# 2026-12-07 · 01. Phase 6: the rule store and the embedding sweep

**Goal:** T9 of the phase 6 plan: the chunks of each edition stored in PostgreSQL with their embeddings, kept current by a reconciling sweep.

## What happened

- The author asked for the next step; the agent named T9, the one the last entry left next, with T12 also unblocked.
- The plan's "ask first" on migration `r0006` was put to the author with the proposed schema. The agent pointed out that ADR 0024 keys a chunk by edition and article number, while T8 splits a long rule into parts; the key became edition, number and part. The author approved it.
- The sweep splits an edition again only when its manifest entry or `CHUNKER_VERSION` changed; a chunk whose content hash is unchanged keeps its vector; vectors are saved per batch, guarded by the hash they were computed from.
- During `make check`, ruff flagged the pending predicate built by string concatenation. The fix simplified the design: `stored()` returns only the edition and its chunker version, and the sweep always asks for pending chunks, which is empty on a rerun.

## Decisions

- `make embed` and the `EMBEDDING_*` settings moved from T9 to T10: without the Voyage adapter the CLI has no embedder to run. Recorded in the plan.
- What is embedded and hashed is the chunk's title over its text, so a rule reads with its subject ([ADR 0024](../adr/0024-regulations-by-edition-embedded-in-pgvector.md), dated note).
- No pgvector Python package: vectors are written in pgvector's text form, and T9 reads none back.
- A vector further than 1e-3 from length 1 is refused, since inner product ranks as cosine only on unit vectors.

## Corrections and redirections

- The self-grade caught two comments that stated unproven facts (Voyage's float32 precision, "a few hundred pages"); both were rewritten. It also asked for a test of the index's distance operator, which was added.
- The agent's first report used an `embedded` outcome for an edition with 0 chunks embedded; replaced by a `split` flag and a count.

## Verification

- `make check`: exit 0; backend 940 tests, 99.97% coverage; frontend 251 tests.
- `make mutation`: exit 0; 2609 killed, 2 timeouts, 0 survivors.
- Sabotage, restored with `cp`: the hash guard on save, the vector kept on upsert, the delete of gone chunks and the split decision each turned the expected tests red.
- `self-grade`: all applicable rows A. `tech-audit`: SHIP.
- `test_an_idle_replay_expires_and_frees_its_place` failed once in a loaded run and passed 5 of 5 alone; unrelated, reported in the PR.

## Next

- Merge PR #40 after CI, then T10: the Voyage adapter and `make embed` (the first real run spends cents; ask first).
