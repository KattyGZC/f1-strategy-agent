# 2026-12-14 · 01. Phase 7: intent and spec

**Goal:** write the phase 7 spec from the choices the author made on 2026-12-13, before any design or code.

## What happened

- The author asked for the next step. Phase 6 and #41 were closed, so the next step was opening phase 7 the way phase 6 was opened: intent and spec first.
- The hosting choices (a VPS running the same compose, a subdomain of a domain Jael owns, every season from 2023 plus a weekly refresh, no staging, observability without tracing, three fixes before going public) were settled on 2026-12-13 and not reopened.
- The agent asked about the three things the spec still needed, each with a proposal, and the author took all three.
- The agent wrote `docs/specs/phase-7-production.md` and the author approved it.

## Decisions

- No login: the demo is public, protected by the edge limits (ADR 0016) and the assistant's budget (ADR 0022). This settles what the phase 6 spec deferred to phase 7.
- Logs, metrics and alerts go to Grafana Cloud's free tier through Alloy, so they do not use the 4 GB host's memory.
- No backups: every stored fact is derived from OpenF1 and the FIA, so recovery is `make rebuild` from the sources, run once on the server and timed. Losing the month's spend with the server is accepted; the answer log lines live in Grafana Cloud.
- Secrets come from GitHub Secrets, a deviation from ADR 0003 that the hosting ADR will record.
- The VPS needs a kernel that mongod 8 accepts, the same constraint that pins CI to `ubuntu-22.04`.

## Verification

- Docs only. `make check` was not run; `make fast-check` runs from the hook before the commit.

## Next

- Session 2, design: the hosting ADR and the spec's seven open questions (the TLS edge, where the weekly job runs, the budget ledger's persistence, memory on 4 GB, the uptime service, where alerts arrive, the VPS provider and region).
