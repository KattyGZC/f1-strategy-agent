# 2026-12-10 · 02. The replay's strategy panel opens the Simulator and the Assistant

**Goal:** replace the replay's "coming soon" strategy panel with links to the tabs that now exist.

## What happened

- The author asked why the assistant was not on the replay screen. The agent traced the panel to the 2026-11-10 redesign, which predates the Simulator and Assistant tabs; the phase 6 spec put the assistant in its own tab, and [ADR 0023](../adr/0023-the-assistants-api-and-tools.md) leaves a replay-to-assistant link out of V1.
- Of removing the panel or turning it into links, the author chose links with the replayed race chosen in the Simulator.
- The panel became `StrategyLinks`: it asks `GET /api/races` whether the session is calibrated, offers "Simulate this race" only then, and always offers "Ask the assistant". App holds the race request and opens the tab; the Simulator chooses the race asked for, also when it is already mounted.

## Decisions

- The race travels as React state, not in the hash: [ADR 0018](../adr/0018-screens-state-and-charts-in-the-frontend.md) unchanged, no route parameter and no new ADR; the URL cannot name a race.

## Corrections and redirections

- The agent first offered the race in the hash (`#/simulator/9590`) and the author chose it. Before coding, the agent found that the Simulator tab would then open `#/simulator` without the race and reset a choice the mounted tab keeps today; it proposed React state, and the author switched to it.

## Verification

- `make frontend-check`: exit 0, 263 tests, 100% lines; `make openapi-check`: exit 0. No backend change.
- On the local stack: the Abu Dhabi race's replay opened the Simulator on that race; its qualifying showed only the assistant link and the not-calibrated notice.
- Sabotage, restored: a Simulator that ignores a new request, and the simulate link shown without a calibration, each turned their tests red.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP after two copy fixes.

## Next

- Merge PR #45 (T13) and this PR after CI, then T14.
