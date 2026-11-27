# 2026-11-26 · 01. Phase 6: the Anthropic adapter, before its recording

**Goal:** build T4 of the phase 6 plan, the Claude adapter behind the `LanguageModel` port, without a live call.

## What happened

The author has no API key yet, so the session built the adapter against streams written by hand in the documented SSE format, served to the real `anthropic` client (2.14.0) through a mock transport. The recording, one short live session, replaces them under the same names; until then the plan's recording box stays open. `services.py` now builds the assistant with T2's three data tools when it is enabled, in place of T3's refusal to start.

## Decisions

- The turn's end carries the provider's record of the turn, replayed unchanged, because Opus 5.5 always thinks and its thinking blocks must come back in a tool loop ([ADR 0021](../adr/0021-the-assistant-is-a-bounded-tool-loop-behind-one-port.md), amended).
- No refusal fallback: it would bill another model's prices against a budget priced for Opus 5.5 (ADR 0021, ADR 0022).
- Effort is a setting, `ASSISTANT_MODEL_EFFORT`, starting at `medium`.
- A result's truncation notice is a `search_result` block of its own, since a tool result that holds one may hold no other kind.
- A mid-stream error keeps the stream's 200, so the adapter tells an overloaded model by the error's `type`.

## Corrections and redirections

- The agent offered three ways forward: record now, build with hand-written fixtures and record later in the same pull request, or switch to T7. The author chose the second, as they had no key yet.

## Verification

- `make check`: exit 0, 808 backend tests and 188 frontend tests passed, total coverage 100.00%.
- `make mutation`: exit 0, 2425 mutants, none survived (2 timed out).
- Sabotage: the spend-limit check and the cache breakpoint on the last block each turned their tests red; both restored.
- No live call; no credits spent.

## Next

- Record the live responses (a few cents, needs the key and the 25 USD workspace limit), then close T4.
