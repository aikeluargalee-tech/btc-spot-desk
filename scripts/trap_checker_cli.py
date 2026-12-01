#!/usr/bin/env python3
"""Tab #05 Spot Trap Checker CLI Engine & Decision Scanner (zero external deps).

Computes live market state in memory via engine/ (no mutation of ledger/state),
evaluates the Phase-1 Traffic Light + 11 live trap radar rules matching traps.js,
and optionally scans user trade plans (--action/--entry/--stop/--target/--flags/--text)
and retrieves trap defense guides (--trap-id).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _repo_commit() -> str | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        )
        return res.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None

from engine.config import load_config  # noqa: E402
from engine.context_overlays import compute_context_overlays  # noqa: E402
from engine.data_fetcher import fetch_all_market_data  # noqa: E402
from engine.news_macro_engine import compute_news_macro  # noqa: E402
from engine.positioning_matrix import compute_positioning_matrix_g  # noqa: E402
from engine.regime_engine import compute_regime  # noqa: E402
from engine.signal_engine import identify_structural_levels  # noqa: E402
from engine.spot_magnet_engine import compute_spot_magnet  # noqa: E402

DEFAULT_OUTPUT = Path("data") / "trap_radar_card.json"
DEFAULT_TRAPS_BUNDLE = REPO_ROOT / "data" / "spot_traps.json"

SITUATION_CHIPS = [
    {"id": "flag_chase_1h", "trapId": "trap_01", "label": "Chasing a fast 1H green candle"},
    {"id": "flag_mid_candle", "trapId": "trap_02", "label": "Entering before candle closes"},
    {"id": "flag_no_retest", "trapId": "trap_03", "label": "Buying breakout without retest"},
    {"id": "flag_panic_dump", "trapId": "trap_04", "label": "Panic-selling on a red drop"},
    {"id": "flag_above_cluster", "trapId": "trap_05", "label": "Buying support above lower liq band"},
    {"id": "flag_short_squeeze", "trapId": "trap_06", "label": "Expecting big overhead squeeze"},
    {"id": "flag_tight_stop", "trapId": "trap_07", "label": "Tight stop just under 1H low"},
    {"id": "flag_order_wall", "trapId": "trap_08", "label": "Trusting a huge order-book wall"},
    {"id": "flag_cheap_dip", "trapId": "trap_15", "label": "Price looks cheap — buying the dip"},
    {"id": "flag_indicators", "trapId": "trap_16", "label": "RSI / MACD / EMA all turned green"},
    {"id": "flag_weekend", "trapId": "trap_13", "label": "Weekend / thin-holiday move"},
    {"id": "flag_chat_target", "trapId": "bonus_b1", "label": "Bold chart target from chat / X"},
]

TEXT_RULES = [
    {
        "id": "bonus_b1",
        "re": re.compile(r"\$\s*\d{2,3}\s*k\b|\b(1[0-9]|2[0-9]|3[0-9])k\b|descending triangle|rising wedge|measured move|bear flag|bull flag|black monday|black friday|catching knives|guaranteed|100% crash|going to \$\d", re.I),
        "sev": "HIGH",
        "msg": "Pasted text contains a bold chart projection or dramatic price target — audit whether it is a prophecy or a conditional If-Then map.",
    },
    {"id": "trap_01", "re": re.compile(r"1h\s*(green|candle|break)|chasing|fomo|4h\s*resistance|pumping\s*fast", re.I), "sev": "WARN", "msg": "Mentions 1H velocity or chasing near resistance (#01)."},
    {"id": "trap_02", "re": re.compile(r"mid[- ]?candle|before\s*(the\s*)?close|wick|live\s*bar|hasn'?t\s*closed", re.I), "sev": "WARN", "msg": "Mentions live candle wicks / unclosed bars (#02)."},
    {"id": "trap_03", "re": re.compile(r"breakout|broke\s*out|retest|failed\s*break", re.I), "sev": "WARN", "msg": "Mentions breakout entry — verify 4H close + polarity retest & real spot volume (#03)."},
    {"id": "trap_04", "re": re.compile(r"panic|capitulat|dumping|all\s*out|sell\s*everything", re.I), "sev": "WARN", "msg": "Mentions panic-selling / crash fear — separate Core BTC from Tactical USDT (#04)."},
    {"id": "trap_05", "re": re.compile(r"heatmap|coinglass|liq(uidation)?\s*(band|cluster|pool)|unswept|support\s*touch", re.I), "sev": "WARN", "msg": "Mentions heatmap / support bounce — verify lower Pull Score wasn't left unswept (#05)."},
    {"id": "trap_06", "re": re.compile(r"short\s*squeeze|overhead\s*cluster|ghost\s*band|squeeze\s*fuel", re.I), "sev": "WARN", "msg": "Assumes overhead liquidity forces a squeeze — check stale clusters, distance >=6%, and BTC OI (#06)."},
    {"id": "trap_07", "re": re.compile(r"stop[- ]?loss|stop\s*limit|oco|swing\s*low|tight\s*stop|stopped\s*out", re.I), "sev": "WARN", "msg": "Mentions tight stops — check ATR buffer and normal daily range (#07)."},
    {"id": "trap_08", "re": re.compile(r"order\s*book|bid\s*wall|ask\s*wall|spoof|buy\s*wall|sell\s*wall", re.I), "sev": "WARN", "msg": "Cites resting order-book walls — unexecuted depth can vanish on contact (#08)."},
    {"id": "trap_09", "re": re.compile(r"deleverag|oi\s*(drop|fell|down)|clean\s*reset|leverage\s*flushed", re.I), "sev": "WARN", "msg": "Claims leverage flushed — audit BTC-unit OI, not USD notional OI (#09)."},
    {"id": "trap_10", "re": re.compile(r"funding\s*rate|0\.01%|neutral\s*funding|overheated\s*long", re.I), "sev": "WARN", "msg": "References funding — remember +0.01%/8h is venue clamp baseline, not crowding (#10)."},
    {"id": "trap_11", "re": re.compile(r"relief\s*bounce|short[- ]?cover|v[- ]?shape|hollow\s*rally", re.I), "sev": "WARN", "msg": "Mentions sharp rebound — verify whether BTC OI rose or fell during the bounce (#11)."},
    {"id": "trap_12", "re": re.compile(r"etf|ibit|fbtc|basis\s*trade|arbitrage\s*unwind|farside|t\+1|treasury", re.I), "sev": "WARN", "msg": "Mentions ETF / basis trade — real spot redemptions still weigh on books regardless of motive; mind T+1 lag (#12)."},
    {"id": "trap_13", "re": re.compile(r"weekend|saturday|sunday|holiday|cme\s*gap", re.I), "sev": "WARN", "msg": "Mentions weekend / holiday price action — apply liquidity discount until Monday confirmation (#13)."},
    {"id": "trap_14", "re": re.compile(r"\bcpi\b|\bpce\b|\bfomc\b|\bnfp\b|powell|fed\s*rate|options\s*expir|headline", re.I), "sev": "WARN", "msg": "Mentions macro event catalyst — enforce 15m post-print blackout before acting (#14)."},
    {"id": "trap_15", "re": re.compile(r"cheap|discount|buy\s*the\s*dip|btfd|dip\s*buy|bottom\s*is\s*in", re.I), "sev": "HIGH", "msg": "Uses 'cheap / buy the dip' reasoning — always gate dip-buying through Phase 1 flow status (#15)."},
    {"id": "trap_16", "re": re.compile(r"\brsi\b|\bmacd\b|ema\s*cross|golden\s*cross|oscillator|indicators?\s*(all|turn)", re.I), "sev": "WARN", "msg": "Relies on lagging oscillators — verify chart location & higher-timeframe wall first (#16)."},
]

RE_MENTIONS_PRICE = re.compile(r"(\$\s*\d{2,3}[,\d]*k?|\b\d{2,3}k\b)", re.I)
RE_MENTIONS_INVAL = re.compile(r"invalidat|cancel|wrong\s*if|stop[- ]?loss|\bsl\b|close\s*(above|below)|unless", re.I)


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _fmt_usd(val: Any) -> str:
    if not _is_num(val):
        return "—"
    return f"${round(float(val)):,}"


def _fmt_pct(val: Any, decimals: int = 2) -> str:
    if not _is_num(val):
        return "—"
    v = float(val)
    return f"{'+' if v >= 0 else ''}{v:.{decimals}f}%"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, default=str)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def load_traps_bundle(path: Path = DEFAULT_TRAPS_BUNDLE) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def compute_traffic_light(state: dict[str, Any] | None) -> dict[str, str]:
    etf = (state or {}).get("etf") or {}
    regime = (state or {}).get("regime") or {}
    macro_st = ((state or {}).get("news_macro") or {}).get("macro_bias", {}).get("status")

    etf5 = etf.get("sum5_usd_m")
    etf1 = etf.get("latest_usd_m")
    d_bias = regime.get("daily_bias")
    score = regime.get("score")

    color = "AMBER"
    label = "AMBER (Selective / Defensive)"
    if (_is_num(etf5) and float(etf5) <= -500.0) or (d_bias == "BEAR" and _is_num(score) and float(score) < 45.0):
        color = "RED"
        label = "RED (Defensive USDT Priority)"
    elif (
        _is_num(etf5)
        and float(etf5) >= 250.0
        and d_bias == "BULL"
        and _is_num(score)
        and float(score) >= 58.0
        and macro_st != "RISK_OFF"
    ):
        color = "GREEN"
        label = "GREEN (Constructive 1.0x Execution)"

    reasons: list[str] = []
    if _is_num(etf5):
        v5 = float(etf5)
        reasons.append(f"5D ETF {'+' if v5 >= 0 else ''}${v5:.1f}M (settled {etf.get('latest_date') or 'latest'})")
    if _is_num(etf1) and float(etf1) < -200.0:
        reasons.append(f"1D ETF ${float(etf1):.1f}M")
    if d_bias:
        reasons.append(f"1D Bias {d_bias}")
    if _is_num(score):
        reasons.append(f"4H Score {float(score):.1f}/100")

    return {"color": color, "label": label, "summary": " · ".join(reasons) or "Telemetry pending"}


def evaluate_live_radar(state: dict[str, Any] | None) -> dict[str, Any]:
    if not state:
        return {
            "traffic_light": {"color": "AMBER", "label": "AMBER (Loading)", "summary": "Waiting for telemetry"},
            "alerts_by_id": {},
            "active_ids": [],
            "watch_ids": [],
        }

    tl = compute_traffic_light(state)
    sm = state.get("spot_magnet") or {}
    m = sm.get("metrics") or {}
    lsce = sm.get("lsce") or {}
    mag = sm.get("magnets") or {}
    ov = state.get("context_overlays") or {}
    mt_l = ov.get("market_time_l") or {}
    etf_reg = ov.get("etf_flow_regime") or {}
    etf = state.get("etf") or {}
    pm_g = state.get("positioning_matrix_g") or {}
    us10y = ((state.get("news_macro") or {}).get("cross_asset") or {}).get("us10y", {}).get("value")
    cal = state.get("macro_calendar") or (state.get("news_macro") or {}).get("calendar_usd") or []
    alerts_by_id: dict[str, dict[str, str]] = {}

    def add_alert(trap_id: str, status: str, reason: str) -> None:
        alerts_by_id[trap_id] = {"id": trap_id, "status": status, "reason": reason}

    # #12 Basis-Trade Unwind & T+1 ETF Lag
    basis = m.get("futures_basis_annualized_pct")
    etf5 = etf.get("sum5_usd_m")
    etf1 = etf.get("latest_usd_m")
    basis_compressed = _is_num(basis) and _is_num(us10y) and float(basis) < float(us10y)
    deep_backwardation = _is_num(basis) and float(basis) <= -2.0
    etf_bleeding = (_is_num(etf5) and float(etf5) < 0) or (_is_num(etf1) and float(etf1) < 0)
    if (_is_num(etf5) and float(etf5) <= -500.0) or deep_backwardation or (basis_compressed and etf_bleeding):
        parts: list[str] = []
        if _is_num(etf5):
            parts.append(f"5D ETF ${float(etf5):.1f}M (settled {etf.get('latest_date') or '—'})")
        if basis_compressed:
            parts.append(f"Futures Basis {_fmt_pct(basis)} < US10Y {float(us10y):.2f}%")
        elif deep_backwardation:
            parts.append(f"Futures Basis {_fmt_pct(basis)} (<= -2% backwardation)")
        parts.append("Today's unprinted US ETF session remains T+1 pending")
        add_alert("trap_12", "ACTIVE", " · ".join(parts))
    elif (_is_num(etf5) and float(etf5) < 0) or (_is_num(etf1) and float(etf1) < 0) or basis_compressed:
        wparts: list[str] = []
        if _is_num(etf5) and float(etf5) < 0:
            wparts.append(f"5D ETF slow outflow ${float(etf5):.1f}M (settled {etf.get('latest_date') or '—'})")
        if _is_num(etf1) and float(etf1) < 0:
            wparts.append(f"Latest settled ({etf.get('latest_date') or '—'}) ETF outflow ${float(etf1):.1f}M")
        if basis_compressed:
            note = "compressed arb carry, no 5D ETF bleed yet" if not etf_bleeding else "compressed carry"
            wparts.append(f"Futures Basis {_fmt_pct(basis)} < US10Y {float(us10y):.2f}% ({note})")
        add_alert("trap_12", "WATCH", f"{' · '.join(wparts)} — watch T+1 ETF lag.")

    # #15 Cheap Price & Capital Paralysis (RED / AMBER regime)
    if tl["color"] == "RED":
        add_alert("trap_15", "ACTIVE", f"Phase 1 is RED ({tl['summary']}). Lower prices alone do not reverse outflow regimes.")
    elif tl["color"] == "AMBER":
        add_alert("trap_15", "WATCH", f"Phase 1 is AMBER ({tl['summary']}). Stage entries slowly; do not rush all tactical USDT.")

    # #05 Unswept Magnet Trap
    lower_c = mag.get("nearest_lower_cluster") or {}
    lower_dist = lower_c.get("distance_pct")
    imb = mag.get("immediate_imbalance_ratio")
    lsce_observed = lsce.get("status") == "SWEEP_AND_RECLAIM_OBSERVED"
    if _is_num(lower_dist) and float(lower_dist) <= 3.5 and _is_num(imb) and float(imb) >= 1.5:
        if lsce_observed and lsce.get("side") == "LOWER":
            add_alert(
                "trap_05",
                "WATCH",
                f"Modelled lower shelf ({_fmt_usd(lower_c.get('price_level'))}) {float(lower_dist):.2f}% away ({float(imb):.1f}x lower skew) shows recent sweep/reclaim; wait for completed 1H/4H close hold.",
            )
        else:
            add_alert(
                "trap_05",
                "ACTIVE",
                f"Modelled lower pool at {_fmt_usd(lower_c.get('price_level'))} sits -{float(lower_dist):.2f}% below spot ({float(imb):.1f}x immediate skew) — don't front-run support.",
            )

    # #06 Ghost Band / Far Magnet
    upper_c = mag.get("nearest_upper_cluster") or {}
    upper_dist = upper_c.get("distance_pct")
    if (_is_num(upper_dist) and float(upper_dist) >= 6.0) or pm_g.get("leverage_state") == "quiet_deleveraging":
        reasons: list[str] = []
        if _is_num(upper_dist) and float(upper_dist) >= 6.0:
            reasons.append(f"Nearest upper pool +{float(upper_dist):.2f}% away (>=6% far filter)")
        if pm_g.get("leverage_state") == "quiet_deleveraging":
            reasons.append("Project G in Quiet Deleveraging (OI falling)")
        add_alert("trap_06", "WATCH", f"{' · '.join(reasons)} — overhead clusters alone are not immediate squeeze fuel.")

    # #07 Obvious Stop-Loss Trap
    exp_day = mt_l.get("expected_day_range_pct")
    if mt_l.get("stop_noise_warning") is True or (_is_num(exp_day) and float(exp_day) >= 2.8):
        day_rng = f"~{float(exp_day):.2f}%" if _is_num(exp_day) else "normal"
        add_alert(
            "trap_07",
            "ACTIVE" if mt_l.get("stop_noise_warning") else "WATCH",
            f"Expected day range is {day_rng} ({mt_l.get('day_of_week') or 'session'}): tight stops under clean 1H lows sit inside routine daily noise.",
        )

    # #09 Fake Deleveraging
    chg24 = m.get("price_change_24h_pct")
    oi24 = m.get("oi_change_24h_pct")
    if _is_num(chg24) and _is_num(oi24) and float(chg24) < 0 and float(oi24) > 0.5:
        add_alert(
            "trap_09",
            "ACTIVE" if float(chg24) <= -1.5 and float(oi24) >= 2.0 else "WATCH",
            f"Spot is {_fmt_pct(chg24)} (24h) while BTC-unit OI rose {_fmt_pct(oi24)} ({etf_reg.get('regime') or 'building leverage'}) — leverage has NOT flushed out.",
        )

    # #10 Baseline Funding Rate Trap
    fund8h = m.get("funding_rate_8h_pct")
    if fund8h is None:
        fund8h = (state.get("derivatives") or {}).get("current_rate_pct")
    if _is_num(fund8h) and abs(float(fund8h) - 0.01) <= 0.004:
        add_alert(
            "trap_10",
            "WATCH",
            f"8h funding is {_fmt_pct(fund8h, 4)} — right around the neutral +0.01%/8h clamp, not an extreme long or squeeze extreme.",
        )

    # #11 Hollow Rally
    chg1h = m.get("price_change_1h_pct")
    if _is_num(chg24) and _is_num(oi24) and float(chg24) > 1.0 and float(oi24) < -0.5 and tl["color"] == "RED":
        add_alert(
            "trap_11",
            "ACTIVE",
            f"Spot bounced {_fmt_pct(chg24)} while BTC OI fell {_fmt_pct(oi24)} inside a RED flow regime — looks like short-covering, not fresh spot demand.",
        )
    elif _is_num(chg1h) and float(chg1h) >= 0.7 and tl["color"] == "RED":
        add_alert(
            "trap_11",
            "WATCH",
            f"Intraday bounce ({_fmt_pct(chg1h)} 1h) inside a RED ETF outflow backdrop — check spot volume & BTC OI.",
        )

    # #13 Weekend / Monday Gap / Thin Liquidity
    if mt_l.get("is_weekend_utc") or (state.get("regime") or {}).get("is_weekend_utc"):
        add_alert("trap_13", "ACTIVE", f"Weekend UTC ({mt_l.get('summary_line') or 'Sat/Sun'}): CME & US ETF desks are closed — thin-book moves often fade.")
    elif mt_l.get("is_monday_gap_risk") or mt_l.get("awake_state") == "QUIET_THIN" or mt_l.get("is_quiet_exec_window"):
        add_alert("trap_13", "WATCH", f"Session note ({mt_l.get('summary_line') or mt_l.get('awake_state')}): verify institutional London/NY volume before trusting breakouts.")

    # #14 Macro Event Whipsaw
    imminent = next((ev for ev in cal if _is_num(ev.get("minutes_away")) and -15 <= float(ev["minutes_away"]) <= 60), None)
    upcoming = None if imminent else next((ev for ev in cal if _is_num(ev.get("minutes_away")) and 60 < float(ev["minutes_away"]) <= 360), None)
    if imminent:
        add_alert("trap_14", "ACTIVE", f'USD event "{imminent.get("title")}" in {round(float(imminent["minutes_away"]))}m — wait through the first 15m whipsaw window.')
    elif upcoming:
        hrs = float(upcoming["minutes_away"]) / 60.0
        add_alert("trap_14", "WATCH", f'Upcoming USD release "{upcoming.get("title")}" in ~{hrs:.1f}h — tighten event awareness.')

    # #01 Fractal Trap
    live_p = (state.get("ticker") or {}).get("price")
    if not _is_num(live_p):
        live_p = m.get("price")
    res4h = m.get("swing_high_4h")
    wk_vwap = m.get("weekly_vwap")
    if _is_num(live_p) and float(live_p) > 0:
        lp = float(live_p)
        ceilings = []
        if _is_num(res4h) and float(res4h) > lp:
            ceilings.append({"name": "4H Swing High", "val": float(res4h), "dist": ((float(res4h) - lp) / lp) * 100.0})
        if _is_num(wk_vwap) and float(wk_vwap) > lp:
            ceilings.append({"name": "Weekly VWAP", "val": float(wk_vwap), "dist": ((float(wk_vwap) - lp) / lp) * 100.0})
        near_wall = next((c for c in ceilings if c["dist"] <= 2.2), None)
        if near_wall and (tl["color"] == "RED" or (_is_num(chg1h) and float(chg1h) >= 0.6)):
            add_alert(
                "trap_01",
                "ACTIVE" if near_wall["dist"] <= 1.2 else "WATCH",
                f"{near_wall['name']} ({_fmt_usd(near_wall['val'])}) is only +{near_wall['dist']:.2f}% above spot — watch R:R before chasing green bars.",
            )

    active_ids = [a["id"] for a in alerts_by_id.values() if a["status"] == "ACTIVE"]
    watch_ids = [a["id"] for a in alerts_by_id.values() if a["status"] == "WATCH"]
    return {
        "traffic_light": tl,
        "alerts_by_id": alerts_by_id,
        "active_ids": active_ids,
        "watch_ids": watch_ids,
    }


def scan_user_decision(
    state: dict[str, Any] | None,
    bundle: dict[str, Any],
    *,
    action: str = "BUY_SPOT",
    entry: float | None = None,
    stop: float | None = None,
    target: float | None = None,
    flags: list[str] | None = None,
    text: str = "",
) -> dict[str, Any]:
    radar = evaluate_live_radar(state)
    alerts = radar["alerts_by_id"]
    sm = (state or {}).get("spot_magnet") or {}
    m = sm.get("metrics") or {}
    mag = sm.get("magnets") or {}
    lsce = sm.get("lsce") or {}
    mt_l = ((state or {}).get("context_overlays") or {}).get("market_time_l") or {}
    live_p = ((state or {}).get("ticker") or {}).get("price")
    if not _is_num(live_p):
        live_p = m.get("price")

    items_by_id = {it["id"]: it for it in (bundle.get("items") or []) if isinstance(it, dict) and "id" in it}
    ref_entry = float(entry) if _is_num(entry) and float(entry) > 0 else (float(live_p) if _is_num(live_p) and float(live_p) > 0 else None)

    sev_rank = {"HIGH": 3, "WARN": 2, "CHECK": 1}
    hits: dict[str, dict[str, Any]] = {}

    def add_hit(trap_id: str, severity: str, source_tag: str, reason: str) -> None:
        existing = hits.get(trap_id)
        if not existing:
            it = items_by_id.get(trap_id) or {}
            hits[trap_id] = {
                "trap_id": trap_id,
                "code": it.get("code") or trap_id,
                "short_title": it.get("short_title") or trap_id,
                "severity": severity,
                "sources": [source_tag],
                "reasons": [reason],
            }
        else:
            if sev_rank[severity] > sev_rank[existing["severity"]]:
                existing["severity"] = severity
            if source_tag not in existing["sources"]:
                existing["sources"].append(source_tag)
            if reason not in existing["reasons"]:
                existing["reasons"].append(reason)

    # 1. Live telemetry context matched against intended action
    if action == "BUY_SPOT":
        if alerts.get("trap_15", {}).get("status") == "ACTIVE":
            add_hit("trap_15", "HIGH", "LIVE TELEMETRY", alerts["trap_15"]["reason"])
        if alerts.get("trap_12", {}).get("status") == "ACTIVE":
            add_hit("trap_12", "HIGH", "LIVE TELEMETRY", alerts["trap_12"]["reason"])
        if "trap_05" in alerts:
            add_hit("trap_05", "HIGH" if alerts["trap_05"]["status"] == "ACTIVE" else "WARN", "LIVE TELEMETRY", alerts["trap_05"]["reason"])
        if alerts.get("trap_09", {}).get("status") == "ACTIVE":
            add_hit("trap_09", "HIGH", "LIVE TELEMETRY", alerts["trap_09"]["reason"])
        if "trap_11" in alerts:
            add_hit("trap_11", "HIGH" if alerts["trap_11"]["status"] == "ACTIVE" else "WARN", "LIVE TELEMETRY", alerts["trap_11"]["reason"])
        if "trap_13" in alerts:
            add_hit("trap_13", "WARN", "LIVE TELEMETRY", alerts["trap_13"]["reason"])
        if alerts.get("trap_14", {}).get("status") == "ACTIVE":
            add_hit("trap_14", "HIGH", "LIVE TELEMETRY", alerts["trap_14"]["reason"])
        if "trap_01" in alerts:
            add_hit("trap_01", "WARN", "LIVE TELEMETRY", alerts["trap_01"]["reason"])
    elif action == "SELL_TRIM":
        sw_low = m.get("swing_low_4h")
        if _is_num(sw_low) and ref_entry:
            dist_low_pct = ((ref_entry - float(sw_low)) / ref_entry) * 100.0
            if -0.5 <= dist_low_pct <= 1.8:
                add_hit(
                    "trap_04",
                    "WARN",
                    "LIVE TELEMETRY",
                    f"Price is only {dist_low_pct:.2f}% from 4H Swing Low ({_fmt_usd(sw_low)}). Avoid panic-selling spot into support before a completed 4H breakdown close.",
                )
        if alerts.get("trap_14", {}).get("status") == "ACTIVE":
            add_hit("trap_14", "HIGH", "LIVE TELEMETRY", alerts["trap_14"]["reason"])
        if alerts.get("trap_05", {}).get("status") == "WATCH" and lsce.get("status") == "SWEEP_AND_RECLAIM_OBSERVED":
            add_hit("trap_04", "CHECK", "LIVE TELEMETRY", f"Recent lower sweep & reclaim observed ({lsce.get('cluster_tested') or 'lower shelf'}) — confirm it isn't a spring before selling spot.")
    elif action == "SET_STOP":
        day_rng = mt_l.get("expected_day_range_pct")
        add_hit(
            "trap_07",
            "HIGH" if mt_l.get("stop_noise_warning") else "WARN",
            "LIVE TELEMETRY",
            f"Expected BTC day range is {'~' + format(float(day_rng), '.2f') + '%' if _is_num(day_rng) else 'elevated'} — anchor stops beyond 4H structure + ATR buffer, not tight under 1H lows.",
        )
        if "trap_05" in alerts:
            add_hit("trap_05", "WARN", "LIVE TELEMETRY", alerts["trap_05"]["reason"])
    elif action == "AUDIT_CALL":
        add_hit("bonus_b1", "CHECK", "CHART HYGIENE", "Separate any external chart target from its regime condition and demand an explicit invalidation level.")
        if "trap_12" in alerts:
            add_hit("trap_12", "WARN", "LIVE TELEMETRY", alerts["trap_12"]["reason"])
        if "trap_15" in alerts:
            add_hit("trap_15", "WARN", "LIVE TELEMETRY", alerts["trap_15"]["reason"])

    # 2. Situation checklist flags
    flag_set = set(flags or [])
    for chip in SITUATION_CHIPS:
        if chip["id"] in flag_set:
            add_hit(chip["trapId"], "HIGH", "CHECKLIST FLAG", f'You flagged: "{chip["label"]}". Review the 4-Step Defense before placing an order.')

    # 3. Quantitative price math checks
    math_summary = None
    if ref_entry:
        has_stop = _is_num(stop) and float(stop) > 0 and float(stop) != ref_entry
        has_target = _is_num(target) and float(target) > 0 and float(target) != ref_entry
        stop_dist_pct = (abs(ref_entry - float(stop)) / ref_entry) * 100.0 if has_stop else None
        target_dist_pct = ((float(target) - ref_entry) / ref_entry) * 100.0 if has_target else None
        rr = abs(target_dist_pct) / stop_dist_pct if (has_stop and has_target and stop_dist_pct and stop_dist_pct > 0) else None

        math_summary = {
            "entry_price": round(ref_entry, 2),
            "entry_source": "Planned Entry" if (_is_num(entry) and float(entry) > 0) else "Current Spot",
            "stop_dist_pct": round(stop_dist_pct, 2) if stop_dist_pct is not None else None,
            "target_dist_pct": round(target_dist_pct, 2) if target_dist_pct is not None else None,
            "rr": round(rr, 2) if rr is not None else None,
        }

        day_rng_val = float(mt_l.get("expected_day_range_pct")) if _is_num(mt_l.get("expected_day_range_pct")) else 3.0
        if stop_dist_pct is not None and stop_dist_pct < max(1.2, day_rng_val * 0.45):
            add_hit(
                "trap_07",
                "HIGH",
                "PRICE MATH",
                f"Your stop distance ({stop_dist_pct:.2f}%) is less than half of BTC's ~{day_rng_val:.2f}% daily range — high probability of getting wicked out.",
            )
        if has_target and target_dist_pct is not None and target_dist_pct >= 6.0:
            add_hit(
                "trap_06",
                "WARN",
                "PRICE MATH",
                f"Target sits +{target_dist_pct:.2f}% above entry (>= 6.0% Far Magnet zone) — don't rely on distant overhead liquidity alone.",
            )

        if action != "SELL_TRIM":
            ceilings = [float(x) for x in (m.get("swing_high_4h"), m.get("weekly_vwap")) if _is_num(x) and float(x) > ref_entry]
            if ceilings:
                nearest_ceil = min(ceilings)
                up_room = ((nearest_ceil - ref_entry) / ref_entry) * 100.0
                if up_room <= 1.8:
                    sev = "HIGH" if (stop_dist_pct is not None and stop_dist_pct > 0 and (up_room / stop_dist_pct) < 1.3) else "WARN"
                    add_hit(
                        "trap_01",
                        sev,
                        "PRICE MATH",
                        f"Overhead 4H/Weekly shelf ({_fmt_usd(nearest_ceil)}) sits only +{up_room:.2f}% above {_fmt_usd(ref_entry)} — tight upside headroom.",
                    )
            lc = mag.get("nearest_lower_cluster") or {}
            lc_px = lc.get("price_level")
            if _is_num(lc_px) and ref_entry > float(lc_px):
                gap_pct = ((ref_entry - float(lc_px)) / ref_entry) * 100.0
                if 0.4 <= gap_pct <= 4.0 and lsce.get("status") != "SWEEP_AND_RECLAIM_OBSERVED":
                    add_hit(
                        "trap_05",
                        "HIGH",
                        "PRICE MATH",
                        f"Your entry ({_fmt_usd(ref_entry)}) sits {gap_pct:.2f}% above a modelled lower pool ({_fmt_usd(lc_px)}) — wait for sweep + closed-candle reclaim.",
                    )

        if rr is not None and rr < 1.5 and action == "BUY_SPOT":
            add_hit(
                "trap_01",
                "WARN",
                "PRICE MATH",
                f"Reward-to-Risk ratio is {rr:.2f} : 1 — aim for asymmetric setups after sweeps/retests rather than cramped upside.",
            )

    # 4. Text / external call analyzer
    raw_text = str(text or "").strip()
    if raw_text:
        for rule in TEXT_RULES:
            if rule["re"].search(raw_text):
                add_hit(rule["id"], rule["sev"], "TEXT SCAN", rule["msg"])
        if RE_MENTIONS_PRICE.search(raw_text) and not RE_MENTIONS_INVAL.search(raw_text):
            add_hit(
                "bonus_b1",
                "HIGH",
                "MISSING INVALIDATION",
                "Your text includes a price level/target with NO invalidation criterion. Under B1, a target without invalidation is entertainment — define what cancels the idea first.",
            )

    sorted_hits = sorted(hits.values(), key=lambda h: (-sev_rank[h["severity"]], str(h["code"])))
    return {
        "action": action,
        "math_summary": math_summary,
        "hits": sorted_hits,
    }


def _lookup_trap_guide(bundle: dict[str, Any], trap_id_raw: str | None) -> dict[str, Any] | None:
    if not trap_id_raw:
        return None
    q = trap_id_raw.strip().lower()
    for it in bundle.get("items") or []:
        if not isinstance(it, dict):
            continue
        if (
            str(it.get("id", "")).lower() == q
            or str(it.get("code", "")).lower() == q
            or str(it.get("id", "")).lower() == f"trap_{q}"
        ):
            return {
                "id": it.get("id"),
                "code": it.get("code"),
                "title": it.get("title"),
                "short_title": it.get("short_title"),
                "pillar": it.get("pillar"),
                "core_mistake": it.get("core_mistake"),
                "key_defense": it.get("key_defense"),
                "quick_steps": it.get("quick_steps") or [],
                "body_md": it.get("body_md") or "",
            }
    return None


def build_trap_radar_card(
    state: dict[str, Any],
    bundle: dict[str, Any],
    *,
    action: str | None = None,
    entry: float | None = None,
    stop: float | None = None,
    target: float | None = None,
    flags: list[str] | None = None,
    text: str = "",
    trap_id: str | None = None,
    now_utc: dt.datetime | None = None,
) -> dict[str, Any]:
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    sgt = now + dt.timedelta(hours=8)

    radar = evaluate_live_radar(state)
    items_by_id = {it["id"]: it for it in (bundle.get("items") or []) if isinstance(it, dict) and "id" in it}

    def enrich(ids: list[str]) -> list[dict[str, Any]]:
        out = []
        for tid in ids:
            it = items_by_id.get(tid) or {}
            al = radar["alerts_by_id"].get(tid) or {}
            out.append({
                "id": tid,
                "code": it.get("code") or tid,
                "short_title": it.get("short_title") or tid,
                "pillar": it.get("pillar") or "",
                "status": al.get("status") or "",
                "reason": al.get("reason") or "",
                "core_mistake": it.get("core_mistake") or "",
                "key_defense": it.get("key_defense") or "",
                "quick_steps": it.get("quick_steps") or [],
            })
        return out

    active_traps = enrich(radar["active_ids"])
    watch_traps = enrich(radar["watch_ids"])

    has_scan_input = any(x is not None and x != "" and x != [] for x in (action, entry, stop, target, flags, text))
    decision_scan = None
    if has_scan_input:
        decision_scan = scan_user_decision(
            state,
            bundle,
            action=action or "BUY_SPOT",
            entry=entry,
            stop=stop,
            target=target,
            flags=flags,
            text=text or "",
        )

    trap_guide = _lookup_trap_guide(bundle, trap_id)
    hits = (decision_scan or {}).get("hits") or []
    ticker = state.get("ticker") or {}

    return {
        "schema_version": "4.0",
        "module": "05_spot_trap_checker",
        "repo_commit": _repo_commit(),
        "generated_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_at_sgt": sgt.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "btc_price": ticker.get("price"),
        "price_source": ticker.get("source"),
        "fetch_errors": list(state.get("fetch_errors") or []),
        "traffic_light": radar["traffic_light"],
        "active_traps": active_traps,
        "watch_traps": watch_traps,
        "decision_scan": decision_scan,
        "trap_guide": trap_guide,
        "guardrails": bundle.get("guardrails") or [],
        "summary": {
            "traffic_light_color": radar["traffic_light"]["color"],
            "active_count": len(active_traps),
            "watch_count": len(watch_traps),
            "scan_hit_count": len(hits),
            "high_severity_hits": sum(1 for h in hits if h.get("severity") == "HIGH"),
        },
    }


def _build_live_state(now: dt.datetime) -> dict[str, Any]:
    cfg = load_config()
    market = fetch_all_market_data()
    regime = compute_regime(market, cfg, dd_tier1_active=False, prev_regime=None, now_utc=now)
    levels = identify_structural_levels(market)
    dummy_signal = {"status": "FLAT", "structural_levels": levels}
    spot_magnet = compute_spot_magnet(market, regime, dummy_signal)
    positioning_matrix_g = compute_positioning_matrix_g(market, cortex_rhyme=None)
    news_macro = compute_news_macro(market, now_utc=now)
    context_overlays = compute_context_overlays(
        market,
        signal=dummy_signal,
        spot_magnet=spot_magnet,
        cortex_rhyme=None,
        news_macro=news_macro,
        now_utc=now,
    )
    return {
        "ticker": market.get("ticker") or {},
        "regime": regime,
        "etf": market.get("etf") or {},
        "derivatives": market.get("derivatives") or {},
        "spot_magnet": spot_magnet,
        "positioning_matrix_g": positioning_matrix_g,
        "news_macro": news_macro,
        "macro_calendar": market.get("macro_calendar") or [],
        "context_overlays": context_overlays,
        "fetch_errors": list(market.get("fetch_errors") or []),
    }


def build_verdict_stub(card: dict[str, Any]) -> dict[str, Any]:
    s = card.get("summary") or {}
    return {
        "schema_version": "1.0",
        "module": "05_spot_trap_checker",
        "saved_at_utc": card.get("generated_at_utc"),
        "generated_at_sgt": card.get("generated_at_sgt"),
        "repo_commit": card.get("repo_commit"),
        "btc_price": card.get("btc_price"),
        "verdict": {
            "traffic_light_color": s.get("traffic_light_color"),
            "active_count": s.get("active_count"),
            "watch_count": s.get("watch_count"),
            "active_codes": [t.get("code") for t in (card.get("active_traps") or [])],
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Tab #05 Spot Trap Checker CLI")
    ap.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Output JSON path")
    ap.add_argument("--verdict-out", default=None, help="Optional path to write canonical verdict stub JSON")
    ap.add_argument("--state-file", default=None, help="Optional offline state.json path")
    ap.add_argument("--stdout", action="store_true", help="Print JSON to stdout instead of writing file")
    ap.add_argument("--action", choices=["BUY_SPOT", "SELL_TRIM", "SET_STOP", "AUDIT_CALL"], default=None)
    ap.add_argument("--entry", type=float, default=None)
    ap.add_argument("--stop", type=float, default=None)
    ap.add_argument("--target", type=float, default=None)
    ap.add_argument("--flags", default="", help="Comma-separated situation chip IDs")
    ap.add_argument("--text", default="", help="Trade idea or external chart call to audit")
    ap.add_argument("--trap-id", default=None, help="Optional trap ID or code (e.g. trap_05, 05, bonus_b1)")
    args = ap.parse_args(argv)

    now = dt.datetime.now(dt.timezone.utc)
    bundle = load_traps_bundle(DEFAULT_TRAPS_BUNDLE)
    if args.state_file:
        state = json.loads(Path(args.state_file).read_text(encoding="utf-8"))
    else:
        state = _build_live_state(now)

    flags_list = [f.strip() for f in args.flags.split(",") if f.strip()] if args.flags else []
    card = build_trap_radar_card(
        state,
        bundle,
        action=args.action,
        entry=args.entry,
        stop=args.stop,
        target=args.target,
        flags=flags_list,
        text=args.text,
        trap_id=args.trap_id,
        now_utc=now,
    )

    if args.verdict_out:
        _atomic_write_json(Path(args.verdict_out), build_verdict_stub(card))

    if args.stdout:
        sys.stdout.write(json.dumps(card, indent=2, default=str) + "\n")
    else:
        out_path = Path(args.output)
        _atomic_write_json(out_path, card)
        s = card["summary"]
        print(
            f"Wrote {args.output} | Traffic Light {s['traffic_light_color']} | "
            f"Active {s['active_count']} | Watch {s['watch_count']} | "
            f"Scan Hits {s['scan_hit_count']} ({s['high_severity_hits']} HIGH)"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
