# 2026-12-29 · 02. Every loaded season calibrated by the refresh and the deploy (#93)

**Goal:** a new `CALIBRATION_VERSION` reaches every loaded season without a manual step.

## What happened

- The author asked which open issue was worth doing next. The agent recommended #93 before #59: #59 may raise `CALIBRATION_VERSION` again, and without #93 that would need the manual `calibrate` of #92 once more.
- `refresh.sh` calibrated only the seasons it swept, and the weekly timer sweeps the season in progress. A served calibration is not read by its version, so after a version change the simulator kept serving the old calibration of 2023 to 2025.
- `calibrate` without `--year` now sweeps every season that holds a loaded Grand Prix (`CalibrateLoadedSeasons`). `refresh.sh` runs it once, and `release.sh` runs it after a good deploy.
- The tech audit caught a regression in the agent's first `refresh.sh`: with `calibrate` after the regulations, a season the manifest does not list yet, which fails `ingest-rules` on purpose (ADR 0028), would have stayed uncalibrated. The calibration now runs between the data steps and the regulations.

## Decisions

- Both the refresh and the deploy calibrate, so a new version is served minutes after its merge. A calibration that fails after a good deploy fails the job and rolls nothing back, since the code is live; the next refresh tries again. Note in [ADR 0028](../adr/0028-a-systemd-timer-runs-the-weekly-refresh.md).
- The step runs in `release.sh`, not `deploy.sh`: `release-check` runs `release.sh` with stand-ins, so the failing calibration is tested too.

## Corrections and redirections

- The agent offered two options: the refresh alone (up to a week late), or the refresh and the deploy. The author chose the refresh and the deploy, the recommended one.

## Verification

- `make check`: exit 0 (backend 1174 passed, 100% coverage; frontend 285 passed; release-check with the new cases). After the last script changes, `make release-check` and shellcheck on the three scripts: exit 0.
- `refresh.sh` has no test of its own; a stub CLI showed the order `ingest 2026, transform 2026, calibrate, ingest-rules 2026, embed 2026, ingest-telemetry`, and the same per season from a first season.
- Sabotage: no calibration in `release.sh` failed the good, first and failed-calibration cases; a calibration failure that did not exit failed the last; an exit code of 0 without `--year` and a seasons query without the Grand Prix filter each failed their test.
- Local stack, 2023 to 2026: an unchanged version finds 93 races `unchanged` in 4 s; a version raised for the measure (reverted) calibrated all 93 in 15 s.

## Next

- After the deploy, read the job's log: one line per season, every race `unchanged`. That is the issue's measure on the server.
