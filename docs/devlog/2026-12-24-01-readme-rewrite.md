# 2026-12-24 · 01. The README, rewritten for a reader

**Goal:** a README that someone new understands in a minute, now that the app is live.

## What happened

- The author found the README hard to follow. It had grown one phase at a time: each phase added paragraphs of endpoints, error codes, settings and `.env` migration notes, so what the app does was buried under how each part behaves.
- The agent proposed a structure for a reader who opens the repository: what it is and the live address, what each screen does, how the data flows, the engineering decisions with their ADRs, how to run it, production, development. The author approved it.
- The first draft said SQLAlchemy, that `make check` runs everything CI runs, and that a weekly job runs on the server. Checked against the code before it was shown: the backend uses psycopg, CI runs more than `make check`, and the weekly timer is T14's. All three were corrected.

## Decisions

- The server's setup steps and the table of its secrets moved, unchanged, to `docs/server.md` and `docs/server.es.md`, since only someone building a server needs them.
- The per-endpoint detail, the error codes and the `ASSISTANT_*` settings left the README without a new reference page: the ADRs and `.env.example` already hold them, and a copy would drift.
- The notes on which lines a `.env` copied before each phase lacks became one line: compare `.env` with `.env.example` after pulling.

## Verification

- `make check`: exit 0 (1163 backend tests, 283 frontend tests).
- Every relative link in the two READMEs and the two server pages resolves to a file.

## Next

- T12 or T14, the author's choice.
