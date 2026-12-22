# 2026-12-22 · 04. Phase 7 T9: the deploy script and its rollback

**Goal:** `infra/deploy.sh` pulls a commit's images, migrates, starts them and smoke tests them; a failing smoke test brings the last good commit back. CI runs the rollback path (ADR 0026).

## What happened

- After #69 published both images, the agent checked them pulled anonymously: the backend image reports the merge's SHA. T8 done; the author asked for T9.
- The agent proposed one script for the server and CI, with no test hook: the failing commit in CI is this commit's images under another tag, so `/api/health` reports a SHA the deploy did not ask for, as an image pushed under the wrong name would.
- The first sabotage run printed nothing, which hid a bug in the check itself: compose lists the dependencies' images too, so the cleanup removed `redis:8` and the other base images. The check now touches only the commit's own images.
- A sabotage without the rollback was caught only by the printed message: the mislabelled images report the good SHA, so `/api/health` cannot tell them apart. The check now reads the tag each running container was started from.

## Decisions

- `pull --policy missing`, so the same script runs on the server and on CI's local images.
- A wrong SHA fails at once; only a stack that does not answer is retried, 20 times 3 seconds.
- The rollback runs the previous images with the new commit's compose files; a compose change the previous images cannot run with is deployed on its own first. Both in a dated note in ADR 0026.

## Verification

- `make deploy-check STACK=prod` locally: "deploy checks passed".
- Sabotage, each restored from a backup: no SHA check (7 failures), no rollback (the stack runs the mislabelled tag), no stop on a failed first deploy ("the stack still runs").
- shellcheck clean; `make fast-check`, `make compose-check` and `make edge-check STACK=prod` exit 0. CI: pending on the pull request.

## Next

- T10, the server: the author creates the Hetzner account and the CX23, Jael adds the DNS record.
