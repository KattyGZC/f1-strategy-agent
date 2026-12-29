# Coding standard: F1 Strategy Agent

Read this before the first edit. It binds every author and every model. If code, a test, a plan or an idea contradicts this file or an accepted ADR in `docs/adr/`, stop and say so. Do not reverse a decision in passing.

## What we are building

A Formula 1 platform with three parts that share one data pipeline:

1. **Pipeline.** Historical sessions from OpenF1 are ingested raw into a document store, cleaned asynchronously into PostgreSQL, and replayed as if live (ADR 0001).
2. **Strategy simulator.** The user sets weather, track temperature, wind, tyre compound, pit plan, starting fuel and driver aggressiveness, and sees predicted lap times and tyre degradation. The predictive model is calibrated on real stints.
3. **Assistant.** An agent with RAG over pgvector (ADR 0002) answers questions with facts it retrieved or computed, and cites them. It never invents a number.

It ships to production from a monorepo with continuous deployment (ADR 0003). It must run locally with one command before it runs anywhere else.

## Status

The rebuild is done: phases 0 to 7 below. The first MVP (February 2026) was removed in phase 0; it stays in git history before that change. The audit that motivated the rebuild is in `docs/devlog/2026-10-26-01-audit-and-agent-setup.md`.

Done:

0. **Foundation.** Monorepo layout, tooling, `make check`, CI, containers. The backend serves `GET /api/health` and the frontend shows it through the generated client.
1. **Ingestion.** `make ingest YEAR=...` stores every OpenF1 response of a season's settled Race and Qualifying sessions in MongoDB, one document per request, within the free rate limit, the season in progress included; a rerun resumes and fetches only what is missing or newly settled. `make ingest-telemetry` does the same for the car telemetry of the latest settled Grand Prix (or `SESSION=...`) and keeps the telemetry of that session only. Scope and size: ADR 0006 and ADR 0007.
2. **Clean model.** `make transform YEAR=...` loads every ingested session of a season into a normalized PostgreSQL schema (drivers per session, laps, stints, pits, intervals, positions, race control, weather, results, qualifying phases, starting grid, overtakes, team radio), typed numbers and closed sets as enums. A reconciling sweep: each session is a pure transform of its raw documents, replaced whole in one transaction, claimed with `SKIP LOCKED`, skipped while its input and `TRANSFORM_VERSION` are unchanged; transient errors are retried, bad data fails its session alone. Alembic migrations run on `make up` and on deploy. Decisions: ADR 0008.
3. **Replay.** Any session of the clean model replays as if live: a pure timeline of its rows, paced by a producer task into a Redis stream per replay and read by the browser over SSE, resuming after `Last-Event-ID`. The viewer starts, pauses, resumes, changes the speed, seeks to a lap (a new generation of the stream that starts with a reset) and stops it; replays are bounded in number and expire when idle. The replay screen folds the events into the timing tower, the followed driver, the weather and race control. Decisions: ADR 0009, ADR 0011, ADR 0012, ADR 0013.
4. **Predictive engine.** `make calibrate` fits, for every loaded season or `YEAR`'s alone, per Race session, a lap-time model on its clean laps (a base and a degradation slope per compound, a progress slope shared by the dry compounds and one for intermediates, driver offsets as fixed effects) by exact least squares in the pure domain, and stores it in PostgreSQL; each excluded lap has a named reason. `predict_stint` gives a stint's lap times from it. A reconciling sweep: a race is skipped while its transform output hash and `CALIBRATION_VERSION` are unchanged, and a reload of the session drops its calibration by cascade. Golden cases hold out a race winner's stint from 2024 races. Decisions: ADR 0014.

5. **Simulator.** Each race's pit loss is measured on its own stops (ADR 0015). `POST /api/simulations` simulates 1 to 4 strategies of stints on a race's stored calibration, for a driver or the average car, in the pure domain: each lap is the model's prediction, each stop adds the pit loss, a strategy the race cannot run is rejected with its reason, and each result names its caveats and what the model leaves out (ADR 0017). `GET /api/races` and `GET /api/races/{session_key}` give the form its options. Every request is traceable by one id, and nginx bounds bodies and rates, tighter for simulations (ADR 0016). The Simulator tab builds the strategies and shows the results and a lap-time chart; the screens are tabs in the URL (ADR 0018).

6. **Assistant.** `POST /api/answers` streams an answer from Claude as typed events: a bounded loop of model turns over read-only tools behind one port (ADR 0021). The tools read the clean model's races, results, stints, laps, race control and weather, run the simulator, and search the FIA Sporting Regulations, embedded per edition in pgvector with `make ingest-rules` and `make embed` (ADR 0024). Every citation names a row, an article or a simulation a tool returned in that answer. Each answer is told the seasons held, the prose of a turn that calls tools is discarded, and each result reads as labelled values with their units. Limits, a daily and monthly budget in Redis, the threat model and the answer log: ADR 0022; the budget's own persistent Redis: ADR 0029; the API and the tools: ADR 0023. The Assistant tab streams the steps, the prose and the citations, and replays a recorded answer while paused. `make assistant-eval` grades 21 golden questions against the real model by code; the run of 2026-12-13 met success criteria 1 to 7 of the spec, and tests and `make check` hold 8 to 11.

7. **Production.** The stack runs on one DigitalOcean server at https://fanf1strategy.jakoda.app (ADR 0026). CI builds images tagged by commit; every commit on `main` whose CI passed is deployed over SSH, migrated, smoke tested through the public address and rolled back on failure, and each release keeps its own `infra/` (`infra/server/release.sh`). Caddy serves HTTPS in front of nginx, which reads the visitor's address from it (ADR 0027). A systemd timer refreshes the season in progress every Monday on the deployed commit, under the deploy's lock (ADR 0028). The assistant's budget lives in a Redis that writes to disk (ADR 0029). Alloy ships logs and metrics to Grafana Cloud, where dashboards, a synthetic check and alert rules mail the author (ADR 0030). Every season from 2023 was loaded on the server once, in 7584 s; checkpoint D checked the spec's twelve success criteria on the live address (devlog 2026-12-28-01).

Next: no phase is planned. Work continues from the open issues; a new phase starts with its spec in `docs/specs/` and is planned in the session that starts it.

Update this section in the change that closes a phase.

## Where things are

| Path | What it holds |
|---|---|
| `AGENTS.md` | This standard |
| `.gitattributes` | LF line endings in every checkout, so formatters and generated files match on Windows |
| `CLAUDE.md` | Entry point for Claude Code |
| `.claude/skills/` | `self-grade`, `tech-audit`, `devlog` |
| `.claude/settings.json`, `.claude/hooks/` | Hooks that run `make fast-check` before the agent commits or stops, and the commands the agent may not run (ADR 0010) |
| `docs/adr/` | Architecture decisions, numbered, one per file. `README.md` holds the index and the template |
| `docs/devlog/` | One entry per working session with the agent, in order. `README.md` holds the format and the index |
| `docs/server.md`, `docs/server.es.md` | How to build the production server and the secrets its deploy needs |
| `docs/specs/` | One spec per phase or large change: intent, objective, success criteria, what is out of scope. The decisions it leads to are ADRs. A long phase adds its plan, one task per pull request |
| `LICENSE` | MIT |
| `README.md`, `README.es.md` | What the app does, the live address, how it works and how to run it, in English and Spanish |
| `Makefile` | The one entry point: `install`, `check`, `fast-check`, `mutation`, `compose-check`, `edge-check`, `assistant-eval`, `format`, `openapi`, `up`, `down`, `push`, `deploy-check`, `release-check`, `alloy-check`, `grafana-check`, `grafana-apply`, `synthetic-apply`, `logs`, `migrate`, `ingest`, `ingest-telemetry`, `ingest-rules`, `embed`, `transform`, `calibrate`, `refresh`, `rebuild`. `assistant-eval` spends credits and writes each run to `.assistant-eval/`, which git ignores |
| `backend/` | Python 3.12 with uv. `src/f1_strategy/{domain,application,adapters}`, `tests/`, `Dockerfile`. Tooling config in `pyproject.toml`. The ingestion CLI is `adapters/cli.py`; settings are read once in `adapters/settings.py`. The assistant's prompts are in `adapters/language_model.py`, how a tool result reads to the model in `adapters/result_text.py`, and the golden questions and their graders in `tests/assistant_eval/` |
| `frontend/` | React, Vite and TypeScript with npm. `openapi.json` and `src/api/schema.ts` are generated by `make openapi`, never edited by hand. `public/assistant-example.json` is the recorded answer the Assistant tab replays while paused, re-recorded when the event format changes. `src/guide/content.ts` holds every text of the usage guide (tours, glossary, Help), so a second language translates one file (ADR 0031) |
| `infra/` | `compose.yaml` for the local stack, on a fixed subnet that reserves Caddy's address; `compose.prod.yaml` overrides it for production (ADR 0026), and `compose-prod.jq` is what `make compose-check` asserts of it; `STACK=prod` runs any `make` target against it; `caddy/Caddyfile` is the production edge in front of nginx (ADR 0027); `assistant-redis.conf` makes the assistant's Redis write to disk, and its restart test reads the same file. Variables come from `.env` (see `.env.example`). `mutation.sh` runs `make mutation` in its container; `edge-check.sh` checks the edge of a running stack (`make edge-check`); `deploy.sh` is the release step the deploy runs on the server (pull, migrate, start, smoke test, roll back, remove older images), and `deploy-check.sh` runs it through its endings against a local production stack (`make deploy-check`); `refresh.sh` runs the sweeps in order for the season in progress or every season (`make refresh`, `make rebuild`); `server/provision.sh` makes an Ubuntu 24.04 host the production server and can run again (`docs/server.md`); `server/release.sh` is what the deploy runs on it, holding the lock the refresh takes: `deploy.sh` on the commit's own release directory with the compose command of `server/compose-command.sh`, then the units of `server/systemd/` installed as user units by `server/install-units.sh` (the weekly refresh's timer, ADR 0028), then the older releases removed, then every loaded season calibrated; `server/refresh-deployed.sh` runs `refresh.sh` on the server against the deployed commit, under the same lock; `release-check.sh` runs both through their endings in a Linux container (`make release-check`); `alloy/config.alloy` is what Alloy ships to Grafana Cloud from the server (ADR 0030, `make alloy-check`); `grafana/dashboards/` and `grafana/alerting/` hold the dashboards and the alerting (contact point, notification policy, rules), which `grafana/apply.sh` applies (`make grafana-apply`, run by the deploy) and `grafana/grafana-check.sh` applies to a throwaway Grafana after `grafana/rules.jq`, promtool and a local Loki read the rules (`make grafana-check`); `grafana/checks/` holds the synthetic checks, which `grafana/apply-checks.sh` applies (`make synthetic-apply`, run by the deploy) |
| `.github/workflows/` | `ci.yml`, CI; `deploy.yml`, the deploy of every commit on `main` whose CI passed (ADR 0026) |

Add every new top-level path here in the change that creates it.

## Before the first edit

Write one sentence: what the user sees, what the API returns, or what row exists after the change. If it is vague, do not code yet.

Then put both blocks in the thread. No code until they are there.

```
Owner check:
- Symptom or goal:
- Cause (mechanism, not the symptom):
- Owner (the module that already decides this):
- Path: through | around
- Reset: wipe the volumes, run the stack and the ingestion again. Does it still hold? yes | no
```

`around` means stop. It is not done if someone has to run SQL by hand, re-run a script in a special order, or special-case one race, driver or season.

```
Evidence:
- Claim:
- Label: proven | inferred
- Artifact (if proven): path:line, test, command output, API response, URL with the quote
```

Proven means an artifact from this session. Inferred means the source is silent, and an inferred claim cannot justify a change. Absence is not evidence: "I did not find a field in OpenF1" is a gap to report, not permission to invent one.

The first answer from a model is usually a local patch. Discard it until the cause and the owner are named. The smallest change is the one that still goes through the owner.

## Architecture

Layers, from the inside out. An inner layer never imports an outer one.

- **Domain.** Pure Python: entities, value objects, the simulation and degradation model. No I/O, no clock, no randomness unless a seeded generator is passed in. No SQLAlchemy, Pydantic settings, HTTP or LLM SDK.
- **Application.** Use cases and ports (protocols). A use case receives its adapters; it does not build them.
- **Adapters.** OpenF1, the document store, PostgreSQL, pgvector, the queue, the LLM, HTTP routes, WebSocket/SSE. Each external SDK is imported by exactly one adapter module, its owner; another adapter asks the owner for a client (`mongo_client`, `http_client`). Pydantic validates at every adapter boundary and is the one exception. import-linter enforces both (ADR 0010).
- **Frontend.** Renders what the API returns. It does not compute lap times, degradation or strategy outcomes.

Owners:

| Concern | Owner (through) | Around (forbidden) |
|---|---|---|
| A lap time or degradation prediction | The domain model | The LLM, the UI, or a SQL expression |
| A fact in an answer (time, position, gap, compound) | A tool that queries the clean store | Model prose or a generated summary |
| Raw data as received | The document store, written once per request | Editing raw documents after the fact |
| Clean data | Migrations plus the transform from raw | Hand-edited rows, ad-hoc `UPDATE`s |
| Order of replayed events | The event timestamp plus an explicit tie-break | Arrival order from the API or the queue |
| Request and response shapes | The OpenAPI schema FastAPI emits, and the client generated from it | A hand-written TypeScript type of an API response |
| Secrets and config | Environment variables, read once by the settings module | A literal in code, a default that hides a missing value in production |

## Determinism

- Join two facts by an id written when the fact was produced (`session_key`, `driver_number` plus `session_key`, `lap_number`, stint number). Never by time proximity ("the closest interval within 2 s").
- When several rows could win, the tie-break is an explicit comparator with named fields in a fixed order. `ORDER BY ... LIMIT 1` with no tie-break is not a decision.
- Timestamps are timezone-aware UTC everywhere. A naive `datetime` is a bug.
- Idempotency keys come from the source (`endpoint` + query params + `session_key`). No clock, no random.
- The simulation is reproducible: the same inputs and seed give the same output.

## Async and concurrency

- I/O is async end to end in services: HTTP client, database driver, queue, LLM client. A blocking call inside a coroutine is a bug; CPU-heavy work goes to a process or thread pool on purpose.
- Concurrency is bounded (semaphore, queue size, worker count) and named in config. Unbounded `gather` over a season is a bug.
- External rate limits are enforced in the adapter that calls the service (OpenF1 free tier: 3 req/s and 30 req/min).
- Retries have a limit and backoff, and only for errors that can succeed on retry.
- Every background task has an owner that awaits or cancels it on shutdown.

## Data

- The schema is the contract. `NOT NULL` means the code does not hunt for nulls. A nullable column means the code handles null.
- Numbers are numbers: gaps in seconds as numeric, laps behind as an integer column, never a string like `"+1 LAP"`.
- Drivers and teams are per session, because numbers and seats change across and within seasons.
- Migrations are one-way, never edited after they ran anywhere, and never drop data in the same step that introduces its replacement.
- Parameterized queries only. Select the columns you need. Index what you filter. No N+1.
- The vector index is declared in a migration with its distance operator.

## Model and RAG

- The LLM chooses tools and writes prose. Numbers in the answer come from tool results, and the answer cites them.
- What is embedded is source material (rules, curated race facts with their ids), not prose the model wrote about the data.
- The prompt never contains secrets. Prompts and model names live in one adapter module.
- If retrieval returns nothing relevant, the answer says so.
- The model adapter is swappable: a local model for development, a hosted one in production, behind one port.

## No magic strings

Closed sets are enums or `Literal` types, defined once: compounds, session types, track status and flags, event types, tool names, queue topics. Call sites use the constant. Raw API values are mapped to enums once, at the ingestion boundary.

## Comments

The default is zero. The only comment that stays explains a non-obvious why that a name cannot carry: an external quirk with its source, a float tolerance, a trade-off. Never: restating the line, section banners, step labels, `TODO`/`FIXME`, commented-out code. Docstrings on public functions only when the name and signature cannot say it (units, edge cases). Prefer a better name or an extracted function.

## Code shape

- One function, one job. Past about 40 lines, split.
- Names carry the unit and the meaning: `lap_time_s`, `track_temp_c`, `fuel_kg`, `tyre_age_laps`.
- Early return; nesting at most three levels.
- Discriminated unions, not two booleans for one state.
- `None` is absence. `0` and `""` are values.
- No `Any` without a written justification. No `cast` before narrowing is exhausted. `mypy --strict` and `tsc --strict`.
- Fail loud. No catch-log-continue: a failed load, parse or model call fails the operation and names what is missing.
- After a refactor, grep for the old implementation and delete it in the same change.

## Tests

- Test behavior through the public function or the HTTP route, not private steps.
- The domain model is tested hard: every branch, edge cases first (zero laps, one-lap stint, wet compound in the dry, empty fuel, a pit on the last lap).
- Every new branch has a negative test: the thing that must not happen does not happen.
- Assert full expected values. No soft asserts whose `else` cannot fail.
- Sabotage once: break the function on purpose, confirm the exact test goes red, restore it.
- A rule that must hold for every input (order independence, reproducibility) gets a `hypothesis` property, not a handful of seeds. The profile is deterministic.
- `make mutation` fails when a domain mutant survives, and CI runs it on every backend change. Kill a survivor with a test through the public function; when it cannot change behavior, remove the code that makes it equivalent instead of excluding it.
- Golden cases from real races record their source (`session_key`, driver, laps) and the tolerance.
- Adapters are tested against real services in containers, not mocks of our own domain.
- A test file must live on a path the test command and CI run. Name the command.
- Fix pre-existing failures you hit, or report them. Do not ignore them as "not this task".

## Security

- External input is validated at the boundary.
- Secrets live in `.env` locally and in the host's secret store when deployed. Never in git, an image, a log or a prompt. `.env.example` lists every variable with a safe placeholder.
- Before any push, check the diff for secrets.

## Docs

- Code, docs, ADRs and the devlog are in English. Straight quotes, no em-dashes.
- `README.md` describes what exists today, not what is planned. When it gains a Spanish twin, `README.es.md` changes in the same commit.
- A lasting decision gets an ADR in `docs/adr/` (context, options, decision, consequences). A one-session tweak does not.
- Every working session with the agent ends with a devlog entry (`devlog` skill). One home per fact: the devlog links to ADRs instead of copying them.

## Before presenting work

`make check` exits 0: for the backend, the unexplained-suppression check, ruff (lint and format), `mypy --strict`, `import-linter`, pytest with at least 90% branch coverage, and `uv build`; for the frontend, the same suppression check, oxlint, Prettier, `tsc`, Vitest with at least 90% coverage, and `vite build`; then the check that the generated API client matches the backend's OpenAPI. Tests fail on any warning. Do not claim a check ran if it did not. `make fast-check` is the static half; the hooks in `.claude/settings.json` run it before every commit and before the agent stops.

A lint suppression (`# noqa`, `# type: ignore`, `oxlint-disable`, `@ts-expect-error`) names its code and its reason after a dash. A rule in this file that a tool can enforce is added to the tool in the same change.

Then run the `self-grade` and `tech-audit` skills. Fix and re-run until every applicable self-grade row is **A** and the audit says **SHIP**. Only then propose commits.

## Git

- Never work on `main`. Branch first: `feat/`, `fix/`, `refactor/`, `test/`, `docs/`, `chore/`, `ci/`.
- Conventional commits (`feat(sim): ...`). Large changes go in several commits, one per layer.
- Show the commit plan and wait for an OK before committing.
- PR description: **What**, **Why**, **How**, **Verification** (commands run and their result). No co-author or tool attribution lines.
- One concern per PR.
- The agent never merges a pull request and never uses `--admin`. `main` requires the CI checks; only the owner may merge past a red one (ADR 0010).

## When you delegate to another model

A subagent does not inherit the chat. Its prompt includes these points verbatim, plus the exact file allowlist:

1. `AGENTS.md` and the accepted ADRs are authoritative. If code, schema or data diverge from the task, stop and report. Do not invent fields, enums, columns or endpoints.
2. No narrative comments, no magic strings, pure domain, async I/O, no LLM call outside its adapter.
3. Touch only the named files. Do not stage anything.
4. Before calling the increment done, review the diff against `AGENTS.md`. A violation is fixed, not noted.
5. One concern per change.

When it returns, run `self-grade` and `tech-audit` on its increment before presenting it.
