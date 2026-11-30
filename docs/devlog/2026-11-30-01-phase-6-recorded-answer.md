# 2026-11-30 · 01. Phase 6: the recorded answer closes T4

**Goal:** record a real answer through the Claude adapter and close T4.

## What happened

The author created a workspace with a 25 USD monthly spend limit and a key with an expiry, kept in `.env`. Before the recording, the author asked whether a newcomer could pick another provider or a local model; the agent mapped what the port already allows and what citations would cost elsewhere, and the author filed it for later as issue #34. A recorder (`tests/record_anthropic.py`) ran the real answer loop on the first suggestion against the local Monza 2024 data and kept only the response bodies. Its first run failed in the recorder itself (it handed on a decoded body with its `content-encoding` header). The second answered in three turns with six citations, each opening its row, but its prose copied the tools' `field: value` text ("he was gap_to_leader_s: 6.153 seconds behind").

## Decisions

- The citations work as ADR 0021 assumed, except their order: a cited block's `citations_delta` arrives before its text. The adapter holds them until the block ends ([ADR 0021](../adr/0021-the-assistant-is-a-bounded-tool-loop-behind-one-port.md), amended).
- The hand-written streams are replaced by the recording; the error inside a stream and the spend limits stay hand-written, since they cannot be provoked.
- A configurable provider, local models included, is deferred to after phase 6 (#34).
- The system prompt asks for facts in plain words, never field names. T15's golden questions check it.

## Corrections and redirections

- For the prose, the agent offered the prompt or rewriting the tools' row text in T2, and recommended a separate task. The author chose the prompt, in this pull request.
- The agent's script for the prompt change failed its own check and the re-recording ran with the old prompt; the agent reported it. That run's prose came out in plain words anyway, so the first run's prose was the model's variance. The recordings in the repository are from it, and the rule's effect is left to T15, since one run cannot show it.

## Verification

- Live calls: three runs, about 0.12 USD in total. The kept run: 3 model turns, `answered`, 7 citations.
- `make check`: exit 0, 808 backend tests and 188 frontend tests passed, total coverage 100.00%.
- Sabotage: emitting a citation where it arrives turned `test_each_citation_follows_the_text_it_cites` red; restored.

## Next

- T5, the Assistant tab.
