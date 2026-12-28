# 2026-12-27 · 03. Phase 7 T14: the first full load on the server

**Goal:** load every season on the live server once, time it, and check a race of each season end to end on the public address.

## What happened

- After [#86](https://github.com/KattyGZC/f1-strategy-agent/pull/86) merged, the agent checked the timer (enabled, next run Mon 2026-12-28 12:00 UTC) and the seven alert rules (health ok; the 8-day rule firing by design).
- With the author's go, the agent ran the rebuild as the transient unit `f1-rebuild` from `ops`. The agent watched it in Grafana. The journal lines of a user unit reach Loki with their `unit` label.
- The rebuild loaded 2023 to 2026, 91 races, and finished with `refresh: done: seasons 2023 to 2026 in 7584 s`. Each season took 28 to 31 minutes, most of it ingestion at the OpenF1 rate limit, and telemetry about 6.
- The agent replayed and simulated one race of each season on the public address. Bahrain 2023 rejected a one-stop strategy with `no_pit_loss`. A check found 7 of the 91 races without a measured pit loss: the first six of 2023 and Las Vegas 2026. Spain 2023 replaced it for the check, and the gap is issue [#89](https://github.com/KattyGZC/f1-strategy-agent/issues/89).
- The assistant was still off in production (`ASSISTANT_ENABLED=false` since 2026-12-23, until this load). The first questions got 503 `assistant_disabled` and spent nothing. The author turned it on and re-ran the deploy, and the four questions were asked again.

## Decisions

- The rebuild ran once, from `ops`, through the same script the weekly timer runs (`refresh-deployed.sh` with a first season of 2023), so its lines and alerts are the weekly run's.
- Races without a pit loss are not fixed in this PR. They need their cause found first ([#89](https://github.com/KattyGZC/f1-strategy-agent/issues/89)).

## Verification

- Rebuild: exit 0 in 7584 s. Dropped rows only in sessions 9951 and 11400, the cases [ADR 0008](../adr/0008-deterministic-clean-model.md) already records.
- Peaks over the run, as a share of each container's memory cap: mongo 41%, alloy 34%, backend 19%, the rest under 13%. The host never had less than 28% of its memory or 81% of its disk free. The 2 GB host holds the load.
- Alerts: after `refresh: done`, the three refresh rules are Normal, and the 8-day rule resolved on its own.
- Replays at speed 60, read over SSE, then deleted (204): Bahrain 2023 (7953), Bahrain 2024 (9472), Australia 2025 (9693), Australia 2026 (11234).
- `POST /api/simulations` simulated Spain 2023 (9102), Bahrain 2024 (5580.502 s), Australia 2025 on intermediates (5369.157 s) and Australia 2026 (4938.459 s).
- `POST /api/answers` answered one question per season (Spain 2023, Bahrain 2024, Australia 2025, Australia 2026), each with citations to tool rows, in 10 to 34 s.

## Next

- Checkpoint D: every success criterion of the spec on the live address, reviewed with the author.
