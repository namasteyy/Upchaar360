# Contributing to Upchaar360

Thanks for helping improve Upchaar360.

## Development setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/db_init.py
python app.py
```

## Workflow

1. Create a branch from `master`, e.g. `feature/lab-barcodes` or `fix/booking-timezone`.
2. Keep changes focused. New features go in a blueprint under `modules/`, with shared logic in `services/`.
3. Add or update tests in `tests/` and run `python -m pytest` before opening a pull request.
4. Use clear commit messages in the imperative mood: `feat: add lab barcode printing`, `fix: ...`, `docs: ...`.
5. Open a pull request and fill in the template.

## Guidelines

- **Patient data is sensitive.** Use real-looking but fake data in tests and screenshots. Never commit real patient information, `.env` files or database dumps.
- Every view that reads patient data must check access (`auth_utils.can_access_patient`) and write an audit entry (`auth_utils.audit`).
- Every POST form must include a CSRF token (`{{ csrf() }}` from `_macros.html`).
- Schema changes must be additive (new tables or nullable columns), so the automatic upgrade in `bootstrap.py` can apply them.
