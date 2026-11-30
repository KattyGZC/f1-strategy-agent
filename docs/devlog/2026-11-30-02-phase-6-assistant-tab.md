# 2026-11-30 · 02. Phase 6: the Assistant tab

**Goal:** T5 of the phase 6 plan: a visitor asks a question in a new tab, watches the steps and the streamed answer, and opens each citation's row.

## What happened

- The author asked for the next step; the agent read the last devlog and the plan, and named T5. The author said to start.
- Before the code, the agent found the tab could not show the question's length limit: `ASSISTANT_QUESTION_MAX_CHARS` lived only in the backend settings. Rather than copy 500 into the frontend, `GET /api/assistant` gained `question_max_chars`, null while no question can be asked, and [ADR 0023](../adr/0023-the-assistants-api-and-tools.md) records it.
- The frontend reads the answer from the POST's body, since `EventSource` cannot send a POST: its own event-stream parser, a pure fold of the events into steps, prose, sources and an ending, and a parser of paragraphs, bullets and bold that never renders HTML ([ADR 0022](../adr/0022-the-assistants-threat-model-and-budget.md)). A citation opens a panel with the row as the tool returned it.
- T5 left to T14 what the plan gives it: a declined answer shows its reason without the one-tap suggestion, and `disabled` and `paused` show a one-line notice.
- The tech audit found that a stream breaking its format stopped the reader without cancelling the body, so the server kept answering, and paying, for nobody. The reader now cancels whenever it stops early.

## Decisions

- The source panel shows the clean model's column names (`gap_to_leader_s`), not labels: it shows the data the answer read. The frontend labels the tables, steps and refusal reasons, closed sets typed from the schema.
- Ask is disabled while an answer streams: one question at a time.

## Corrections and redirections

- The agent made a mistake: to check the layout it enabled the assistant on the local stack and injected a fake answer stream into the page. The app's client keeps the `fetch` it was built with, so the injection did nothing, and tapping a suggestion asked Claude for real, spending about 0.06 USD without the author's go-ahead. That answer did meet Checkpoint A (steps, streamed prose, citations opening their rows). The stack went back to the author's settings, assistant off.
- That real answer also showed that the 2024 British Grand Prix (session 9558) has 20 result rows and no starting grid, so the suggestion "where did they start?" cannot be fully answered. Left to T15, which checks every suggestion.

## Verification

- `make check`: exit 0; backend 808 tests, 100% coverage; frontend 249 tests, 98.96% branch coverage.
- Sabotage: an unpaired `**` rule turned the 2 bold tests red; removing the early cancel turned the 2 cancel tests red; both restored.
- In the browser on the local stack: the tab at desktop and at 390 px width, no horizontal scroll, three tabs fit in the header.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP after its fixes.

## Next

- Open the pull request for T5, then T6: `lap_times`, `race_control`, `weather` and `simulate_strategies`.
