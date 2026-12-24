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
- **Alloy on the host** (added 2026-12-24, phase 7 plan T12). Alloy v1.23.0 runs from `infra/compose.prod.yaml` under the compose profile `observability`, which the deploy turns on in the server's `.env` (`COMPOSE_PROFILES`), so it starts only where there is an account to send to; `make alloy-check` validates `infra/alloy/config.alloy` in CI. **Logs**: Docker's `local` driver writes files only Docker reads, so the containers' lines come through Docker's socket, mounted read-only; read-only is the file, not the API, and whoever holds the socket controls Docker, so Alloy publishes no port. Only containers of the compose project `f1-strategy` are read, labelled by their compose service; the backend's level becomes a label and the request id stays in the line, found with `|= "<id>"`. The journal comes from the host's journal directories. **Metrics**: the host's from Alloy's unix exporter (cpu, meminfo, filesystem, loadavg) and each container's from its cAdvisor (memory and CPU), kept to a closed list of names, about 60 series as counted from that list. cAdvisor needs the host's cgroup namespace (`cgroup: host`: with cgroup v2 a container sees only its own cgroup) and containerd's socket. Alloy's own hostname is dropped as a label: each deploy recreates it, and a label that changes would open new series each time. Measured on 2026-12-24 with the local production stack: 97 MiB, under a 256 MiB cap. **Dashboards** are JSON in `infra/grafana/dashboards/`, applied by `make grafana-apply` (`infra/grafana/apply.sh`) as the deploy's last step, into the folder `f1-strategy`, each replacing the stack's copy; `make grafana-check` applies them twice to a throwaway Grafana. The traffic panels leave out the health checks, which Docker and the smoke test send, and latency leaves out the streams, which stay open for minutes. Two tokens, both in the `production` environment: Alloy's access policy (`logs:write`, `metrics:write` on the stack only) and the dashboards' service account (Editor).
- **Alerts and the uptime check** (added 2026-12-24, phase 7 plan T13). The synthetic check, `infra/grafana/checks/ready.json`, asks `/api/health/ready` through the public address every minute from Ohio and North Virginia, the public probes nearest the host, for about 86k of the free tier's 100k executions a month; it wants a 200 over TLS and follows no redirect. `make synthetic-apply` (`infra/grafana/apply-checks.sh`) adds it or replaces it by its job, with Synthetic Monitoring's own access token; the deploy runs it before the alerting, so the site-down rule never waits without data on a check that does not exist yet. The alerting is files beside the dashboards, applied by `make grafana-apply` through Grafana's provisioning API, which locks them in Grafana's UI: one email contact point, a notification policy that sends every alert to it, and one rule group. Its rules: the site down or not ready, when fewer than half of the last two minutes' checks passed, for one minute, which mails within about four; the host's available memory under 10% for 5 minutes; its root disk under 15% free for 10 minutes. No data alerts too, since it means the checks or Alloy stopped. The address lives in the `production` environment, not in this public repository. Provisioning alerting needs more than the Editor role in Grafana Cloud: the dashboards' service account also has the fixed role "Write via Provisioning API" (`fixed:alerting.provisioning:writer`). The refresh's two rules, a failed or missing refresh and a session waiting past the limit, are T14's, with the timer they watch.
