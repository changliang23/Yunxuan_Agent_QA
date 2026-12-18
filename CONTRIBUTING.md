# Contributing to Agent QA Gate

Thanks for considering a contribution. This project is small on purpose — we'd rather ship a tight loop than a broad platform.

## What we accept

- **Bug fixes** in the eval engine, gate logic, or SDKs
- **New trajectory detectors** in `app/services/trajectory.py` (we already have 7: low tool success, redundant calls, loops, too many steps, slow step, high error, long duration)
- **Industry golden templates** in `data/templates/` (English-first — we'd love a 50-case customer-service pack, a legal-review pack, or a medical-triage pack)
- **Webhook adapters** — Discord, Teams, Opsgenie, PagerDuty all fit the same shape as `slack_notify.py`
- **Documentation improvements** — especially if you got confused following the quickstart

## What we politely decline

- Enterprise features (SSO, RBAC, audit logs, SOC2 tooling) — those are on the paid cloud roadmap, not the open core
- Heavy framework rewrites (React frontend, ORM swaps) — the single-page HTML UI is a feature, not a bug
- LLM vendor lock-in — we already abstract the judge behind `settings.effective_judge_*`

## Development setup

```bash
git clone git@github.com:yunxuan/agent-qa.git
cd agent-qa

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
uvicorn app.main:app --reload --port 8765
```

## Running tests

```bash
pytest -q
# Should print 118+ passed. Tests use data/test_qa.db via conftest.py.
```

**Before opening a PR**, make sure:
- `pytest -q` passes
- You added a test for whatever you changed
- If you touched the gate / eval engine, run one golden case end-to-end with `python -m scripts.import_ai_engineering_scenarios`

## Commit messages

Short, imperative, present tense:
- `fix: handle empty spans in trace ingestion`
- `feat: add Discord webhook adapter`
- `docs: clarify judge fallback behavior`

No need for Co-Authored-By trailers — we squash-merge.

## Code style

- Python: black-compatible, type-annotated on public functions
- Frontend: vanilla JS in `static/index.html`. No build step.
- No new dependencies unless they're tiny and pure-Python

## Getting help

Open an issue if:
- You found a bug with steps to reproduce
- You want to propose a feature — talk before writing code
- The quickstart took more than 10 minutes to get working

## License

By contributing, you agree that your contributions are licensed under the project's [MIT License](LICENSE).
