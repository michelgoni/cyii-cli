# AGENTS.md

Read-only `cyii` CLI that archives Canal de Isabel II water consumption, meter readings and invoice PDFs. Product docs are in Spanish; code, comments and commits are in English.

## Commands

```bash
.venv/bin/python -m pytest -q                          # full suite; live tests excluded by pytest.ini
.venv/bin/python -m pytest tests/test_consumption.py -q # one file
.venv/bin/python -m pytest -q -m live                  # needs network and, sometimes, a portal session
bin/cyii --help                                        # run from checkout, no install
python3 scripts/smoke.py                               # offline smoke: states a real user can hit
```

Runtime is stdlib-only; `.venv` only needs `pytest`.

## Task workflow and status

[`PLAN.md`](PLAN.md) is the only source of truth for task order, current status and execution protocol. Read its "Estado de ejecución" section and `git log` before starting; this file deliberately keeps no status snapshot.

- One task per turn, triggered by the literal word `siguiente`.
- Each task ends in one Conventional Commit, after the test suite passes.
- Every task report ends with an explicit verdict: **finished** or **not finished**, and when not finished, exactly what is missing and whether it is blocked, deferred or simply pending. Never leave completion implicit.
- Never `git push`, create a remote, install globally, or touch other repos.

## Hard constraints

- Python 3.9+ and **zero runtime dependencies**. Stdlib only (`urllib`, `sqlite3`, `csv`, `html.parser`, `argparse`). Every module uses `from __future__ import annotations`; no `match`, no PEP 604 unions at runtime.
- Read-only against the portal: GET/POST for queries and downloads only.
- Never print or commit `session.json`, cookie values, contract numbers, addresses or personal data. Real captures go to gitignored `fixtures-local/`; only invented-data `fixtures/` is committed.
- Exit codes are part of the interface: `0` ok, `1` generic error, `2` bad usage, `3` expired session, `4` unexpected HTML/format, `5` blocked/rate-limited.
- On parse failure, exit 4 and name the missing selector; never return empty data as success.

## Portal quirks

- The server omits its TLS intermediate. `cyii/http.py` loads bundled `cyii/certs/sectigo_ov_r36.pem`; never disable certificate verification.
- Login is manual: reCAPTCHA Enterprise on a Liferay portlet. The CLI only consumes a cookie captured from Chrome via `pbpaste | bin/cyii auth set`. No automated login, headless browser or captcha service.
- Rate limit: max 1 request/second and 20/minute. On 403/429/reset, wait 30 s, retry once, then exit 5.
- Consumption CSV is in **liters with a dot decimal**, dates are `dd/mm/yyyy`, and `Frecuencia` is `DIARIA` or `HORARIA`. Convert to m3 only at the parse boundary; the schema stores m3.
- Hourly queries are capped at 30-day windows; retention is ~183 days. Invoice rows arrive in one HTML page, and PDF URLs must be extracted from the HTML, not constructed.
- Session file: `~/Library/Application Support/cyii/session.json` (mode 0600). Data: `~/cyii-data/` (`cyii.db`, `invoices/`).

## Testing

- Tests are offline by default (`addopts = -m "not live"`). Mark anything needing network or a real session `@pytest.mark.live`.
- Use synthetic fixtures in `fixtures/` and fake fetchers/transports; unit tests must not require a session.
- Before committing, run the full offline suite and check it passes.
