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
