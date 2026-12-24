# 2026-12-24 · 02. Phase 7 T12: Alloy and the dashboards

**Goal:** the live host's logs and metrics in Grafana Cloud, a request findable by its id, and the five panels of the plan.

## What happened

- The author did not know her way around Grafana Cloud, so the agent drove her browser. It created an access policy for Alloy (`logs:write`, `metrics:write`, on the stack only) and a service account (Editor) for the dashboards. She copied each token into the `production` environment herself, and asked for the "fanf1" prefix in their names.
- A local run of Alloy v1.23.0 against throwaway Loki and Prometheus receivers found four things the docs did not say:
  - `alloy validate` does not check function names.
  - cAdvisor saw no container until Alloy had the host's cgroup namespace and containerd's socket.
  - Alloy's hostname as a label would open new series on every deploy.
  - The machine's other compose projects needed filtering out.
- Grafana 12 answers an Editor that reads a missing folder with 403, not 404; `grafana-check` caught it on its first run.
- An `honor_timestamps` change was made, then removed: nothing showed that it fixed anything. The local Prometheus reported every sample as not written while storing them; whether Grafana Cloud does the same is read on the live host.

## Decisions

- Alloy runs under a compose profile that the deploy turns on, so it runs only on the server, where there is an account to send to.
- Alloy reads Docker's socket, mounted read-only, and publishes no port (ADR 0030, note of 2026-12-24).
- The dashboards are applied by the deploy as its last step, so a Grafana that cannot be reached does not stop a release.

## Verification

- `make check`, `make alloy-check` and `make grafana-check` exit 0.
- Sabotage: without `overwrite`, `grafana-check` failed with HTTP 412; restored.
- actionlint and shellcheck exit 0.
- Skipped until merge: the journal, cAdvisor and the `local` log driver on the server, and every panel with live data.

## Next

- Merge, check the panels and a request id in Grafana Cloud, then T13.
