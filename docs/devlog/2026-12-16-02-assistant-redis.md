# 2026-12-16 · 02. Phase 7 checkpoint A and T5: the assistant's own Redis

**Goal:** review checkpoint A and close #57, then move the assistant's budget, pause flag and places to a Redis that writes to disk, so a restart or a deploy cannot set the month's spend back to zero (ADR 0029). First task of slice B.

## What happened

- The author merged #63. The agent put the checkpoint A evidence against #57's "done when" in a table, and the author approved closing it. The table is in the closing comment of #57.
- The agent first read where the budget's Redis was wired: compose, settings, `services.py`, readiness and the tests. Then it chose how to make the test prove the stack's own setting. Writing the flags in compose and again in the test would let them drift. So the flags live in one file, `infra/assistant-redis.conf`. Compose mounts it, and the restart test starts its Redis container with the same file.
- The plan asked for `ASSISTANT_REDIS_URI` in `.env.example`. The agent left it out, because compose already sets the replays' `REDIS_URI` from the service name, and the new address follows that convention. The plan records the change.
- The first sabotage (`appendonly no`) failed the test with a `TypeError`, which does not say what went wrong. The test now reads `None` for a missing key, so the same sabotage fails with `[None, None] == [250000, 250000]`.
- During its own review the agent found that the new test file copied the budget tests' constants. It moved the test into `tests/test_budget_store.py`.

## Decisions

- Recorded in a dated note in ADR 0029:
  - the configuration file;
  - readiness probes the new Redis as `assistant_redis` whether or not the assistant is enabled, since the stack always runs it;
  - both clients share `REDIS_MAX_CONNECTIONS` and `REDIS_TIMEOUT_S`.
- The HTTP tests keep the assistant's keys in database 1 of the test server, apart from the replays' as in the stack, and empty both between tests.

## Verification

- `make check` exit 0: 1162 backend tests, 100 % coverage; 283 frontend tests.
- Sabotage: `appendonly no` in the config. `test_the_spend_survives_a_restart_of_the_assistant_redis` went red, and the file was restored from a backup.
- On the local stack (`make up`):
  - readiness answered `assistant_redis: ok`;
  - `CONFIG GET` answered `appendonly yes` and `appendfsync everysec`;
  - a key written before `up -d --force-recreate assistant-redis` was read back after it, so the named volume keeps the data;
  - `make edge-check` exit 0.
- With the new Redis on a closed port, readiness answers 503 naming `assistant_redis` (test).

## Next

- T6: Caddy in front and `real_ip` in nginx.
