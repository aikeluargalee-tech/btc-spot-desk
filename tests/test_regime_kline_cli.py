import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import regime_kline_cli as rk  # noqa: E402


class TestRegimeKlineCli(unittest.TestCase):
    def test_build_regime_kline_card_structure_and_ordering(self):
        now = dt.datetime(2026, 12, 1, 14, 0, 0, tzinfo=dt.timezone.utc)
        market = {
            "ticker": {"price": 60500.0, "source": "Binance Vision Spot"},
            "klines": {"sources": {"1h": "OKX", "4h": "OKX", "1d": "OKX"}},
            "fetch_errors": [],
        }
        regime = {
            "score": 42.5,
            "bias": "FLAT",
            "daily_bias": "BEAR",
            "is_weekend_utc": False,
            "last_4h_close_utc": "2026-12-01 12:00 UTC",
            "dominant_factors": ["1D EMA Bear", "ETF Outflow"],
            "htf_structural_break": False,
            "thresholds": {"long": 68, "short": 32},
            "groups": {"trend": 40},
            "contributions": {"ema": -5.0},
        }
        playbook = {
            "state_of_regime": {
                "code": "R2",
                "id": "bear_chop",
                "name": "Bearish Chop",
                "bias": "BEAR",
                "volatility_modifier": "NORMAL",
                "flow_modifier": "OUTFLOW",
                "spot_taker_buy_ratio_24h": 0.48,
                "summary": "Choppy below key 4H resistance.",
            },
            "kline_patterns": {
                "active_count": 2,
                "by_timeframe": {
                    "1d": [{"id": "PIN_BAR", "name": "Hammer", "direction": "BULLISH"}],
                    "4h": [],
                    "1h": [{"id": "INSIDE_BAR", "name": "Inside Bar", "direction": "NEUTRAL"}],
                },
            },
            "cortex_11p": {
                "feed_status": {"1h": "OK", "4h": "OK"},
                "timeframes_evaluated": ["1H", "4H", "1D"],
                "pattern_state_flags": {
                    "p01_double_bottom_sweep": {"reclaimed_range_low": False},
                    "p02_double_top_sweep": {"reclaimed_below_range_high": True, "sweep_wick_high": 61200.0},
                },
                "microstructure_rulebook_3": {"rule_1": "wait"},
                "price_and_pois": {"price": 60500.0},
            },
        }
        levels = [
            {"price": 55000.0, "label": "30D VAL", "kind": "volume"},
            {"price": 58900.0, "label": "7D VAL", "kind": "volume"},
            {"price": 59400.0, "label": "7D Tactical VPOC", "kind": "volume"},
            {"price": 60400.0, "label": "4H Swing High #3", "kind": "resistance"},
            {"price": 60700.0, "label": "7D VAH", "kind": "volume"},
            {"price": 61200.0, "label": "4H Swing Low #2", "kind": "support"},
            {"price": 61500.0, "label": "Prior 4H High", "kind": "resistance"},
            {"price": 69000.0, "label": "30D VAH", "kind": "volume"},
        ]

        card = rk.build_regime_kline_card(market, regime, playbook, levels, now_utc=now)
        self.assertEqual(card["generated_at_utc"], "2026-12-01T14:00:00Z")
        self.assertEqual(card["generated_at_sgt"], "2026-12-01T22:00:00+08:00")
        self.assertEqual(card["summary"]["regime_code"], "R2")
        self.assertEqual(card["summary"]["active_kline_count"], 2)
        self.assertEqual(card["summary"]["active_l2_flags_count"], 1)
        self.assertEqual(card["cortex_11p"]["active_flags"][0]["pattern"], "p02_double_top_sweep")

        vp = card["structural_levels"]["volume_profile"]
        self.assertEqual(vp["7D VPOC"], 59400.0)
        self.assertEqual(vp["30D VAH"], 69000.0)

        sups = card["structural_levels"]["nearest_supports"]
        ress = card["structural_levels"]["nearest_resistances"]
        self.assertTrue(all(s["kind"] != "resistance" for s in sups))
        self.assertTrue(all(r["kind"] != "support" for r in ress))
        # R2: Crossed levels below/above spot are reclassified with provenance, never dropped
        self.assertEqual([s["price"] for s in sups], [60400.0, 59400.0, 58900.0, 55000.0])
        self.assertEqual(sups[0]["kind"], "support_flipped")
        self.assertEqual(sups[0]["original_kind"], "resistance")
        self.assertTrue(sups[0]["reclaimed"])
        self.assertEqual([r["price"] for r in ress], [60700.0, 61200.0, 61500.0, 69000.0])
        self.assertEqual(ress[1]["kind"], "resistance_flipped")
        self.assertEqual(ress[1]["original_kind"], "support")
        self.assertTrue(ress[1]["broken"])

    def test_state_file_cli_roundtrip(self):
        fake_state = {
            "ticker": {"price": 61000.0, "source": "Test"},
            "klines": {"sources": {"1h": "OKX"}},
            "regime": {
                "score": 51.0,
                "bias": "FLAT",
                "daily_bias": "NEUTRAL",
                "state_of_regime": {"code": "R3", "name": "Range Equilibrium", "bias": "NEUTRAL"},
            },
            "kline_patterns": {"active_count": 0, "by_timeframe": {"1d": [], "4h": [], "1h": []}},
            "cortex_11p": {"pattern_state_flags": {}},
            "signal": {"structural_levels": [{"price": 60000.0, "label": "7D VPOC", "kind": "volume"}]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            out_path = Path(tmp) / "out.json"
            verdict_path = Path(tmp) / "last_regime_verdict.json"
            state_path.write_text(json.dumps(fake_state), encoding="utf-8")
            rc = rk.main(["--state-file", str(state_path), "--output", str(out_path), "--verdict-out", str(verdict_path)])
            self.assertEqual(rc, 0)
            out = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(out["summary"]["regime_code"], "R3")
            self.assertEqual(out["btc_price"], 61000.0)
            vstub = json.loads(verdict_path.read_text(encoding="utf-8"))
            self.assertTrue(vstub["saved_at_utc"])
            self.assertTrue(vstub["generated_at_sgt"])
            self.assertEqual(vstub["verdict"]["regime_code"], "R3")

    def test_r8_calendar_fetch_error_neutralises_event_proximity(self):
        from engine.regime_engine import _score_session_context

        now = dt.datetime(2026, 12, 1, 14, 0, 0, tzinfo=dt.timezone.utc)
        res_err = _score_session_context(
            now,
            calendar=[],
            macro={},
            etf=None,
            fetch_errors=["ForexFactory calendar: HTTPError 429"],
        )
        self.assertEqual(res_err["calendar_status"], "UNAVAILABLE")
        self.assertEqual(res_err["calendar_error"], "ForexFactory calendar: HTTPError 429")
        self.assertEqual(res_err["components"]["event_proximity"], 50.0)
        self.assertIn("NextEv=unknown (ForexFactory calendar: HTTPError 429)", res_err["summary"])

        res_ok = _score_session_context(now, calendar=[], macro={}, etf=None, fetch_errors=[])
        self.assertEqual(res_ok["calendar_status"], "OK")
        self.assertEqual(res_ok["components"]["event_proximity"], 72.0)
        self.assertIn("NextEv=none", res_ok["summary"])


if __name__ == "__main__":
    unittest.main()
