# 2026-12-23 · 03. Phase 7 T11: deploy on merge

**Goal:** every commit on `main` whose CI passes reaches the server, with no person in between.

## What happened

- The agent wrote `.github/workflows/deploy.yml` and `infra/server/release.sh` on top of T9's `deploy.sh` and T10's server.
- Self-grade showed `release.sh` had no test on a CI path; `make release-check` was added and sabotaged twice.
- The tech audit found two Medium issues, fixed before the PR. A re-run deleted the release the running stack mounts from. The ADR claimed the job stopped before touching the server, but the copy ran before the check.
- The author created the `production` environment, its six secrets and three variables.

## Decisions

- **A release directory per commit** ([ADR 0026](../adr/0026-one-vps-runs-the-compose-stack-deployed-by-sha.md), note of 2026-12-23). A file rewritten in place does not recreate its container, so a Caddyfile change would never reach Caddy. Measured, not assumed.
- **Only `infra/` on the server**, and `.env` rebuilt from the commit's `.env.example` on every deploy.
- **`provision.sh` stays out of the deploy**: it needs root, which the deploy user lacks.
- **Database passwords.** The agent proposed generating them straight into GitHub, unseen. The author asked whether not knowing them was wise. She now keeps them in her password manager, so she can reach the databases without going through the server.
- **Separate API keys for production**, so they can be revoked on their own and their spend seen on its own.
- `ASSISTANT_ENABLED=false` until T14 loads the data.

## Verification

- `make check` exit 0; `make release-check` exit 0, red under both sabotages; shellcheck and actionlint exit 0.
- The remote extraction, run on a scratch directory: a re-run keeps the inode, a truncated archive leaves no release.
- The pinned host key matches the fingerprint of the author's first login.
- Skipped until merge: the deploy itself.

## Next

- Merge #75, watch the first deploy, check HTTPS and the SHA on the live address, then checkpoint C.
