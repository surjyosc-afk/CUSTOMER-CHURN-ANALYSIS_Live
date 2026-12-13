# Contributing

Contributions to the Customer Churn Analytics & Prescriptive Recommendation Engine are welcome!

## Development Setup

1. Fork the repository on GitHub and clone your fork locally.
2. Create a feature branch:
   ```bash
   git checkout -b feat/your-change
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Build the local SQLite database and run all verification tests before making changes:
   ```bash
   python scripts/run_pipeline.py
   python -m unittest discover -s tests -v
   ```

## Guidelines

- **Keep SQL scripts aligned:** Any change to risk flags, cleaning rules, or views in `sql/` should stay mirrored in `scripts/run_pipeline.py` and verified in `tests/test_pipeline.py`.
- **Preserve attribution & license:** Do not alter `LICENSE` or remove existing author/contributor credits.
- **Avoid double-counting risk segments:** Risk flags overlap (one customer can match up to 7 flags). Never report summed flag `mrr_exposed` values as total deduplicated revenue savings.
- **Verify locally before committing:** Run `python scripts/summarize.py`, `python scripts/run_pipeline.py`, and `python -m unittest discover -s tests -v`.
