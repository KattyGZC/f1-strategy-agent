# 2026-12-10 · 01. Phase 6: the answers' edge and the answer log

**Goal:** T13 of the phase 6 plan: nginx gives `/api/answers` its own rate limit and an unbuffered stream, and every answer leaves one `answer` log line.

## What happened

- The agent named the owners before coding: `BudgetedAnswers.answer` already wraps each answer with its meter and its cost, the loop owns rounds and tool calls, and `frontend/nginx.conf` owns the edge.
- Built by layer: the meter (renamed `AnswerMeter`) records the tools called in order and the rounds; `BudgetedAnswers` watches the last event and writes the line with the outcome or code, the four token counts, `cost_usd`, `duration_ms` from a new monotonic clock, and the question's length and the first 12 hex digits of its SHA-256. An exception is logged as `internal_error`, the code the route answers with; a cancelled answer logs neither.
- While reading the route, the agent suspected that cancelling the answer task after `done` could cut the Redis settle. A probe with a slow ledger passed, so it is not reported as a bug; the line is written before the settle anyway, and a test pins that order.
- nginx: `location = /api/answers` with the `answers` zone (6r/m, burst 2) on top of the API's, `proxy_buffering off` and a 120 s read timeout. Without credits the stack cannot stream an answer, so `make edge-check` reads the running nginx's config with `nginx -T` and compares its read timeout with the backend's `ASSISTANT_ANSWER_TIMEOUT_S`, and bursts `/api/answers` for a 429.

## Decisions

- The log keeps the metered cost; an answer cut inside a turn is still charged at least its reservation ([ADR 0022](../adr/0022-the-assistants-threat-model-and-budget.md)). The tech audit noted that the two then differ; left as is.
- No reconciliation with Anthropic's Usage and Cost API: it is aggregated by time bucket, arrives about 30 minutes late and needs an Admin key, which an individual account gets only by setting up an organization. The author declined the organization.

## Corrections and redirections

- The author asked whether the real cost of a cut answer could be known later. The agent checked the docs: `message_start` carries the input usage at the turn's start, output arrives at its end, and the docs say nothing about how a cancelled stream is billed. It proposed reading `message_start` so a cut turn logs a known floor; not done in this PR.
- The author noticed the replay screen still shows the "What if / Ask the strategist, coming soon" panel from the 2026-11-10 redesign, which predates both tabs. Of removing it or turning it into links, the author chose links that open the Simulator with the replay's race chosen; that goes in its own PR.

## Verification

- `make check`: exit 0; backend 1064 tests, 100% coverage; frontend 253 tests.
- `make edge-check` on the local stack: passed.
- Sabotage, restored: logging the question, writing the line after the settle, and a config with buffering on and an answer timeout of 200 s each turned their check red.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP, one Low finding (above).
- Not run: `make mutation`, since the domain is unchanged; the stack with the real model.

## Next

- Merge the T13 PR after CI. Then the replay panel's links (the race in the hash, ADR 0018), then T14.
