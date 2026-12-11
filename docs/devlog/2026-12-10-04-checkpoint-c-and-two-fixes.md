# 2026-12-10 · 04. Phase 6: Checkpoint C, a key in the log and the missing grid

**Goal:** run Checkpoint C on the local stack, and fix what it found.

## What happened

- The author asked for the checkpoint in the browser, with a test budget of 1 USD for the day. The agent backed up `.env`, lowered one limit at a time, restarted the backend and drove the Assistant tab in ego-browser, with `curl` through nginx for the codes before the stream.
- Every limit ended with its own code: question length 422 `invalid_request` (as [ADR 0023](../adr/0023-the-assistants-api-and-tools.md) decides), the edge 429 `rate_limited` from the fourth request, `assistant_busy` with one answer at a time, `tool_rounds_exceeded`, `answer_too_long` and `answer_timeout`. With the daily budget at 0 the tab showed the paused notice, the day it resumes and the example, and the replay and simulator tabs kept working. The checkpoint spent 0.27 USD; `.env` was restored byte for byte.
- Two faults came out. The live answer to "Who won the 2024 British Grand Prix, and where did they start?" said it had no grid: `race_results` read the grid by the race's key, but OpenF1 publishes it under the qualifying session ([ADR 0006](../adr/0006-raw-data-scope.md)), and the tests had stored a made-up grid under the race. And a setting the agent lowered too far stopped the backend with a validation error that echoed the first characters of the Voyage key into the log.
- Both were fixed in one pull request: settings never echo their input, and the grid is read from the qualifying session of the same meeting, sprint weekends included.

## Decisions

- The pairing of a session with the one holding its grid is a closed mapping in the domain (`GRID_SESSION`), and migration 0007 makes a session's name unique in its meeting, so the join cannot pick between two rows.
- A grid citation carries the qualifying session's key: it names the row it opens.

## Corrections and redirections

- The agent proposed the two fixes as their own PR before T15, key first; the author agreed.
- The first secret test passed with the fix removed, because pydantic cuts a long input before the key; the agent replaced it with short values the echo would show whole.

## Verification

- `make check`: exit 0; backend 1071 tests, frontend 282.
- On the local data, without the model: Silverstone 2024 takes 20 grid rows from session 9554 (Hamilton 2nd); China 2024's sprint takes its Sprint Qualifying grid and its Grand Prix the Qualifying one (Hamilton 2nd and 18th).
- Sabotage, restored: settings that echo their input turned three tests red; a sprint mapped to the Grand Prix qualifying turned two.
- Not run: a live answer after the fix, to keep the day's budget; T15's golden run covers it.

## Next

- Merge this PR, then T15; decide there whether text from a tool turn should reach the answer.
