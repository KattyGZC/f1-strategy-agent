# 2026-12-26 · 01. T13 on the live host, a container memory rule, and a check of the rules

**Goal:** prove T13's alert end to end, alert before the kernel kills one container, and make CI catch a rule Grafana could never evaluate.

## What happened

- On 2026-12-25, with the author's OK, the backend was stopped on the server: the probes dropped at 05:03 UTC, the rule went pending at 05:04 and firing at 05:05, and the email arrived at 05:05, about 3 minutes in. Started again at 05:07:58, the probes passed at 05:08 and the alert was Normal at 05:09.
- The host's memory rule cannot see one service at its cap: the kernel kills that container while the host still has room. The agent proposed a fourth rule from the plan's risks table, and the author accepted it: it fires per service past 90% of its `mem_limit` for 5 minutes.
- Sabotaging the new rule left `make grafana-check` green. Probed by hand, Grafana 12.4's provisioning API stored, with a 200, a rule whose condition names no query, one that reads a data source that does not exist, and one whose PromQL does not parse. The script's comment said the API checked the data source; it does not.
- `grafana-check` now reads the rules before applying them: `infra/grafana/rules.jq` checks each condition and data source, and promtool v3.17.0 parses every PromQL.

## Decisions

- The rules check goes into this branch, not a separate issue (the author's call).
- `max by (service)` of the ratio, not `sum`: the ratio of a service is not additive.

## Verification

- `make check`: exit 0.
- Sabotage: a data source `nope` and a condition `Z` turned the check red through rules.jq, an unclosed parenthesis through promtool; each named the rule; restored.
- shellcheck: exit 0.
- Skipped until merge: the new rule evaluating on the stack.

## Next

- Merge, check the container rule is Normal on the stack, then T14.
