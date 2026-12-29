# Architecture decision records

One decision per file, numbered in order. An accepted ADR binds the code (`AGENTS.md`). To change one, write a new ADR that supersedes it and mark the old one `Superseded by NNNN`; do not rewrite history.

| # | Decision | Status |
|---|---|---|
| [0001](0001-replay-instead-of-live-feed.md) | Replay historical sessions instead of consuming the live feed | Accepted |
| [0002](0002-pgvector-as-vector-store.md) | pgvector as the vector store | Accepted |
| [0003](0003-monorepo-with-continuous-deployment.md) | Monorepo with continuous deployment to production | Accepted; secrets superseded by 0026 |
| [0004](0004-mongodb-as-raw-document-store.md) | MongoDB as the raw document store | Accepted |
| [0005](0005-react-vite-typescript-frontend.md) | React, Vite and TypeScript for the frontend | Accepted |
| [0006](0006-raw-data-scope.md) | Raw data scope: Race and Qualifying by season, telemetry by session | Accepted; telemetry superseded by 0007 |
| [0007](0007-telemetry-of-the-latest-grand-prix.md) | Telemetry of the latest settled Grand Prix, one session kept | Accepted |
| [0008](0008-deterministic-clean-model.md) | A deterministic clean model: one transaction per session, replaced whole | Accepted |
| [0009](0009-replay-from-the-clean-model.md) | Replay from the clean model, through Redis Streams, to the browser over SSE | Accepted; seek catch-up superseded by 0013 |
| [0010](0010-quality-gates.md) | Quality gates: the agent cannot commit red, main cannot merge red except by its owner | Accepted |
| [0011](0011-a-viewer-stops-their-replay.md) | A viewer stops their replay | Accepted |
| [0012](0012-seek-to-a-lap.md) | A seek replaces the replay's stream with a new generation | Accepted; seek catch-up superseded by 0013 |
| [0013](0013-a-seek-sends-what-is-still-current.md) | A seek sends at once only the events still current at its lap | Accepted |
| [0014](0014-per-race-linear-lap-time-model.md) | Lap time is a per-race linear model calibrated on clean laps | Accepted |
| [0015](0015-pit-loss-from-neighbouring-laps.md) | Pit loss is measured per race against the driver's neighbouring laps | Accepted |
| [0016](0016-request-tracing-and-edge-limits.md) | Every request is traceable by one id, and the edge bounds what reaches the API | Accepted |
| [0017](0017-strategy-simulation-in-the-race-it-was-calibrated-on.md) | A strategy is simulated in the race it was calibrated on, from the model alone | Accepted |
| [0018](0018-screens-state-and-charts-in-the-frontend.md) | Screens are tabs in the URL, state stays in React, charts are drawn in SVG | Accepted |
| [0019](0019-the-edge-says-how-long-a-browser-keeps-each-file.md) | The edge says how long a browser keeps each file | Accepted |
| [0020](0020-the-fonts-are-served-by-the-edge.md) | The fonts are served by the edge | Accepted |
| [0021](0021-the-assistant-is-a-bounded-tool-loop-behind-one-port.md) | The assistant is a bounded tool loop behind one port, without an agent framework | Accepted |
| [0022](0022-the-assistants-threat-model-and-budget.md) | The assistant's threat model: read-only tools, enforced limits and a budget of our own | Accepted; which Redis holds the budget superseded by 0029 |
| [0023](0023-the-assistants-api-and-tools.md) | The assistant's API: a status, one POST answered as a stream of typed events, and a closed set of tools | Accepted; row tables superseded by 0025 |
| [0024](0024-regulations-by-edition-embedded-in-pgvector.md) | The Sporting Regulations are kept per edition, split by article and embedded in pgvector | Accepted |
| [0025](0025-find-races-returns-citable-session-rows.md) | `find_races` returns citable `session` rows | Accepted |
| [0026](0026-one-vps-runs-the-compose-stack-deployed-by-sha.md) | One VPS runs the compose stack, deployed by commit SHA over SSH | Accepted |
| [0027](0027-caddy-terminates-tls-and-nginx-trusts-only-caddy.md) | Caddy terminates TLS, and nginx trusts the client address only from Caddy | Accepted |
| [0028](0028-a-systemd-timer-runs-the-weekly-refresh.md) | A systemd timer on the host runs the weekly refresh | Accepted |
| [0029](0029-the-assistant-has-its-own-persistent-redis.md) | The assistant's budget and places live in a Redis of their own, written to disk | Accepted |
| [0030](0030-grafana-cloud-watches-the-host-and-mails-the-author.md) | Grafana Cloud holds the logs, metrics, uptime check and alerts, and mails the author | Accepted |
| [0031](0031-the-usage-guide-is-a-tour-a-help-screen-and-term-hints.md) | The usage guide is a react-joyride tour per screen, a Help screen and term hints, from one text catalog | Accepted |

## Template

```markdown
# NNNN. <Decision as a short sentence>

- Status: Proposed | Accepted | Superseded by NNNN
- Date: YYYY-MM-DD

## Context

What forces the decision. Facts carry their source.

## Options

1. **<Option>**: pros, cons.
2. **<Option>**: pros, cons.

## Decision

What we do, in one or two sentences.

## Consequences

What becomes easier, what becomes harder, what the code must now respect.
```
