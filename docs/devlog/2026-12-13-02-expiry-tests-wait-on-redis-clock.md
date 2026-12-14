# 2026-12-13 · 02. The expiry tests wait on the Redis clock

**Goal:** fix the flaky idle replay test (#41) so deploy on merge can trust CI.

## What happened

- The author asked for the next step. The last entry named #41 first, ahead of phase 7.
- The issue blamed a 0.2 s margin and suggested polling with a deadline. The agent read the store: Redis decides expiry on its own clock (the Docker VM's), and the test slept on the host's. A loaded VM lags the host, so a longer sleep or a poll would still measure the wrong clock.
- Two more tests had the same flaw: the replay lease and the budget place of an answer that never settled.
- `backend/tests/redis_clock.py` waits until the server's `TIME` is past the deadline, and fails loud if that clock stays 10 s behind. The three tests use it; no production code changed ([#54](https://github.com/KattyGZC/f1-strategy-agent/pull/54)).

## Decisions

- Wait on the clock that decides expiry instead of the deadline poll the issue proposed: the cause was which clock was measured, not how long the test waited.

## Corrections and redirections

- The agent proposed starting phase 7 in this session. The author kept it for a new session with its own entry, and closed this one at #41.

## Verification

- `make check`: exit 0, backend 1127 tests at 100% coverage, frontend 283. CI on #54: backend, contract, mutation and stack passed.
- Sabotage: the helper returning at once turned the three tests red; restored and checked with `cmp`.
- Not run: the three tests repeated under a CPU load. The command was denied because it ended processes by name.
- `self-grade`: every applicable row A. `tech-audit`: SHIP, after one rename that put the unit in a name.
- Left out: `test_a_read_keeps_a_watched_replay_alive` still sleeps on the host's clock. It fails only if the Redis clock runs ahead, the opposite case.

## Next

- Phase 7, production: its spec, the hosting ADR, deploy on merge, observability and a public demo.
