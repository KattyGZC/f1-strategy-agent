# Spec: Phase 7, production

- Status: approved by the author on 2026-12-14; closed on 2026-12-28, every success criterion checked on the live address (devlog 2026-12-28-01)
- Date: 2026-12-14
- Decisions it leads to are recorded as ADRs; this spec does not replace them. The tasks go in a phase 7 plan once the design is settled.

## Intent

Choices the author made on 2026-12-13, after the tradeoffs were explained, and on 2026-12-14 (session 1 of phase 7):

- **Outcome:** the app runs on a public address, every merge to `main` that passes CI reaches it without a person, and the author learns when it breaks before a visitor does.
- **User:** the same visitors as phase 6, plus the author as operator. She wants to learn how a server is run, so the host is a server she manages, not a platform that hides it.
- **Why now:** phases 0 to 6 built every part the product promises. ADR 0003 asks for continuous deployment, and ADRs 0006, 0007, 0008 and 0016 left a scheduled refresh, alerts, TLS and proxy handling to this phase.
- **Success:** a visitor opens the address, replays any race from 2023 on, runs a simulation and asks the assistant a question; a merge shows up there within minutes; a broken deploy undoes itself; an outage pages the author.
- **Constraint:** about 10 USD a month for hosting, on top of the 25 USD model budget of ADR 0022.
- **Out of scope:** see the last section but one.

## Objective

Deploy the same compose stack (ADR 0003) to one virtual server, behind TLS on a subdomain, and keep it fed and watched.

1. **Host.** One VPS of about 4 GB of memory and 10 USD a month runs the images CI built. The subdomain belongs to a domain Jael owns; he adds the DNS record and nothing else.
2. **Deploy on merge.** CI builds the backend and frontend images once, tags them with the commit SHA and pushes them to GitHub Container Registry. A deploy job connects over SSH, runs the migrations as a release step, starts the new images, and runs a smoke test. When the smoke test fails, the previous SHA is started again and the author is alerted. There is no staging.
3. **Data.** Every OpenF1 season from 2023 is loaded once. A weekly scheduled job runs the reconciling sweeps in order (ingest, ingest-telemetry, transform, calibrate, embed), so the season in progress stays current. A run that fails or leaves a session waiting raises an alert (ADR 0008).
4. **Observability.** An external uptime check, logs and metrics shipped to Grafana Cloud's free tier by an agent on the host, and alerts there. Traces (OpenTelemetry) are later.
5. **Hardening before it is public.** The fixes found on 2026-12-13: nginx reads the client address from the proxy in front of it (`real_ip`), so rate limits are per visitor and not shared by everyone; the assistant's budget ledger survives a restart and a deploy; the databases publish no port on the host.
6. **Recovery.** Every stored fact is derived from OpenF1 and the FIA, so recovery is a rebuild from those sources, not a backup. The rebuild is one command, run once for real on the server and timed.

The demo is public, with no login. The edge limits (ADR 0016) and the assistant's limits and budget (ADR 0022) protect it.

### User stories

- As a visitor, I open the address over HTTPS and every tab works, for any race from 2023 on.
- As the author, I merge a pull request and see its SHA live within 15 minutes, without touching the server.
- As the author, when a deploy breaks the smoke test, the previous version is back on its own and I get an alert naming the SHA.
- As the author, when the site is down or answers with errors, I get an alert within 5 minutes.
- As the author, I can find every log line of a request by its id in one place, and see request rate, error rate, latency and the assistant's spend over time.
- As the author, the season in progress refreshes every week, and a failed refresh tells me which step and which session.
- As the author, if the server is lost I can build a new one from the repository and one command.

## Tech stack

Additions to what phases 0 to 6 use:

- **Host:** one VPS, Hetzner-class, about 4 GB of memory, a Linux distribution whose kernel mongod 8 accepts (CI pins `ubuntu-22.04` because mongod 8 refuses kernels 6.19 to 7.0.13, SERVER-121912). Docker Engine with the compose plugin.
- **Images:** GitHub Container Registry, tagged by commit SHA, never `latest`.
- **Secrets:** GitHub Secrets, written to the host's `.env` by the deploy job. A deviation from ADR 0003's "host's secret store", recorded in the hosting ADR.
- **Observability:** Grafana Cloud free tier (logs, metrics, alerts) through Grafana Alloy on the host; an external uptime check.
- **TLS:** a certificate from Let's Encrypt, renewed without a person. Which process terminates TLS is decided in the design.

## Commands

Existing, unchanged: everything in `AGENTS.md`'s Makefile row. `make up` stays the local stack.

New (names proposed, fixed in the plan):

```
make rebuild    # loads every season from 2023 and runs every sweep, in order; on a fresh server, the recovery
make refresh    # the weekly sweeps for the season in progress; what the scheduled job runs
```

Deploy has no make target: it runs from GitHub Actions only, so no deploy depends on a laptop.

## Project structure

File names are proposals:

```
infra/compose.yaml             → the local stack, unchanged in purpose
infra/compose.prod.yaml        → production overrides: images by SHA, no published database ports, persistence, the TLS edge, Alloy
infra/alloy/                   → the agent's config: which logs and metrics go to Grafana Cloud
infra/deploy.sh                → the release step run over SSH: pull, migrate, start, smoke test, roll back
.github/workflows/deploy.yml   → build, push and deploy on a green main
docs/specs/phase-7-production.md, docs/adr/  → this spec and the phase's decisions
```

## Testing strategy

- **Compose:** CI's `stack` job also starts the production compose file with local images and runs `make edge-check` against it, so the production overrides are tested on every pull request that touches them.
- **Edge:** `make edge-check` gains the `real_ip` case: two clients behind the same proxy are limited separately, and a forged `X-Forwarded-For` from outside the trusted proxy is ignored.
- **Budget ledger:** a test restarts Redis and reads the day's and the month's spend back.
- **Deploy script:** the rollback path runs in CI against a smoke test that fails on purpose.
- **Production:** the smoke test after each deploy, the uptime check, and one recorded rebuild of the server.
- `make check` stays offline and free: no deploy, no SSH, no Grafana call.

## Boundaries

- **Always:** images are tagged by SHA and the same image runs in CI and in production. Migrations stay one-way and expand before they contract, so the previous image still runs after a rollback. Every secret comes from GitHub Secrets. The server exposes SSH, HTTP and HTTPS only.
- **Ask first:** creating or paying for any account (VPS, Grafana Cloud, uptime service), asking Jael for the DNS record, any command run on the server by hand, the first full load.
- **Never:** a manual change on the server that the repository does not hold. A secret in an image, a log, the repository or a workflow file. A database port reachable from the internet. Root SSH with a password.

## Success criteria

1. A merge to `main` with green CI is serving at the public address within 15 minutes, and `GET /api/health` returns that commit's SHA.
2. A deploy whose smoke test fails is replaced by the previous SHA without a person, and an alert names both SHAs.
3. The address serves HTTPS with a certificate that renews on its own; HTTP redirects to HTTPS.
4. The replay, simulator and assistant tabs work for at least one race of each season from 2023 to the season in progress.
5. The weekly job runs the sweeps in order; a failed step or a session waiting longer than a limit raises an alert that names it.
6. The uptime check alerts within 5 minutes of the site going down or `/api/health/ready` failing.
7. Every log line reaches Grafana Cloud and can be found by request id; dashboards show request rate, error rate, latency p90 and the assistant's spend per day.
8. Two visitors behind the same proxy hit the rate limits separately (`make edge-check`).
9. The assistant's spend for the day and the month survives a restart of Redis and a deploy.
10. A port scan of the server finds 22, 80 and 443 only.
11. `make rebuild` on an empty server restores the data of every season; the run is timed once and recorded in the devlog.
12. Hosting costs at most 12 USD a month, model usage aside.

## Out of scope (deferred)

- **Login and per-user quotas:** the demo stays open; the edge and the budget protect it. Decided on 2026-12-14.
- **Staging:** the smoke test and the automatic rollback stand in for it.
- **Tracing (OpenTelemetry):** after the logs and metrics are in use.
- **Backups:** recovery is the rebuild from the sources. The assistant's spend for the day and the month is the only state a rebuild does not restore; losing it with the server is accepted. The answer log is log lines, kept in Grafana Cloud.
- **On-demand ingestion of a session through a queue:** its own feature, if ever.
- **More than one server, a CDN, Kubernetes:** one host serves a demo.
- **A Spanish interface:** issue #13.

## Open questions

Answered in the design session of 2026-12-14: ADRs 0026 to 0030 and the [plan](phase-7-plan.md). As they were asked, with the agent's proposal:

1. **The TLS edge.** Caddy in front of nginx (certificates handled for us, one more process) or certbot beside the existing nginx (one process, a renewal job to own). Proposed: Caddy, which also makes the `real_ip` fix concrete: nginx trusts the Caddy container only.
2. **Where the weekly job runs.** A systemd timer on the host running a one-shot compose service, or a scheduled GitHub Actions job over SSH. Proposed: the systemd timer, so the refresh does not depend on GitHub and its exit code and logs reach Alloy like any other.
3. **The budget ledger's persistence.** Redis with append-only persistence for the whole instance, or a second Redis for the ledger only, so replays stay throwaway. Proposed: decided against ADR 0022 in the design, with memory on a 4 GB host as the measure.
4. **Memory on 4 GB.** PostgreSQL, MongoDB, Redis, the backend, nginx, the TLS edge and Alloy on one host. Measured with every season loaded before the VPS size is final.
5. **Which uptime service.** Grafana Cloud's synthetic checks or an independent free service. Proposed: independent, so the check does not share a failure with the logs.
6. **Where alerts arrive.** Email, or a phone notification. The author chooses.
7. **The VPS provider and region.** Hetzner-class at about 10 USD, a region close to the visitors and with a kernel mongod 8 accepts.
