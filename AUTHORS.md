# Authors & Collaboration

This repository is a joint collaboration between **Saptarshi Mandal** and **Surjyo Shekhar Chatterjee**, combining SQL-based prescriptive churn modeling with a reproducible Python/SQLite pipeline and live web deployment.

## Collaborators

| Name | Role | Primary Ownership | Links |
|---|---|---|---|
| **Saptarshi Mandal** | Co-Author · Analytics & BI Architecture | MySQL 8.0 schema & views (`sql/01`–`06`), 7-flag composite risk scoring model, retention recommendation playbook, 6-page Power BI workbook (`dashboard/churn.pbix`), and initial summary tooling | [GitHub](https://github.com/Saptarshi-Mandal-1234) · [LinkedIn](https://www.linkedin.com/in/saptarshi-mandal-cs) |
| **Surjyo Shekhar Chatterjee** | Co-Author · Data Engineering & Deployment | `churned_mrr_exposed` fix in `sql/06_strategic_recommendations.sql`, standalone SQLite pipeline (`scripts/run_pipeline.py`), 6-page interactive Streamlit web app (`app.py`), automated verification suite (`tests/test_pipeline.py`), security hardening, and Railway container deployment (`Dockerfile`) | [GitHub](https://github.com/surjyosc-afk) |

## Joint Milestones

1. **Analytics & Prescriptive Engine** — Modeled 7,043 Telco customer accounts across 7 risk flags and mapped each flag to actionable retention playbooks.
2. **Reproducible Local Pipeline & Testing** — Eliminated manual database import friction with `scripts/run_pipeline.py` and verified data/view invariants in `tests/test_pipeline.py`.
3. **Live Web Dashboard** — Shipped the 6-page Streamlit interface (`app.py`) with read-only SQLite querying, XSRF/CORS protections, and live hosting on Railway.
