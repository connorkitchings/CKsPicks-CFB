# 2026-12-20 V6 holdout inventory (Task 4)

- Branch `connor/v6-holdout-inventory`. Extended `scripts/research/export_2026_holdout.py` and `tests/test_export_2026_holdout.py`; added a results entry to `docs/plans/2026-11-12/05-holdout-replay-readiness.md`.
- Scope: inventory only. Pinned Preview-lake objects (hash-verified) and git history; finals by hash only; no provider, forecast, residual or ledger look.
- Result: inventory complete and reproducible (two identical runs); confirmation blocked for Weeks 0-7 and Week 14. See the results entry in the holdout contract and `~/cfb_ratings_lab_v6/output/holdout-2026/inventory.md`.
- Left for the owner: D7 (reduced population or evidence recovery).
