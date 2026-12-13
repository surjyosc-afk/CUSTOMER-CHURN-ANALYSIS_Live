"""Interactive 6-page Streamlit dashboard for Customer Churn Analytics.

Powered by the local SQLite database built by scripts/run_pipeline.py so
anyone can explore the descriptive, predictive-scoring, and prescriptive
recommendation views without requiring Power BI Desktop or MySQL.
"""

from __future__ import annotations

from contextlib import closing
import sqlite3
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from scripts.run_pipeline import DEFAULT_CSV, DEFAULT_DB, build_database

st.set_page_config(
    page_title="Customer Churn Analytics & Prescriptive Engine",
    page_icon="📉",
    layout="wide",
)

PRIORITY_BADGES = {
    "High": "🔴 High",
    "Medium": "🟠 Medium",
    "Low": "🟢 Low",
}


def _schema_is_current(db_path: Path) -> bool:
    """Return True if the local SQLite database has the latest expected views."""
    try:
        with closing(sqlite3.connect(db_path)) as conn:
            cols = {
                row[1]
                for row in conn.execute("PRAGMA table_info(v_strategic_recommendations)").fetchall()
            }
        return "churned_mrr_exposed" in cols
    except sqlite3.Error:
        return False


@st.cache_resource
def ensure_database(db_path: Path = DEFAULT_DB) -> Path:
    """Build or refresh the local SQLite database if missing or outdated."""
    if not db_path.exists() or not _schema_is_current(db_path):
        build_database(csv_path=DEFAULT_CSV, db_path=db_path)
    return db_path


@st.cache_data
def query_df(sql: str, params: tuple = ()) -> pd.DataFrame:
    """Run a read-only SQL query against the local SQLite database."""
    db_path = ensure_database().resolve()
    ro_uri = f"file:{db_path.as_posix()}?mode=ro"
    with closing(sqlite3.connect(ro_uri, uri=True)) as conn:
        return pd.read_sql_query(sql, conn, params=params)


def render_executive_summary() -> None:
    st.header("Executive Summary")
    overall = query_df("SELECT * FROM v_overall_churn").iloc[0]
    revenue = query_df("SELECT * FROM v_revenue_at_risk").iloc[0]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Customers", f"{int(overall['total_customers']):,}")
    c2.metric("Overall Churn Rate", f"{overall['churn_rate_pct']:.2f}%")
    c3.metric("MRR Lost to Churn", f"${revenue['mrr_lost_to_churn']:,.2f}")
    c4.metric("% Revenue at Risk", f"{revenue['pct_revenue_at_risk']:.2f}%")

    col_left, col_right = st.columns(2)
    with col_left:
        st.subheader("Churn Rate by Contract Type")
        contract_df = query_df("SELECT * FROM v_churn_by_contract")
        chart = (
            alt.Chart(contract_df)
            .mark_bar(color="#287259")
            .encode(
                x=alt.X("Contract:N", sort="-y", title="Contract"),
                y=alt.Y("churn_rate_pct:Q", title="Churn Rate (%)"),
                tooltip=["Contract", "total_customers", "churned", "churn_rate_pct"],
            )
        )
        st.altair_chart(chart, width="stretch")

    with col_right:
        st.subheader("Churn Rate by Tenure Bucket")
        tenure_df = query_df("SELECT * FROM v_churn_by_tenure")
        order = ["0-6 months", "7-12 months", "13-24 months", "25-48 months", "49+ months"]
        chart = (
            alt.Chart(tenure_df)
            .mark_bar(color="#1f6feb")
            .encode(
                x=alt.X("tenure_bucket:N", sort=order, title="Tenure Bucket"),
                y=alt.Y("churn_rate_pct:Q", title="Churn Rate (%)"),
                tooltip=["tenure_bucket", "total_customers", "churned", "churn_rate_pct"],
            )
        )
        st.altair_chart(chart, width="stretch")

    st.subheader("Churn Rate by Payment Method")
    pay_df = query_df("SELECT * FROM v_churn_by_payment")
    p_left, p_right = st.columns(2)
    with p_left:
        donut = (
            alt.Chart(pay_df)
            .mark_arc(innerRadius=55)
            .encode(
                theta=alt.Theta("churned:Q", title="Churned Customers"),
                color=alt.Color("PaymentMethod:N", title="Payment Method"),
                tooltip=["PaymentMethod", "total_customers", "churned", "churn_rate_pct"],
            )
        )
        st.altair_chart(donut, width="stretch")
    with p_right:
        st.dataframe(pay_df, width="stretch", hide_index=True)


def render_segment_deep_dive() -> None:
    st.header("Segment Deep-Dive")

    col_a, col_b = st.columns(2)
    with col_a:
        st.subheader("Internet Service × Tech Support")
        support_df = query_df("SELECT * FROM v_churn_by_support")
        heatmap_base = alt.Chart(support_df).encode(
            x=alt.X("TechSupport:N", title="Tech Support"),
            y=alt.Y("InternetService:N", title="Internet Service"),
        )
        heatmap = heatmap_base.mark_rect().encode(
            color=alt.Color("churn_rate_pct:Q", scale=alt.Scale(scheme="orangered"), title="Churn %"),
            tooltip=["InternetService", "TechSupport", "total_customers", "churned", "churn_rate_pct"],
        )
        labels = heatmap_base.mark_text(fontWeight="bold", color="#111111").encode(
            text=alt.Text("churn_rate_pct:Q", format=".1f"),
        )
        st.altair_chart(heatmap + labels, width="stretch")

    with col_b:
        st.subheader("Revenue at Risk by Contract")
        rev_contract = query_df("SELECT * FROM v_revenue_at_risk_by_contract")
        bar = (
            alt.Chart(rev_contract)
            .mark_bar(color="#d9534f")
            .encode(
                x=alt.X("Contract:N", sort="-y"),
                y=alt.Y("mrr_lost_to_churn:Q", title="MRR Lost ($)"),
                tooltip=["Contract", "mrr_lost_to_churn", "churned_customers"],
            )
        )
        st.altair_chart(bar, width="stretch")

    col_c, col_d = st.columns(2)
    with col_c:
        st.subheader("Estimated CLTV by Contract Type")
        st.dataframe(query_df("SELECT * FROM v_cltv_by_contract"), width="stretch", hide_index=True)
    with col_d:
        st.subheader("Demographics Breakdown (Senior Citizen × Dependents)")
        st.dataframe(query_df("SELECT * FROM v_churn_by_demographics"), width="stretch", hide_index=True)

    st.subheader("Risk Score Validation (0–7 Heuristic)")
    score_df = query_df(
        """
        SELECT
            risk_score,
            COUNT(*) AS customers,
            SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) AS churned,
            ROUND(100.0 * SUM(CASE WHEN Churn = 'Yes' THEN 1 ELSE 0 END) / COUNT(*), 2) AS churn_rate_pct
        FROM customer_risk_flags
        GROUP BY risk_score
        ORDER BY risk_score
        """
    )
    score_chart = (
        alt.Chart(score_df)
        .mark_line(point=True, color="#b22222")
        .encode(
            x=alt.X("risk_score:O", title="Composite Risk Score (0–7)"),
            y=alt.Y("churn_rate_pct:Q", title="Observed Churn Rate (%)"),
            tooltip=["risk_score", "customers", "churned", "churn_rate_pct"],
        )
    )
    st.altair_chart(score_chart, width="stretch")


def render_at_risk_customers() -> None:
    st.header("At-Risk Customer List + Prescriptive Recommendation Panel")

    col_f1, col_f2, col_f3 = st.columns(3)
    min_score = col_f1.slider("Minimum Risk Score", min_value=0, max_value=7, value=4)
    churn_filter = col_f2.selectbox("Churn Status", ["All", "No (Active / Saveable)", "Yes (Churned)"])
    contract_filter = col_f3.selectbox("Contract", ["All", "Month-to-month", "One year", "Two year"])

    where_clauses = ["risk_score >= ?"]
    params: list[object] = [min_score]
    if churn_filter.startswith("No"):
        where_clauses.append("Churn = 'No'")
    elif churn_filter.startswith("Yes"):
        where_clauses.append("Churn = 'Yes'")
    if contract_filter != "All":
        where_clauses.append("Contract = ?")
        params.append(contract_filter)

    where_sql = " AND ".join(where_clauses)
    totals_df = query_df(
        f"""
        SELECT COUNT(*) AS matching_customers, ROUND(COALESCE(SUM(MonthlyCharges), 0), 2) AS matching_mrr
        FROM customer_risk_flags
        WHERE {where_sql}
        """,
        tuple(params),
    ).iloc[0]

    m1, m2 = st.columns(2)
    m1.metric("Matching Customers", f"{int(totals_df['matching_customers']):,}")
    m2.metric("Matching Monthly Revenue", f"${totals_df['matching_mrr']:,.2f}/mo")

    customers_df = query_df(
        f"""
        SELECT customerID, Churn, Contract, tenure, MonthlyCharges, risk_score
        FROM customer_risk_flags
        WHERE {where_sql}
        ORDER BY risk_score DESC, MonthlyCharges DESC
        LIMIT 250
        """,
        tuple(params),
    )

    st.caption(
        f"Showing top {len(customers_df)} of {int(totals_df['matching_customers']):,} matching customers "
        "(sorted by risk score & monthly charges)."
    )
    st.dataframe(customers_df, width="stretch", hide_index=True, height=260)

    if not customers_df.empty:
        selected_id = st.selectbox("Select a Customer ID to Inspect Recommendations", customers_df["customerID"].tolist())
        recs_df = query_df(
            """
            SELECT flag_name, priority, observation, likely_cause, recommended_action, expected_impact
            FROM v_customer_recommendations
            WHERE customerID = ?
            ORDER BY CASE priority WHEN 'High' THEN 1 WHEN 'Medium' THEN 2 ELSE 3 END
            """,
            (selected_id,),
        )
        if recs_df.empty:
            st.info("This customer has 0 triggered risk flags.")
        else:
            recs_df["priority"] = recs_df["priority"].map(lambda p: PRIORITY_BADGES.get(p, p))
            st.subheader(f"Matched Retention Playbook for `{selected_id}`")
            st.dataframe(recs_df, width="stretch", hide_index=True)

    st.subheader("Aggregate Recommendation Volume Across Filtered Customers")
    flag_counts_df = query_df(
        f"""
        SELECT r.flag_name, COUNT(*) AS affected_customers
        FROM v_customer_recommendations r
        JOIN customer_risk_flags c ON c.customerID = r.customerID
        WHERE {' AND '.join(f'c.{clause}' for clause in where_clauses)}
        GROUP BY r.flag_name
        ORDER BY affected_customers DESC
        """,
        tuple(params),
    )
    if not flag_counts_df.empty:
        flag_chart = (
            alt.Chart(flag_counts_df)
            .mark_bar(color="#287259")
            .encode(
                y=alt.Y("flag_name:N", sort="-x", title="Risk Flag"),
                x=alt.X("affected_customers:Q", title="Affected Customers"),
                tooltip=["flag_name", "affected_customers"],
            )
        )
        st.altair_chart(flag_chart, width="stretch")


def render_revenue_simulator() -> None:
    st.header("Revenue Impact Simulator (What-If)")
    st.markdown(
        "Model projected monthly and annualized MRR savings by reducing churn among "
        "**Month-to-month** customers (the highest-churn contract segment)."
    )

    rev_df = query_df(
        "SELECT mrr_lost_to_churn, churned_customers FROM v_revenue_at_risk_by_contract WHERE Contract = 'Month-to-month'"
    ).iloc[0]
    mtm_mrr_lost = float(rev_df["mrr_lost_to_churn"])
    mtm_churned = int(rev_df["churned_customers"])

    reduction_pct = st.slider(
        "% Reduction in Month-to-Month Churn",
        min_value=0,
        max_value=100,
        value=20,
        step=5,
    )
    monthly_saved = mtm_mrr_lost * (reduction_pct / 100.0)
    annual_saved = monthly_saved * 12.0
    customers_retained = round(mtm_churned * (reduction_pct / 100.0))

    c1, c2, c3 = st.columns(3)
    c1.metric("Baseline MTM MRR Lost", f"${mtm_mrr_lost:,.2f}/mo")
    c2.metric("Projected Monthly Revenue Saved", f"${monthly_saved:,.2f}/mo")
    c3.metric("Projected Annualized Savings", f"${annual_saved:,.2f}/yr", f"~{customers_retained:,} customers retained")

    st.info(
        "Interpretation note: This is a single-segment linear sensitivity model based on historical "
        "monthly charges for churned month-to-month accounts, not a causal guarantee."
    )


def render_strategic_summary() -> None:
    st.header("Strategic Summary — Risk Factors Ranked by Revenue Exposure")
    strat_df = query_df("SELECT * FROM v_strategic_recommendations")

    chart = (
        alt.Chart(strat_df)
        .mark_bar()
        .encode(
            y=alt.Y("flag_name:N", sort="-x", title="Risk Flag"),
            x=alt.X("mrr_exposed:Q", title="Total MRR Exposed ($/month)"),
            color=alt.Color("priority:N", scale=alt.Scale(domain=["High", "Medium"], range=["#d9534f", "#f0ad4e"])),
            tooltip=[
                "flag_name",
                "priority",
                "customers_affected",
                "churned_affected",
                "flag_churn_rate_pct",
                "mrr_exposed",
                "churned_mrr_exposed",
            ],
        )
    )
    st.altair_chart(chart, width="stretch")

    st.dataframe(strat_df, width="stretch", hide_index=True)
    st.warning(
        "Overlapping segments must not be summed directly into guaranteed savings — a single customer "
        "can trigger multiple risk flags simultaneously."
    )


def render_action_plan() -> None:
    st.header("Prioritized 90-Day Retention Action Plan")
    strat_df = query_df("SELECT * FROM v_strategic_recommendations")

    st.markdown(
        "Phased rollout derived from `v_strategic_recommendations`, balancing **observed churn rate**, "
        "**actual churned MRR lost (`churned_mrr_exposed`)**, and implementation effort."
    )

    phases = [
        (
            "Days 1–30 · Quick Wins & High-Churned-MRR Leakage",
            ["flag_month_to_month", "flag_fiber_no_support", "flag_electronic_check"],
            "Target the largest active revenue leaks and highest-friction billing/onboarding segments.",
        ),
        (
            "Days 31–60 · Early-Lifecycle & High-Charge Retention",
            ["flag_new_customer", "flag_high_charge_low_tenure"],
            "Deploy automated 30/60/90-day onboarding check-ins and proactive value reviews for >$70/mo cohorts.",
        ),
        (
            "Days 61–90 · Add-On Adoption & Portfolio Hardening",
            ["flag_no_online_security", "flag_no_tech_support"],
            "Bundle free trial add-ons (Online Security & Tech Support) for broadband customers lacking protection.",
        ),
    ]

    for title, flags, summary in phases:
        with st.expander(title, expanded=True):
            st.write(summary)
            subset = strat_df[strat_df["flag_name"].isin(flags)][
                [
                    "flag_name",
                    "priority",
                    "customers_affected",
                    "flag_churn_rate_pct",
                    "mrr_exposed",
                    "churned_mrr_exposed",
                    "recommended_action",
                ]
            ]
            st.dataframe(subset, width="stretch", hide_index=True)


PAGES = {
    "1. Executive Summary": render_executive_summary,
    "2. Segment Deep-Dive": render_segment_deep_dive,
    "3. At-Risk Customers & Playbook": render_at_risk_customers,
    "4. Revenue Impact Simulator": render_revenue_simulator,
    "5. Strategic Summary": render_strategic_summary,
    "6. Prioritized 90-Day Plan": render_action_plan,
}


def main() -> None:
    st.sidebar.title("Churn Analytics")
    st.sidebar.caption("Local SQLite + Prescriptive Playbook")
    selection = st.sidebar.radio("Navigate", list(PAGES.keys()))
    PAGES[selection]()


if __name__ == "__main__":
    main()
