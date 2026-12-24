# 2026-12-24 · 04. Phase 7 T13: alerts and the uptime check

**Goal:** an email within 5 minutes when the site is down or not ready, and when the host runs low on memory or disk.

## What happened

- The docs showed that Grafana Cloud's provisioning API needs more than the Editor role.
- Through the author's browser session, the agent:
  - gave the dashboards' service account the fixed role "Write via Provisioning API";
  - initialized Synthetic Monitoring;
  - stored her Grafana account's email as a secret without printing it.
- She copied the new Synthetic Monitoring token herself.
- The real API's validate endpoint checked the check before any code used it. `ipVersion` turned out to be a string, so it was left at its default.
- A role assignment the agent first added to `grafana-check` did nothing on Grafana OSS, which has no RBAC, and was removed.

## Decisions

- The refresh's two rules move to T14, with the timer they watch (the author's call).
- The site-down rule fires when fewer than half of two minutes' checks pass, for one minute.
- No data alerts on every rule.
- The deploy applies the check before the rules.
- The email address stays out of the repository.

## Verification

- `make check`: exit 0.
- Sabotage: without the rule group's request, `grafana-check` turned red on all three rules; restored.
- `apply-checks.sh` against a stub of the API: it added the check, then updated it, and refused a wrong token with 401.
- actionlint and shellcheck: exit 0.
- Skipped until merge: the role on Grafana Cloud, the real check, and the email on a stopped backend.

## Next

- Merge, check the rules and the check on the stack, stop the backend with the author's OK, then T14.
