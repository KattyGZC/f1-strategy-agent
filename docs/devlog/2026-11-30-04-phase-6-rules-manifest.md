# 2026-11-30 · 04. Phase 6: the regulations' manifest and make ingest-rules

**Goal:** T7 of the phase 6 plan: every FIA Sporting Regulations edition of 2024 to 2026 listed in a manifest and stored as received, verified by its hash.

## What happened

- The author asked for the next task; the agent named T7 (T12 was also unblocked) and the author said to start.
- Before the code, the agent read the FIA's listing, downloaded the 22 Sporting editions of 2024 to 2026 outside the repository, and extracted 2024 Issue 7 and 2026 Iss 09 with `pypdf`: both numbering formats are as ADR 0024 says. The listing also links the "2026 Sporting Regulations PU", left out.
- Two questions came out of the evidence, and the author answered both (below).
- httpx2 moved to a new owner, `adapters/http_client.py`, in its own commit; the OpenF1 and FIA adapters ask it for a client and a retried GET.
- The manifest's 22 entries were derived from the listing's file names and each hash computed on the downloaded PDF.

## Decisions

- The date that picks the edition in force is the issue's own, printed on the document, not the listing's "Published on", which can trail it (2026 Iss 06: 2026-04-28 vs 07.05.26) ([ADR 0024](../adr/0024-regulations-by-edition-embedded-in-pgvector.md), dated note).
- One owner for httpx2 rather than a second importer ([ADR 0010](../adr/0010-quality-gates.md), dated note).
- Editions are downloaded one at a time: a season has at most 9.

## Corrections and redirections

- The agent offered both choices with a recommendation each; the author chose the recommended ones.
- The agent's first `make mutation` failed: the new domain tests were not in mutmut's test selection, so two mutants had no tests. Added and run again.
- The tech audit found ADR 0010 still naming `openf1` as httpx2's owner, and the manifest written with CRLF; both fixed before the commits.

## Verification

- `make check`: exit 0; backend 882 tests, 100% coverage; frontend 251 tests.
- `make mutation`: exit 0; 2445 killed, 2 timeouts, 0 survivors.
- Sabotage: `!=` to `==` in `differs_from` turned 7 tests red; restored with `cp`.
- Local stack: `make ingest-rules YEAR=2024` fetched 8 editions, the rerun 0; the SHA-256 recomputed in MongoDB matched all 8.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP.

## Next

- Merge PR #38 after CI, then T8: splitting an edition into articles, skipping the table of contents and the page headers.
