#!/usr/bin/env python3
"""Tab #01 Regime & Kline Patterns CLI Engine (zero third-party dependencies).

Collects live market data via engine/, computes R1-R5 State of Regime, 4H/1D
Regime score, 7D/30D structural levels, and Layer-1/Layer-2 Kline playbooks
without touching data/ledger.json, data/audit_log.json, or data/state.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine.config import load_config  # noqa: E402
from engine.data_fetcher import fetch_all_market_data  # noqa: E402
from engine.kline_playbook_engine import compute_regime_and_kline_playbook  # noqa: E402
from engine.regime_engine import compute_regime  # noqa: E402
from engine.signal_engine import compute_mtf_volume_profiles, identify_structural_levels  # noqa: E402

DEFAULT_OUTPUT = Path("data") / "regime_kline_card.json"
VP_LABELS = ("7D VAH", "7D VPOC", "7D VAL", "30D VAH", "30D VPOC", "30D VAL")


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


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, default=str)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _extract_structural_levels(
    levels: list[dict[str, Any]],
    btc_price: float | None,
    klines: dict[str, Any] | None = None,
) -> dict[str, Any]:
    vp: dict[str, float] = {}
    label_alias = {"7D Tactical VPOC": "7D VPOC"}
    for lvl in levels:
        label = label_alias.get(lvl.get("label"), lvl.get("label"))
        price = lvl.get("price")
        if label in VP_LABELS and isinstance(price, (int, float)):
            vp[label] = float(price)

    if isinstance(klines, dict):
        for k, v in compute_mtf_volume_profiles({"klines": klines}).items():
            vp.setdefault(k, float(v))

    supports: list[dict[str, Any]] = []
    resistances: list[dict[str, Any]] = []
    if isinstance(btc_price, (int, float)) and btc_price > 0:
        for lvl in levels:
            px = lvl.get("price")
            if not isinstance(px, (int, float)):
                continue
            orig_kind = str(lvl.get("kind") or "").lower()
            base_label = str(lvl.get("label") or "")
            dist_pct = round(((float(px) - btc_price) / btc_price) * 100.0, 2)
            if px < btc_price:
                if orig_kind == "resistance":
                    supports.append({
                        "price": float(px),
                        "label": f"{base_label} (reclaimed)",
                        "kind": "support_flipped",
                        "original_kind": "resistance",
                        "reclaimed": True,
                        "dist_pct": dist_pct,
                    })
                else:
                    supports.append({
                        "price": float(px),
                        "label": base_label,
                        "kind": lvl.get("kind") or "",
                        "reclaimed": False,
                        "dist_pct": dist_pct,
                    })
            elif px > btc_price:
                if orig_kind == "support":
                    resistances.append({
                        "price": float(px),
                        "label": f"{base_label} (broken)",
                        "kind": "resistance_flipped",
                        "original_kind": "support",
                        "broken": True,
                        "dist_pct": dist_pct,
                    })
                else:
                    resistances.append({
                        "price": float(px),
                        "label": base_label,
                        "kind": lvl.get("kind") or "",
                        "broken": False,
                        "dist_pct": dist_pct,
                    })
        supports.sort(key=lambda x: x["price"], reverse=True)
        resistances.sort(key=lambda x: x["price"])

    return {
        "volume_profile": vp,
        "nearest_supports": supports[:4],
        "nearest_resistances": resistances[:4],
    }


def _flatten_kline_patterns(by_tf: dict[str, Any]) -> list[dict[str, Any]]:
    flattened: list[dict[str, Any]] = []
    for tf in ("1d", "4h", "1h"):
        items = by_tf.get(tf) or []
        if not isinstance(items, list):
            continue
        for pat in items:
            if not isinstance(pat, dict):
                continue
            entry = dict(pat)
            entry.setdefault("timeframe", tf.upper())
            flattened.append(entry)
    return flattened


def _extract_active_l2_flags(flags: dict[str, Any]) -> list[dict[str, Any]]:
    active: list[dict[str, Any]] = []
    for key, val in flags.items():
        if isinstance(val, dict):
            true_keys = [sk for sk, sv in val.items() if sv is True]
            if true_keys:
                active.append({"pattern": key, "triggered_fields": true_keys, "details": val})
        elif val and str(val).upper() not in ("INACTIVE", "NONE", "FALSE", "0"):
            active.append({"pattern": key, "value": val})
    return active


def build_regime_kline_card(
    market: dict[str, Any],
    regime: dict[str, Any],
    playbook: dict[str, Any],
    levels: list[dict[str, Any]],
    now_utc: dt.datetime | None = None,
) -> dict[str, Any]:
    """Assemble clean Tab #01 JSON card from computed engine outputs."""
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    sgt = now + dt.timedelta(hours=8)

    ticker = market.get("ticker") or {}
    btc_price = ticker.get("price")
    klines = market.get("klines") or {}
    sor_raw = playbook.get("state_of_regime") or regime.get("state_of_regime") or {}
    kp_raw = playbook.get("kline_patterns") or {}
    by_tf = kp_raw.get("by_timeframe") or {}
    c11_raw = playbook.get("cortex_11p") or {}
    l2_flags = c11_raw.get("pattern_state_flags") or {}

    active_patterns = _flatten_kline_patterns(by_tf)
    active_flags = _extract_active_l2_flags(l2_flags)
    structural = _extract_structural_levels(levels or [], btc_price, klines=klines)

    state_of_regime = {
        "code": sor_raw.get("code"),
        "id": sor_raw.get("id"),
        "name": sor_raw.get("name"),
        "bias": sor_raw.get("bias"),
        "volatility_modifier": sor_raw.get("volatility_modifier"),
        "flow_modifier": sor_raw.get("flow_modifier"),
        "spot_taker_buy_ratio_24h": sor_raw.get("spot_taker_buy_ratio_24h"),
        "summary": sor_raw.get("summary"),
    }

    active_kline_count = kp_raw.get("active_count")
    if not isinstance(active_kline_count, int):
        active_kline_count = len(active_patterns)

    return {
        "schema_version": "4.0",
        "module": "01_regime_kline_patterns",
        "repo_commit": _repo_commit(),
        "generated_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_at_sgt": sgt.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "btc_price": btc_price,
        "price_source": ticker.get("source"),
        "klines_sources": klines.get("sources") or {},
        "fetch_errors": list(market.get("fetch_errors") or []),
        "regime": {
            "score": regime.get("score"),
            "bias": regime.get("bias"),
            "daily_bias": regime.get("daily_bias"),
            "is_weekend_utc": bool(regime.get("is_weekend_utc")),
            "last_4h_close_utc": regime.get("last_4h_close_utc"),
            "dominant_factors": list(regime.get("dominant_factors") or []),
            "htf_structural_break": regime.get("htf_structural_break"),
            "thresholds": regime.get("thresholds") or {},
            "groups": regime.get("groups") or {},
            "contributions": regime.get("contributions") or {},
            "state_of_regime": state_of_regime,
        },
        "structural_levels": structural,
        "kline_patterns": {
            "active_count": active_kline_count,
            "active_patterns": active_patterns,
            "by_timeframe": by_tf,
        },
        "cortex_11p": {
            "feed_status": c11_raw.get("feed_status") or {},
            "timeframes_evaluated": list(c11_raw.get("timeframes_evaluated") or []),
            "pattern_state_flags": l2_flags,
            "active_flags": active_flags,
            "microstructure_rulebook_3": c11_raw.get("microstructure_rulebook_3") or {},
            "price_and_pois": c11_raw.get("price_and_pois") or {},
        },
        "summary": {
            "regime_code": state_of_regime.get("code"),
            "regime_name": state_of_regime.get("name"),
            "regime_score": regime.get("score"),
            "regime_bias": regime.get("bias"),
            "daily_bias": regime.get("daily_bias"),
            "active_kline_count": active_kline_count,
            "active_l2_flags_count": len(active_flags),
            "is_weekend_utc": bool(regime.get("is_weekend_utc")),
        },
    }


def _build_from_state_file(state_path: Path) -> dict[str, Any]:
    state = json.loads(state_path.read_text(encoding="utf-8"))
    regime = state.get("regime") or {}
    market = {
        "ticker": state.get("ticker") or {},
        "klines": state.get("klines") or {},
        "fetch_errors": state.get("fetch_errors") or [],
    }
    playbook = {
        "state_of_regime": regime.get("state_of_regime") or {},
        "kline_patterns": state.get("kline_patterns") or {},
        "cortex_11p": state.get("cortex_11p") or {},
    }
    levels = (state.get("signal") or {}).get("structural_levels") or []
    return build_regime_kline_card(market, regime, playbook, levels)


def run_live(output_path: Path | None = None) -> dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc)
    cfg = load_config()
    market = fetch_all_market_data()
    regime = compute_regime(market, cfg, dd_tier1_active=False, prev_regime=None, now_utc=now)
    levels = identify_structural_levels(market)
    playbook = compute_regime_and_kline_playbook(
        market,
        regime,
        {"status": "FLAT", "structural_levels": levels},
    )
    regime["state_of_regime"] = playbook["state_of_regime"]
    card = build_regime_kline_card(market, regime, playbook, levels, now_utc=now)
    if output_path is not None:
        _atomic_write_json(output_path, card)
    return card


def build_verdict_stub(card: dict[str, Any]) -> dict[str, Any]:
    s = card.get("summary") or {}
    return {
        "schema_version": "1.0",
        "module": "01_regime_kline_patterns",
        "saved_at_utc": card.get("generated_at_utc"),
        "generated_at_sgt": card.get("generated_at_sgt"),
        "repo_commit": card.get("repo_commit"),
        "btc_price": card.get("btc_price"),
        "verdict": {
            "regime_code": s.get("regime_code"),
            "regime_score": s.get("regime_score"),
            "regime_bias": s.get("regime_bias"),
            "daily_bias": s.get("daily_bias"),
            "active_kline_count": s.get("active_kline_count"),
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Tab #01 Regime & Kline Patterns CLI")
    ap.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Output JSON path")
    ap.add_argument("--verdict-out", default=None, help="Optional path to write canonical verdict stub JSON")
    ap.add_argument("--state-file", default=None, help="Optional offline state.json path")
    ap.add_argument("--stdout", action="store_true", help="Print JSON to stdout instead of writing file")
    args = ap.parse_args(argv)

    if args.state_file:
        card = _build_from_state_file(Path(args.state_file))
        if not args.stdout:
            _atomic_write_json(Path(args.output), card)
    else:
        out_path = None if args.stdout else Path(args.output)
        card = run_live(out_path)

    if args.verdict_out:
        _atomic_write_json(Path(args.verdict_out), build_verdict_stub(card))

    if args.stdout:
        sys.stdout.write(json.dumps(card, indent=2, default=str) + "\n")
    else:
        s = card["summary"]
        print(
            f"Wrote {args.output} | {s['regime_code']}: {s['regime_name']} | "
            f"Score {s['regime_score']} ({s['regime_bias']}, 1D {s['daily_bias']}) | "
            f"Kline {s['active_kline_count']} | L2 Flags {s['active_l2_flags_count']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
