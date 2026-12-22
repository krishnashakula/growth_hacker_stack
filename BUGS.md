# Bug log

Newest first.

## 024 — Error reports included login tokens

**Cause:** the error middleware attached every request header to Sentry events, including `Authorization` and `Cookie`. The existing filter covered only one part of the event and matched capitalised names, while the framework sends lower-case ones.

**Fix:** `service/analytics_fetcher/analytics_fetcher/error_tracking.py` — `redact_headers`, used by the filter and by both places in `main.py`.

**Verified:** `test_error_reports_do_not_contain_credentials` failed before (the token was in the report), passes after.

## 023 — Sessions, API keys and profile changes were never saved

**Cause:** `DatabaseService` flushed without committing, and the login token did not carry the session, so logging out always failed and could not have ended access. Rows were also unusable after a commit, which made sign-up answer 500 although the user was created; the profile endpoint's return statement was unreachable.

**Fix:** `service/analytics_fetcher/analytics_fetcher/database.py` commits and keeps rows readable; `main.py` ties each token to its saved session, so logging out or disabling an account ends access at once; new passwords are hashed. Tokens issued before this change stop working: users log in again.

**Verified:** `tests/test_auth_api.py` against a real Postgres 15: 6 of 7 tests failed before, 7 pass after.

## 022 — Users could make themselves administrators

**Cause:** the sign-up and profile-update requests accepted `is_admin` (and `is_active`).

**Fix:** `service/analytics_fetcher/analytics_fetcher/models.py` — both fields removed from the public request models. Administrators are now created only in the database: `UPDATE users SET is_admin = true WHERE username = '...'`. Review existing ones with `SELECT username, created_at FROM users WHERE is_admin`.

**Verified:** `test_sign_up_cannot_grant_admin` and `test_profile_update_cannot_grant_admin` failed before, pass after.

## 021 — Two security tests failed on any date after 2024-01-01

**Cause:** `test_validate_api_key` and `test_validate_session` mocked a "valid" record with the hard-coded expiry `2024-01-01`, so the code correctly rejected it. The same suite also used a key that is not a Fernet key, compared a numeric log level with a string, read `DB_HOST` from the CI environment while testing defaults, and counted the built-in alerts as the test's own.

**Fix:** `service/analytics_fetcher/tests/` — expiries relative to now, a generated Fernet key, isolated environment, assertions on the alert under test. No assertion was removed.

**Verified:** before: 11 failed, 7 errors; after: `cd service/analytics_fetcher && pytest tests/ --cov=analytics_fetcher --cov-report=xml`: 48 passed.

## 020 — CI `safety check` never looked at the project's dependencies

**Cause:** it ran in a job that installs only bandit and safety, so it scanned safety's own environment (and failed on safety's `filelock<4` pin). The lint job likewise ran mypy without the project's packages.

**Fix:** `.github/workflows/ci-cd.yml:86-116` — safety reads both requirements files; the lint job installs the requirements and type stubs.

**Verified:** `safety check -r service/analytics_fetcher/requirements.txt -r service/trending_service/requirements.txt`: 0 reported (unpinned packages are skipped by safety's default).

## 019 — OpenTelemetry 1.21.0 pins had known vulnerabilities

**Cause:** the pins were held back by `opentelemetry-exporter-jaeger`, abandoned at 1.21.0. Two ReDoS advisories (CVE-2026-126360, CVE-2026-114603) cover opentelemetry-api up to 1.45.1.

**Fix:** `service/analytics_fetcher/requirements.txt:28-34` — 1.46.2 / 0.67b2 and no Jaeger exporter; `service/analytics_fetcher/analytics_fetcher/tracing.py:45` exports over OTLP, which Jaeger accepts. `TRACING_EXPORTER` and `JAEGER_AGENT_*` are no longer read.

**Verified:** `safety check -r ...` before: 2 reported; after: 0. `cd service/analytics_fetcher && pytest tests/ --cov=analytics_fetcher --cov-report=xml`: 48 passed.

## 018 — Trending service `/health` always answered 500

**Cause:** the timestamp was an un-awaited `asyncio.to_thread(...)` coroutine, which JSON cannot serialize; a `# type: ignore` hid it.

**Fix:** `service/trending_service/main.py:473` — plain `datetime.now(timezone.utc).isoformat()`.

**Verified:** TestClient `GET /health` before: 500; after: 200.

## 017 — Trending service never used its JSON log format

**Cause:** it imported `pythonjsonlogger.json`, which exists only from 3.1, while requirements pin `<3.0.0`; the ImportError fallback hid it.

**Fix:** `service/trending_service/main.py:84` — import `pythonjsonlogger.jsonlogger`.

**Verified:** formatter class before: `Formatter`; after: `JsonFormatter`.

## 016 — Trending service could parse untrusted feeds with the stdlib XML parser

**Cause:** a fallback to `xml.etree.ElementTree` ran when lxml was missing (bandit B314/B405), although lxml is a hard requirement.

**Fix:** `service/trending_service/main.py:256` — lxml only, with `resolve_entities=False`.

**Verified:** RSS, Atom and entity-bearing samples give the same titles as before; `bandit -c pyproject.toml -r service/`: 0 issues.

## 015 — Analytics API exited at startup

**Cause:** `DatabaseService.get_session` was defined twice, so the by-token lookup replaced the session factory; `execute("SELECT 1")` is not allowed in SQLAlchemy 2; and `postgresql://` means psycopg 3 from SQLAlchemy 2.1 while psycopg2 is installed.

**Fix:** `service/analytics_fetcher/analytics_fetcher/database.py:33,67,243` — `get_session_by_token`, `text(...)`, explicit `postgresql+psycopg2` URL (also escapes special characters in the password).

**Verified:** against a throwaway Postgres 17 and Redis 7: `initialize()` False before the driver fix, True after; `main` imports and `/health` answers 200.

## 014 — Sentry calls fail with current sentry-sdk

**Cause:** `push_scope` was removed in sentry-sdk 3 and requirements have no upper bound, so every 4xx/5xx response would raise. A second copy of the middleware also reported each 5xx twice.

**Fix:** `service/analytics_fetcher/analytics_fetcher/main.py:97`, `error_tracking.py:62` — `new_scope`; duplicate middleware removed; floor raised to 2.0.0.

**Verified:** `mypy service/`: no issues in 52 files; `new_scope` present in sentry-sdk 2.0.0 and 3.1.0.

## 013 — `MetricsCollector` and `PerformanceMonitor` could not be created

**Cause:** metrics were registered twice in one constructor (duplicated timeseries), again for every instance, and used without their `service` label.

**Fix:** `service/analytics_fetcher/analytics_fetcher/monitoring.py:56` — metrics are class attributes, registered once, always labelled.

**Verified:** `cd service/analytics_fetcher && pytest tests/ --cov=analytics_fetcher --cov-report=xml`: 48 passed.

## 012 — Tracing module could not be imported and spans never nested

**Cause:** wrong module name for the aiohttp instrumentation, which was not in requirements either; the context manager never made its span current.

**Fix:** `service/analytics_fetcher/analytics_fetcher/tracing.py:10,83`.

**Verified:** `test_nested_spans` and the rest: `cd service/analytics_fetcher && pytest tests/ --cov=analytics_fetcher --cov-report=xml`: 48 passed.

## 011 — `performance.py` was a syntax error

**Cause:** the file ended inside a `try` block, without its `except`.

**Fix:** `service/analytics_fetcher/analytics_fetcher/performance.py:308` — handler restored; unreadable metrics are now logged instead of silently skipped.

**Verified:** `black --check service/`: 52 files unchanged; timings recorded and read back on a real Redis.

## 010 — Callers used `CacheService` methods that did not exist

**Cause:** `auth/service.py` and `performance.py` call `setex`, `hget`, `hgetall`, `sadd`, `smembers`, `scan_iter` and `pipeline`.

**Fix:** `service/analytics_fetcher/analytics_fetcher/cache.py:201` — methods added.

**Verified:** exercised on a real Redis 7; `mypy service/`: no issues in 52 files.

## 009 — Sessions and API keys broke on a real Redis

**Cause:** session metadata was stored as a dict, which redis-py rejects, and `.decode()` was called on values that are already `str` (`decode_responses=True`).

**Fix:** `service/analytics_fetcher/analytics_fetcher/session.py:43`, `api_key.py` — JSON metadata, no `.decode()`.

**Verified:** three sessions created with a limit of two leave two; API key created and validated on a real Redis 7.

## 008 — `SecurityManager` failed when `logs/` was missing

**Cause:** the audit log handler opened `logs/audit.log` without creating the directory.

**Fix:** `service/analytics_fetcher/analytics_fetcher/security.py:64`.

**Verified:** `cd service/analytics_fetcher && pytest tests/ --cov=analytics_fetcher --cov-report=xml`: 48 passed.

## 007 — Invalid `LOG_LEVEL` and fetch interval were no longer reported clearly

**Cause:** the validators were lost when settings moved out of `fetch.py`.

**Fix:** `service/analytics_fetcher/analytics_fetcher/settings.py:162,170` — validators restored.

**Verified:** `cd service/analytics_fetcher && pytest tests/ --cov=analytics_fetcher --cov-report=xml`: 48 passed.

## 006 — Fetcher health server never started

**Cause:** `from health_server import HealthServer` hit the empty top-level `health_server.py`; the ImportError was logged as missing dependencies.

**Fix:** `service/analytics_fetcher/analytics_fetcher/fetch.py:403` — relative imports, `sys.path` change removed.

**Verified:** `mypy service/`: no issues in 52 files; not run against a live port.

## 005 — Auth middleware could not protect a route

**Cause:** `requires_permissions` was called on the class, and the dependency passed no credentials to `authenticate_request`; `uuid4` was never imported.

**Fix:** `service/analytics_fetcher/analytics_fetcher/auth/middleware.py:52`, `auth/service.py:6`.

**Verified:** `mypy service/`: no issues in 52 files. `auth/routes.py` still cannot be imported: nothing provides `AuthenticationService` to FastAPI.

## 004 — Backup module could not run

**Cause:** `aioboto3` and `aiofiles` were not in requirements, the `backup_*` settings did not exist, and the S3 client context manager was awaited.

**Fix:** `service/analytics_fetcher/analytics_fetcher/backup.py:34`, `settings.py:150`, requirements.

**Verified:** module imports, `mypy service/`: no issues in 52 files; no backup was run.

## 003 — `decorators.py`, `enterprise_config.py` and `ha_scalability.py` had import or call-time errors

**Cause:** undefined `P`/`Concatenate`, `BaseSettings` imported from pydantic v2, a call to a missing `_load_state`, and `raise None` for negative retries.

**Fix:** `service/analytics_fetcher/analytics_fetcher/decorators.py:10`, `enterprise_config.py:5`, `ha_scalability.py:23`.

**Verified:** all three import; `mypy service/`: no issues in 52 files.

## 002 — CI could not collect a single test

**Cause:** tests imported `fetch` and `..monitoring` from before the move into the inner package.

**Fix:** `service/analytics_fetcher/tests/__init__.py` and package-relative imports; `DatabaseManager` is async again, as its tests and callers expect.

**Verified:** before: 3 collection errors; after: `cd service/analytics_fetcher && pytest tests/ --cov=analytics_fetcher --cov-report=xml`: 48 passed.

## 001 — Real OAuth credentials and passwords published in `.env.example`

**Cause:** `.env.example` was filled with the real values from `.env` instead of placeholders. It is committed (it has to be, as the template), so commit 74173fb (2025-05-16), which is on the public `origin/main`, and every later commit published: LinkedIn client ID, client secret and access token; Reddit client ID and secret; Twitch client ID and secret; the Postgres password; the n8n basic-auth password; and the LinkedIn person URN.

**Fix:** `.env.example` — all ten values blanked (`KEY=`); the real values stay only in the ignored `.env`. This does not remove them from git history or from GitHub: every one of these credentials must be rotated/revoked at LinkedIn, Reddit, Twitch, n8n and Postgres. Rewriting history (`git filter-repo`) + force-push is optional cleanup after rotation, never a substitute for it.

**Verified:** before — `gitleaks git --redact` on the full history: 10 findings (linkedin-client-id, twitch-api-token ×2, generic-api-key ×2, in 2 commits), and a value-by-value comparison showed 9 values identical to a real local `.env` and present on `origin/main`. After — the working-tree `.env.example` has all ten keys empty (checked line by line); `gitleaks git --pre-commit --staged --redact` on the fix commit: 0 findings. History still contains the old values (expected until rotation and optional rewrite).
