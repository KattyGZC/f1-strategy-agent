# Plan: Phase 6, the assistant (V1)

- Status: draft, 2026-11-23
- Source: [the phase 6 spec](phase-6-assistant.md) and [ADR 0021](../adr/0021-the-assistant-is-a-bounded-tool-loop-behind-one-port.md) to [ADR 0024](../adr/0024-regulations-by-edition-embedded-in-pgvector.md), which bind where this plan differs.
- Each task is one pull request, planned again in the session that starts it (owner check, evidence). A box is ticked in the pull request that closes it.

## Overview

The phase is cut into vertical slices. The first one answers a fact question end to end, from the tab to the model and back, so the riskiest pieces (the tool loop, the provider's streamed citations, the SSE route) meet early. Each later slice adds one kind of question or one guarantee: what if, rules, limits and budget, refusals and the paused state. The golden questions close the phase.

## Dependency graph

```
T1 contract and loop ── T2 first data tools
T1 ── T3 HTTP and settings
T1 ── T4 Anthropic adapter
T3 + T4 ── T5 the tab ── checkpoint A
T2 + T5 ── T6 what-if and the remaining data tools

T7 manifest and ingest-rules ── T8 splitter ── T9 rule store and embed sweep ── T10 Voyage adapter
T5 + T10 ── T11 search_rules ── checkpoint B

T3 + T4 ── T12 budget and concurrency ── T13 edge and the answer log
T5 + T12 ── T14 refusals and the paused state ── checkpoint C

T1 to T14 ── T15 golden questions and the eval ── T16 close the phase
```

T7 to T10 depend on no other task and can run in parallel with slice A and B.

## Tasks

### Slice A: a fact question, end to end

#### T1. The answer's contract and the tool loop

- [x] `domain/assistant.py`: the closed sets `ToolName`, `AnswerEventKind`, `StepStatus`, `DeclineReason`, the answer outcomes and error codes, the `row` source and the answer events, as frozen dataclasses (ADR 0023), and the ledger that numbers citations. The `article` source joins in T11 and the `simulation` source in T6, where their fields are built and tested.
- [x] `application/assistant.py`: the `LanguageModel` and tool ports and the bounded loop of ADR 0021, against a scripted fake model. Limits come in as values: tool rounds, output tokens per turn (a `max_tokens` stop), the answer's timeout through a passed-in timer. Tool inputs are validated by each tool's adapter, which answers `Rejected`; the loop never imports Pydantic.
- [x] Tests: an answer that ends, each limit reached with its code, an invalid tool input (`rejected`, counts as a round), a failing tool (`failed`), an empty result (`empty`), `decline_question`, a citation outside the ledger dropped, a stop reason the loop does not know.

Verification: `make check`, `make mutation` (no surviving domain mutant). Files: 2 source, 2 test. Size M. Depends on nothing.

#### T2. The first data tools: `find_races`, `race_results`, `driver_strategy`

- [x] One Pydantic input model per tool; its JSON schema is the tool's `input_schema`.
- [x] Our own queries in a `READ ONLY` transaction; a `session_key` the clean model lacks is an error result; results capped by `ASSISTANT_TOOL_MAX_ROWS` with a truncation notice (`Found.omitted_rows`; T4 writes the notice).
- [x] Each row becomes a `row` source with its key (`row:<table>:<session_key>:<key...>`); a race of `find_races` is a `session` row (ADR 0025).
- [x] Testcontainers tests on a synthetic race, including a write attempted inside the read-only transaction being refused.

Verification: `make check`. Files: `adapters/assistant_tools.py`, the reads in `adapters/clean_store.py`, their test. Size M. Depends on T1.

#### T3. Settings and the HTTP contract

- [x] Settings: `ASSISTANT_ENABLED` (required) and `ASSISTANT_QUESTION_MAX_CHARS`, the two T3 reads; `.env.example` lists them. The keys, the model's settings, the answer's limits and the check on the SDK timeout move to T4, which builds the answer they configure; the budget's to T12. Until T4, an enabled assistant refuses to start, naming the missing adapter.
- [x] `ErrorCode` gains the assistant's codes (ADR 0023).
- [x] `GET /api/assistant` (`available` or `disabled`, the 4 suggestions defined in `adapters/assistant_suggestions.py`) and `POST /api/answers` as SSE of typed events, the task cancelled when the browser disconnects. The `decline_question` tool, which offers a suggestion by id.
- [x] Route tests with the fake model: event order, the errors before the stream, 503 `assistant_disabled`, the request id; `make openapi` regenerates the client.

Verification: `make check` with no credentials. Files: `adapters/settings.py`, `adapters/http/errors.py`, `adapters/http/assistant.py`, `adapters/http/services.py`, `adapters/assistant_suggestions.py`, the decline in `adapters/assistant_tools.py`, tests. Size M. Depends on T1.

#### T4. The Anthropic adapter

- [x] Add `anthropic` (approved in ADR 0021); `adapters/language_model.py` is its only importer, with an import-linter contract.
- [x] Map a streamed turn to the port's events: text deltas, `citations_delta` with `search_result_location`, tool calls, the stop reason and the usage (input, cache write, cache read, output).
- [x] Tool results as `search_result` blocks with citations on; `cache_control` on tools, system and the last input block; the model, `max_tokens`, retries and timeout from settings.
- [x] Errors: the spend limit (both documented shapes), overloaded or failing after retries (`model_unavailable`), `refusal` (`model_refused`), any other 400 (`internal_error`). Unknown event types ignored.
- [x] Tests against recorded responses: one real answer's three turns, recorded by `tests/record_anthropic.py` (0.06 USD). An error inside a stream and the spend limits cannot be provoked, so their fixtures follow the documented shapes.
- [x] Settings moved from T3: the keys as `SecretStr` required only when enabled, `ASSISTANT_MODEL`, `ASSISTANT_MAX_OUTPUT_TOKENS`, `ASSISTANT_MODEL_MAX_RETRIES`, `ASSISTANT_MODEL_TIMEOUT_S`, `ASSISTANT_ANSWER_TIMEOUT_S`, `ASSISTANT_MAX_TOOL_ROUNDS`, `ASSISTANT_TOOL_MAX_ROWS`, and `ASSISTANT_MODEL_EFFORT` (ADR 0021, the turn's record); they refuse an SDK timeout that is not below the answer's (ADR 0021). `services.py` builds the answer with T2's tools when enabled, in place of T3's refusal to start.

Verification: `make check` with no credentials. Files: `adapters/language_model.py`, `adapters/settings.py`, `adapters/http/services.py`, the recordings under `tests/fixtures/`, its test, `pyproject.toml`, `uv.lock`. Size M. Depends on T1. Highest provider risk: if the citations do not arrive as ADR 0021 quotes, ADR 0021 is revisited here, before the tab relies on them.

#### T5. The Assistant tab

- [x] A tab in the URL (ADR 0018): the suggestions, a question box with its length limit, the steps as they arrive, the prose rendered as paragraphs, bullets and bold by our own parser, never HTML (ADR 0022).
- [x] Citation markers open a panel that shows a `row` source; an `error` event shows its message; one line says the question is sent to the providers and stored nowhere.
- [x] Vitest: streaming text, steps, citations, each error code, text that looks like HTML or a link staying plain.

Verification: `make check`. Files: `frontend/src/assistant/` (3 to 5 files), `ScreenTabs.tsx`, `screens.ts`. Size M. Depends on T3 (generated types) and T4 (the event shapes it renders).

**Checkpoint A.** `make check` exits 0. With the stack up and a key set, a fact question about a 2024 race is answered in the tab with its steps and a citation that opens its row. **Ask first:** this spends cents. Review with the author.

### Slice B: what if, and the rest of the data

#### T6. `lap_times`, `race_control`, `weather`, `simulate_strategies`

- [x] The three row tools with their bounds (lap range, category, readings every 10 minutes, at most 30).
- [x] `simulate_strategies` calls the phase 5 use case with the body of `POST /api/simulations`, and returns one `simulation` source; the panel shows it.
- [x] Tests as in T2, and a simulation the race cannot run coming back as the simulator's own rejection.

Verification: `make check`. Files: the tools module, its test, the panel. Size M. Depends on T2 and T5.

### Slice C: the regulations

#### T7. The manifest and `make ingest-rules`

- [x] Before the code: extract the text of one 2024 and one 2026 edition with `pypdf` locally, not committed, and confirm the two numbering formats of ADR 0024.
- [x] `adapters/rules_manifest.json`: every edition in force at a race of the clean model, with URL, date, issue, revision and SHA-256, written by hand from the FIA's listing.
- [x] `make ingest-rules YEAR=...` downloads what the raw store lacks, checks the hash (a mismatch fails the run and names the edition) and stores the bytes, one document per edition.
- [x] Tests: the manifest's schema, a resumed run, a hash that differs.

Verification: `make check`, then `make ingest-rules YEAR=2024` on the local stack. Files: the manifest, `raw_store.py`, `cli.py`, an application module, tests, `Makefile`. Size M. Depends on nothing.

#### T8. Splitting an edition into articles

- [x] `domain/rules.py`: one parser per numbering format, one chunk per numbered sub-article with its number, title, page and text; a long article split at its points.
- [x] `pypdf` added (approved in ADR 0024) and used by the CLI only. Its owner is `adapters/pdf_text.py`; T10's `make embed` is the CLI that calls it.
- [x] Tests on synthetic text in both formats; hypothesis properties: no text lost, numbers in order.

Verification: `make check`, `make mutation`. Files: `domain/rules.py`, its test, the CLI's extraction, `pyproject.toml`, `uv.lock`. Size M. Depends on T7.

#### T9. The rule store and `make embed`

- [x] **Ask first:** migration `r0006` with `rule_edition` and `rule_chunk`, `embedding vector(1024)` and an HNSW index with `vector_ip_ops`. Approved 2026-12-07, keyed by edition, number and part.
- [x] `adapters/rule_store.py` and an embedder port; `application/embedding.py` is the reconciling sweep (content hash, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION`, `CHUNKER_VERSION`).
- [x] Tests on pgvector in a container with a fake embedder: a rerun embeds nothing, a changed chunk only that one.
- `make embed` and the `EMBEDDING_*` settings moved to T10: the CLI has no embedder to run until the Voyage adapter exists. `adapters/pdf_text.py` reads a stored edition's pages for it.

Verification: `make check`, `make mutation`. Files: the migration, the store, the use case, the stored edition's pages, tests. Size M. Depends on T8.

#### T10. The Voyage adapter

- [x] `adapters/embeddings.py` calls the embeddings endpoint with `httpx2`, checked against Voyage's API reference when written; `input_type` `document`, batch limits, its own rate limit, retries on 429 and 5xx only, a timeout. The `query` input type joins in T11, which is the first to embed a question.
- [x] Tests against recorded responses (`tests/record_voyage.py`).
- [x] `make embed YEAR=...` in the CLI and the `Makefile`, with the settings `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION` and the batch size, in `.env.example` and the READMEs (moved from T9).
- [x] **Ask first:** the first real `make embed YEAR=2024` spends cents. Approved 2026-12-07 with a margin of 1.50 USD.

Verification: `make check`, then `make embed YEAR=2024` twice, the second embedding nothing. Files: the adapter, its test, settings, the CLI, the `Makefile`, the READMEs. Size M. Depends on T9.

#### T11. `search_rules`

- [x] The edition in force at a race as a pure function: the race's own season, latest date on or before `date_start`, ties by issue then revision; none before the season's first issue.
- [x] Ranking by distance in one edition, `RULES_MIN_SCORE`, `RULES_TOP_K`; nothing passing means the tool says no article matches. Approved 2026-12-07: `RULES_MIN_SCORE` 0.40, and the question's embedding bounded by `RULES_QUERY_TIMEOUT_S` (10) and `RULES_QUERY_MAX_ATTEMPTS` (2).
- [x] The `article` source with an excerpt capped by `RULES_EXCERPT_MAX_CHARS` and the FIA's URL at `#page=N`; the panel shows it.
- [x] Tests: next season's issue published during this one is not chosen, the two issues of 2024's Issue 6, an empty retrieval.

Verification: `make check`, `make mutation`. Files: `domain/rules.py`, the tools module, the panel, tests. Size M. Depends on T1, T5, T10.

**Checkpoint B.** "Why was there a safety car" on a 2024 race is answered with a `race_control` row and an article of the edition in force that day. **Ask first:** cents. Review with the author.

### Slice D: limits, budget and refusals

#### T12. The budget and concurrent answers

- [x] Settings: `ASSISTANT_MAX_CONCURRENT`, the daily and monthly budgets, `ASSISTANT_ANSWER_RESERVE_USD` and the four prices (ADR 0022).
- [x] A Redis adapter: concurrent answers counted across instances (`assistant_busy`); the reservation in integer micro-dollars against the UTC day and month, undone when it would pass either; replaced by the real cost when the answer ends, for any reason; the provider's limit sets a pause flag until the end of the month. Approved 2026-12-08: a place in the count expires, so a dead process frees it, and an answer stopped inside a model turn is charged at least its reservation (ADR 0022).
- [x] `GET /api/assistant` answers `paused` with `resumes_at`; `POST /api/answers` answers 503 `assistant_paused`.
- [x] Tests with a fixed clock: a day's limit, a month's limit, the turn of a day and of a month, two answers reserving at once, the reservation released after an error.

Verification: `make check`. Files: a budget module in application, its Redis adapter, the route, tests. Size M. Depends on T3 and T4.

#### T13. The edge and the answer log

- [x] nginx: the `answers` zone (6 per minute, burst 2), buffering off and a read timeout above `ASSISTANT_ANSWER_TIMEOUT_S`; `make edge-check` covers both.
- [x] One `answer` log line: request id, outcome or code, tools in order, rounds, the four token counts, cost and duration, the question's length and the first 12 hex of its SHA-256. A test asserts the question and the keys never appear.

Verification: `make check`, `make edge-check` on the stack. Files: `frontend/nginx.conf`, `infra/edge-check.sh`, the use case or route, tests. Size S. Depends on T12.

#### T14. Refusals and the paused state in the tab

- [x] The `declined` event shows the reason and offers its suggestion with one tap.
- [x] The `paused` state: a short notice and the recorded example replayed with its timing (spec, criterion 9). The `disabled` state: a short notice. In both, the replay and simulator tabs keep working.
- [x] A test parses the recorded example with the generated event types. Until T15 records the real one, the test uses a small hand-made recording, and T15 replaces it.

Verification: `make check`. Files: `frontend/src/assistant/`, `frontend/public/`. Size M. Depends on T5 and T12.

**Checkpoint C.** Each limit of success criterion 8 ends the answer with its own code on the local stack, and the tab shows the paused state with the budget set to zero. Review with the author.

### Slice E: the golden questions and the close

#### T15. The golden questions and `make assistant-eval`

- [x] About 20 questions: facts, what if and rules, out of scope, no relevant retrieval, English and Spanish. Each expected answer checked by hand against the clean model, with its `session_key`, drivers and laps recorded. 21 questions in `backend/tests/assistant_eval/questions.py`.
- [x] The suggestions of `GET /api/assistant` are among them.
- [x] `make assistant-eval` runs them against the real model and reports per question: citations, the numbers checked, calls of a data tool where there should be none, a tool's field name copied into the prose (T4's first recording did, "gap_to_leader_s: 6.153"), the time to the first step, the duration and the cost; and the p90 and the mean. It also counts the text of turns that went on to call tools.
- [x] **Ask first:** each run spends credits (about 2 USD at the spec's target). The results tune `RULES_MIN_SCORE` and `ASSISTANT_ANSWER_RESERVE_USD`, and changing a limit's value is also asked first. The run of 2026-12-11 cost 0.91 USD: `RULES_MIN_SCORE` stays at 0.40, the reserve goes to 0.30 (ADR 0022).
- [x] Record the example answer of T14: the Silverstone suggestion's answer of that run.
- [x] The run of 2026-12-11 met criteria 1 to 4, 6 and 7, not 5: the 2023 Monaco question called `find_races` twice before declining, because the model does not know which seasons the clean model holds. And 4 of 21 answers showed the text of a turn that went on to call tools, twice the model's own reasoning. Each gets its own pull request (the seasons the model is told; that text kept out of the answer), then one more run closes T15.
  - [x] The seasons the model is told: each answer reads the seasons that have a Race session, and the question goes after a line that names them; a read that fails fails the answer (ADR 0021).
  - [x] That text kept out of the answer: a `discard` event withdraws the text and citations of a turn that went on to call tools (ADR 0023); the eval grades only what follows the last one.
  - [x] One more run. The first run of 2026-12-13 (0.91 USD) met criteria 1 to 7, and no answer showed tool-turn text; one answer still copied column names ("lap_duration: 83.226"), so each column now reads as a label in words with its unit (ADR 0021). The second run of 2026-12-13 (0.89 USD) met criteria 1 to 7 with no column name and no tool-turn text in any answer; its five numbers marked for review were checked by hand and are right.

Verification: `make check` stays free of credentials; one eval run meets success criteria 1 to 7. Files: the questions, the eval command, `Makefile`, the recording. Size M. Depends on T1 to T14.

#### T16. Close the phase

- [ ] `README.md` and `README.es.md` describe the assistant and its commands; `AGENTS.md` moves phase 6 to Done and lists the new paths; the spec's status is closed.

Verification: `make check`. Size S. Depends on T15.

## Before the first live call

- The author sets the workspace's spend limit to 25 USD in the Claude Console (ADR 0022), and creates the Anthropic and Voyage keys, kept in `.env` only.

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Streamed citations on `search_result` blocks do not behave as documented | High: ADR 0021 rests on them | T4 comes before the tab, with recorded responses; a mismatch reopens ADR 0021 then. Checked in T4: they work; only their order differs, handled in the adapter |
| The FIA's PDFs extract badly (margin column, page breaks inside an article) | Medium: wrong or merged article numbers | The extraction check opens T7; the splitter's properties catch lost text |
| Real cost per question above 0.10 USD | Medium: fewer questions a month | Caching from T4, result caps, the eval reports it; the reserve follows the measured maximum |
| The FIA objects to the private index | Low now | ADR 0024: only the manifest and `make embed` change |
| The answer's timeout and the SDK's timeout race each other | Medium: an answer ends with the wrong code | T3's settings refuse an SDK timeout not below the answer's |

## Open questions

- Which seasons the clean model holds when T7 starts decides the manifest's editions. It is checked then, on the local stack.
