# 2026-12-07 · 02. Phase 6: the Voyage embedder and make embed

**Goal:** T10 of the phase 6 plan: a real embedder behind T9's sweep, and `make embed YEAR=...` run against Voyage AI.

## What happened

- The author merged PR #40 and authorized real calls for this session, with a margin of 1.50 USD.
- The agent checked the endpoint, batch limits, normalization, rate limits, price and error codes against Voyage's documentation before writing the adapter.
- The author had no Voyage account. They created one and put the key in `.env` themselves; it never went through the chat.
- Two answers were recorded for the adapter's tests: two synthetic texts (31 tokens) and an unknown model's 400. The FIA's text is not committed.
- The first `make embed YEAR=2024` failed with 429: an account without a payment method is held to 3 requests and 10K tokens per minute. The run stored the first edition's 237 chunks and embedded none; nothing was spent.
- After the author added a payment method, a first retry still got 429. The agent stopped retrying and asked the author to check the billing page and the key's organization; the next run passed.
- `make embed YEAR=2024` embedded 2381 chunks of 8 editions in about 2 minutes; the second run embedded nothing in 4 seconds.

## Decisions

- `truncation` is sent as false, so a text past the model's context fails instead of being embedded in part.
- The vectors are ordered by `index`, since the reference does not promise that `data` follows the order of `input`.
- The `query` input type waits for T11, the first task to embed a question.
- The batch size setting is capped at Voyage's 1000 texts per request, so a bad value fails at start, not mid-run.

## Corrections and redirections

- The adapter test expected Voyage's whole error detail, but the adapter cuts the body at 200 characters, as the OpenF1 and FIA adapters do. The test was wrong and now asserts the exact message.

## Verification

- `make check`: exit 0; backend 956 tests, 100% coverage; frontend 251 tests. An earlier run failed only on the flaky replay test (issue #41) while mutation ran alongside.
- `make mutation`: exit 0; 2609 killed, 2 timeouts, 0 survivors.
- A query for "When is the safety car deployed?" ranked 2024 Issue 7's 55.3 first, then four more rules of article 55.
- Sabotage, restored: the ordering by `index`, the model check and the key check each turned the expected test red.
- The key appears nowhere in the diff or the fixtures.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP.

## Next

- Merge PR #42 after CI, then T11: `search_rules`, the edition in force at a race, and the `article` source (checkpoint B, which spends cents; ask first).
