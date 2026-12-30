# Development log

This project is built in working sessions with an AI coding agent (Claude Code). Each session leaves one entry here, in order, so the way the project was built stays visible: what was asked, what the agent proposed, where the author corrected it, what was decided and how it was checked.

Entries are written with the `devlog` skill (`.claude/skills/devlog/`) at the end of each session, drafted by the agent and approved by the author. An entry is not rewritten later; a later entry corrects it.

## Index

| Date | Entry |
|---|---|
| 2026-10-26 | [01. Audit of the first MVP and agent setup](2026-10-26-01-audit-and-agent-setup.md) |
| 2026-10-26 | [02. Phase 0: foundation](2026-10-26-02-phase-0-foundation.md) |
| 2026-10-26 | [03. Phase 1: ingestion](2026-10-26-03-phase-1-ingestion.md) |
| 2026-10-27 | [01. Telemetry of the latest Grand Prix](2026-10-27-01-latest-grand-prix-telemetry.md) |
| 2026-10-27 | [02. Phase 2: clean model](2026-10-27-02-phase-2-clean-model.md) |
| 2026-10-29 | [01. Phase 3: replay API](2026-10-29-01-phase-3-replay-api.md) |
| 2026-11-05 | [01. Quality gates for agent-written code](2026-11-05-01-quality-gates.md) |
| 2026-11-05 | [02. Domain mutants](2026-11-05-02-domain-mutants.md) |
| 2026-11-05 | [03. Phase 3: replay screen](2026-11-05-03-phase-3-replay-screen.md) |
| 2026-11-10 | [01. A viewer stops their replay](2026-11-10-01-stop-replay.md) |
| 2026-11-10 | [02. Seek to a lap](2026-11-10-02-seek-to-a-lap.md) |
| 2026-11-12 | [01. Compact a seek's catch-up](2026-11-12-01-compact-seek-catch-up.md) |
| 2026-11-12 | [02. Phase 4 predictive engine](2026-11-12-02-phase-4-predictive-engine.md) |
| 2026-11-15 | [01. Pit loss and request tracing](2026-11-15-01-pit-loss-and-request-tracing.md) |
| 2026-11-16 | [01. Edge limits and strategy simulation](2026-11-16-01-edge-limits-and-strategy-simulation.md) |
| 2026-11-18 | [01. Phase 5: the simulator API and screen](2026-11-18-01-phase-5-simulator-api-and-screen.md) |
| 2026-11-22 | [01. Phase 6: intent and spec](2026-11-22-01-phase-6-intent-and-spec.md) |
| 2026-11-23 | [01. Phase 6: design of the assistant](2026-11-23-01-phase-6-design.md) |
| 2026-11-23 | [02. Phase 6: the plan](2026-11-23-02-phase-6-plan.md) |
| 2026-11-25 | [01. Phase 6: the answer's contract and the tool loop](2026-11-25-01-phase-6-answer-loop.md) |
| 2026-11-25 | [02. Phase 6: the first data tools](2026-11-25-02-phase-6-first-data-tools.md) |
| 2026-11-25 | [03. Phase 6: the assistant's HTTP contract](2026-11-25-03-phase-6-assistant-http.md) |
| 2026-11-26 | [01. Phase 6: the Anthropic adapter, before its recording](2026-11-26-01-phase-6-anthropic-adapter.md) |
| 2026-11-30 | [01. Phase 6: the recorded answer closes T4](2026-11-30-01-phase-6-recorded-answer.md) |
| 2026-11-30 | [02. Phase 6: the Assistant tab](2026-11-30-02-phase-6-assistant-tab.md) |
| 2026-11-30 | [03. Phase 6: lap times, race control, weather and what-if simulations](2026-11-30-03-phase-6-what-if-tools.md) |
| 2026-11-30 | [04. Phase 6: the regulations' manifest and make ingest-rules](2026-11-30-04-phase-6-rules-manifest.md) |
| 2026-12-02 | [01. Phase 6: splitting an edition into its numbered rules](2026-12-02-01-phase-6-rules-split.md) |
| 2026-12-07 | [01. Phase 6: the rule store and the embedding sweep](2026-12-07-01-phase-6-rule-store.md) |
| 2026-12-07 | [02. Phase 6: the Voyage embedder and make embed](2026-12-07-02-phase-6-voyage-embedder.md) |
| 2026-12-07 | [03. Phase 6: search_rules and the cited article](2026-12-07-03-phase-6-search-rules.md) |
| 2026-12-08 | [01. Phase 6: the budget and concurrent answers](2026-12-08-01-phase-6-budget.md) |
| 2026-12-10 | [01. Phase 6: the answers' edge and the answer log](2026-12-10-01-phase-6-edge-and-answer-log.md) |
| 2026-12-10 | [02. The replay's strategy panel opens the Simulator and the Assistant](2026-12-10-02-replay-strategy-links.md) |
| 2026-12-10 | [03. Phase 6: refusals and the paused state in the tab](2026-12-10-03-phase-6-refusals-and-paused.md) |
| 2026-12-10 | [04. Phase 6: Checkpoint C, a key in the log and the missing grid](2026-12-10-04-checkpoint-c-and-two-fixes.md) |
| 2026-12-11 | [01. Phase 6 T15: the golden questions and the first eval run](2026-12-11-01-phase-6-golden-questions.md) |
| 2026-12-13 | [01. Phase 6 closes: the seasons held, tool-turn text, readable results](2026-12-13-01-phase-6-closes.md) |
| 2026-12-13 | [02. The expiry tests wait on the Redis clock](2026-12-13-02-expiry-tests-wait-on-redis-clock.md) |
| 2026-12-14 | [01. Phase 7: intent and spec](2026-12-14-01-phase-7-intent-and-spec.md) |
| 2026-12-14 | [02. Phase 7: design, the first full load and the plan](2026-12-14-02-phase-7-design.md) |
| 2026-12-14 | [03. Phase 7 T1: the virtual safety car's 2026 wording](2026-12-14-03-vsc-wording.md) |
| 2026-12-14 | [04. Phase 7 T2: what the rows of 2023 to 2026 mean](2026-12-14-04-transform-real-rows.md) |
| 2026-12-14 | [05. Phase 7 T3: the regulations of 2023](2026-12-14-05-rules-2023.md) |
| 2026-12-16 | [01. Phase 7 T4: make refresh and make rebuild](2026-12-16-01-refresh.md) |
| 2026-12-16 | [02. Phase 7 checkpoint A and T5: the assistant's own Redis](2026-12-16-02-assistant-redis.md) |
| 2026-12-17 | [01. Phase 7 T6: Caddy in front, real_ip in nginx](2026-12-17-01-caddy-real-ip.md) |
| 2026-12-17 | [02. Phase 7 T7: the production compose file, tested in CI](2026-12-17-02-compose-prod.md) |
| 2026-12-22 | [01. Phase 7 T8: images by SHA in GitHub Container Registry](2026-12-22-01-images-by-sha.md) |
| 2026-12-22 | [02. The image push to GHCR, one image at a time](2026-12-22-02-ghcr-sequential-push.md) |
| 2026-12-22 | [03. The GHCR push, traced to its cause](2026-12-22-03-ghcr-push-root-cause.md) |
| 2026-12-22 | [04. Phase 7 T9: the deploy script and its rollback](2026-12-22-04-deploy-script.md) |
| 2026-12-23 | [01. Phase 7 T10: the server](2026-12-23-01-the-server.md) |
| 2026-12-23 | [02. The runner's port 443](2026-12-23-02-runner-port-443.md) |
| 2026-12-23 | [03. Phase 7 T11: deploy on merge](2026-12-23-03-deploy-on-merge.md) |
| 2026-12-23 | [04. The deploy key's line endings](2026-12-23-04-deploy-key-line-endings.md) |
| 2026-12-23 | [05. The first deploy's TLS failure](2026-12-23-05-first-deploy-tls-failure.md) |
| 2026-12-23 | [06. Checkpoint C: live by a merge](2026-12-23-06-checkpoint-c.md) |
| 2026-12-24 | [01. The README, rewritten for a reader](2026-12-24-01-readme-rewrite.md) |
| 2026-12-24 | [02. Phase 7 T12: Alloy and the dashboards](2026-12-24-02-alloy-and-dashboards.md) |
| 2026-12-24 | [03. T12 on the live host](2026-12-24-03-t12-on-the-live-host.md) |
| 2026-12-24 | [04. Phase 7 T13: alerts and the uptime check](2026-12-24-04-alerts-and-uptime.md) |
| 2026-12-26 | [01. T13 on the live host, a container memory rule, and a check of the rules](2026-12-26-01-container-memory-and-rules-check.md) |
| 2026-12-27 | [01. The container memory rule reads anonymous memory](2026-12-27-01-container-memory-reads-anonymous-memory.md) |
| 2026-12-27 | [02. Phase 7 T14: the weekly timer and the refresh's alerts](2026-12-27-02-refresh-timer.md) |
| 2026-12-27 | [03. Phase 7 T14: the first full load on the server](2026-12-27-03-first-full-load.md) |
| 2026-12-28 | [01. Phase 7: checkpoint D and the phase closed](2026-12-28-01-checkpoint-d-and-phase-7-closed.md) |
| 2026-12-28 | [02. Pit stops from the out-laps (#89)](2026-12-28-02-pit-stops-from-out-laps.md) |
| 2026-12-29 | [01. The assistant's stops from the out-laps (#94)](2026-12-29-01-driver-strategy-stops-from-out-laps.md) |
| 2026-12-29 | [02. Every loaded season calibrated by the refresh and the deploy (#93)](2026-12-29-02-calibrate-every-loaded-season.md) |
| 2026-12-29 | [03. A usage guide: a tour per screen, a Help tab and term hints](2026-12-29-03-usage-guide.md) |
| 2026-12-29 | [04. The vite and parse5 advisories](2026-12-29-04-vite-parse5-advisories.md) |

## Template

File name: `YYYY-MM-DD-NN-<slug>.md`, where `NN` is the session number that day.

```markdown
# YYYY-MM-DD · NN. <Title>

**Goal:** one sentence.

## What happened

Short, in order: what was asked, what the agent did, what came out.

## Decisions

- <Decision>: why. Link the ADR if there is one.

## Corrections and redirections

- The agent proposed <X>. The author chose <Y>, because <reason>.

## Verification

- `<command>`: <result>. Or: not run, because <reason>.

## Next

- The first thing the next session does.
```

Sections with nothing to say are omitted.
