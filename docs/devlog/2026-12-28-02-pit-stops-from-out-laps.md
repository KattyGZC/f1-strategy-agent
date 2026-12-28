# 2026-12-28 · 02. Pit stops from the out-laps (#89)

**Goal:** find why 7 of the 91 races had no pit loss, and fix it through its owner.

## What happened

- The agent queried OpenF1: the first six races of 2023 have no `pit` rows at all, while their laps flag every out-lap. In Spain 2023 the pit rows, the stint changes and the out-laps name the same 43 stops.
- Las Vegas 2026 has 23 pit rows. Run through `measure_pit_loss`, all 23 are excluded (20 neutralised by the lap 19 to 25 safety car): the rule is right, the race keeps no pit loss.
- A scratch script calibrated all 93 local races before and after the change. 84 are identical. The six 2023 races get a pit loss. Australia 2026 goes from 1.078 s to 25.355 s: its pit rows put 7 stops on lap 46, where the laps run at race pace. Mexico City 2026 and Miami 2025 had pit rows with no out-lap.
- `GET /api/races` now says whether each race's pit loss was measured, and the Simulator opens on the latest race whose pit loss was.

## Decisions

- Stops come from the out-laps only, for the pit loss and for the model's pit-in lap: one source. Notes in [ADR 0015](../adr/0015-pit-loss-from-neighbouring-laps.md), [0014](../adr/0014-per-race-linear-lap-time-model.md) and [0017](../adr/0017-strategy-simulation-in-the-race-it-was-calibrated-on.md). `CALIBRATION_VERSION` 5.
- The Simulator opens on the latest race with a pit loss, not on a fixed id.

## Corrections and redirections

- The agent offered three options for the stops (out-laps always, out-laps as a fallback, leave the six races without one) and two for the opening race. The author chose out-laps always and the latest race with a pit loss, both recommended.
- The agent first wrote in ADR 0015 that the weekly refresh recalibrates every race. Reading `infra/refresh.sh` showed it covers only the season in progress: the note now says the server runs `calibrate` once for the earlier seasons.

## Verification

- `make check`: exit 0 (backend 1164 passed, 100% coverage; frontend 285 passed; build; OpenAPI; compose, release, Grafana checks).
- Local stack recalibrated for 2023 to 2026: `/api/races` lists 91 races, only Las Vegas 2026 without a pit loss; Bahrain 2023 measures 24.735 s on 43 stops.
- Sabotage: `pit_in_laps` without the `- 1` failed the pit loss tests and the golden hash; without the lap 1 guard only the golden hash failed, so `test_a_start_from_the_pit_lane_is_not_a_stop` was added and fails on it. `find` in place of `findLast` failed the Simulator's opening tests.

## Next

- After the deploy: `calibrate` on the server for 2023, 2024 and 2025, then check `/api/races` and close #89.
