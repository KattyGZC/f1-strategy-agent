# 2026-12-24 · 03. T12 on the live host

**Goal:** check T12's verification on the server after #80 merged.

## What happened

- The deploy of `aaa9cdb` went live and applied the dashboard.
- Grafana Cloud received logs from the 8 services and the journal, a request id from a live request found its line, and 45 metric series arrived, memory per container among them. The `local` log driver, the journal and cAdvisor without `privileged` worked on Ubuntu.
- Four findings:
  - The dashboard opened on the alert-history Loki source, since a Grafana Cloud stack has three; its panels were empty until a source was picked by hand.
  - The journal's `unit` label took a new value for each SSH session.
  - The errors panel's axis climbed to 10000% while every value was 0.
  - Alloy used 182 MiB on the server against 97 MiB locally, under its 256 MiB cap.

## Decisions

- The data source variables filter by name (`-logs$`, `-prom$`).
- SSH sessions share one `unit` value, so the label stays a closed set.
- Alloy's cap stays; T13's memory alert will watch it.

## Verification

- `make alloy-check` and `make grafana-check` exit 0.
- Skipped until merge: the default data source in the browser, and the session label on the server.

## Next

- Merge, open the dashboard without picking a source, then T13.
