# 0030. Grafana Cloud holds the logs, metrics, uptime check and alerts, and mails the author

- Status: Accepted
- Date: 2026-12-14

## Context

The phase 7 spec asks for an alert within 5 minutes of the site going down or `/api/health/ready` failing, every log line findable by request id, and dashboards of request rate, error rate, latency p90 and the assistant's spend per day. Logs, metrics and alerts go to Grafana Cloud's free tier through Alloy, so they do not use the host's memory (decided 2026-12-14). Its free tier gives 10k active metric series and 50 GB of logs a month, 14 days of retention ([grafana.com](https://grafana.com/products/cloud/free-tier)). The backend already writes one structured line per request with its id (ADR 0016) and one per answer with its cost (ADR 0022).

The author wants as few accounts and tools as possible.

## Options

1. **An independent uptime service** beside Grafana Cloud. The check does not fail together with the place that alerts, at the cost of one more account and a second place to configure alerts.
2. **Grafana Cloud's synthetic checks.** One account for logs, metrics, uptime and alerts. If Grafana Cloud itself is down, the author learns nothing until it is back; for a demo, accepted.

## Decision

Option 2.

- **Alloy** runs on the host as a compose service with a memory cap, and ships the containers' logs, the journal (deploys, the refresh of ADR 0028) and metrics from its built-in exporters: the host's (memory, disk, CPU) and each container's, filtered to stay well under the series limit. Its config lives in `infra/alloy/`.
- **Metrics from logs.** Request rate, error rate, latency p90 and spend per day are LogQL queries over the lines the backend already writes; the backend gains no metrics endpoint.
- **Uptime.** A synthetic HTTP check of `/api/health/ready` through the public address, from Grafana's probes, frequent enough to alert within 5 minutes. Its execution quota is read when the account is created and the frequency fitted to it.
- **Alerts** go by email to the author: the site down or not ready, a host memory or disk threshold, a failed or missing weekly refresh, a session waiting longer than the limit. A failed deploy alerts through GitHub's own mail (ADR 0026).
- Dashboards and alert rules are kept as files in `infra/grafana/` and applied with Grafana's API from a make target, so they are rebuilt with everything else.

## Consequences

- The Grafana Cloud token lives in GitHub Secrets and reaches the host through `.env` (ADR 0026).
- 14 days of retention bounds how far back an incident can be read.
- Traces (OpenTelemetry) stay out of scope; when they come, Alloy already receives them.
