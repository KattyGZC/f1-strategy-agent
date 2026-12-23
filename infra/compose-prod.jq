# Reads `docker compose config --format json` of the production stack and names every service that
# breaks ADR 0026 or ADR 0027: only Caddy publishes ports, every service has a memory cap and comes
# back after a reboot, and Caddy publishes on every address.
[
  (.services | to_entries[] | select(.key != "caddy" and .value.ports) | "\(.key) publishes a port"),
  (if .services.caddy.ports then empty else "caddy publishes no port" end),
  (.services.caddy.ports[]? | select(.host_ip) | "caddy publishes \(.published) only on \(.host_ip)"),
  (.services | to_entries[] | select(.value.mem_limit | not) | "\(.key) has no mem_limit"),
  (.services | to_entries[] | select(.value.restart != "unless-stopped") | "\(.key) is not restarted")
]
| if length == 0 then "the production compose file publishes only Caddy and caps every service"
  else error(join("; ")) end
