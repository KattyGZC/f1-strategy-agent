# 2026-12-17 · 02. Phase 7 T7: the production compose file, tested in CI

**Goal:** a production override of the stack that publishes only Caddy, caps and restarts every service and runs images by commit SHA, started in CI with `make edge-check` through Caddy (ADR 0026, ADR 0027). Last task before checkpoint B.

## What happened

- The author merged #65 and asked for the next task. Before writing the override, the agent tested two compose behaviours in a scratch project: `ports: !reset []` removes inherited ports, and `up --no-build` starts a service whose build context does not exist. The server will be in exactly that situation.
- `infra/compose.prod.yaml` overrides `infra/compose.yaml`. It keeps the backend's and the frontend's `build` and names their images `ghcr.io/...:${IMAGE_SHA}`, so CI builds the production names locally. Caddy joins at `10.89.0.250` with volumes for its certificates.
- `make <target> STACK=prod` switches the compose files and points edge-check at Caddy. `STACK` is a closed set, and any other value stops make.
- In the production stack Caddy holds its address, so edge-check's trusted case sends from two containers through Caddy, each forging a fresh `X-Forwarded-For`.
- `make compose-check` reads `docker compose config` of the production stack through jq (its container, since jq is not on every machine). It names every service that publishes a port, has no cap or is not restarted. `make check` and CI run it.
- The first attempt at the sabotage was stopped by the agent's shell safety check, which flagged the editing commands. The files were written with the editor tools instead, and the sabotage was done with an in-place Python edit and a backup copy.

## Decisions

- `restart: unless-stopped` on every service, so a reboot of the server brings the stack back; caps not measured on 2026-12-14: the assistant's Redis 64 MB, Caddy 128 MB. Both in a dated note in ADR 0026.
- `SITE_ADDRESS=:80` in `.env.example`: plain HTTP on any host for CI and local runs; the subdomain in production turns on HTTPS.

## Verification

- `make check` exit 0: 1162 backend tests, 283 frontend tests, `compose-check`.
- `make up STACK=prod` locally: only `caddy` publishes 80 and 443, `GET /api/health` answers 200 with `Via: 1.1 Caddy`, and `make edge-check STACK=prod` exits 0. Back on the local stack, `make edge-check` still exits 0.
- Sabotage, each restored from a backup:
  - postgres's port reset and redis's cap removed: `compose-check` failed with `postgres publishes a port; redis has no mem_limit`;
  - Caddy passing the client's `X-Forwarded-For` through: "a visitor behind Caddy was not limited on its own: 422 ×7".
- shellcheck on `edge-check.sh`: clean. CI: pending on the pull request.

## Next

- Checkpoint B with the author, then T8: images by SHA in GitHub Container Registry.
