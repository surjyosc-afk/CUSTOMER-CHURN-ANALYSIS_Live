"""Verification tests for the local Customer Churn Analytics SQLite pipeline."""

from __future__ import annotations

from contextlib import closing
import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.run_pipeline import DEFAULT_CSV, FLAG_NAMES, build_database


class ChurnPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls._tmpdir.name) / "test_churn.db"
        cls.summary = build_database(csv_path=DEFAULT_CSV, db_path=cls.db_path)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmpdir.cleanup()

    def test_dataset_counts_and_clean_nulls(self) -> None:
        self.assertEqual(self.summary["raw_rows"], 7043)
        self.assertEqual(self.summary["overall"]["total_customers"], 7043)
        self.assertEqual(self.summary["overall"]["churned_customers"], 1869)
        self.assertAlmostEqual(self.summary["overall"]["churn_rate_pct"], 26.54, places=2)

        with closing(sqlite3.connect(self.db_path)) as conn:
            null_charges = conn.execute(
                "SELECT COUNT(*) FROM clean_telco_churn WHERE total_charges IS NULL"
            ).fetchone()[0]
        self.assertEqual(null_charges, 0)

    def test_risk_score_bounds_and_monotonic_trend(self) -> None:
        rows = self.summary["risk_score_validation"]
        scores = [r["risk_score"] for r in rows]
        self.assertEqual(scores, list(range(7, -1, -1)))

        score_to_rate = {r["risk_score"]: r["churn_rate_pct"] for r in rows}
        self.assertAlmostEqual(score_to_rate[0], 3.00, places=2)
        self.assertAlmostEqual(score_to_rate[7], 78.51, places=2)
        for lower in range(7):
            self.assertLess(score_to_rate[lower], score_to_rate[lower + 1])

    def test_strategic_recommendations_include_churned_mrr_exposed(self) -> None:
        strat = self.summary["strategic_recommendations"]
        self.assertEqual(len(strat), len(FLAG_NAMES))
        by_flag = {r["flag_name"]: r for r in strat}

        for flag in FLAG_NAMES:
            self.assertIn(flag, by_flag)
            self.assertGreater(by_flag[flag]["mrr_exposed"], by_flag[flag]["churned_mrr_exposed"])
            self.assertGreater(by_flag[flag]["churned_mrr_exposed"], 0)

        self.assertAlmostEqual(by_flag["flag_no_online_security"]["mrr_exposed"], 264774.35, places=2)
        self.assertAlmostEqual(by_flag["flag_month_to_month"]["churned_mrr_exposed"], 120847.10, places=2)

    def test_customer_recommendations_join_matches_sum_of_flags(self) -> None:
        with closing(sqlite3.connect(self.db_path)) as conn:
            total_flag_hits = conn.execute("SELECT SUM(risk_score) FROM customer_risk_flags").fetchone()[0]
            rec_rows = conn.execute("SELECT COUNT(*) FROM v_customer_recommendations").fetchone()[0]
        self.assertEqual(total_flag_hits, rec_rows)


if __name__ == "__main__":
    unittest.main()
