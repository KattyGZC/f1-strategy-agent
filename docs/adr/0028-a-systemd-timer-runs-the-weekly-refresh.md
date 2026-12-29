# 0028. A systemd timer on the host runs the weekly refresh

- Status: Accepted
- Date: 2026-12-14

## Context

ADRs 0006, 0007 and 0008 leave the refresh of the season in progress to a scheduled job in phase 7: the reconciling sweeps in order (ingest, ingest-telemetry, transform, calibrate, embed), an alert on a failed step or a session left waiting (ADR 0008 writes the run table that alerts read). A full season ingest takes about 20 minutes at the OpenF1 free tier's rate (measured on 2026-12-14: 1215 s for 2023, 1310 s for 2025, 1247 s for 2026).

## Options

1. **A scheduled GitHub Actions job over SSH.** The schedule sits in the repository with the deploy, but the refresh depends on GitHub's scheduler (delayed or skipped under load, disabled after 60 days without commits on a public repository) and its logs live in GitHub, not with the application's.
2. **A systemd timer on the host.** The refresh depends only on the host; its exit code and output go to the journal, which Alloy ships with every other log (ADR 0030).

## Decision

Option 2.

- `f1-refresh.timer` fires every Monday at 12:00 UTC: a race in the Americas ends about 22:00 UTC on Sunday and settles 6 hours later (`SESSION_SETTLE_H`), and noon leaves room for a race delayed by a red flag. `Persistent=true` runs at boot a refresh missed while the host was down. The timer starts `f1-refresh.service`, a one-shot unit that runs `infra/refresh.sh`: each sweep in order as a one-off container of the deployed backend image, stopping at the first that fails and logging which step and which sessions.
- `make refresh` runs the same script against the local stack; `make rebuild` runs it for every season from 2023, with `ingest-rules` and `embed` for each.
- Both units live in `infra/server/` and are installed by `cloud-init.yaml` (ADR 0026), so the schedule is in the repository even though it runs on the host.
- A refresh uses the backend image that is running. `refresh.sh` and `deploy.sh` take the same lock file (`flock`), so a migration and a refresh never run at once; a deploy that finds a refresh running waits for it.

## Consequences

- The alert on a failed or missing refresh is a Grafana Cloud rule over the journal's lines (ADR 0030): a failed step, a session waiting longer than a limit, or no successful run in 8 days.
- The season the refresh sweeps across New Year, and the limit for a waiting session, are fixed in the plan's task.
- Changing the schedule is a pull request plus a deploy that reinstalls the units.
- **The season, the instant and the waiting limit** (added 2026-12-16, phase 7 plan T4, #57).
  - The season in progress is the season of the latest settled Grand Prix (`season-in-progress`, the `year` of its session row), the race `ingest-telemetry` picks. It turns over with the first race of a year, so January and February still refresh the season that ended, where late corrections land, and no calendar rule is kept.
  - `refresh.sh` takes one instant when it starts and passes it to every step that reads the season (`--as-of`). The index of a season in progress is cut at the hour (ADR 0006), so a transform that started in a later hour than its ingest looked for an index that was never stored and failed with `SeasonNotIngestedError`; a full ingest of 2026 takes about 20 minutes. An instant later than the clock is refused, since a session that has not settled would be read as if it had.
  - Each season's steps are ingest, transform, calibrate, `ingest-rules` and `embed`, then `ingest-telemetry` once. The weekly refresh runs `ingest-rules` too: a rerun stores and embeds nothing that has not changed, and a manifest change merged during the week reaches production without a manual step. A season the manifest does not list yet fails the refresh at `ingest-rules`, after its data is loaded, which is the signal to add its edition.
  - A session waiting for its raw data longer than `TRANSFORM_WAITING_LIMIT_H` (192 hours: one weekly refresh missed, plus a day) is named on stderr by the transform, with when it started waiting. The run still exits 0, since waiting is not a failure (ADR 0008); the alert reads the line.
- **User units, installed by the deploy; the lock on the server** (added 2026-12-27, phase 7 plan T14). `provision.sh` replaced `cloud-init.yaml` (ADR 0026, note of 2026-12-23), and the deploy logs in as `deploy`, which has no sudo, so the units are user units of `deploy`: `release.sh` installs `infra/server/systemd/` into its `~/.config/systemd/user` after every good deploy (`install-units.sh`), reloads the manager only when a file changed, and enables the timer; `provision.sh` enables lingering, so that manager runs the timer with nobody logged in. A schedule change reaches the host with the merge, and no step needs root. The service starts `infra/server/refresh-deployed.sh` of the deployed commit, which runs that release's `refresh.sh` with its images. The lock (`/srv/f1/deploy.lock`) is taken by `release.sh` and `refresh-deployed.sh`, not by `deploy.sh` and `refresh.sh`: `release.sh` also removes older releases, and a refresh runs from one, so the lock covers the whole release step; `make refresh` and `make deploy-check` on a laptop need none. A deploy waits for a refresh for up to 40 minutes (the weekly refresh takes about 25), then fails naming it; the deploy job's timeout is 50 minutes. A full rebuild takes hours, so a merge during one fails and is re-run after it. The rebuild runs as a transient unit, `f1-rebuild`, started with `systemd-run` (`docs/server.md`), so it outlives the SSH session and its lines reach Grafana Cloud like the weekly run's. Alloy labels a user unit's journal lines by the unit, not by `user@<uid>.service`.
- **Every loaded season is calibrated, by the refresh and by the deploy** (added 2026-12-29, issue #93). The refresh calibrated only the seasons it swept, and the timer sweeps the season in progress, so a new `CALIBRATION_VERSION` (version 5, #92) reached the earlier seasons only when someone ran `calibrate` on the server, and the simulator served their old calibration meanwhile: a served calibration is not read by version. `calibrate` without `--year` now sweeps every season that holds a loaded Grand Prix. `refresh.sh` runs it once, after the seasons' steps, in place of a `calibrate` per season. `release.sh` runs it too, under the lock, after a good deploy has installed the units and removed the old releases, so a new version is served minutes after its merge, not at the next Monday. A race whose fingerprint did not change is skipped, so an unchanged version recalibrates nothing. The code is live whatever the calibration finds: a failure rolls nothing back, fails the deploy job naming the step, and the next refresh tries again.
