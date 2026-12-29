# F1 Strategy Agent

[Español](README.es.md)

Replay a past Formula 1 race as if it were live, test pit strategies on a tyre model calibrated on that race, and ask an assistant questions it answers only with data it looked up, citing each fact.

**Live:** https://fanf1strategy.jakoda.app. Deployed by every merge to `main`. It holds every season from 2023, and a weekly job keeps the season in progress current.

## What it does

- **Replay.** Pick a Grand Prix, a session and a speed from 1x to 60x, and watch it unfold: the timing tower (position, gap, last lap, tyre and its age), the driver you follow with sectors and speed traps, the weather, and race control messages. Pause, change the speed, or jump to any lap.
- **Simulator.** Pick a race and a driver, build up to 4 strategies of stints (compound, laps, tyre age), and compare their total race time and a lap-by-lap chart. Each result says what the model leaves out and where it is extrapolating.
- **Assistant.** Ask about races, results, strategies, lap times, weather or the FIA Sporting Regulations. Claude answers through read-only tools over the same data and the simulator; every number cites the row, simulation or regulation article it came from, and opening a citation shows it.
- **Help.** Each screen has a short tour that opens on the first visit and can be taken again or skipped, the terms that need it (pit loss, tyre age, interval...) have a definition next to them, and the Help tab explains every screen, the terms and what the app does not do.

Data: every Race and Qualifying session from 2023 on, from [OpenF1](https://openf1.org), and the FIA Sporting Regulations of each season.

## How it works

```mermaid
flowchart LR
  OpenF1 -->|ingest| Mongo[(MongoDB<br/>raw responses)]
  FIA[FIA regulations] -->|ingest| Mongo
  Mongo -->|transform, embed| PG[(PostgreSQL + pgvector<br/>clean model)]
  PG -->|calibrate| PG
  PG --> API[FastAPI]
  API -->|events| Redis[(Redis<br/>replay streams)]
  Redis -->|SSE| Web[React app]
  API --> Web
  API <-->|tools| Claude
```

1. **Ingest** stores every OpenF1 response as received, within its free rate limit. A rerun fetches only what is missing.
2. **Transform** turns the raw documents into typed PostgreSQL tables (laps, stints, pits, intervals, positions, race control, weather, results). The same input always gives the same rows.
3. **Calibrate** fits a lap-time model per race on its clean laps, and measures the race's pit loss on its own stops.
4. **Serve**: the API replays a session through a Redis stream per replay, simulates strategies on a calibration, and runs the assistant. nginx serves the app and limits the API; in production Caddy sits in front of it with HTTPS.

`make refresh` runs the whole sweep for the season in progress, in order.

**Stack:** Python 3.12, FastAPI, psycopg and Alembic; React, Vite and TypeScript; PostgreSQL with pgvector, MongoDB, Redis; Claude for the assistant and Voyage AI for the embeddings; Docker Compose, nginx, Caddy; GitHub Actions and one DigitalOcean server.

## Engineering highlights

Each decision has its record in [docs/adr/](docs/adr/README.md).

- **Deterministic data pipeline.** The same raw data gives the same rows whatever the order, the number of workers or a crash halfway; each session loads in one transaction, and a session with bad data fails alone, naming the document and the row ([ADR 0008](docs/adr/0008-deterministic-clean-model.md)).
- **A model that states its error.** Predicting each driver's last stint from the rest of the race, the mean error is 0.46 s per lap in the median and 0.80 s at the 90th percentile, on dry tyres over the 2024 season. Every lap the fit leaves out has a named reason ([ADR 0014](docs/adr/0014-per-race-linear-lap-time-model.md)).
- **An assistant that cannot invent a number.** It answers in a bounded loop over read-only tools, and a citation must name something a tool returned in that answer ([ADR 0021](docs/adr/0021-the-assistant-is-a-bounded-tool-loop-behind-one-port.md)). A daily and monthly budget, kept in a persistent Redis, pauses it before the spend limit; 21 golden questions are graded against the real model ([ADR 0022](docs/adr/0022-the-assistants-threat-model-and-budget.md)).
- **Layers enforced by the build.** The domain is pure Python with no I/O; `import-linter` fails the build if an inner layer imports an outer one, and mutation testing checks the domain's tests.
- **Deploy by commit, with rollback.** CI builds images tagged with the commit SHA. A merge to `main` deploys them, runs a smoke test through the public address, and rolls back to the previous commit if it fails ([ADR 0026](docs/adr/0026-one-vps-runs-the-compose-stack-deployed-by-sha.md)).
- **Traceable requests.** Every response carries a request id that the logs and the error messages share, and errors have one shape with a code from a closed list ([ADR 0016](docs/adr/0016-request-tracing-and-edge-limits.md)).

## Run it locally

Requirements: Docker, [uv](https://docs.astral.sh/uv/), Node.js 22 and GNU Make.

```sh
cp .env.example .env
make up      # the whole stack, with the database migrated
```

Open http://localhost:8080. `make down` stops it. After pulling changes, compare your `.env` with `.env.example`: a new setting is added there first.

### Load data

```sh
make refresh # the season in progress: ingest, transform, calibrate, regulations, embeddings, latest telemetry
make rebuild # the same for every season from 2023; about 2 hours on an empty stack
```

Or one step at a time:

| Command | What it does |
|---|---|
| `make ingest YEAR=2024` | Raw OpenF1 data of a season's settled sessions; about 20 minutes per season |
| `make ingest-telemetry` | Car telemetry of the latest Grand Prix (`SESSION=<key>` for another); only one session is kept ([ADR 0007](docs/adr/0007-telemetry-of-the-latest-grand-prix.md)) |
| `make transform YEAR=2024` | The clean PostgreSQL model of what was ingested; about a minute per season |
| `make calibrate` | The lap-time model and pit loss of each race of every loaded season, or of `YEAR=2024` alone; a race that did not change is skipped |
| `make ingest-rules YEAR=2024` | The season's FIA Sporting Regulations, checked against the manifest's SHA-256 |
| `make embed YEAR=2024` | The regulations split by article and embedded with Voyage AI |

Every step can run again: it skips what is already done and continues where a failed run stopped. A failure exits with code 1 and one line naming what failed.

`make embed` needs a `VOYAGE_API_KEY`. Without a payment method on the Voyage account its rate limit is too low for a season, although the first 200M tokens are free.

### Turn the assistant on

Set `ASSISTANT_ENABLED=true` and an `ANTHROPIC_API_KEY` in `.env`, and run `make up` again. Set a spend limit on the Anthropic workspace too; the app keeps its own daily and monthly budget below it (`ASSISTANT_*` in `.env.example`). With the assistant off, the default, no key is needed and the other screens work the same.

## Production

One DigitalOcean server runs the same compose stack with a production override: images by SHA, memory caps, and Caddy as the only published service. Every commit on `main` whose CI passes is deployed by [`.github/workflows/deploy.yml`](.github/workflows/deploy.yml): it copies the commit's `infra/` to the server, writes the `.env` from GitHub Secrets, migrates, starts the stack, and runs the smoke test; a failure rolls back and fails the workflow. Then it applies the dashboards, the alerting and the uptime check, and installs the systemd timer that refreshes the season in progress every Monday at 12:00 UTC on the deployed commit ([ADR 0028](docs/adr/0028-a-systemd-timer-runs-the-weekly-refresh.md)). On the server, Alloy ships every container's logs, the journal, and the host's and containers' memory and CPU to Grafana Cloud, where a dashboard shows request rate, server errors, latency, the assistant's spend per day and memory per container, and finds every line of a request by its id. A synthetic check asks `/api/health/ready` every minute from two probes, and an email goes out when the site is down or not ready, the host runs low on memory or disk, or a container nears its memory cap, and when a weekly refresh fails, a session waits past its limit or no refresh succeeds for 8 days ([ADR 0030](docs/adr/0030-grafana-cloud-watches-the-host-and-mails-the-author.md)). How to build a new server and which secrets it needs: [docs/server.md](docs/server.md).

## Develop

```sh
make install # backend and frontend dependencies
make check   # lint, format, types, layer rules, tests with coverage, build, API contract, compose and release checks
```

| Command | What it does |
|---|---|
| `make fast-check` | The static half of `make check`, in about a minute |
| `make format` | Apply the formatters |
| `make openapi` | Regenerate the frontend's API client after changing an endpoint |
| `make mutation` | Mutation testing of the domain; fails if a mutant survives |
| `make assistant-eval` | The 21 golden questions against the real model, through a running stack; about 1 USD a run, `ONLY=<id>` for one |
| `make edge-check` | Request ids, errors, limits, headers and caching of a running stack's edge |
| `make compose-check` | The production compose file publishes only Caddy, and caps and restarts every service |
| `make deploy-check` | `infra/deploy.sh` against a local production stack: first deploy, deploy, rollback |
| `make release-check` | `infra/server/release.sh` keeps the right releases, installs the timer and waits for a refresh; `refresh-deployed.sh` runs the deployed commit |
| `make alloy-check` | The Alloy configuration parses and uses only arguments its components have |
| `make grafana-check` | Every alert rule resolves and its PromQL and LogQL parse; the dashboards and the alerting apply, and apply again, to a throwaway Grafana |
| `make grafana-apply` | The dashboards and the alerting to the stack at `GRAFANA_URL`; the deploy runs it |
| `make synthetic-apply` | The uptime check to Synthetic Monitoring at `GRAFANA_SM_URL`; the deploy runs it |
| `make push` | This commit's images to GitHub Container Registry; CI runs it on `main` |

Add `STACK=prod` to run a target against the production stack locally. The rules the code follows are in [AGENTS.md](AGENTS.md).

## How it is built

The project is being rebuilt in phases with an AI coding agent. [AGENTS.md](AGENTS.md) holds the standard the author and the agent follow and the status of each phase, [docs/adr/](docs/adr/README.md) the decisions, and [docs/devlog/](docs/devlog/README.md) one entry per working session: what was asked, what the agent proposed, where it was corrected, and how each result was verified.

## License

[MIT](LICENSE).
