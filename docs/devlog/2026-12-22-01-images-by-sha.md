# 2026-12-22 · 01. Phase 7 T8: images by SHA in GitHub Container Registry

**Goal:** every commit on `main` publishes its backend and frontend images, tagged with the SHA, and `GET /api/health` reports the SHA the running image was built from (ADR 0026). First task of slice C.

## What happened

- The agent presented checkpoint B from CI's run on `main` after #66: every job green, the production stack up behind Caddy, `make edge-check STACK=prod` passing. The author approved it and asked for T8.
- The agent proposed pushing from the `stack` job instead of a separate job that rebuilds after every job passes, so the published image is the one the production stack ran in CI. The job now runs on every commit to `main`, docs-only ones included, since the deploy needs images for every SHA.
- The backend image takes `IMAGE_SHA` as a build argument and refuses to build without one. `ApiSettings.image_sha` reads it, and `create_app` takes it as a required keyword.
- With `STACK=prod`, one-off runs no longer pass `--build`. This closes the open point from T7: the image `make push` publishes is the one `up` built.
- The audit found the SHA layers placed before the virtualenv in the Dockerfile, so every commit would have pushed the whole venv again. They moved to the end.
- Docker Desktop was not running when `make check` started; the agent started it, and the frontend format check, which had failed on one test file, was fixed and rerun.

## Decisions

- Images are published once the `stack` job passes; the green gate is the deploy (T11), which waits for the whole run. Dated note in ADR 0026.
- The local stack's image says `local`, not the commit's SHA, since it is built from a working copy that may hold uncommitted changes.

## Verification

- `make check` exit 0: 1162 backend tests at 100% coverage, 283 frontend tests, `openapi-check`, `compose-check`.
- `make up STACK=prod`: `/api/health` reports the HEAD SHA; `make edge-check STACK=prod` passes; `make migrate STACK=prod` leaves the image id unchanged. `make up`: `local`.
- `docker build backend` without the argument fails, naming it.
- Sabotage, each restored: another SHA in the route turned `test_health_names_the_image_it_runs_in` red; no `min_length` turned `test_an_api_without_its_image_sha_is_refused` red.
- The push to GHCR runs only on `main`: verified after the merge, not in the PR.

## Next

- After the merge: the author sets both packages public, then T9, the deploy script and its rollback.
