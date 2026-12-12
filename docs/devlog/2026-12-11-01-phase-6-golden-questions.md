# 2026-12-11 · 01. Phase 6 T15: the golden questions and the first eval run

**Goal:** a golden set checked by hand, a command that runs it against the real model and grades it by code, and one paid run.

## What happened

- Before the code, two choices went to the author: what to do with text the model writes in a turn that goes on to call tools (T4's recording showed "Norris is usually #4; verify via results?" to the reader), and how to fit a run of about 2 USD into the 2 USD daily budget.
- The agent checked 21 questions on the 2024 clean model and recorded where each fact lives. They cover facts, what-ifs, rules, empty retrieval and out-of-scope questions, in English and Spanish. The sources were stints, results with the qualifying session's grid, laps, race control, weather, and Articles 6.4, 30.5 m), 55 and 57.
- `make assistant-eval` asks the questions through nginx one at a time, at the edge's pace. It reads each answer's log line by its request id and grades the answer by code:
  - outcome, mentioned facts and cited source kinds;
  - every number against the cited sources and the question;
  - tool field names in the prose, the language, an empty rules search, and data tools called before a decline.

  It measures the first step, the duration, the cost and the narration. `grade` regrades a saved run for free.
- A one-question run (0.05 USD) caught a grader fault: "mediums" and "hards". The full run of 21 questions cost 0.91 USD. Reading the answers showed two more faults, "twice" and clock times such as "15:30" read as lap times. All three were fixed and the same run regraded for free.
- Criteria 1 to 4, 6 and 7 were met:
  - first step p90 1.98 s, longest answer 21.5 s;
  - mean cost 0.043 USD, dearest 0.090;
  - 15 of 15 answers cited their sources, and both empty-retrieval questions said so.

  Five answers held numbers no cited source has. All were checked by hand and are right: derived values, a rule's 50% cut from its excerpt, and readings the model saw but did not cite.
- Criterion 5 was not met. "Who won the 2023 Monaco Grand Prix?" called `find_races` twice before declining, because the model is not told which seasons exist. Separately, 4 of 21 answers showed text from tool turns, twice the model's own reasoning ("No race named, so use season. Which season? Use latest...").

## Decisions

- Graders are code, not a model judge. A number code cannot place is marked for review by hand.
- The eval goes through the edge and reads the cost from the answer log, so it measures what a browser gets.
- `RULES_MIN_SCORE` stays at 0.40. The reserve goes from 0.75 to 0.30 ([ADR 0022](../adr/0022-the-assistants-threat-model-and-budget.md)).
- The paused tab now replays the run's Silverstone answer, which is real and has no narration.

## Corrections and redirections

- The agent proposed keeping tool-turn text out of the answer before T15. The author chose to measure it first. With the run's data, the author chose the fix, in its own pull request.
- For criterion 5, the author chose to tell the model the loaded seasons over accepting the lookup and editing the spec.
- The daily limit was raised to 5 USD for the run only. `.env` was backed up and restored byte for byte (`cmp`).

## Verification

- `make check`: exit 0. Backend 1114 tests at 100% coverage, frontend 282. A first run had 272 errors, all testcontainers timeouts right after Docker Desktop started; the rerun was clean.
- Sabotage, restored: rounding that always matches turned 3 tests red; counting finished steps as calls turned 1 red.
- The example first failed Prettier because it was written with CRLF on Windows. The eval now writes LF.

## Next

- Two pull requests: the seasons the model is told, and tool-turn text kept out of the answer. Then one more run of about 1 USD closes T15, then T16.
