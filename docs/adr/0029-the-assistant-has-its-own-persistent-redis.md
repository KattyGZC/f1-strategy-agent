# 0029. The assistant's budget and places live in a Redis of their own, written to disk

- Status: Accepted
- Date: 2026-12-14

## Context

ADR 0022 keeps the assistant's budget in Redis: the day's and the month's spend in micro-dollars, the provider's pause flag, and the places among `ASSISTANT_MAX_CONCURRENT`, all touched by one Redis script so answers admitted at once never pass a limit together. The stack's only Redis runs with `--save ""` and `--appendonly no` because replays are throwaway and rebuilt from the clean model (ADR 0009). In production a restart or a deploy would set the spend back to zero and let the month's budget be spent twice (phase 7 spec, criterion 9). Measured on 2026-12-14: Redis peaks at 39 MB with ten replays, about 6 MB each.

## Options

1. **Append-only persistence for the one Redis.** One service, but every replay event is written to disk and replayed at start, for data that is meant to vanish.
2. **A second Redis for the assistant only.** About 10 MB more, and each store keeps the durability its data needs.

## Decision

Option 2.

- A service `assistant-redis` runs with `--appendonly yes --appendfsync everysec` and a named volume, and holds everything ADR 0022's script touches: the spend, the pause flag and the places. They stay in one instance because a Redis script cannot span two.
- The backend reads its address from a new setting, `ASSISTANT_REDIS_URI`; the replay Redis keeps `REDIS_URI` and stays throwaway.
- A place still expires on the Redis server's clock (ADR 0022), so a place written to disk before a crash frees itself after the restart.

## Consequences

- Supersedes "kept in Redis" in ADR 0022 only where it says which Redis; its limits, script and pause are unchanged.
- At most one second of spend can be lost in a crash. Accepted: the provider's spend limit is the hard cap behind our budget.
- Losing the server loses the month's spend (spec, Backups); the assistant then starts the month from zero, under the provider's limit.
- A test restarts `assistant-redis` and reads the day's and the month's spend back.
- **The configuration file and readiness** (added 2026-12-16, phase 7 plan T5). The flags live in `infra/assistant-redis.conf`, which compose mounts and the restart test (`tests/test_budget_store.py`) starts its container with, so the test checks the stack's own setting. `GET /api/health/ready` probes this Redis as `assistant_redis` next to `postgres` and `redis`, whether or not the assistant is enabled, since the stack always runs it; it uses the replays' `REDIS_MAX_CONNECTIONS` and `REDIS_TIMEOUT_S`.
