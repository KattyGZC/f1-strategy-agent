# 2026-12-22 · 02. The image push to GHCR, one image at a time

**Goal:** the CI run on `main` after #67 publishes both images; it failed at `make push STACK=prod`.

## What happened

- The author reported the red run on `main` before it ended. Every step before the push passed, the SHA check and `make edge-check STACK=prod` included; GHCR answered `unknown blob` while both images uploaded.
- The agent first suspected the empty layer the backend's `RUN test` guard creates, and tested a guard inside `ENV` that adds no layer. A rerun of the failed job ruled the theory out: GHCR already held that layer and the push failed again. The `ENV` change was not kept.
- Reports from other projects match two images uploading to GHCR at once, which `docker compose push` does. `make push` now passes `--parallel 1`. No retry was added.
- The author asked whether rerunning the job would do. It would not: a rerun runs the merge commit's code, which still pushes in parallel.

## Verification

- `--dry-run` with `--parallel 1`: compose accepts the flag and pushes the backend, then the frontend.
- The fix itself is verified by the CI run on `main` after #68 merges, not in the PR.

## Next

- After the merge: check that run publishes both images, set both packages public, then T9.
