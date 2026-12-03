# 2026-12-02 · 01. Phase 6: splitting an edition into its numbered rules

**Goal:** T8 of the phase 6 plan: each stored edition of the Sporting Regulations becomes chunks with a number, a part, a title, a page and a text, ready for T9 to store and embed.

## What happened

- The author asked for the next step; the agent named T8 (T12 was also unblocked) and recommended it to close slice C in order. The author accepted.
- Before the code, the agent extracted the 22 editions of the manifest with `pypdf`, outside the repository, and ran throwaway parsers over them. The evidence shaped the design:
  - A sub-article number that a line wrap puts at the start of a line is often a reference ("10.1 which", "40.6, the following"). Accepting only a number that moves forward in its article and reads like a heading left no false cut in any edition.
  - 2026's B5.12 (VSC) and B5.13 (Safety Car) state when they are used before their first numbered rule, so text under a heading became a chunk with the heading's number.
  - Every page header ends in its "Issue N" line within 8 lines, though its wording differs between issues.
  - The editions that print numbers the reading cannot follow (2024 Issues 1 to 3, 2026 Iss 01 to 04) were never in force at a race, by the first race dates in OpenF1.
- `pypdf` got one owner, `adapters/pdf_text.py`; T9's `make embed` will call it.
- A first `make mutation` left 4 survivors in the reader: an initial title nobody read, a `""` versus `None` that changed nothing, and no test for a repeated number. The agent removed the title state (a rule takes the title of the rule before it) and added the tests; the same change made numbers start at 1, since a front-matter line such as "0.5 ..." could have opened a rule before article 1.
- A rule that a previous line ending in "Article" holds back was written, measured on the 22 editions, found to change nothing and removed.

## Decisions

- The appendices are left out of V1: their text is not numbered, and two of them hold the rules of later seasons. The agent offered three options with that one recommended; the author chose it. 2026's definitions are lost with them.
- A rule past 3000 characters is split at its points into parts that keep its number; a chunk is keyed by edition, number and part.
- Struck-through text is indexed with the rest, since `pypdf` cannot tell it apart. Recorded as a known limit in [ADR 0024](../adr/0024-regulations-by-edition-embedded-in-pgvector.md), with the other reading rules (dated note).

## Corrections and redirections

- The self-grade caught a pattern with backtracking (flagged by the editor), a mutable list in a frozen dataclass, an approximate count in the ADR note, and [ADR 0010](../adr/0010-quality-gates.md)'s owner list missing anthropic as well as pypdf. All fixed before the commits.

## Verification

- `make check`: exit 0; backend 918 tests, 100% coverage; frontend 251 tests.
- `make mutation`: exit 0; 2609 killed, 2 timeouts, 0 survivors.
- Sabotage: `>` to `!=` in the forward check turned 2 tests red; `>` to `>=` on the length limit turned `test_a_rule_of_exactly_the_limit_is_one_chunk` red; restored with `cp` both times.
- The final splitter over the 22 editions: numbers strictly in order in all of them; the editions in force read every article, 2024's and 2025's ending at 64.1 and 2026's at B11.8.5.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP.

## Next

- Merge the pull request after CI, then T9: migration `r0006` (ask first), the rule store and `make embed` with a fake embedder.
