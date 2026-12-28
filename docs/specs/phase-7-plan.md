# Plan: Phase 7, production

- Status: draft, 2026-12-14
- Source: [the phase 7 spec](phase-7-production.md) and [ADR 0026](../adr/0026-one-vps-runs-the-compose-stack-deployed-by-sha.md) to [ADR 0030](../adr/0030-grafana-cloud-watches-the-host-and-mails-the-author.md), which bind where this plan differs.
- Each task is one pull request, planned again in the session that starts it (owner check, evidence). A box is ticked in the pull request that closes it.

## Overview

The first slice makes every season load, because the first full load of 2026-12-14 showed the pipeline only ever ran on 2024 ([#57](https://github.com/KattyGZC/f1-strategy-agent/issues/57)) and production's first load would fail the same way. The second hardens the stack while it is still local: the assistant's Redis, the TLS edge, the production compose file, each tested in CI. The third reaches the server and deploys on merge. The fourth feeds and watches it. The phase closes on the spec's criteria, checked on the live address.

## Dependency graph

```
T1 neutralisation messages ─┐
T2 transform on real rows ──┼── T4 rebuild and refresh ── checkpoint A
T3 2023 regulations ────────┘

T5 the assistant's Redis ─┐
T6 Caddy and real_ip ─────┼── T7 production compose in CI ── checkpoint B
                          │
T7 ── T8 images by SHA ── T9 deploy script and rollback
T7 ── T10 the server ──── T11 deploy on merge ── checkpoint C

T11 ── T12 Alloy, logs and dashboards ── T13 alerts and uptime
T4 + T11 ── T14 the weekly timer and the first full load ── checkpoint D

T1 to T14 ── T15 close the phase
```

Slices A and B are independent and can interleave. T10 needs the provider account (ask first) and can start once T7 fixes what the host runs.

## Tasks

### Slice A: every season loads ([#57](https://github.com/KattyGZC/f1-strategy-agent/issues/57))

#### T1. Every neutralisation message OpenF1 writes

- [x] Read every distinct safety car message in `race_control` for 2023 to 2026 and fix the closed set in `domain/clean_laps.py` (`VSC DEPLOYED` and any other wording); an unknown one still fails loud, naming it. Seven in the raw store; 2026 adds `VSC DEPLOYED` and `VSC ENDING`; `CALIBRATION_VERSION` 4.
- [x] Tests with the real messages as fixtures; ADR 0014 gets a dated note if the set changes what a clean lap is. The note records the new wording; what a clean lap is does not change.
- [x] Find why one 2025 race is `not_calibrated` and fix it here or in T2, whichever owns the cause. Spa 2025 (9939) is `not_identifiable`: every driver started on intermediates and stopped once between laps 12 and 14, so tyre age moves with the lap. Once 2026 calibrates, Zandvoort 2026 (11353) is `no_clean_laps`: 32 isolated rainy readings of 191, spread over the race, each open ADR 0014's 20-minute drying margin, and together they exclude 1050 slick laps although no driver fitted intermediates. Both follow ADR 0014 as written; whether a lone reading means a wet track is a model question, filed as [#59](https://github.com/KattyGZC/f1-strategy-agent/issues/59).

Verification: `make check`, `make mutation`; `make calibrate` for 2026 calibrates the 13 races it failed. Size S. Depends on nothing.

#### T2. The transform reads the rows 2023 to 2026 really hold

- [x] A decision per cause, recorded as dated notes in ADR 0008: a stint whose last lap is before its first (a driver out on lap 1, a later stint), a stint with no compound, a race control message on lap 0, a non-numeric position (`RT` and every other code the results hold), a child row for a driver not in the session. Every raw row of the 234 sessions was read against every schema check first: these five are all there are. One note in ADR 0008, `TRANSFORM_VERSION` 2, migration 0008.
- [x] Each case tested with its real row as the fixture; no row is dropped without the rule that drops it. The transform prints each dropped row's session, endpoint and driver.

Verification: `make check`, `make mutation`; `make transform` for 2023, 2025 and 2026 exits 0 with no failed session. Size M. Depends on nothing.

#### T3. The regulations of 2023

- [x] Add the 2023 Sporting Regulations to the manifest (ADR 0024), or record in ADR 0024 that 2023 is outside the assistant's rules and why. Added: the listing's 8 issues. Two prints of 2023 broke the reading ("issue N" in lowercase, article 40's heading without its parenthesis); both are read now, `CHUNKER_VERSION` 2, and 2024 Issues 1 to 3 read whole with them.

Verification: `make ingest-rules YEAR=2023` and `make embed YEAR=2023` exit 0, or the decision is recorded. Size S. Depends on nothing.

#### T4. `make rebuild` and `make refresh`

- [x] `infra/refresh.sh`: the sweeps in order for one season, stopping at the first failure and logging the step and the sessions (ADR 0028); `make refresh` runs it for the season in progress, `make rebuild` for every season from 2023 with `ingest-rules` and `embed`. Every step reads the season as of one instant (`--as-of`), since a transform in a later hour than its ingest did not find the season's index; the weekly refresh runs `ingest-rules` and `embed` too.
- [x] Which season the refresh sweeps across New Year, and the limit for a session left waiting, fixed here. The season of the latest settled Grand Prix; 192 hours (`TRANSFORM_WAITING_LIMIT_H`). Both in a dated note in ADR 0028.

Verification: on a clean local stack, `make rebuild` exits 0 and is timed; a second run fetches nothing new. Size S. Depends on T1 to T3.

**Checkpoint A.** Every season from 2023 loads, transforms and calibrates with no failure on a clean stack. Review with the author. Reviewed 2026-12-16: `make rebuild` exit 0 on a clean stack, 234 sessions and 0 failed, 91 races calibrated and 2 `not_calibrated` for a named reason (#59); #57 closed.

### Slice B: the stack ready to be public

#### T5. The assistant's own Redis

- [x] `assistant-redis` with append-only persistence and a volume; `ASSISTANT_REDIS_URI` in settings; the budget ledger, the pause flag and the places move to it (ADR 0029). The address is set in `infra/compose.yaml` like `REDIS_URI`, so `.env.example` does not carry it.
- [x] A test restarts it and reads the day's and the month's spend back.

Verification: `make check`. Size S. Depends on nothing.

#### T6. Caddy in front, `real_ip` in nginx

- [x] nginx trusts `X-Forwarded-For` from Caddy's fixed address only (ADR 0027); `make edge-check` gains the two `real_ip` cases. The fixed subnet lives in `infra/compose.yaml`, so both stacks share Caddy's address; the checks send from it, as Caddy would, and from any other address.
- [x] `infra/caddy/Caddyfile` for the production overrides; locally nginx stays the edge.

Verification: `make check`, `make edge-check` against the local stack, a sabotage per case (trusting the whole subnet, no `real_ip`), and `caddy validate` of the Caddyfile. Size S. Depends on nothing.

#### T7. The production compose file, tested in CI

- [x] `infra/compose.prod.yaml`: images by SHA, no published database or backend port, Caddy the only published service, a `mem_limit` per service (ADR 0026), `assistant-redis`, Caddy at the fixed address `infra/compose.yaml` reserves. Every service restarts unless stopped. `make compose-check` reads the file's configuration and names any service that breaks these rules; `make check` runs it.
- [x] CI's `stack` job also starts it with local images (`make up STACK=prod`) and runs `make edge-check STACK=prod`. There Caddy holds its address, so the trusted case goes through Caddy itself instead of standing in for it.

Verification: CI green; `make compose-check` (`docker compose ... config`) shows no port but Caddy's; a sabotage per check. Size M. Depends on T5, T6.

**Checkpoint B.** The production compose file runs in CI with Caddy, the persistent ledger and the `real_ip` checks. Review with the author. Reviewed 2026-12-22: CI on `main` after #66 green in every job; the `stack` job starts the production stack, Caddy answers on port 80 and `make edge-check STACK=prod` passes.

### Slice C: deploy on merge

#### T8. Images by SHA in GitHub Container Registry

- [x] CI builds the backend and frontend once per green commit on `main`, tags them with the SHA, pushes them as public packages. The `stack` job pushes the images it built and checked on every commit to `main`; the deploy, not the push, waits for the whole run (dated note in ADR 0026). The author makes each package public once, after its first push.
- [x] `GET /api/health` reports the image's SHA, from a build argument. A build without one fails; the local stack's image says `local`. With `STACK=prod`, one-off runs reuse the image `up` built, so the image CI pushes is the one it checked.

Verification: a merge publishes both images; `docker run` of the backend image answers its SHA. Size S. Depends on T7.

#### T9. The deploy script and its rollback

- [x] `infra/deploy.sh`: pull the SHA's images, migrate, start, smoke test (`/api/health` SHA and `/api/health/ready`), record the good SHA; on failure start the previous SHA, check it, exit non-zero naming both (ADR 0026). It takes the compose command, the SHA, the public address and the state file as arguments; a failed pull or migration stops before the running stack is touched.
- [x] CI runs the rollback path against a smoke test that fails on purpose. `make deploy-check STACK=prod` deploys this commit's images under another tag, which report this commit's SHA, so the smoke test fails without a hook in the script: a first deploy stops the stack, a good one is recorded, a failing one after it is rolled back.

Verification: CI shows the rollback restoring the previous SHA. Size M. Depends on T8.

#### T10. The server

- [x] **Ask first:** the author created the DigitalOcean account and the 2 GB Droplet in New York (ADR 0026, note of 2026-12-23). Jael adds the DNS record in T11, when there is something to serve.
- [x] `infra/server/provision.sh` (admin and deploy users, key-only SSH, no root login, Docker with compose, unattended upgrades that reboot, swap, `ufw`), safe to run again, and the Cloud Firewall (22, 80, 443). A script instead of cloud-init, so it runs again on a live host; the systemd units move to T14.
- [x] `infra/deploy.sh` keeps the images of the deployed commit and the one before it only; `make deploy-check` checks both.
- [x] A section in the README on creating the server from that script.

Verification: a server made from the script, which a second run leaves unchanged; a port scan finds 22, 80 and 443 only, on IPv4 and IPv6; mongod 8 starts on its kernel. Size M. Depends on T7.

#### T11. Deploy on merge

- [x] `.github/workflows/deploy.yml`: after CI on `main`, copy the commit's compose files and scripts over SSH with the pinned host key, write `.env` from GitHub Secrets, run `deploy.sh`. The whole `infra/` of the commit, into a release directory of its own (ADR 0026, note of 2026-12-23), through `infra/server/release.sh`.
- [x] The author adds the secrets in GitHub (application secrets, SSH key, host key).

Verification: a merge reaches the address within 15 minutes and `/api/health` answers its SHA; HTTPS with a valid certificate, HTTP redirected. Size M. Depends on T9, T10.

**Checkpoint C.** The app answers over HTTPS on the subdomain, deployed by a merge without a person; a broken deploy rolls itself back. Review with the author.

### Slice D: fed and watched

#### T12. Alloy, the logs and the dashboards

- [x] **Ask first:** the author creates the Grafana Cloud account (2026-12-16), and on 2026-12-24 Alloy's access policy and the dashboards' service account, whose tokens are in the `production` environment.
- [x] Alloy in `compose.prod.yaml` with `infra/alloy/`: container logs, the journal, host metrics filtered under the series limit (ADR 0030).
- [x] Dashboards as files in `infra/grafana/`, applied by a make target: request rate, error rate, latency p90, spend per day, memory per container.

Verification: a request id found in Grafana Cloud end to end; every panel shows data from the live host. Size M. Depends on T11.

#### T13. Alerts by email and the uptime check

- [x] The synthetic check of `/api/health/ready`, at the frequency the free quota allows within 5 minutes: every minute from Ohio and North Virginia, about 86k of the 100k executions a month.
- [x] Rules: site down or not ready, host memory or disk, a container past 90% of its memory cap (added 2026-12-25, which the risks table below asked for). The refresh's two rules (failed or missing for 8 days, a session waiting past the limit) move to T14, which creates the timer they watch and the lines they read (decided with the author on 2026-12-24).

Verification: stopping the backend on the server mails the author within 5 minutes; starting it again resolves the alert. Size S. Depends on T12.

#### T14. The weekly timer and the first full load

- [x] `f1-refresh.timer` and `.service` (ADR 0028) installed by `provision.sh` and by the deploy when they change; `refresh.sh` and `deploy.sh` share one lock (ADR 0028). User units of `deploy`, installed by every deploy; `provision.sh` enables lingering. The lock is taken by `release.sh` and `refresh-deployed.sh`, which cover the release step and the refresh on the server (ADR 0028, note of 2026-12-27).
- [x] The refresh's alert rules, moved from T13: refresh failed or missing for 8 days, a session waiting past the limit. `make grafana-check` parses their LogQL with a local Loki.
- [x] **Ask first:** the first `make rebuild` on the server, timed, recorded in the devlog. Run on 2026-12-27 as the transient unit `f1-rebuild` (`refresh-deployed.sh` from 2023): 7584 s, exit 0. The assistant was turned on in production after it. Seven races without a pit loss are issue [#89](https://github.com/KattyGZC/f1-strategy-agent/issues/89).

Verification: the timer is listed as active; the rebuild exits 0; a race of each season replays, simulates and is answered by the assistant on the live address. Size M. Depends on T4, T11.

**Checkpoint D.** Every success criterion of the spec checked on the live address. Review with the author. Approved on 2026-12-28; the evidence of each criterion is in devlog 2026-12-28-01.

#### T15. Close the phase

- [x] `README.md` and `README.es.md` give the public address and how the server is run; `AGENTS.md` moves phase 7 to Done and lists the new paths; the spec's status is closed.

Verification: `make check`. Size S. Depends on T1 to T14.

## Before the first deploy

- The author creates the DigitalOcean and Grafana Cloud accounts, asks Jael for the DNS record, and adds the secrets in GitHub. Each is asked for in its task.

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| The 2 GB host runs out of memory under a rebuild or real traffic | Medium: OOM kill, a restart | 2 GB of swap; the rebuild measured in T14; a resize to 4 GB |
| Real traffic or a refresh pushes a service past its cap | Medium: OOM kill, a restart | Memory alerts per container (T13); the 8 GB plan, measured first |
| More data shapes break the pipeline after 2026 | Medium: a refresh fails | The refresh stops loud at the step and session (T4, T13); fixes go through the same tests as T1 and T2 |
| The synthetic check's free quota does not allow a 5-minute alert | Low | Read when the account is made; the check runs less often or from one probe |
| GitHub Actions is down during a merge | Low: the deploy waits | Nothing to do on the server; the next green merge deploys |

## Open questions

- None from the design session; the spec's seven are answered in ADRs 0026 to 0030.
