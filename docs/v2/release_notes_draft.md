# v2.0.0 release notes (draft, not released)

V2 turns the asset-level monitor into a portfolio risk review.

## Added

Portfolio and policy files; aligned returns; portfolio risk and a stable score; limit checks and events; risk drivers and diversification; macro context and similar regimes; five stress scenarios; what-if allocations and a bounded search; a text-based Power BI project. Issues #16 to #39; details are in `CHANGELOG.md`.

## Upgrade from V1

1. Close Power BI and other programs using the database.
2. Run `python -m scripts.migrate_db`. It writes `financial_risk.pre-v2.db.bak` first.
3. Run `python -m scripts.run_portfolio_review --ingest` to reload prices on one adjustment basis and add DGS2.

## Known limitations

See the README and `docs/v2/validation.md`.

## Not included

Scheduling, notifications, Streamlit, broker connections and trading.

## Before tagging

- [ ] All V2 pull requests reviewed and merged in order
- [ ] Open rows in `docs/v2/validation.md` completed (GitHub checks)
- [x] Screenshots of the V2 pages and a worked example added
- [ ] Tests pass on the final `main` commit and in a clean checkout
- [ ] Annotated `v2.0.0` tag and GitHub release; `v1.0.0` unchanged
