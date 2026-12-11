# 2026-12-10 · 03. Phase 6: refusals and the paused state in the tab

**Goal:** T14: a declined question offers its suggestion, and a paused assistant shows a notice and a recorded example answer.

## What happened

- The tab learned three paths to the paused state: `GET /api/assistant` says `paused`, `POST /api/answers` answers 503 `assistant_paused`, or the provider's spend limit ends a stream with an `assistant_paused` event ([ADR 0022](../adr/0022-the-assistants-threat-model-and-budget.md)). All three show the same notice, the day it resumes when the API knows it, and the example replayed with its timing. `disabled` stays a short notice and loads nothing.
- A declined answer shows its reason and an "Ask instead" button with the suggestion its `suggestion_id` names, asked with one tap.
- The plan allowed a hand-made recording until T15. Instead of inventing an answer, the agent ran T4's three recorded model turns through the real answer loop against the local Monza 2024 data, with no network and no credits, and kept the events as the API serializes them: six steps, seven citations with their rows. Only the timing is hand-made.
- That run showed the model's turn-2 working note ("Norris is usually #4; verify via results? ...") reaching the stream as answer text. The agent left it out of the example and flagged it for T15.

## Decisions

- The example is `frontend/public/assistant-example.json`: the question and each event with `at_ms`. A test parses the served file and checks it ends answered with every citation's source, so T15's recording is checked by the same test.
- The paused view replaces the question box: the spec's notice plus example, with nothing to ask until the budget resets.

## Verification

- `make check`: exit 0; backend 1064 tests, frontend 282 tests, 99.88% lines.
- The rebuilt frontend container serves `/assistant-example.json` as `200 application/json`.
- Sabotage, restored: the paused event treated as another error, and the offer's tap doing nothing, turned three tests red.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP; one Low: the example's timing is hand-made until T15.
- Checkpoint C (each limit's code on the stack, paused with the budget at zero) is not run yet: it is the author's review.

## Next

- Merge this PR after CI, Checkpoint C with the author, then T15; decide there whether text from a tool turn should reach the answer.
