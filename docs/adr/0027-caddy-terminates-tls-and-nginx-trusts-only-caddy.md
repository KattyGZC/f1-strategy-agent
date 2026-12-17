# 0027. Caddy terminates TLS, and nginx trusts the client address only from Caddy

- Status: Accepted
- Date: 2026-12-14

## Context

The public address must serve HTTPS with a Let's Encrypt certificate renewed without a person, and redirect HTTP to HTTPS (phase 7 spec, criterion 3). nginx is the edge today (ADR 0016): it applies the request limits per client address, and ADR 0016 notes that behind another proxy the address needs `real_ip`. Without it, every visitor would share one address, the proxy's, and one visitor's burst would limit everyone.

## Options

1. **certbot beside nginx.** One proxy, but a renewal job, its timer, a reload hook and the ACME challenge path to own and to test.
2. **Caddy in front of nginx.** One more container (about 30 MB), and certificates are obtained and renewed by Caddy itself. nginx keeps every rule ADRs 0016, 0019 and 0020 tested.
3. **Caddy instead of nginx.** One process fewer, but every tested rule would be rewritten, and Caddy's rate limiting needs a third-party module.

## Decision

Option 2.

- Caddy is the only service that publishes ports (80 and 443). Its config is a few lines: the subdomain, `reverse_proxy` to nginx, and the client address passed in `X-Forwarded-For`. Its certificate state lives in a named volume, so a redeploy does not ask Let's Encrypt again.
- Caddy gets a fixed address on the compose network (`compose.prod.yaml` fixes the subnet). nginx sets `set_real_ip_from` to that one address and `real_ip_header X-Forwarded-For`, so a header from any other container or from the internet is never trusted, and a forged `X-Forwarded-For` sent to Caddy is replaced by the address Caddy saw.
- The local stack keeps nginx as the edge, with no Caddy; the production overrides add it.

## Consequences

- `make edge-check` gains the `real_ip` cases: two clients behind the trusted proxy are limited separately, and a forged header from an untrusted address is ignored. CI runs it against the production compose file.
- The request id of ADR 0016 is unchanged: Caddy forwards it, nginx still sets one when absent.
- A Let's Encrypt outage at renewal time leaves the current certificate valid for weeks; Caddy retries on its own.
- **The network and the checks** (added 2026-12-17, phase 7 plan T6). The fixed subnet, `10.89.0.0/24`, is set in `infra/compose.yaml` rather than `compose.prod.yaml`, so the local stack and production share Caddy's address, `10.89.0.250`, above the range containers draw from (`10.89.0.0/25`). `frontend/nginx.conf` names it; `make edge-check` reads it from the running nginx and sends from it, as Caddy would, and from a drawn address. The Caddyfile (`infra/caddy/Caddyfile`) reads the public host from `SITE_ADDRESS`.
