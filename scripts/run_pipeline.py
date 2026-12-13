"""Reproducible local SQLite runner for the Customer Churn Analytics pipeline.

Mirrors the MySQL workflow (sql/01 through sql/06) using Python's built-in
sqlite3 engine so the full pipeline, risk scoring, prescriptive playbook, and
strategic views can be built and verified locally without manual Workbench
imports.
"""

from __future__ import annotations

from contextlib import closing
import argparse
import csv
import json
import sqlite3
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV = ROOT / "data" / "telco-churn.csv"
DEFAULT_DB = ROOT / "churn_analysis.db"
REPORTS_DIR = ROOT / "reports"

PLAYBOOK_ROWS = [
    (
        "flag_month_to_month",
        "Customer is on a month-to-month contract",
        "No lock-in period, low switching cost, easy to leave anytime",
        "Offer a discounted 1-year or 2-year contract upgrade (e.g. 10-15% off) before renewal date",
        "Month-to-month customers churn at the highest rate of all contract types",
        "High",
    ),
    (
        "flag_new_customer",
        "Customer is within their first 6 months (onboarding window)",
        "Poor onboarding experience, unmet early expectations",
        "Trigger a structured onboarding check-in call/email at day 30, 60, and 90; offer a first-90-days loyalty discount",
        "Early-tenure churn is disproportionately high",
        "High",
    ),
    (
        "flag_no_tech_support",
        "Customer has internet service but no tech support add-on",
        "Unresolved technical issues go unaddressed, leading to frustration",
        "Offer a free 3-month trial of the tech support add-on to at-risk segments",
        "Customers without tech support show a notably higher churn rate",
        "Medium",
    ),
    (
        "flag_no_online_security",
        "Customer has internet service but no online security add-on",
        "Security/privacy concerns unaddressed, perceived lower service value",
        "Bundle online security free for the first 2 months as part of a retention offer",
        "Correlates with segments showing above-average churn",
        "Medium",
    ),
    (
        "flag_high_charge_low_tenure",
        "Customer pays >$70/month but has been with the company <= 12 months",
        "Price shock relative to perceived value in early relationship stage",
        "Proactive outreach explaining value/bundle savings; offer a loyalty discount tied to a 1-year commitment",
        "Reduces price-driven early churn",
        "High",
    ),
    (
        "flag_electronic_check",
        "Customer pays via electronic check",
        "Historically correlated with higher friction / lower engagement payment method",
        "Incentivize switch to auto-pay (credit card or bank transfer) with a small one-time bill credit",
        "Electronic check payers show the highest churn rate among all payment methods",
        "Medium",
    ),
    (
        "flag_fiber_no_support",
        "Fiber optic customer with no tech support and no online security",
        "Higher expectations and technical complexity compound dissatisfaction",
        "Proactively bundle a support package for all new fiber signups at onboarding",
        "Typically the single highest-churn segment",
        "High",
    ),
]

FLAG_NAMES = [row[0] for row in PLAYBOOK_ROWS]


def _load_raw_csv(conn: sqlite3.Connection, csv_path: Path) -> int:
    """Load raw Telco churn CSV rows into raw_telco_churn."""
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = list(reader)

    if not rows:
        raise ValueError(f"No rows found in {csv_path}")

    customer_ids = {r["customerID"] for r in rows}
    if len(customer_ids) != len(rows):
        raise ValueError("Duplicate customerID values detected in raw dataset")

    conn.execute("DROP TABLE IF EXISTS raw_telco_churn")
    conn.execute(
        """
        CREATE TABLE raw_telco_churn (
            customerID          TEXT PRIMARY KEY,
            gender              TEXT,
            SeniorCitizen       INTEGER,
            Partner             TEXT,
            Dependents          TEXT,
            tenure              INTEGER,
            PhoneService        TEXT,
            MultipleLines       TEXT,
            InternetService     TEXT,
            OnlineSecurity      TEXT,
            OnlineBackup        TEXT,
            DeviceProtection    TEXT,
            TechSupport         TEXT,
            StreamingTV         TEXT,
            StreamingMovies     TEXT,
            Contract            TEXT,
            PaperlessBilling    TEXT,
            PaymentMethod       TEXT,
            MonthlyCharges      REAL,
            TotalCharges        TEXT,
            Churn               TEXT
        )
        """
    )
    cols = [
        "customerID", "gender", "SeniorCitizen", "Partner", "Dependents",
        "tenure", "PhoneService", "MultipleLines", "InternetService",
        "OnlineSecurity", "OnlineBackup", "DeviceProtection", "TechSupport",
        "StreamingTV", "StreamingMovies", "Contract", "PaperlessBilling",
        "PaymentMethod", "MonthlyCharges", "TotalCharges", "Churn",
    ]
    conn.executemany(
        f"INSERT INTO raw_telco_churn ({','.join(cols)}) VALUES ({','.join(['?'] * len(cols))})",
        [
            [
                int(r[c]) if c in {"SeniorCitizen", "tenure"}
                else float(r[c]) if c == "MonthlyCharges"
                else r[c]
                for c in cols
            ]
            for r in rows
        ],
    )
    return len(rows)


def _create_clean_table(conn: sqlite3.Connection) -> None:
    """Create clean_telco_churn matching sql/02_clean_data.sql."""
    conn.execute("DROP TABLE IF EXISTS clean_telco_churn")
    conn.execute(
        """
        CREATE TABLE clean_telco_churn AS
        SELECT
            customerID,
            gender,
            CASE WHEN SeniorCitizen = 1 THEN 'Yes' ELSE 'No' END AS senior_citizen,
            Partner,
            Dependents,
            tenure,
            PhoneService,
            MultipleLines,
            InternetService,
            OnlineSecurity,
            OnlineBackup,
            DeviceProtection,
            TechSupport,
            StreamingTV,
            StreamingMovies,
            Contract,
            PaperlessBilling,
            PaymentMethod,
            MonthlyCharges,
            CASE
                WHEN TRIM(TotalCharges) = '' THEN MonthlyCharges
                ELSE CAST(TotalCharges AS REAL)
            END AS total_charges,
            Churn,
            CASE
                WHEN tenure <= 6  THEN '0-6 months'
                WHEN tenure <= 12 THEN '7-12 months'
                WHEN tenure <= 24 THEN '13-24 months'
                WHEN tenure <= 48 THEN '25-48 months'
                ELSE '49+ months'
            END AS tenure_bucket
        FROM raw_telco_churn
        """
    )


def _create_analysis_views(conn: sqlite3.Connection) -> None:
    """Create analytical views matching sql/03_analysis_queries.sql."""
    conn.executescript(
        """
        CREATE VIEW IF NOT EXISTS v_overall_churn AS
        SELECT
            COUNT(*) AS total_customers,
            SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) AS churned_customers,
            ROUND(100.0 * SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) / COUNT(*), 2) AS churn_rate_pct
        FROM clean_telco_churn;

        CREATE VIEW IF NOT EXISTS v_churn_by_contract AS
        SELECT
            Contract,
            COUNT(*) AS total_customers,
            SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) AS churned,
            ROUND(100.0 * SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) / COUNT(*), 2) AS churn_rate_pct
        FROM clean_telco_churn
        GROUP BY Contract
        ORDER BY churn_rate_pct DESC;

        CREATE VIEW IF NOT EXISTS v_churn_by_tenure AS
        SELECT
            tenure_bucket,
            COUNT(*) AS total_customers,
            SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) AS churned,
            ROUND(100.0 * SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) / COUNT(*), 2) AS churn_rate_pct
        FROM clean_telco_churn
        GROUP BY tenure_bucket
        ORDER BY MIN(tenure);

        CREATE VIEW IF NOT EXISTS v_churn_by_payment AS
        SELECT
            PaymentMethod,
            COUNT(*) AS total_customers,
            SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) AS churned,
            ROUND(100.0 * SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) / COUNT(*), 2) AS churn_rate_pct
        FROM clean_telco_churn
        GROUP BY PaymentMethod
        ORDER BY churn_rate_pct DESC;

        CREATE VIEW IF NOT EXISTS v_churn_by_support AS
        SELECT
            InternetService,
            TechSupport,
            COUNT(*) AS total_customers,
            SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) AS churned,
            ROUND(100.0 * SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) / COUNT(*), 2) AS churn_rate_pct
        FROM clean_telco_churn
        GROUP BY InternetService, TechSupport
        ORDER BY churn_rate_pct DESC;

        CREATE VIEW IF NOT EXISTS v_cltv_by_contract AS
        SELECT
            Contract,
            ROUND(AVG(MonthlyCharges), 2) AS avg_monthly_charge,
            ROUND(AVG(tenure), 1) AS avg_tenure_months,
            ROUND(AVG(MonthlyCharges) * AVG(tenure), 2) AS estimated_cltv
        FROM clean_telco_churn
        GROUP BY Contract;

        CREATE VIEW IF NOT EXISTS v_revenue_at_risk AS
        SELECT
            ROUND(SUM(CASE WHEN Churn = 'Yes' THEN MonthlyCharges ELSE 0 END), 2) AS mrr_lost_to_churn,
            ROUND(SUM(MonthlyCharges), 2) AS total_mrr,
            ROUND(100.0 * SUM(CASE WHEN Churn = 'Yes' THEN MonthlyCharges ELSE 0 END) / SUM(MonthlyCharges), 2) AS pct_revenue_at_risk
        FROM clean_telco_churn;

        CREATE VIEW IF NOT EXISTS v_revenue_at_risk_by_contract AS
        SELECT
            Contract,
            ROUND(SUM(CASE WHEN Churn = 'Yes' THEN MonthlyCharges ELSE 0 END), 2) AS mrr_lost_to_churn,
            COUNT(CASE WHEN Churn = 'Yes' THEN 1 END) AS churned_customers
        FROM clean_telco_churn
        GROUP BY Contract
        ORDER BY mrr_lost_to_churn DESC;

        CREATE VIEW IF NOT EXISTS v_churn_by_demographics AS
        SELECT
            senior_citizen,
            Dependents,
            COUNT(*) AS total_customers,
            SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) AS churned,
            ROUND(100.0 * SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) / COUNT(*), 2) AS churn_rate_pct
        FROM clean_telco_churn
        GROUP BY senior_citizen, Dependents;
        """
    )


def _create_risk_flags_table(conn: sqlite3.Connection) -> None:
    """Create customer_risk_flags matching sql/04_risk_flags.sql."""
    conn.execute("DROP TABLE IF EXISTS customer_risk_flags")
    conn.execute(
        """
        CREATE TABLE customer_risk_flags AS
        WITH base AS (
            SELECT
                customerID,
                Churn,
                Contract,
                tenure,
                tenure_bucket,
                MonthlyCharges,
                TechSupport,
                OnlineSecurity,
                InternetService,
                PaymentMethod,
                CASE WHEN Contract = 'Month-to-month' THEN 1 ELSE 0 END AS flag_month_to_month,
                CASE WHEN tenure <= 6 THEN 1 ELSE 0 END AS flag_new_customer,
                CASE WHEN TechSupport = 'No' AND InternetService != 'No' THEN 1 ELSE 0 END AS flag_no_tech_support,
                CASE WHEN OnlineSecurity = 'No' AND InternetService != 'No' THEN 1 ELSE 0 END AS flag_no_online_security,
                CASE WHEN MonthlyCharges > 70 AND tenure <= 12 THEN 1 ELSE 0 END AS flag_high_charge_low_tenure,
                CASE WHEN PaymentMethod = 'Electronic check' THEN 1 ELSE 0 END AS flag_electronic_check,
                CASE WHEN InternetService = 'Fiber optic' AND TechSupport = 'No' AND OnlineSecurity = 'No'
                     THEN 1 ELSE 0 END AS flag_fiber_no_support
            FROM clean_telco_churn
        )
        SELECT
            *,
            (flag_month_to_month + flag_new_customer + flag_no_tech_support +
             flag_no_online_security + flag_high_charge_low_tenure +
             flag_electronic_check + flag_fiber_no_support) AS risk_score
        FROM base
        """
    )


def _create_playbook_and_strategic_views(conn: sqlite3.Connection) -> None:
    """Create playbook table and prescriptive/strategic views (sql/05 & sql/06)."""
    conn.execute("DROP TABLE IF EXISTS recommendation_playbook")
    conn.execute(
        """
        CREATE TABLE recommendation_playbook (
            flag_name           TEXT PRIMARY KEY,
            observation         TEXT,
            likely_cause        TEXT,
            recommended_action  TEXT,
            expected_impact     TEXT,
            priority            TEXT
        )
        """
    )
    conn.executemany(
        "INSERT INTO recommendation_playbook VALUES (?, ?, ?, ?, ?, ?)",
        PLAYBOOK_ROWS,
    )

    rec_unions = "\nUNION ALL\n".join(
        f"""
        SELECT c.customerID, c.Churn, c.Contract, c.tenure_bucket, c.MonthlyCharges, c.risk_score,
               p.flag_name, p.observation, p.likely_cause, p.recommended_action, p.expected_impact, p.priority
        FROM customer_risk_flags c
        JOIN recommendation_playbook p ON p.flag_name = '{flag}'
        WHERE c.{flag} = 1
        """.strip()
        for flag in FLAG_NAMES
    )

    flag_summary_unions = "\nUNION ALL\n".join(
        f"""
        SELECT
            '{flag}' AS flag_name,
            SUM({flag}) AS customers_affected,
            SUM(CASE WHEN {flag} = 1 AND Churn = 'Yes' THEN 1 ELSE 0 END) AS churned_affected,
            ROUND(SUM(CASE WHEN {flag} = 1 THEN MonthlyCharges ELSE 0 END), 2) AS mrr_exposed,
            ROUND(SUM(CASE WHEN {flag} = 1 AND Churn = 'Yes' THEN MonthlyCharges ELSE 0 END), 2) AS churned_mrr_exposed
        FROM customer_risk_flags
        """.strip()
        for flag in FLAG_NAMES
    )

    conn.executescript(
        f"""
        DROP VIEW IF EXISTS v_strategic_recommendations;
        DROP VIEW IF EXISTS v_flag_summary;
        DROP VIEW IF EXISTS v_customer_recommendations;

        CREATE VIEW v_customer_recommendations AS
        {rec_unions};

        CREATE VIEW v_flag_summary AS
        {flag_summary_unions};

        CREATE VIEW v_strategic_recommendations AS
        SELECT
            f.flag_name,
            p.observation,
            p.likely_cause,
            p.recommended_action,
            p.expected_impact,
            p.priority,
            f.customers_affected,
            f.churned_affected,
            ROUND(100.0 * f.churned_affected / NULLIF(f.customers_affected, 0), 2) AS flag_churn_rate_pct,
            f.mrr_exposed,
            f.churned_mrr_exposed
        FROM v_flag_summary f
        JOIN recommendation_playbook p ON p.flag_name = f.flag_name
        ORDER BY f.mrr_exposed DESC;
        """
    )


def _drop_views(conn: sqlite3.Connection) -> None:
    for view_name in [
        "v_overall_churn",
        "v_churn_by_contract",
        "v_churn_by_tenure",
        "v_churn_by_payment",
        "v_churn_by_support",
        "v_cltv_by_contract",
        "v_revenue_at_risk",
        "v_revenue_at_risk_by_contract",
        "v_churn_by_demographics",
        "v_customer_recommendations",
        "v_flag_summary",
        "v_strategic_recommendations",
    ]:
        conn.execute(f"DROP VIEW IF EXISTS {view_name}")


def build_database(csv_path: Path = DEFAULT_CSV, db_path: Path = DEFAULT_DB) -> dict[str, Any]:
    """Build the SQLite database from scratch and return key verification metrics."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.row_factory = sqlite3.Row
            _drop_views(conn)
            raw_count = _load_raw_csv(conn, csv_path)
            _create_clean_table(conn)
            _create_analysis_views(conn)
            _create_risk_flags_table(conn)
            _create_playbook_and_strategic_views(conn)

            overall = dict(conn.execute("SELECT * FROM v_overall_churn").fetchone())
            revenue = dict(conn.execute("SELECT * FROM v_revenue_at_risk").fetchone())
            risk_scores = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT
                        risk_score,
                        COUNT(*) AS customers,
                        SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) AS churned,
                        ROUND(100.0 * SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) / COUNT(*), 2) AS churn_rate_pct
                    FROM customer_risk_flags
                    GROUP BY risk_score
                    ORDER BY risk_score DESC
                    """
                ).fetchall()
            ]
            strategic = [
                dict(r)
                for r in conn.execute("SELECT * FROM v_strategic_recommendations").fetchall()
            ]

    return {
        "raw_rows": raw_count,
        "overall": overall,
        "revenue_at_risk": revenue,
        "risk_score_validation": risk_scores,
        "strategic_recommendations": strategic,
    }


def export_reports(summary: dict[str, Any], reports_dir: Path = REPORTS_DIR) -> None:
    """Write machine-readable pipeline summary and strategic CSV to reports/."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / "pipeline_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )

    strat_rows = summary["strategic_recommendations"]
    if strat_rows:
        fieldnames = list(strat_rows[0].keys())
        with (reports_dir / "strategic_recommendations.csv").open(
            "w", encoding="utf-8", newline=""
        ) as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(strat_rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run local SQLite churn analytics pipeline")
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="Path to telco-churn.csv")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Output SQLite DB path")
    parser.add_argument("--no-export", action="store_true", help="Skip writing reports/ artifacts")
    args = parser.parse_args()

    summary = build_database(csv_path=args.csv, db_path=args.db)
    if not args.no_export:
        export_reports(summary)

    print(json.dumps(summary["overall"], indent=2))
    print(json.dumps(summary["revenue_at_risk"], indent=2))
    print(f"Database built at: {args.db}")


if __name__ == "__main__":
    main()
