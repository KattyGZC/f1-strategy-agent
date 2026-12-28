# 2026-12-28 · 01. Phase 7: checkpoint D and the phase closed

**Goal:** check every success criterion of the phase 7 spec on the live address, then close the phase.

## What happened

- The agent checked the twelve criteria against the live server, Grafana Cloud and CI, and presented a table of evidence. The author approved it with two items open: the first scheduled refresh, due on Monday 12:00 UTC, and the hosting bill.
- The author read the bill on DigitalOcean and shared it: 1.73 USD of usage for December, on a server created on 2026-12-23, a pace of about 12 USD a month.
- The timer ran on Monday at 12:00:05 UTC and closed the last criterion.
- The Simulator opens on the first race of its list, 2023 Bahrain, one of the seven races without a pit loss. It was added to [#89](https://github.com/KattyGZC/f1-strategy-agent/issues/89): the screen should open on a race that can simulate a stop.
- T15: the READMEs describe the loaded server and the weekly refresh, `AGENTS.md` moves phase 7 to Done with no phase next, and the spec is closed.

## Decisions

- Criteria 2 (rollback) and 6 (uptime alert) were accepted on earlier evidence instead of breaking production again: `make deploy-check` runs the rollback on every push to `main` (checkpoint C), and the backend was stopped on the server on 2026-12-25, with the email about 3 minutes later.
- No next phase is planned. Work continues from the open issues.

## Verification

| # | Criterion | Evidence |
|---|---|---|
| 1 | A merge is live within 15 minutes | [#90](https://github.com/KattyGZC/f1-strategy-agent/pull/90) merged 00:26:23 UTC, deploy done 00:32:04; `/api/health` reports `41a3edc` |
| 2 | A failed smoke test rolls back on its own | `make deploy-check` on every push to `main` (checkpoint C) |
| 3 | HTTPS that renews; HTTP redirects | HTTP answers 308 to https; Let's Encrypt certificate, valid to 2027-03-24, renewed by Caddy |
| 4 | Replay, simulator and assistant for a race of each season | [Devlog 2026-12-27-03](2026-12-27-03-first-full-load.md) through the API; in the browser, a 60x replay of Abu Dhabi 2026, a one-stop simulation of Spain 2023, and the Assistant tab available |
| 5 | The weekly job runs in order; a failure alerts | Timer at 12:00:05 UTC: every step succeeded, `refresh: done: seasons 2026 to 2026 in 76 s`; the three refresh rules are inactive |
| 6 | An outage alerts within 5 minutes | Backend stopped on 2026-12-25: email about 3 minutes in ([devlog 2026-12-26-01](2026-12-26-01-container-memory-and-rules-check.md)) |
| 7 | Lines found by request id; the dashboards | Request `f8864848…` found in Loki; the production dashboard has request rate, server errors, p90 latency, spend per day |
| 8 | Visitors behind one proxy are limited apart | CI on the merge: `make edge-check STACK=prod`, "edge checks passed" |
| 9 | The spend survives a Redis restart and a deploy | 0.476265 USD for the day and the month, read after the deploy recreated the assistant's Redis (uptime 204 s); Grafana's panel shows the same |
| 10 | Only 22, 80 and 443 | Listeners on the server, IPv4 and IPv6; `ufw` denies the rest |
| 11 | The rebuild restores every season on an empty server | 7584 s; all 2642 raw responses were fetched after the rebuild started |
| 12 | Hosting at most 12 USD a month | DigitalOcean: 1.73 USD in about 4.4 days, about 12 USD a month |

- `make check`: exit 0 (backend 1163 tests, 100% coverage; frontend 283; the compose, release, Alloy and Grafana checks).

## Next

- [#89](https://github.com/KattyGZC/f1-strategy-agent/issues/89), the races without a pit loss, then the backlog the author picks.
