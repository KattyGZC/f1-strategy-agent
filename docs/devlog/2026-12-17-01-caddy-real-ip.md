# 2026-12-17 · 01. Phase 7 T6: Caddy in front, real_ip in nginx

**Goal:** behind Caddy, nginx limits each visitor by the address Caddy saw, and believes `X-Forwarded-For` from Caddy's address only (ADR 0027). Second task of slice B.

## What happened

- The author asked for the next step after #64; the agent read the plan and proposed T6, and the author approved starting it.
- The plan's verification said "`make edge-check` against the production compose file", which only arrives in T7. The agent chose to test nginx's rule now on the local stack: requests sent from a container at Caddy's reserved address, standing in for Caddy, and from a container at any other address.
- That needs the address to exist locally, so the fixed subnet moved from the planned `compose.prod.yaml` into `infra/compose.yaml`: `10.89.0.0/24`, containers drawing from the lower half, Caddy's `10.89.0.250` in the upper. The subnet sits outside Docker's default pools.
- The checks use the answers' zone (burst 2), which makes the fourth request of an address within ten seconds deterministic, with a body that fails validation so no answer is asked. Visitors are random documentation addresses (RFC 3849), so a rerun does not start throttled.
- The first run passed with curl complaining about a trailing `next` in its config; the separator now goes before each request instead. The first sabotage showed the "one trusted address" check accepted a CIDR; it now requires one IPv4 address.
- `infra/caddy/Caddyfile` is three lines: the host from `SITE_ADDRESS` and `reverse_proxy` to nginx. Without `trusted_proxies`, Caddy replaces any `X-Forwarded-For` a client sends.

## Decisions

- The subnet in the base compose file, so both stacks share Caddy's address: a dated note in ADR 0027.
- `edge-check` reads the trusted address from the running nginx (`nginx -T`), so the address is written once in nginx and once in compose.
- In T7 Caddy holds its address, so the trusted case goes through Caddy itself: noted in the plan.
- `SITE_ADDRESS` enters `.env.example` in T7, with the first service that reads it.

## Verification

- `make check` exit 0: 1162 backend tests, 100 % coverage; 283 frontend tests.
- `make edge-check` exit 0. Statuses seen: from Caddy's address `422 ×6, 429` (two visitors limited apart, the first one's fourth request limited); from another address `422 ×3, 429` (the header ignored).
- Sabotage, each restored from a backup:
  - trusting the whole subnet: "X-Forwarded-For from an address that is not Caddy's was believed" went red;
  - no `real_ip`: "two visitors behind Caddy share a limit" and both configuration checks went red.
- `caddy validate` (caddy 2.10): valid; `caddy fmt --diff`: no change; shellcheck on `edge-check.sh`: clean.

## Next

- T7: the production compose file in CI, then checkpoint B.
