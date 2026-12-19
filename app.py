import streamlit as st
import requests
import pandas as pd
import re
from datetime import date, datetime

try:
    import pdfplumber
    HAS_PDFPLUMBER = True
except ImportError:
    HAS_PDFPLUMBER = False

st.set_page_config(page_title="HKJC & SA Racecard Hub", layout="wide")

# ==========================================
# SHARED HELPERS & SESSION STATE
# ==========================================
HKJC_GRAPHQL_URL = "https://hkjc.com"

HKJC_QUERY = """
query racing($date: String, $venueCode: String, $raceNo: Int, $oddsTypes: [OddsType]) {
  raceMeetings(date: $date, venueCode: $venueCode) {
    date
    venueCode
    races {
      no
      raceName_en
      distance
      runners {
        no
        name_en
        barrierDrawNumber
        handicapWeight
        jockey { name_en }
        trainer { name_en }
        scratched
      }
    }
    pmPools(oddsTypes: $oddsTypes, raceNo: $raceNo) {
      oddsType
      oddsNodes {
        combString
        oddsValue
        hotFavourite
      }
    }
  }
}
"""


def parse_float(val):
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def norm_horse_name(name: str) -> str:
    """Normalizes horse names (strips country tags like (AUS) & punctuation) for matching."""
    cleaned = re.sub(r"\([A-Z]{2,4}\)", "", str(name).upper())
    cleaned = re.sub(r"[^A-Z0-9\s]", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


if "hk_saved_picks" not in st.session_state:
    st.session_state.hk_saved_picks = {}
if "sa_saved_picks" not in st.session_state:
    st.session_state.sa_saved_picks = {}
if "sa_formlines_bank" not in st.session_state:
    st.session_state.sa_formlines_bank = {}


# ==========================================
# TAB 1: HKJC LIVE FETCHER
# ==========================================
def fetch_hkjc_race(race_date: str, venue: str, race_no: int):
    payload = {
        "operationName": "racing",
        "variables": {
            "date": race_date,
            "venueCode": venue,
            "raceNo": race_no,
            "oddsTypes": ["WIN", "PLA"],
        },
        "query": HKJC_QUERY,
    }
    headers = {
        "Content-Type": "application/json",
        "Origin": "https://hkjc.com",
        "Referer": "https://hkjc.com",
        "User-Agent": "Mozilla/5.0",
    }

    res = requests.post(HKJC_GRAPHQL_URL, json=payload, headers=headers, timeout=15)
    res.raise_for_status()
    meetings = res.json().get("data", {}).get("raceMeetings", [])

    if not meetings:
        return None, "No meeting found for this date and venue."

    meeting = meetings[0]
    races = {r["no"]: r for r in meeting.get("races", [])}
    target_race = races.get(race_no)

    if not target_race:
        return None, f"Race {race_no} not found (meeting has {len(races)} races)."

    pools = {p["oddsType"]: p["oddsNodes"] for p in meeting.get("pmPools", [])}
    win_map = {str(n["combString"]): n for n in pools.get("WIN", [])}
    pla_map = {str(n["combString"]): n["oddsValue"] for p in pools.get("PLA", [])}

    rows = []
    for r in target_race.get("runners", []):
        no_str = str(r.get("no", ""))
        scratched = r.get("scratched", False)
        win_node = win_map.get(no_str, {})
        raw_win = win_node.get("oddsValue")
        win_num = None if scratched else parse_float(raw_win)
        win_val = "SCR" if scratched else (str(raw_win) if raw_win is not None else "-")
        pla_val = "SCR" if scratched else str(pla_map.get(no_str, "-"))
        fav_flag = "🔥" if win_node.get("hotFavourite") and not scratched else ""

        rows.append({
            "No": int(no_str) if no_str.isdigit() else no_str,
            "Draw": r.get("barrierDrawNumber", "-"),
            "Horse": f"{r.get('name_en', '')} {fav_flag}".strip(),
            "WIN": win_val,
            "WIN_NUM": win_num,
            "PLA": pla_val,
            "Wgt": r.get("handicapWeight", "-"),
            "Jockey": (r.get("jockey") or {}).get("name_en", "-"),
            "Trainer": (r.get("trainer") or {}).get("name_en", "-"),
            "Scratched": scratched,
        })

    df = pd.DataFrame(rows).sort_values("No").reset_index(drop=True)
    meta = f"{venue} R{race_no} — {target_race.get('raceName_en', '')} ({target_race.get('distance', '')}m)"
    return df, meta


# ==========================================
# TAB 2: TUNED FORMGRIDS & SA PARSER
# ==========================================
def parse_sa_text(raw_text: str) -> tuple[pd.DataFrame, str]:
    """
    Auto-detects and parses:
      1. Formgrids 'Formlines' table
      2. Formgrids 'Racecard' table (PrevRuns | No | Horse | Days | MR (HFM) | A S | Equip | Wght | Dr | Trainer | Jockey)
      3. Standard SA Racecards / PDF text
    """
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    upper_blob = raw_text.upper()

    # --- MODE A: Formgrids 'Formlines' Table ---
    if "COMING OUT TO WIN" in upper_blob or "FORM SOURCE" in upper_blob:
        form_rows = []
        current_meeting = ""
        header_re = re.compile(
            r"^(?P<date>\d{4}-\d{2}-\d{2})\s+(?P<venue>[A-Za-z\s]+?)\s+(?P<dist>\d{3,4})\b.*?(?P<pct>\d+(?:\.\d+)?%)\s+(?P<winner>[A-Z0-9\s\'\-\(\)\.]+)$"
        )
        runner_re = re.compile(
            r"^(?P<horse>[A-Z][A-Z0-9\s\'\-\(\)\.]+?)\s+(?P<source>[A-Z][A-Z0-9\s\'\-\(\)\.]+?)\s+(?P<fin>\d{1,2})\s+(?P<lbh>\d+(?:\.\d+)?)\s+(?P<dr>\d{1,2})\s+(?P<wgt>\d{2}(?:\.\d)?)$"
        )

        for ln in lines:
            hm = header_re.match(ln)
            if hm:
                current_meeting = (
                    f"{hm.group('date')} {hm.group('venue').strip()} "
                    f"({hm.group('dist')}m) — Winner: {hm.group('winner').strip()} [{hm.group('pct')}]"
                )
                continue

            rm = runner_re.match(ln)
            if rm:
                form_rows.append({
                    "Horse": rm.group("horse").strip(),
                    "Form Source": rm.group("source").strip(),
                    "Fin": int(rm.group("fin")),
                    "LBH": float(rm.group("lbh")),
                    "Draw": int(rm.group("dr")),
                    "Wgt": float(rm.group("wgt")),
                    "Ref Race": current_meeting or "-",
                })

        if form_rows:
            df = pd.DataFrame(form_rows).drop_duplicates().reset_index(drop=True)
            df.insert(0, "No", range(1, len(df) + 1))
            return df, "Formgrids Formlines"

    # --- MODE B: Formgrids 'Racecard' Table (matches your screenshot) ---
    # Example line:
    # 11.1 7.6 5.9 9.5 4  SKIP THE LINE  27  70 (75)  3 f  A  61  4  Alan Greeff  Richard Fourie
    # Or with missing MR:
    # 2  MAGGIES VISION  28  3 f  A  60  5  D A McKenzie  Kyle Strydom
    fg_card_re = re.compile(
        r"^(?:(?P<prev>[\d\.\s\-/]+?)\s+)?(?P<no>\d{1,2})\s+"
        r"(?P<horse>[A-Z][A-Z0-9\s\'\-\(\)\.]{2,28}?)\s+"
        r"(?P<days>\d{1,3})\s+"
        r"(?:(?P<mr>\d{2,3})(?:\s*\((?P<hfm>\d{2,3})\))?\s+)?"
        r"(?P<age_sex>\d{1,2}\s*[fcgshmFCGSHM])\s+"
        r"(?:(?P<equip>[A-Z]{1,3}(?:\s+[A-Z]{1,3})?)\s+)?"
        r"(?P<wgt>\d{2}(?:\.\d)?)\s+"
        r"(?P<draw>\d{1,2})\s+"
        r"(?P<rest>.+)$"
    )

    fg_rows = []
    for ln in lines:
        if any(hdr in ln.upper() for hdr in ["PREVIOUS RACES", "MR (HFM)", "RACEAVG MR", "CARD A"]):
            continue
        m = fg_card_re.match(ln)
        if m:
            no = int(m.group("no"))
            if no > 24:
                continue
            mr_val = int(m.group("mr")) if m.group("mr") else 0
            hfm_val = m.group("hfm")
            mr_display = f"{mr_val} ({hfm_val})" if (mr_val and hfm_val) else (str(mr_val) if mr_val else "-")

            # Split Trainer and Jockey (often tab-separated or double-space separated)
            rest = m.group("rest").strip()
            parts = re.split(r"\t+|\s{2,}", rest)
            if len(parts) >= 2:
                trainer, jockey = parts[0].strip(), " ".join(parts[1:]).strip()
            else:
                trainer, jockey = rest, "-"

            fg_rows.append({
                "No": no,
                "Draw": m.group("draw"),
                "Horse": re.sub(r"\s+", " ", m.group("horse")).strip(),
                "Days": int(m.group("days")),
                "MR": mr_val,
                "MR (HFM)": mr_display,
                "Wgt": m.group("wgt"),
                "Equip": (m.group("equip") or "-").strip(),
                "Trainer": trainer,
                "Jockey": jockey,
                "Odds": "-",
                "Jockey / Trainer / Notes": f"J: {jockey} | T: {trainer}",
            })

    if fg_rows:
        df = pd.DataFrame(fg_rows).drop_duplicates(subset=["No"]).sort_values("No").reset_index(drop=True)
        return df, "Formgrids Racecard"

    # --- MODE C: Generic Fallback Racecard / PDF Parser ---
    rows = []
    runner_pattern = re.compile(
        r"^(?P<no>\d{1,2})[\.\)\s]+(?P<horse>[A-Z][A-Za-z0-9\s\'\-\.&]{2,28}?)"
        r"(?:\s*\((?P<draw>\d{1,2})\))?"
        r"(?:\s+(?P<wgt>\d{2}(?:\.\d)?))?"
        r"(?:\s+(?P<mr>\d{2,3}))?"
        r"(?:\s+(?P<rest>.*))?$"
    )

    for line in lines:
        if any(skip in line.upper() for skip in ["RACE ", "METRES", "TURF", "POLYTRACK", "MERIT RATED", "NO.", "HORSE"]):
            continue
        m = runner_pattern.match(line)
        if m:
            no = int(m.group("no"))
            if no > 24:
                continue
            horse = re.sub(r"\s+", " ", m.group("horse")).strip()
            draw = m.group("draw") or "-"
            wgt = m.group("wgt") or "-"
            mr = int(m.group("mr")) if m.group("mr") else 0
            rest = (m.group("rest") or "").strip()

            odds_match = re.search(r"(\d+/\d+|\d+\.\d{1,2})\s*$", rest)
            odds_str = odds_match.group(1) if odds_match else "-"
