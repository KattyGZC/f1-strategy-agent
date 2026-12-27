# 2026-12-27 · 02. Phase 7 T14: the weekly timer and the refresh's alerts

**Goal:** schedule the weekly refresh on the server, keep it apart from a deploy, and mail its failures; the first full rebuild waits for the next PR.

## What happened

- The agent proposed splitting T14: the timer and the alert rules first, then the rebuild on the server once the timer was live, watched in Grafana. The author agreed.
- The plan said `provision.sh` and the deploy install the units, and `refresh.sh` and `deploy.sh` share a lock. Neither fits as written: the deploy logs in as `deploy`, which has no sudo, and `release.sh` removes old releases a refresh may be running from. The units became user units of `deploy`, installed by every deploy; `provision.sh` only turns on lingering. The lock moved to `release.sh` and a new `refresh-deployed.sh` ([ADR 0028](../adr/0028-a-systemd-timer-runs-the-weekly-refresh.md), note of 2026-12-27).
- `release-check` gained the lock, the units and the refresh, and now runs in a Debian container: Git Bash on Windows has no `flock`.
- Grafana stores LogQL it cannot parse, as it did with PromQL (#84), so `grafana-check` now asks a local Loki to run each rule's query.
- The tech audit found two things, fixed before the commit: the lock tests waited on `sleep 1` instead of a signal that the lock was held, and `refresh-deployed.sh` took `compose-command.sh` from the release that started it instead of the deployed one.

## Decisions

- A deploy waits for a refresh for up to 40 minutes, then fails naming it; the job's timeout is 50 minutes. A merge during a multi-hour rebuild fails and is re-run.
- The rebuild runs as a transient unit, `f1-rebuild`, so it outlives SSH and its lines reach Grafana like the weekly run's.
- The failed and waiting rules clear an hour after their line; the 8-day rule watches until a run succeeds, and fires until the first rebuild finishes.

## Verification

- `make check`: exit 0 (backend 1163 tests, 100% coverage; frontend 283). `make release-check`, `make grafana-check`, `make alloy-check` and shellcheck: exit 0.
- Sabotage: no `flock` in `refresh-deployed.sh`, no unit install in `release.sh`, a LogQL missing a parenthesis: each failed its check; restored.
- `systemd-analyze verify` on Ubuntu 24.04 passes both units; next run Mon 2026-12-28 12:00 UTC.
- On the server: `provision.sh` run again as `ops`, exit 0, lingering on for `deploy`; `systemctl --user -M deploy@ list-timers` from `ops` works.
- Skipped until merge: the timer listed on the server, the journal labels of a user unit in Grafana, the Loki uid `grafanacloud-logs` (rule health).

## Next

- Merge, check the three items above, then the first `make rebuild` on the server (ask first).
