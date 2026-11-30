# 2026-11-30 · 03. Phase 6: lap times, race control, weather and what-if simulations

**Goal:** T6 of the phase 6 plan: the assistant reads laps, race control and weather, and simulates strategies, citing a simulation like a row.

## What happened

- The author asked for the next step; the agent read the last devlog and the plan, found PR #36 merged, and named T6. The author said to start.
- Before the code, the agent found that ADR 0021's `simulation:<n>` cannot be built: the id is computed from the source, by the ledger and by the adapter, and one tool serves every answer. It offered a digest of the request, or numbering inside the answer loop; the author chose the digest ([ADR 0021](../adr/0021-the-assistant-is-a-bounded-tool-loop-behind-one-port.md), dated note).
- The simulation's request and response models moved out of the route into `adapters/simulation_bodies.py`, so the route, the tool and the citation share one contract. The tool runs the phase 5 use case; the citation panel reuses the Simulator tab's results.
- The tech audit found one name for two things (`RaceWeather`), a reader written twice and repeated enum types; all fixed before the commits.
- With the author's go-ahead, one real question checked it in the browser. It showed the asked strategies numbered twice in the panel, fixed in its own commit.

## Decisions

- A simulation's id is a digest of its request: the same request in one answer is one source, since the simulator is deterministic.
- `weather` keeps the earliest reading and each next one 10 minutes or more after the last kept; `race_control` leaves out a message without a lap when a lap bound is given ([ADR 0023](../adr/0023-the-assistants-api-and-tools.md), dated note).
- The model reads each strategy's outcome, not its laps one by one; the panel shows the laps.

## Corrections and redirections

- The agent proposed the digest id and the author chose it over numbering in the loop.
- The agent asked before spending on a browser check; the author approved it, since this is testing and the provider's month renews on 2 December (translated).
- The agent made two mistakes: a stray `cat` waited on input and hung a command until it was stopped; and the first `make mutation` ran while a sabotage was in place, so it tested broken code. The file was restored with `cp` and mutation ran again.

## Verification

- `make check`: exit 0; backend 850 tests, 100% coverage; frontend 251 tests, 98.98% branch coverage.
- `make mutation`: exit 0, 0 survivors, after a test of the exact digest of a two-strategy request killed the one survivor.
- Sabotage: `>=` to `>` in the weather spacing turned 4 tests red; restored.
- Browser, local stack: "Should Leclerc have stopped twice at Monza 2024?" ran four tools, the last `simulate_strategies`, and cited the simulation; its panel at desktop and at 390 px, no horizontal scroll. The CSS fix was checked by applying the same rule on the open page, not on a rebuilt frontend. The assistant was turned off again afterwards.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP after its fixes.

## Next

- Merge PR #37 after CI, then slice C: T7, the regulations' manifest and `make ingest-rules`.
