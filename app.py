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

HKJC_GRAPHQL_URL = "https://" + "info.cld.hkjc.com/graphql/base/"


HKJC_QUERY = """
query racing($date: String, $venueCode: String, $raceNo: Int, $oddsTypes: [OddsType]) {
  raceMeetings(date: $date, venueCode: $venueCode) {
    id
    status
    venueCode
    date
    pmPools(oddsTypes: $oddsTypes, raceNo: $raceNo) {
      id
      status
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

def fetch_hkjc_race(race_date: str, venue: str, race_no: int):
    # 1. Fetch official HKJC HTML racecard (works without GraphQL whitelisting)
    slash_date = race_date.replace("-", "/")
    card_url = (
        "https://" + f"https://hkjc.com{slash_date}&Racecourse={venue}&RaceNo={race_no}"
    )
    headers = {"User-Agent": "Mozilla/5.0"}
    html_res = requests.get(card_url, headers=headers, timeout=15)
    html_res.raise_for_status()

    tables = pd.read_html(html_res.text)
    card_df = None
    for tbl in tables:
        cols = [str(c).strip() for c in tbl.columns]
        if any("Horse No" in c for c in cols) and any("Jockey" in c for c in cols):
            card_df = tbl.copy()
            card_df.columns = cols
            break

    if card_df is None or card_df.empty:
        return None, f"No HKJC racecard published for {venue} R{race_no} on {race_date} (HKJC races Wednesdays & Sundays)."

    # 2. Try fetching live WIN/PLA pool odds from HKJC GraphQL (best-effort)
    win_map, pla_map = {}, {}
    try:
        payload = {
            "operationName": "racing",
            "variables": {"date": race_date, "venueCode": venue, "raceNo": race_no, "oddsTypes": ["WIN", "PLA"]},
            "query": HKJC_QUERY,
        }
        gql_headers = {
            "Content-Type": "application/json",
            "Origin": "https://" + "bet.hkjc.com",
            "Referer": "https://" + "bet.hkjc.com/",
            "User-Agent": "Mozilla/5.0",
        }
        g_res = requests.post(HKJC_GRAPHQL_URL, json=payload, headers=gql_headers, timeout=10)
        if g_res.ok:
            meetings = g_res.json().get("data", {}).get("raceMeetings", [])
            if meetings:
                pools = {p["oddsType"]: p["oddsNodes"] for p in meetings[0].get("pmPools", [])}
                win_map = {str(n["combString"]): n for n in pools.get("WIN", [])}
                pla_map = {str(n["combString"]): n["oddsValue"] for n in pools.get("PLA", [])}
    except Exception:
        pass

    rows = []
    for _, r in card_df.iterrows():
        no_str = str(r.get("Horse No.", "")).strip()
        if not no_str.isdigit():
            continue
        horse_name = str(r.get("Horse", "-")).strip()
        wgt = str(r.get("Wt.", "-")).strip()
        jockey = str(r.get("Jockey", "-")).strip()
        draw = str(r.get("Draw", "-")).strip()
        trainer = str(r.get("Trainer", "-")).strip()
        rtg = str(r.get("Rtg.", "-")).strip()
        form = str(r.get("Last 6 Runs", "-")).strip()

        scratched = "SCR" in horse_name.upper() or "WITHDRAWN" in horse_name.upper()
        win_node = win_map.get(no_str, {})
        raw_win = win_node.get("oddsValue")
        win_num = None if scratched else parse_float(raw_win)
        win_val = "SCR" if scratched else (str(raw_win) if raw_win is not None else "-")
        pla_val = "SCR" if scratched else str(pla_map.get(no_str, "-"))
        fav_flag = "🔥" if win_node.get("hotFavourite") and not scratched else ""

        rows.append({
            "No": int(no_str),
            "Draw": draw,
            "Horse": f"{horse_name} (Rtg {rtg}) {fav_flag}".strip(),
            "WIN": win_val,
            "WIN_NUM": win_num,
            "PLA": pla_val,
            "Wgt": wgt,
            "Jockey": f"{jockey} [{form}]",
            "Trainer": trainer,
            "Scratched": scratched,
        })

    if not rows:
        return None, f"Could not parse runners for {venue} R{race_no} on {race_date}."

    df = pd.DataFrame(rows).sort_values("No").reset_index(drop=True)
    meta = f"{venue} R{race_no} — HKJC Racecard ({race_date})"
    return df, meta


def fetch_hkjc_race(race_date: str, venue: str, race_no: int):
    # 1. Fetch official HKJC HTML racecard (works without GraphQL whitelisting)
    slash_date = race_date.replace("-", "/")
    card_url = (
        "https://" + f"https://hkjc.com{slash_date}&Racecourse={venue}&RaceNo={race_no}"
    )
    headers = {"User-Agent": "Mozilla/5.0"}
    html_res = requests.get(card_url, headers=headers, timeout=15)
    html_res.raise_for_status()

    tables = pd.read_html(html_res.text)
    card_df = None
    for tbl in tables:
        cols = [str(c).strip() for c in tbl.columns]
        if any("Horse No" in c for c in cols) and any("Jockey" in c for c in cols):
            card_df = tbl.copy()
            card_df.columns = cols
            break

    if card_df is None or card_df.empty:
        return None, f"No HKJC racecard published for {venue} R{race_no} on {race_date} (HKJC races Wednesdays & Sundays)."

    # 2. Try fetching live WIN/PLA pool odds from HKJC GraphQL (best-effort)
    win_map, pla_map = {}, {}
    try:
        payload = {
            "operationName": "racing",
            "variables": {"date": race_date, "venueCode": venue, "raceNo": race_no, "oddsTypes": ["WIN", "PLA"]},
            "query": HKJC_QUERY,
        }
        gql_headers = {
            "Content-Type": "application/json",
            "Origin": "https://" + "bet.hkjc.com",
            "Referer": "https://" + "bet.hkjc.com/",
            "User-Agent": "Mozilla/5.0",
        }
        g_res = requests.post(HKJC_GRAPHQL_URL, json=payload, headers=gql_headers, timeout=10)
        if g_res.ok:
            meetings = g_res.json().get("data", {}).get("raceMeetings", [])
            if meetings:
                pools = {p["oddsType"]: p["oddsNodes"] for p in meetings[0].get("pmPools", [])}
                win_map = {str(n["combString"]): n for n in pools.get("WIN", [])}
                pla_map = {str(n["combString"]): n["oddsValue"] for n in pools.get("PLA", [])}
    except Exception:
        pass

    rows = []
    for _, r in card_df.iterrows():
        no_str = str(r.get("Horse No.", "")).strip()
        if not no_str.isdigit():
            continue
        horse_name = str(r.get("Horse", "-")).strip()
        wgt = str(r.get("Wt.", "-")).strip()
        jockey = str(r.get("Jockey", "-")).strip()
        draw = str(r.get("Draw", "-")).strip()
        trainer = str(r.get("Trainer", "-")).strip()
        rtg = str(r.get("Rtg.", "-")).strip()
        form = str(r.get("Last 6 Runs", "-")).strip()

        scratched = "SCR" in horse_name.upper() or "WITHDRAWN" in horse_name.upper()
        win_node = win_map.get(no_str, {})
        raw_win = win_node.get("oddsValue")
        win_num = None if scratched else parse_float(raw_win)
        win_val = "SCR" if scratched else (str(raw_win) if raw_win is not None else "-")
        pla_val = "SCR" if scratched else str(pla_map.get(no_str, "-"))
        fav_flag = "🔥" if win_node.get("hotFavourite") and not scratched else ""

        rows.append({
            "No": int(no_str),
            "Draw": draw,
            "Horse": f"{horse_name} (Rtg {rtg}) {fav_flag}".strip(),
            "WIN": win_val,
            "WIN_NUM": win_num,
            "PLA": pla_val,
            "Wgt": wgt,
            "Jockey": f"{jockey} [{form}]",
            "Trainer": trainer,
            "Scratched": scratched,
        })

    if not rows:
        return None, f"Could not parse runners for {venue} R{race_no} on {race_date}."

    df = pd.DataFrame(rows).sort_values("No").reset_index(drop=True)
    meta = f"{venue} R{race_no} — HKJC Racecard ({race_date})"
    return df, meta



def parse_float(val):
    try:
        return float(val)
    except (TypeError, ValueError):
        return None

def norm_horse_name(name: str) -> str:
    cleaned = re.sub(r"\([A-Z]{2,4}\)", "", str(name).upper())
    cleaned = re.sub(r"[^A-Z0-9\s]", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()

if "hk_saved_picks" not in st.session_state:
    st.session_state.hk_saved_picks = {}
if "sa_saved_picks" not in st.session_state:
    st.session_state.sa_saved_picks = {}
if "sa_formlines_bank" not in st.session_state:
    st.session_state.sa_formlines_bank = {}

RACING_API_USER = ""  # Optional: your free theracingapi.com username
RACING_API_PASS = ""  # Optional: your free theracingapi.com password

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
        "Origin": "https://" + "https://hkjc.com",
        "Referer": "https://" + "https://hkjc.com",
        "User-Agent": "Mozilla/5.0",
    }
    res = requests.post(HKJC_GRAPHQL_URL, json=payload, headers=headers, timeout=15)
    if not res.ok:
        return None, f"HKJC API ({res.status_code}): {res.text[:250]}"

    body = res.json()
    if "errors" in body:
        return None, f"HKJC GraphQL Error: {body['errors'][0].get('message', body['errors'])}"

    meetings = body.get("data", {}).get("raceMeetings", [])
    if not meetings:
        return None, "No HKJC meeting found for this date and venue."

    pools = {p["oddsType"]: p["oddsNodes"] for p in meetings[0].get("pmPools", [])}
    win_map = {str(n["combString"]): n for n in pools.get("WIN", [])}
    pla_map = {str(n["combString"]): n["oddsValue"] for n in pools.get("PLA", [])}

    if not win_map and not pla_map:
        return None, f"No pool odds open yet for {venue} Race {race_no} on {race_date}."

    # Optional: Enrich with runner names, draws, weights & jockeys from The Racing API free tier
    runner_meta = {}
    if RACING_API_USER and RACING_API_PASS:
        try:
            r_res = requests.get(
                "https://" + "https://theracingapi.com",
                auth=(RACING_API_USER, RACING_API_PASS),
                params={"region_codes": ["hk"], "date": race_date},
                timeout=10,
            )
            if r_res.ok:
                cards = [c for c in r_res.json().get("racecards", []) if venue in c.get("course", "").upper() or True]
                if len(cards) >= race_no:
                    for run in cards[race_no - 1].get("runners", []):
                        runner_meta[str(run.get("number", ""))] = run
        except Exception:
            pass

    all_nos = sorted(set(win_map.keys()) | set(pla_map.keys()), key=lambda x: int(x) if x.isdigit() else 999)
    rows = []
    for no_str in all_nos:
        win_node = win_map.get(no_str, {})
        raw_win = win_node.get("oddsValue")
        scratched = str(raw_win).upper() in ["SCR", "NONE", ""] and raw_win is not None
        win_num = None if scratched else parse_float(raw_win)
        win_val = "SCR" if scratched else (str(raw_win) if raw_win is not None else "-")
        pla_val = "SCR" if scratched else str(pla_map.get(no_str, "-"))
        fav_flag = "🔥" if win_node.get("hotFavourite") and not scratched else ""

        extra = runner_meta.get(no_str, {})
        horse_name = extra.get("horse", f"Runner #{no_str}")
        rows.append({
            "No": int(no_str) if no_str.isdigit() else no_str,
            "Draw": extra.get("draw", "-"),
            "Horse": f"{horse_name} {fav_flag}".strip(),
            "WIN": win_val,
            "WIN_NUM": win_num,
            "PLA": pla_val,
            "Wgt": extra.get("lbs", "-"),
            "Jockey": extra.get("jockey", "-"),
            "Trainer": extra.get("trainer", "-"),
            "Scratched": scratched,
        })

    df = pd.DataFrame(rows).sort_values("No").reset_index(drop=True)
    meta = f"{venue} Race {race_no} — Live HKJC Pool Odds ({race_date})"
    return df, meta



def parse_sa_text(raw_text: str) -> tuple[pd.DataFrame, str]:
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    upper_blob = raw_text.upper()

    if "COMING OUT TO WIN" in upper_blob or "FORM SOURCE" in upper_blob:
        form_rows = []
        current_meeting = ""
        header_re = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2})\s+(?P<venue>[A-Za-z\s]+?)\s+(?P<dist>\d{3,4})\b.*?(?P<pct>\d+(?:\.\d+)?%)\s+(?P<winner>[A-Z0-9\s\'\-\(\)\.]+)$")
        runner_re = re.compile(r"^(?P<horse>[A-Z][A-Z0-9\s\'\-\(\)\.]+?)\s+(?P<source>[A-Z][A-Z0-9\s\'\-\(\)\.]+?)\s+(?P<fin>\d{1,2})\s+(?P<lbh>\d+(?:\.\d+)?)\s+(?P<dr>\d{1,2})\s+(?P<wgt>\d{2}(?:\.\d)?)$")
        for ln in lines:
            hm = header_re.match(ln)
            if hm:
                current_meeting = f"{hm.group('date')} {hm.group('venue').strip()} ({hm.group('dist')}m) — Winner: {hm.group('winner').strip()} [{hm.group('pct')}]"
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
        if m and int(m.group("no")) <= 24:
            mr_val = int(m.group("mr")) if m.group("mr") else 0
            hfm_val = m.group("hfm")
            mr_display = f"{mr_val} ({hfm_val})" if (mr_val and hfm_val) else (str(mr_val) if mr_val else "-")
            rest = m.group("rest").strip()
            parts = re.split(r"\t+|\s{2,}", rest)
            trainer, jockey = (parts[0].strip(), " ".join(parts[1:]).strip()) if len(parts) >= 2 else (rest, "-")
            fg_rows.append({
                "No": int(m.group("no")),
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
        return pd.DataFrame(fg_rows).drop_duplicates(subset=["No"]).sort_values("No").reset_index(drop=True), "Formgrids Racecard"

    rows = []
    runner_pattern = re.compile(r"^(?P<no>\d{1,2})[\.\)\s]+(?P<horse>[A-Z][A-Za-z0-9\s\'\-\.&]{2,28}?)(?:\s*\((?P<draw>\d{1,2})\))?(?:\s+(?P<wgt>\d{2}(?:\.\d)?))?(?:\s+(?P<mr>\d{2,3}))?(?:\s+(?P<rest>.*))?$")
    for line in lines:
        if any(skip in line.upper() for skip in ["RACE ", "METRES", "TURF", "POLYTRACK", "MERIT RATED", "NO.", "HORSE"]):
            continue
        m = runner_pattern.match(line)
        if m and int(m.group("no")) <= 24:
            mr = int(m.group("mr")) if m.group("mr") else 0
            rest = (m.group("rest") or "").strip()
            odds_match = re.search(r"(\d+/\d+|\d+\.\d{1,2})\s*$", rest)
            rows.append({
                "No": int(m.group("no")),
                "Draw": m.group("draw") or "-",
                "Horse": re.sub(r"\s+", " ", m.group("horse")).strip(),
                "Days": "-",
                "MR": mr,
                "MR (HFM)": str(mr) if mr else "-",
                "Wgt": m.group("wgt") or "-",
                "Equip": "-",
                "Trainer": "-",
                "Jockey": "-",
                "Odds": odds_match.group(1) if odds_match else "-",
                "Jockey / Trainer / Notes": (rest[:odds_match.start()].strip() if odds_match else rest) or "-",
            })
    if not rows:
        return pd.DataFrame(), "Unknown"
    return pd.DataFrame(rows).drop_duplicates(subset=["No"]).sort_values("No").reset_index(drop=True), "SA Racecard"
st.title("🏇 Dual Racecard Hub: HK & South Africa")
tab_hk, tab_sa = st.tabs(["🇭🇰 Hong Kong (Live HKJC)", "🇿🇦 South Africa (Parser & Formlines)"])

with tab_hk:
    col1, col2, col3, col4 = st.columns([2, 1, 1, 2])
    with col1:
        hk_date = st.date_input("Race Date", value=date.today(), key="hk_date")
    with col2:
        hk_venue = st.selectbox("Venue", ["ST", "HV"], key="hk_venue")
    with col3:
        hk_race_no = st.number_input("Race #", min_value=1, max_value=12, value=1, step=1, key="hk_race")
    with col4:
        auto_refresh = st.toggle("Auto-Refresh (30s)", value=True, key="hk_auto")
        refresh_sec = st.slider("Interval (sec)", 10, 120, 30, disabled=not auto_refresh, key="hk_int")

    with st.expander("🎯 Value / Overlay Filter", expanded=False):
        vcol1, vcol2 = st.columns(2)
        with vcol1:
            min_overlay = st.number_input("Min Overlay WIN Odds", 1.5, 100.0, 6.0, 0.5, key="hk_min_o")
        with vcol2:
            max_overlay = st.number_input("Max Overlay WIN Odds", 2.0, 200.0, 25.0, 1.0, key="hk_max_o")
        custom_raw = st.text_input("Custom Targets (e.g. 3:5.5, 7:10.0)", key="hk_targets")

    custom_targets = {}
    for item in custom_raw.split(","):
        if ":" in item:
            h_p, o_p = item.split(":", 1)
            if h_p.strip().isdigit() and parse_float(o_p.strip()) is not None:
                custom_targets[int(h_p.strip())] = parse_float(o_p.strip())

    @st.fragment(run_every=(refresh_sec if auto_refresh else None))
    def render_hk_fragment():
        t1, t2 = st.columns([3, 1])
        with t2:
            if st.button("🔄 Refresh Now", use_container_width=True, key="hk_ref_btn"):
                st.rerun(scope="fragment")
        try:
            d_str = hk_date.strftime("%Y-%m-%d")
            df, info = fetch_hkjc_race(d_str, hk_venue, int(hk_race_no))
            if df is None:
                st.warning(info)
                return

            def flag_runner(row):
                if row["Scratched"] or row["WIN_NUM"] is None:
                    return ""
                w, h_no = row["WIN_NUM"], row["No"]
                if h_no in custom_targets:
                    return f"💎 Target ≥{custom_targets[h_no]}" if w >= custom_targets[h_no] else ""
                return "💰 Value" if (min_overlay <= w <= max_overlay) else ""

            df["Flag"] = df.apply(flag_runner, axis=1)
            with t1:
                st.subheader(info)
                st.caption(f"Last updated: {datetime.now().strftime('%H:%M:%S')}")

            st.dataframe(df[["No", "Draw", "Horse", "WIN", "PLA", "Flag", "Wgt", "Jockey", "Trainer"]], use_container_width=True, hide_index=True)
            st.divider()
            st.markdown("#### 📋 HK Quick Pick & Copy")
            active = df[~df["Scratched"]]
            opts = [f"#{r['No']} {r['Horse']} (WIN {r['WIN']})" for _, r in active.iterrows()]
            picked = st.multiselect("Top picks:", opts, default=opts[:3] if len(opts) >= 3 else opts, key=f"hk_pick_{d_str}_{hk_venue}_{hk_race_no}")
            r_key = f"{hk_venue} R{hk_race_no}"
            line = f"{r_key} ({d_str}): " + (", ".join(picked) if picked else "None")

            b1, b2 = st.columns(2)
            with b1:
                if st.button("➕ Save HK Race", use_container_width=True, key="hk_save"):
                    st.session_state.hk_saved_picks[r_key] = line
                    st.success(f"Saved {r_key}")
            with b2:
                if st.button("🗑️ Clear HK Sheet", use_container_width=True, key="hk_clear"):
                    st.session_state.hk_saved_picks = {}
                    st.rerun(scope="fragment")
            st.code("\n".join(st.session_state.hk_saved_picks.values()) if st.session_state.hk_saved_picks else line, language="text")
        except Exception as e:
            st.error(f"HKJC fetch error: {e}")

    render_hk_fragment()

with tab_sa:
    bank_count = len(st.session_state.sa_formlines_bank)
    fbar1, fbar2 = st.columns([3, 1])
    with fbar1:
        if bank_count > 0:
            st.info(f"🔥 **Formlines Bank Active:** {bank_count} hot-form horse(s) stored for auto-matching.")
        else:
            st.caption("Tip: Paste a Formgrids 'Formlines' table first and save it to auto-flag hot-form runners on today's racecard.")
    with fbar2:
        if bank_count > 0 and st.button("🧹 Clear Bank", use_container_width=True):
            st.session_state.sa_formlines_bank = {}
            st.rerun()

    scol1, scol2, scol3 = st.columns([2, 2, 1])
    with scol1:
        sa_track = st.selectbox("SA Track", ["Fairview", "Turffontein", "Vaal", "Kenilworth", "Durbanville", "Greyville", "Scottsville"], key="sa_track")
    with scol2:
        sa_date = st.date_input("Meeting Date", value=date.today(), key="sa_date")
    with scol3:
        sa_race_no = st.number_input("Race #", min_value=1, max_value=12, value=1, step=1, key="sa_race")

    input_mode = st.radio("Input Source", ["📋 Paste Formgrids (Racecard or Formlines)", "📄 Upload Racecard PDF"], horizontal=True)
    extracted_text = ""
    if input_mode.startswith("📋"):
        extracted_text = st.text_area("Copy & paste directly from Formgrids:", height=180)
    else:
        uploaded_pdf = st.file_uploader("Upload SA Racecard PDF", type=["pdf"])
        if uploaded_pdf is not None and HAS_PDFPLUMBER:
            with pdfplumber.open(uploaded_pdf) as pdf:
                selected_page = st.selectbox("Select PDF Page", list(range(1, len(pdf.pages) + 1)), key="sa_pdf_page")
                extracted_text = pdf.pages[selected_page - 1].extract_text() or ""

    if extracted_text.strip():
        sa_df, detected_mode = parse_sa_text(extracted_text)
        if sa_df.empty:
            st.warning("Could not detect runner rows. Check that you copied the runner rows cleanly.")
        else:
            st.caption(f"✅ Auto-detected format: **{detected_mode}** ({len(sa_df)} entries)")
            if detected_mode == "Formgrids Formlines":
                sa_df["Tag"] = sa_df.apply(lambda r: " ".join([x for x in ["🔥 Placed/Close" if r["Fin"] <= 3 else ("⚡ Tight LBH" if r["LBH"] <= 2.5 else ""), "🎯 Low Draw" if r["Draw"] <= 4 else ""] if x]), axis=1)
                st.dataframe(sa_df[["No", "Horse", "Form Source", "Fin", "LBH", "Draw", "Wgt", "Tag", "Ref Race"]], use_container_width=True, hide_index=True)
                if st.button("💾 Save These Horses to Formlines Matcher Bank", type="primary", use_container_width=True):
                    for _, r in sa_df.iterrows():
                        k = norm_horse_name(r["Horse"])
                        if k:
                            st.session_state.sa_formlines_bank[k] = {"source": r["Form Source"], "fin": r["Fin"], "lbh": r["LBH"], "ref": r["Ref Race"]}
                    st.success("Stored! Now paste a daily racecard to see automatic matches.")
                sa_opts = [f"{r['Horse']} (ex-{r['Form Source']}, Fin {r['Fin']}, {r['LBH']}L)" for _, r in sa_df.iterrows()]
                sa_key = f"{sa_track} Formlines"
            else:
                max_mr = sa_df["MR"].max()
                def tag_sa(r):
                    b = []
                    nn = norm_horse_name(r["Horse"])
                    if nn in st.session_state.sa_formlines_bank:
                        fl = st.session_state.sa_formlines_bank[nn]
                        b.append(f"🔥 Hot Form (Fin {fl['fin']}, {fl['lbh']}L)")
                    if max_mr > 0 and r["MR"] == max_mr:
                        b.append("⭐ Top MR")
                    if str(r["Draw"]).isdigit() and 1 <= int(r["Draw"]) <= 4:
                        b.append("🎯 Low Draw")
                    return " | ".join(b)
                sa_df["Tag"] = sa_df.apply(tag_sa, axis=1)
                cols = ["No", "Draw", "Horse", "MR (HFM)", "Wgt", "Days", "Equip", "Tag", "Jockey", "Trainer"] if detected_mode == "Formgrids Racecard" else ["No", "Draw", "Horse", "Wgt", "MR", "Odds", "Tag", "Jockey / Trainer / Notes"]
                st.dataframe(sa_df[cols], use_container_width=True, hide_index=True)
                sa_opts = [f"#{r['No']} {r['Horse']} (Dr {r['Draw']}, MR {r['MR (HFM)']})" for _, r in sa_df.iterrows()]
                sa_key = f"{sa_track} R{sa_race_no}"

            st.divider()
            sa_picked = st.multiselect("Select SA picks:", sa_opts, default=sa_opts[:3] if len(sa_opts) >= 3 else sa_opts, key=f"sa_pick_{sa_key}_{detected_mode}")
            sa_line = f"{sa_key} ({sa_date.strftime('%Y-%m-%d')}): " + (", ".join(sa_picked) if sa_picked else "None")
            sb1, sb2 = st.columns(2)
            with sb1:
                if st.button("➕ Save SA Picks", use_container_width=True, key="sa_save"):
                    st.session_state.sa_saved_picks[sa_key] = sa_line
                    st.success(f"Saved {sa_key}")
            with sb2:
                if st.button("🗑️ Clear SA Sheet", use_container_width=True, key="sa_clear"):
                    st.session_state.sa_saved_picks = {}
                    st.rerun()
            st.code("\n".join(st.session_state.sa_saved_picks.values()) if st.session_state.sa_saved_picks else sa_line, language="text")

if st.session_state.hk_saved_picks or st.session_state.sa_saved_picks:
    st.divider()
    st.subheader("🌍 Master Daily Sheet (HK + SA Combined)")
    master_lines = []
    if st.session_state.hk_saved_picks:
        master_lines.append("=== 🇭🇰 HONG KONG ===")
        master_lines.extend(st.session_state.hk_saved_picks.values())
    if st.session_state.sa_saved_picks:
        if master_lines:
            master_lines.append("")
        master_lines.append("=== 🇿🇦 SOUTH AFRICA ===")
        master_lines.extend(st.session_state.sa_saved_picks.values())
    master_text = "\n".join(master_lines)
    st.code(master_text, language="text")
    st.download_button(
        "⬇️ Download Combined Daily Picks (.txt)",
        master_text,
        file_name=f"Daily_Picks_{date.today().strftime('%Y-%m-%d')}.txt",
        use_container_width=True,
    )

