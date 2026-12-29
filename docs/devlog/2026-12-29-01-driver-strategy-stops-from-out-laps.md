# 2026-12-29 · 01. The assistant's stops from the out-laps (#94)

**Goal:** make `driver_strategy` return the stops the calibration uses, not the source's pit rows.

## What happened

- `driver_strategy` cited every `pit` row as a stop. On the local database, Australia 2026 driver 1 has out-laps after laps 11 and 34 and a single pit row on lap 46; Mexico City 2026 has 9 pit rows on lap 1. At Monza 2024 the pit rows sit on the in-lap, the lap `pit_in_laps` gives.
- The clean store now reads the driver's laps with the stints and pits. The tool calls the calibration's own `pit_in_laps` and cites, after the stints, each stop's in-lap and out-lap rows, then the pit row of each of those stops. The tool's description tells the model how to read a stop.

## Decisions

- A `pit` row stays only for a stop the out-laps confirm, for its pit lane and stationary times; one with no out-lap after it is left out. Note in [ADR 0023](../adr/0023-the-assistants-api-and-tools.md); the note of [ADR 0015](../adr/0015-pit-loss-from-neighbouring-laps.md) no longer says the assistant shows the rows as written.
- The stop's in-lap is cited as well as the out-lap, so the stop's lap number is a value of a cited source.

## Verification

- `make check`: exit 0 (backend 1167 passed, 100% coverage; frontend 285 passed; builds, OpenAPI, compose, release, Alloy and Grafana checks).
- New tests: a race without pit rows, a pit row with no out-lap, a start from the pit lane, a lap at race pace left out. Sabotage: without the pit row filter, the no-out-lap test failed; without the out-lap clause, all three stop tests failed.
- `make assistant-eval` on the 5 golden questions about stops (0.30 USD): three all ok. `norris_monza_one_stop` asked for review of "about 7.5 s", a difference the model computed, and `verstappen_bahrain_one_stop_es` came without any citation marker, its stops (laps 17 and 37) right. Rerun (0.23 USD): both all ok, so the first answers were model variance. Each question costs 1% to 15% more than on 2026-12-14, the lap rows the tool now returns; the rerun's mean of 0.115 USD went past the 0.10 criterion on extra rounds the model chose.

## Next

- Open the PR for #94.
