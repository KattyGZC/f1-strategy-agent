# 2026-12-07 · 03. Phase 6: search_rules and the cited article

**Goal:** T11 of the phase 6 plan: the assistant searches the regulations in force on the day of a race and cites each article, and checkpoint B runs against the real model.

## What happened

- After PR #42 was merged, the agent planned T11 and, before writing code, measured the threshold the plan leaves open: 14 questions embedded (about 150 tokens) and ranked against 2024 Issue 7. Relevant ones in English and Spanish found their article first, scoring 0.51 to 0.67; unrelated ones scored 0.20 to 0.33.
- The agent put four decisions to the author: `RULES_MIN_SCORE` 0.40, `RULES_QUERY_TIMEOUT_S` 10 and `RULES_QUERY_MAX_ATTEMPTS` 2 for the question's embedding during an answer, an article id that carries its part, and `VOYAGE_API_KEY` required by an enabled assistant. The author approved all four and kept the session's margin for checkpoint B.
- `EXPLAIN` showed the planner ranking one edition exactly today; the query makes that hold as the table grows, since a filtered approximate scan can return fewer than `RULES_TOP_K` rows.
- A first `make mutation` left 4 survivors: a race whose UTC day differs from the local one was untested, and `excerpt` had a case that gave an empty excerpt. Both fixed; the second run had none.

## Decisions

- The edition in force comes from the committed manifest, not from what was embedded, so a missing `make embed` ends the answer with an error that names it instead of searching an earlier edition in silence.
- The model reads a rule whole; the panel shows an excerpt and links the FIA's PDF at its page, as ADR 0024 allows.
- The model writes the query in English, the regulations' language, whatever the question's.

## Corrections and redirections

- Checkpoint B's first run ended with `internal_error` before reaching the model: `search_rules` had no description. The test that guarded descriptions listed the tools "offered today" by hand; it now requires every `ToolName`, and the unreachable error path was removed.
- The second run answered from race control only. The spec names this exact question as one answered by crossing race control with the regulations, so the prompt now asks for both when a question asks why race control did something. The third run did. One run is not proof; T15's golden questions are.

## Verification

- `make check`: exit 0; backend 993 tests, 100% coverage; frontend 253 tests.
- `make mutation`: exit 0; 2658 killed, 2 timeouts, 0 survivors.
- Checkpoint B: 7 cited `race_control` rows and articles 55.3 and 55.4 of 2024 Issue 6 V2, the edition in force on 2024-05-05; the stored PDF holds them at pages 60 and 61, as linked.
- Sabotage, restored: no tie-break, no minimum score and the latest edition instead of the one in force turned 1, 2 and 5 tests red.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP.

## Next

- Merge PR #43 after CI, then T12: the budget and concurrent answers. The question's embedding is not in the budget; at about 10 tokens it is negligible, and T12 should say so.
