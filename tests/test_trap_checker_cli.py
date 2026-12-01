import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import trap_checker_cli as tc  # noqa: E402


def _base_state():
    return {
        "ticker": {"price": 60500.0},
        "etf": {"sum5_usd_m": 100.0, "latest_usd_m": 50.0, "latest_date": "1 Dec"},
        "regime": {"daily_bias": "NEUTRAL", "score": 52.0, "is_weekend_utc": False},
        "news_macro": {"macro_bias": {"status": "NEUTRAL"}, "cross_asset": {"us10y": {"value": 4.2}}, "calendar_usd": []},
        "macro_calendar": [],
        "derivatives": {"current_rate_pct": 0.01},
        "positioning_matrix_g": {"leverage_state": "neutral"},
        "context_overlays": {
            "market_time_l": {"stop_noise_warning": False, "expected_day_range_pct": 2.0, "is_weekend_utc": False},
            "etf_flow_regime": {"regime": "NEUTRAL"},
        },
        "spot_magnet": {
            "metrics": {
                "price": 60500.0,
                "futures_basis_annualized_pct": 6.0,
                "price_change_24h_pct": 0.2,
                "price_change_1h_pct": 0.1,
                "oi_change_24h_pct": 0.1,
                "funding_rate_8h_pct": 0.01,
                "swing_high_4h": 62500.0,
                "swing_low_4h": 59800.0,
                "weekly_vwap": 62000.0,
            },
            "magnets": {
                "nearest_lower_cluster": {"price_level": 59500.0, "distance_pct": 1.65},
                "nearest_upper_cluster": {"price_level": 64500.0, "distance_pct": 6.6},
                "immediate_imbalance_ratio": 1.8,
            },
            "lsce": {"status": "NONE"},
        },
        "fetch_errors": [],
    }


class TestTrapCheckerCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = tc.load_traps_bundle()

    def test_traffic_light_red_amber_green(self):
        s_red = _base_state()
        s_red["etf"]["sum5_usd_m"] = -600.0
        self.assertEqual(tc.compute_traffic_light(s_red)["color"], "RED")

        s_green = _base_state()
        s_green["etf"]["sum5_usd_m"] = 400.0
        s_green["regime"] = {"daily_bias": "BULL", "score": 65.0}
        self.assertEqual(tc.compute_traffic_light(s_green)["color"], "GREEN")

        s_amber = _base_state()
        self.assertEqual(tc.compute_traffic_light(s_amber)["color"], "AMBER")

    def test_evaluate_live_radar_fires_expected_traps(self):
        s = _base_state()
        s["etf"]["sum5_usd_m"] = -1200.0  # trap_12 + RED -> trap_15
        s["spot_magnet"]["metrics"]["price_change_24h_pct"] = -2.0
        s["spot_magnet"]["metrics"]["oi_change_24h_pct"] = 2.5  # trap_09 ACTIVE
        s["spot_magnet"]["metrics"]["swing_high_4h"] = 61000.0  # +0.83% away + RED -> trap_01 ACTIVE
        s["context_overlays"]["market_time_l"]["stop_noise_warning"] = True  # trap_07 ACTIVE
        s["context_overlays"]["market_time_l"]["is_weekend_utc"] = True  # trap_13 ACTIVE
        s["macro_calendar"] = [{"title": "US CPI", "minutes_away": 20}]  # trap_14 ACTIVE

        radar = tc.evaluate_live_radar(s)
        for tid in ("trap_12", "trap_15", "trap_05", "trap_07", "trap_09", "trap_13", "trap_14", "trap_01"):
            self.assertEqual(radar["alerts_by_id"][tid]["status"], "ACTIVE")
        self.assertEqual(radar["alerts_by_id"]["trap_06"]["status"], "WATCH")
        self.assertEqual(radar["alerts_by_id"]["trap_10"]["status"], "WATCH")

        # Verify trap_05 downgrades to WATCH after SWEEP_AND_RECLAIM_OBSERVED on LOWER
        s["spot_magnet"]["lsce"] = {"status": "SWEEP_AND_RECLAIM_OBSERVED", "side": "LOWER"}
        radar2 = tc.evaluate_live_radar(s)
        self.assertEqual(radar2["alerts_by_id"]["trap_05"]["status"], "WATCH")

    def test_trap_12_basis_discrimination(self):
        # Compressed basis (+2% < US10Y 4.2%) with positive ETFs -> WATCH (not ACTIVE)
        s1 = _base_state()
        s1["spot_magnet"]["metrics"]["futures_basis_annualized_pct"] = 2.0
        s1["etf"] = {"sum5_usd_m": 200.0, "latest_usd_m": 50.0, "latest_date": "1 Dec"}
        r1 = tc.evaluate_live_radar(s1)
        self.assertEqual(r1["alerts_by_id"]["trap_12"]["status"], "WATCH")

        # Deep backwardation (<= -2.0%) even with positive ETFs -> ACTIVE
        s2 = _base_state()
        s2["spot_magnet"]["metrics"]["futures_basis_annualized_pct"] = -2.5
        s2["etf"] = {"sum5_usd_m": 200.0, "latest_usd_m": 50.0, "latest_date": "1 Dec"}
        r2 = tc.evaluate_live_radar(s2)
        self.assertEqual(r2["alerts_by_id"]["trap_12"]["status"], "ACTIVE")

        # Compressed basis (-0.5% < US10Y) with negative ETFs -> ACTIVE
        s3 = _base_state()
        s3["spot_magnet"]["metrics"]["futures_basis_annualized_pct"] = -0.5
        s3["etf"] = {"sum5_usd_m": -100.0, "latest_usd_m": 10.0, "latest_date": "1 Dec"}
        r3 = tc.evaluate_live_radar(s3)
        self.assertEqual(r3["alerts_by_id"]["trap_12"]["status"], "ACTIVE")

        # Heavy 5D ETF outflow (<= -500) -> ACTIVE
        s4 = _base_state()
        s4["etf"] = {"sum5_usd_m": -600.0, "latest_usd_m": -50.0, "latest_date": "1 Dec"}
        r4 = tc.evaluate_live_radar(s4)
        self.assertEqual(r4["alerts_by_id"]["trap_12"]["status"], "ACTIVE")

        # R1 / R4: Slow 5D ETF bleed (-400M) + positive 1D (+20M) + healthy basis (+6%) -> WATCH (never silent)
        s5 = _base_state()
        s5["spot_magnet"]["metrics"]["futures_basis_annualized_pct"] = 6.0
        s5["etf"] = {"sum5_usd_m": -400.0, "latest_usd_m": 20.0, "latest_date": "1 Dec"}
        r5 = tc.evaluate_live_radar(s5)
        self.assertEqual(r5["alerts_by_id"]["trap_12"]["status"], "WATCH")

    def test_scan_user_decision_math_and_text(self):
        s = _base_state()
        scan = tc.scan_user_decision(
            s,
            self.bundle,
            action="BUY_SPOT",
            entry=60500.0,
            stop=60100.0,   # 0.66% stop (< 1.2%) -> HIGH trap_07
            target=60900.0, # R:R 1.0 (< 1.5) -> trap_01
            text="Buy the dip right now, going to $95k fast",  # trap_15 + bonus_b1 missing invalidation
        )
        hit_ids = {h["trap_id"]: h for h in scan["hits"]}
        self.assertIn("trap_07", hit_ids)
        self.assertEqual(hit_ids["trap_07"]["severity"], "HIGH")
        self.assertIn("trap_05", hit_ids)
        self.assertIn("trap_15", hit_ids)
        self.assertIn("bonus_b1", hit_ids)
        self.assertIn("MISSING INVALIDATION", hit_ids["bonus_b1"]["sources"])

    def test_cli_state_file_and_trap_lookup(self):
        s = _base_state()
        with tempfile.TemporaryDirectory() as tmp:
            sp = Path(tmp) / "state.json"
            op = Path(tmp) / "traps_out.json"
            vp = Path(tmp) / "last_trap_verdict.json"
            sp.write_text(json.dumps(s), encoding="utf-8")
            rc = tc.main([
                "--state-file", str(sp),
                "--output", str(op),
                "--verdict-out", str(vp),
                "--action", "SELL_TRIM",
                "--entry", "60000",
                "--trap-id", "05",
            ])
            self.assertEqual(rc, 0)
            out = json.loads(op.read_text(encoding="utf-8"))
            self.assertEqual(out["summary"]["traffic_light_color"], "AMBER")
            self.assertEqual(out["trap_guide"]["id"], "trap_05")
            self.assertIsNotNone(out["decision_scan"])
            vstub = json.loads(vp.read_text(encoding="utf-8"))
            self.assertTrue(vstub["saved_at_utc"])
            self.assertTrue(vstub["generated_at_sgt"])
            self.assertEqual(vstub["verdict"]["traffic_light_color"], "AMBER")


if __name__ == "__main__":
    unittest.main()
