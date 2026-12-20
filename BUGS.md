# Bug log

Newest first.

## 001 — Real OAuth credentials and passwords published in `.env.example`

**Cause:** `.env.example` was filled with the real values from `.env` instead of placeholders. It is committed (it has to be, as the template), so commit 74173fb (2025-05-16), which is on the public `origin/main`, and every later commit published: LinkedIn client ID, client secret and access token; Reddit client ID and secret; Twitch client ID and secret; the Postgres password; the n8n basic-auth password; and the LinkedIn person URN.

**Fix:** `.env.example` — all ten values blanked (`KEY=`); the real values stay only in the ignored `.env`. This does not remove them from git history or from GitHub: every one of these credentials must be rotated/revoked at LinkedIn, Reddit, Twitch, n8n and Postgres. Rewriting history (`git filter-repo`) + force-push is optional cleanup after rotation, never a substitute for it.

**Verified:** before — `gitleaks git --redact` on the full history: 10 findings (linkedin-client-id, twitch-api-token ×2, generic-api-key ×2, in 2 commits), and a value-by-value comparison showed 9 values identical to a real local `.env` and present on `origin/main`. After — the working-tree `.env.example` has all ten keys empty (checked line by line); `gitleaks git --pre-commit --staged --redact` on the fix commit: 0 findings. History still contains the old values (expected until rotation and optional rewrite).
