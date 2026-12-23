# F1 Strategy Agent

[Español](README.es.md)

A Formula 1 platform being rebuilt in phases: a pipeline that ingests historical OpenF1 sessions and replays them as if live, a strategy simulator with a predictive tyre and lap-time model, and an assistant that answers with facts it retrieved and cites them. The plan, the standard the code follows and the current phase are in [AGENTS.md](AGENTS.md).

## What exists today

Phase 0, the foundation:

- **Backend** (`backend/`): Python 3.12, FastAPI, `GET /api/health` names the commit its image was built from. Layered as domain, application and adapters; `import-linter` fails the build if an inner layer imports an outer one.
- **Frontend** (`frontend/`): React, Vite and TypeScript in strict mode. It shows the API status through a client generated from the backend's OpenAPI schema.
- **Infrastructure** (`infra/compose.yaml`): PostgreSQL with pgvector, MongoDB, Redis for the replays, a second Redis for the assistant's budget, the backend and the frontend.
- **CI** (`.github/workflows/ci.yml`): the same checks as `make check` on every pull request, a check that the generated client matches the API, mutation testing of the domain, and a smoke test of the full stack with the edge checks. `main` takes changes only through a pull request with these checks green; the owner can merge past a red one (ADR 0010).

Phase 1, ingestion:

- **Raw OpenF1 data in MongoDB**: every response of a season's Race and Qualifying sessions, one document per request, keyed by the endpoint and its parameters. A session is ingested once it ended at least `SESSION_SETTLE_H` hours ago (6 by default), so the season in progress works too: run it again after a race weekend and it adds only the new sessions. The client stays under OpenF1's free limit (3 requests per second, 30 per minute) and retries only errors that can succeed on retry.
- **Car telemetry** (`car_data`, `location`) of the latest settled Grand Prix, per driver in 30-minute windows. Only one session of telemetry is kept: when a new one is fully stored, the previous one is deleted, because each race weighs about 150 MB and the free MongoDB tier is 512 MB ([ADR 0007](docs/adr/0007-telemetry-of-the-latest-grand-prix.md)).

Phase 2, the clean model:

- **Typed tables in PostgreSQL** for every ingested session: meetings, sessions, drivers per session, laps, stints, pits, intervals, positions, race control, weather, results, qualifying phases, starting grid, overtakes and team radio. Times and gaps are exact numbers, a gap of "+1 LAP" is a lap count, closed sets are enums, and constraints reject what the 2024 season did not show ([ADR 0008](docs/adr/0008-deterministic-clean-model.md)).
- **A deterministic load**: the same raw data gives the same rows, whatever the order, the number of workers or a crash in the middle. Each session is replaced whole in one transaction, a rerun loads only what changed, and a session with bad data fails alone with the document and row that caused it.

Phase 3, the replay:

- **A replay API** over any session in the clean model: `POST /api/replays` starts one at 1x to 60x, `/pause`, `/resume` and `/speed` control it, `/seek` moves it to the earliest start of a lap ([ADR 0012](docs/adr/0012-seek-to-a-lap.md)), `DELETE /api/replays/{id}` stops it and frees its place ([ADR 0011](docs/adr/0011-a-viewer-stops-their-replay.md)), and `GET /api/replays/{id}/events` streams its laps, positions, intervals, pits, race control, weather, overtakes and team radio over Server-Sent Events, in the order and at the pace they happened. A viewer that reconnects resumes after its last event; after a seek the stream starts again with a reset, then what is still current at that lap (each driver's latest position, interval and lap, the latest weather, and every pit, race control message, overtake and team radio), so a late lap shows in under a second ([ADR 0013](docs/adr/0013-a-seek-sends-what-is-still-current.md)). The events go through a Redis stream per replay; the same session always gives the same stream ([ADR 0009](docs/adr/0009-replay-from-the-clean-model.md)).
- **The loaded sessions**: `GET /api/sessions` lists every session in the clean model with its meeting, the latest first, and `GET /api/sessions/{session_key}` adds its drivers with their team and colour, and its last lap number.
- **The replay screen** at http://localhost:8080: pick a Grand Prix, one of its sessions and a speed, and watch it as it happened: the leader's lap and the latest flag for the whole track, the timing tower (position, interval or gap to the leader, last lap, tyre and its age, last stop), the last lap of the driver you follow with its sectors and speed traps, the weather and race control. Pause, resume and change the speed while it plays, or type a lap and go to it: the screen rebuilds as it was at that lap's start and plays on; choosing another session stops the replay you leave. The strategy panel opens the Simulator tab with the replayed race chosen, when that race is calibrated, and the Assistant tab; the circuit map has its place on the screen but is not built yet. Every number on the screen came in an event: the screen keeps the latest value of each, and every race control message.

Phase 4, the predictive engine:

- **A lap-time model per race**, calibrated on its clean laps: for each compound a base lap time and a degradation per lap of tyre age, one slope per lap of race shared by the dry compounds (fuel burn and track evolution together, since there is no fuel data) and one for intermediates (the track dries while they run), and each driver's pace against the average car. A lap counts only when nothing else explains its time: lap 1, pit laps, safety car, virtual safety car and red flag periods and the lap after them, slick laps in the rain and the 20 minutes after it, and outliers are left out, each with its reason ([ADR 0014](docs/adr/0014-per-race-linear-lap-time-model.md)).
- **Predictions of a stint**: given a compound, the tyre's age, the first lap and the number of laps, the lap time of each lap, for a driver or the average car, flagged when the tyre is older or newer than any lap the race calibrated. Holding out each driver's last stint of at least 10 clean laps and predicting it from the rest of the race, the mean error per lap is 0.46 s in the median and 0.80 s at the 90th percentile on dry tyres over the 2024 season.
- Not calibrated yet, and said so: starting fuel, wind, driver aggressiveness, full wet tyres and Sprints. Track temperature is recorded per race, not fitted.

Phase 5, the simulator:

- **The pit loss of each race**, measured on its own stops: a stop costs its in-lap and out-lap over the driver's lap before and lap after, and the race's value is the median of its usable stops (19.2 s at Spa to 29.5 s in Singapore in 2024). Rain does not exclude a stop, since the laps around it run in the same rain; stops under a safety car, virtual safety car or red flag, next to another stop or right after lap 1 do, each with its reason. A race measured on fewer than 5 stops keeps its value, marked as not reliable: Interlagos in 2024, with 1 ([ADR 0015](docs/adr/0015-pit-loss-from-neighbouring-laps.md)).
- **Every request is traceable by one id**: each API response carries `X-Request-ID`, and the backend logs one JSON line per request (method, route template, status, error code, duration) and every other line under that id. Every error answers `{"detail", "code", "request_id"}`, with `code` from a closed list, and the screen shows the request id next to the error. An unexpected failure is logged once with its traceback and answers 500 without it. `GET /api/health/ready` checks PostgreSQL and both Redis instances and answers 503 naming the one that does not answer; the stack's healthcheck uses it. At the edge, nginx gives every request its own id (never the client's), answers a body over 8 KB with 413 `payload_too_large` and more than 30 requests per second from one address (bursts of 60) with 429 `rate_limited` in the same shape, and sets a content security policy and the other security headers on every response ([ADR 0016](docs/adr/0016-request-tracing-and-edge-limits.md)). It also tells the browser to check `index.html` on every load and to keep the hashed scripts and styles for a year, and answers 404 for one the build no longer has, so a new build reaches every browser on its next load ([ADR 0019](docs/adr/0019-the-edge-says-how-long-a-browser-keeps-each-file.md)). The fonts come from the build too, so no screen loads anything from another origin ([ADR 0020](docs/adr/0020-the-fonts-are-served-by-the-edge.md)).
- **Strategies simulated on a race's calibration**: several strategies of stints (compound, laps, tyre age at the start), for a driver or the average car. Each lap is the model's prediction, each stop adds the race's pit loss once, and each strategy gets its total race time and its gap to the fastest; one the race cannot run (laps that do not add up to the race, a compound it did not calibrate, a stop where there is no pit loss) is rejected with its reason and the stint. Each result names its caveats (a pit loss not reliable, a tyre age outside the calibrated ones, one dry compound only) and what the model leaves out: the standing start, starting fuel, wind, driver aggressiveness, track temperature, and rain on slick tyres in the 4 races of 2024 that had rain, now counted with each calibration ([ADR 0017](docs/adr/0017-strategy-simulation-in-the-race-it-was-calibrated-on.md)).
- **A simulator API**, after `make calibrate`: `GET /api/races` lists the calibrated races, the earliest first, and `GET /api/races/{session_key}` gives what one race's model carries, so a form can be built from it: its laps, the compounds a stint can run with their calibrated tyre ages and error, the drivers with a calibrated pace, the pit loss and whether it is reliable, the track temperature, the rain readings and what is not modelled. `POST /api/simulations` takes the race, an optional driver (none is the average car) and 1 to 4 strategies of 1 to 6 stints, and answers each strategy simulated or rejected, in order; nothing is stored. A race or driver without a calibration answers 404 `race_not_calibrated` or `driver_not_calibrated`, a body outside those bounds 422. At the edge, `/api/simulations` is also limited to 5 requests per second per address (bursts of 10).
Phase 6, the assistant:

- **The assistant's API** ([ADR 0023](docs/adr/0023-the-assistants-api-and-tools.md)): `GET /api/assistant` says whether the assistant is available, the longest question it takes and its four suggested questions, and `POST /api/answers` takes one question and streams the answer as Server-Sent Events of typed steps, text, citations of the rows a tool returned, a `discard` that withdraws the text of a turn that went on to call tools, a refusal with a suggestion, and a last `done` or `error` with its code and request id. With `ASSISTANT_ENABLED` true and an `ANTHROPIC_API_KEY`, the answer comes from Claude (`ASSISTANT_MODEL`) in a bounded loop over read-only tools: `find_races`, `race_results`, `driver_strategy`, `lap_times`, `race_control` and `weather` read the clean model, and `simulate_strategies` runs the simulator on a calibrated race. Before its first turn, the answer reads which seasons have races in the clean model and tells the model, so a question about another season is declined without reading data; each tool result reaches the model as labelled values with their units, never as column names. Every citation names a row or a simulation one of them returned ([ADR 0021](docs/adr/0021-the-assistant-is-a-bounded-tool-loop-behind-one-port.md)); the answer's rounds, time and output tokens per turn are bounded by `ASSISTANT_*` settings, and the backend refuses to start with a model timeout that is not below the answer's. A question longer than `ASSISTANT_QUESTION_MAX_CHARS` answers 422. While `ASSISTANT_ENABLED` is false, the default, no key is needed and every question answers 503 `assistant_disabled`. Each answer reserves `ASSISTANT_ANSWER_RESERVE_USD` against a budget of `ASSISTANT_DAILY_BUDGET_USD` per UTC day and `ASSISTANT_MONTHLY_BUDGET_USD` per UTC month, kept in a Redis of its own that writes to disk every second so a restart does not reset the spend ([ADR 0029](docs/adr/0029-the-assistant-has-its-own-persistent-redis.md)), and is charged its real cost at the `ASSISTANT_PRICE_*` prices when it ends ([ADR 0022](docs/adr/0022-the-assistants-threat-model-and-budget.md)). A reservation that would pass either pauses the assistant: `GET /api/assistant` answers `paused` with `resumes_at`, the next UTC midnight or the first day of the next month, and a question answers 503 `assistant_paused`; the provider's spend limit pauses it until the end of the month, with `resumes_at` null. More than `ASSISTANT_MAX_CONCURRENT` answers at once, across instances, answer 503 `assistant_busy`. Each answer writes one `answer` log line under its request id: its outcome or error code, the tools it called in order, its rounds, its input, cache write, cache read and output tokens, its cost in USD and its duration; of the question, only its length and the first 12 hex digits of its SHA-256. At the edge, `/api/answers` is limited to 6 questions per minute per address (bursts of 2), and its stream passes through unbuffered for up to 120 seconds.

- **The simulator screen**, the Simulator tab next to Replay: pick a calibrated race and a driver or the average car, and build up to 4 strategies of up to 6 stints from the compounds that race calibrated, each stint with its laps and the tyre's age at its start. The screen shows the race's model (laps, pit loss and whether it is reliable, track temperature, model error, the calibrated compounds and their tyre ages), then each strategy as the API answered it: its total, its gap to the fastest, its stops and caveats, or why it was rejected; a chart of every simulated strategy's lap times, dashed where the tyre is older or newer than any the race calibrated, with each stop marked; and what the simulation leaves out. The open tab lives in the URL (`#/replay`, `#/simulator`), so a reload or a link opens it again, and a replay keeps playing behind the simulator ([ADR 0018](docs/adr/0018-screens-state-and-charts-in-the-frontend.md)).

- **The assistant screen**, the Assistant tab (`#/assistant`): the suggested questions, which ask at a tap, and a question box that holds the API's length limit, with one line saying the question is sent to the model providers and stored nowhere. The answer shows the tools it ran as steps while they run, then streams its prose as paragraphs, bullet lines and bold, read by the frontend's own parser and never rendered as HTML, so a link or markup the model writes stays plain text ([ADR 0022](docs/adr/0022-the-assistants-threat-model-and-budget.md)). Each citation opens a panel with the row it names, under the clean model's column names, or with the simulation it names: the strategies asked for and the simulator's answer, as the Simulator tab shows it. Text the model writes before it calls a tool goes away when the tool starts, so only the answer stays. An answer that ends early shows its message and request id; a refused question shows why and offers a suggested question at a tap. While the assistant is disabled the tab says so; while it is paused it also replays a recorded answer at its real pace. The replay and simulator tabs work either way.

- **The FIA Sporting Regulations, kept per edition** ([ADR 0024](docs/adr/0024-regulations-by-edition-embedded-in-pgvector.md)): a committed manifest lists every edition of 2023 to 2026 (2026's Section B) with its issue, revision, issue date, URL on fia.com and SHA-256, and `make ingest-rules` stores each PDF in MongoDB as received. `make embed` splits each stored edition into its numbered rules and embeds them with Voyage AI's `voyage-4` into pgvector; a rerun embeds only the chunks that changed. The assistant's `search_rules` searches the edition in force on the day of the race asked about, and cites each article with an excerpt and a link to its page of the FIA's PDF; it needs a `VOYAGE_API_KEY` too, and `RULES_*` settings bound it.

## Run it locally

Requirements: Docker, [uv](https://docs.astral.sh/uv/), Node.js 22 and GNU Make.

```sh
cp .env.example .env
make up
```

Open http://localhost:8080; the replay screen lists the sessions loaded with `make transform` (below), and the Simulator tab the races calibrated with `make calibrate`. `make down` stops the stack. `make up` also brings the PostgreSQL schema to the latest migration; `make migrate` does only that. A `.env` copied before phase 2 needs the new `POSTGRES_CONNECT_TIMEOUT_S` and `TRANSFORM_*` lines from `.env.example`, and one copied before phase 3 the `POSTGRES_POOL_SIZE`, `REDIS_*` and `REPLAY_*` lines, `REPLAY_APPEND_BATCH` included; one copied before phase 5 needs `LOG_LEVEL` and `READINESS_TIMEOUT_S`, and one copied before phase 6 the `ASSISTANT_*` and `FIA_*` lines and `ANTHROPIC_API_KEY`, and the `VOYAGE_*`, `EMBEDDING_*` and `RULES_*` lines; one copied before phase 7 needs `TRANSFORM_WAITING_LIMIT_H`.

Ingest raw data while the stack is up:

```sh
make ingest YEAR=2026              # settled Race and Qualifying sessions, about 20 minutes per full season
make ingest-telemetry              # car_data and location of the latest settled Grand Prix
make ingest-telemetry SESSION=9472 # or of another session (2024 Bahrain race); either replaces the stored telemetry
make ingest-rules YEAR=2024        # the editions of a season's FIA Sporting Regulations in the manifest, 2023 to 2026
make embed YEAR=2024               # split and embed those editions with Voyage AI, about 2 minutes per season
```

If a run fails, it exits with code 1 and one line naming the request that failed. Run the same command again: what was stored is skipped and the run continues from there. An edition whose download does not match the manifest's SHA-256 fails the run, naming it, and is not stored.

`make embed` needs a `VOYAGE_API_KEY`. Voyage limits an account without a payment method to 3 requests and 10K tokens per minute, which a season's batches exceed, so the run fails with 429 until one is added; the first 200M tokens of `voyage-4` are free either way. A run that stops is resumed by the next.

Load an ingested season into the clean PostgreSQL model:

```sh
make transform YEAR=2026 # every ingested session that changed since its last load, in about a minute per season
```

A session whose raw data is still incomplete waits for the next run, and once it has waited longer than `TRANSFORM_WAITING_LIMIT_H` the run names it on stderr; a session whose data the schema does not describe fails alone, with one line naming the document and the row, and the run exits with code 1. Running it again loads only what changed (ADR 0008).

Calibrate the lap-time model of every race of a transformed season:

```sh
make calibrate YEAR=2024 # each race whose clean rows or model changed, in a few seconds per season
```

A race whose clean laps cannot determine the model is recorded as not calibrated, with its reason; one whose race control the model does not describe fails alone, naming the message, and the run exits with code 1. A transform that reloads a race drops its calibration, and the next run computes it again (ADR 0014). The calibration holds the race's pit loss too; a calibration made before it existed is computed again on the next run (ADR 0015). `make migrate` removes the calibrations made before rain readings were counted, and the next run computes them again (ADR 0017).

Or run every step at once, the way the weekly job does (ADR 0028):

```sh
make refresh # the season in progress: ingest, transform, calibrate, ingest-rules, embed, then the latest telemetry
make rebuild # the same for every season from 2023, about 100 minutes on an empty stack (6039 s on 2026-12-16)
```

Each step reads the seasons as of the instant the run started, and the run stops at the first step that fails, with a `refresh:` line naming it and its season. The season in progress is the season of the latest settled Grand Prix, so January still refreshes the season that ended. A second run fetches nothing new.

Turn the assistant on, once a season is transformed and its rules embedded: set `ASSISTANT_ENABLED=true` and an `ANTHROPIC_API_KEY` in `.env`, and run `make up` again. Set a spend limit on the Anthropic workspace as well (25 USD a month here, ADR 0022); the app keeps its own daily and monthly budget below it.

## The server

Production runs on one DigitalOcean Droplet (Basic, 1 vCPU, 2 GB) in New York ([ADR 0026](docs/adr/0026-one-vps-runs-the-compose-stack-deployed-by-sha.md)). A new server is made from the repository:

1. Create the Droplet with Ubuntu 24.04 (LTS) x64 and your own public SSH key, with IPv6 on. DigitalOcean's image logs in as `root`, with that key.
2. Make the key the deploy logs in with, an Ed25519 key (`ssh-keygen -t ed25519 -C f1-deploy`, or a password manager's SSH key). Its private half goes to GitHub Secrets with the deploy workflow.
3. Provision the host, with both public keys in files:

   ```sh
   scp infra/server/provision.sh admin.pub deploy.pub root@<address>:
   ssh root@<address> sh provision.sh admin.pub deploy.pub
   ```

   It creates the `ops` user, with your key and sudo, and the `deploy` user, with the deploy's key and Docker; then it turns off root login and password SSH, so from then on you log in as `ops`. It installs Docker Engine with the compose plugin, applies security upgrades (Ubuntu's and Docker's) by itself and reboots for them at 04:00 UTC, and adds a 2 GB swap file and a host firewall (`ufw`: 22, 80 and 443, IPv4 and IPv6). It stops, naming the cause, on a host that is not Ubuntu 24.04 on its 6.8 kernel, which mongod 8 needs. Run it again as `ops` with `sudo` after changing it; a run on a host that already matches changes nothing.
4. Create a Cloud Firewall (Networking > Firewalls) with inbound SSH, HTTP and HTTPS from all IPv4 and IPv6 and the default outbound rules, applied to the Droplet's tag. It is stateful, so replies to the host's own connections need no rule.
5. Ask Jael for the DNS record of the subdomain, an `A` to the Droplet's IPv4.
6. Create the `production` environment in the repository's settings (Environments), allowed to deploy from `main` only, with these secrets and variables. Only the deploy job reads them.

   | Name | Kind | Value |
   |---|---|---|
   | `DEPLOY_SSH_KEY` | secret | the deploy key's private half, in OpenSSH format |
   | `DEPLOY_KNOWN_HOSTS` | secret | the server's host key line, from `ssh-keyscan -t ed25519 <address>`; check its fingerprint against the one your first login accepted |
   | `POSTGRES_PASSWORD`, `MONGO_ROOT_PASSWORD` | secret | letters and digits only; the databases keep the password of their first start |
   | `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY` | secret | the assistant's and the embeddings' keys |
   | `DEPLOY_HOST` | variable | the Droplet's IPv4 |
   | `SITE_ADDRESS` | variable | the subdomain, which turns on HTTPS |
   | `ASSISTANT_ENABLED` | variable | `true` or `false` |

From then on every commit on `main` whose CI passes is deployed by `.github/workflows/deploy.yml`: it extracts the commit's `infra/` into `/srv/f1/releases/<sha>`, writes `/srv/f1/.env` from the commit's `.env.example` with the values above, and runs `infra/server/release.sh`, which runs `infra/deploy.sh` (migrations, start, smoke test through the public address, rollback) and keeps the releases of the deployed commit and the one before it. A deploy that fails, or rolls back, fails the workflow, and GitHub mails the author. To apply a changed secret or variable, re-run the last deploy in Actions.

## Develop

```sh
make install    # backend and frontend dependencies
make check      # lint, format, types, layer rules, tests with coverage, build, API contract, production compose file, the release script
make fast-check # the static half of make check, in about a minute; Claude Code runs it before a commit
make mutation   # mutation testing of the domain in a Linux container; fails if a mutant survives
make assistant-eval # the 21 golden questions against the real model, through a running stack with the assistant on; about 1 USD a run, ONLY=<id> for one
make compose-check # the production compose file publishes only Caddy, and caps and restarts every service
make edge-check # against a running stack (STACK=prod: the production stack, behind Caddy): request ids, error shape, limits, headers, caching, fonts, the answers' stream and whose X-Forwarded-For is believed, at nginx
make push       # STACK=prod only: this commit's backend and frontend images to GitHub Container Registry; CI runs it on every commit to main
make deploy-check # STACK=prod only, on a running production stack: infra/deploy.sh fails a first deploy, deploys this commit keeping only the previous commit's images, then rolls a failing one back
make release-check # infra/server/release.sh keeps the deployed and the previous release, keeps every one when a deploy fails, and fails on a commit it has no release of
make format     # apply the formatters
make openapi    # regenerate the frontend API client after changing an endpoint
```

## How it is built

Decisions are recorded in [docs/adr/](docs/adr/README.md). Each working session with the AI coding agent leaves an entry in [docs/devlog/](docs/devlog/README.md).
