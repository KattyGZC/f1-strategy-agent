# The server

[Español](server.es.md)

Production runs on one DigitalOcean Droplet (Basic, 1 vCPU, 2 GB) in New York ([ADR 0026](adr/0026-one-vps-runs-the-compose-stack-deployed-by-sha.md)). A new server is made from the repository:

1. Create the Droplet with Ubuntu 24.04 (LTS) x64 and your own public SSH key, with IPv6 on. DigitalOcean's image logs in as `root`, with that key.
2. Make the key the deploy logs in with, an Ed25519 key (`ssh-keygen -t ed25519 -C f1-deploy`, or a password manager's SSH key). Its private half goes to GitHub Secrets with the deploy workflow.
3. Provision the host, with both public keys in files:

   ```sh
   scp infra/server/provision.sh admin.pub deploy.pub root@<address>:
   ssh root@<address> sh provision.sh admin.pub deploy.pub
   ```

   It creates the `ops` user, with your key and sudo, and the `deploy` user, with the deploy's key and Docker; then it turns off root login and password SSH, so from then on you log in as `ops`. It installs Docker Engine with the compose plugin, applies security upgrades (Ubuntu's and Docker's) by itself and reboots for them at 04:00 UTC, and adds a 2 GB swap file and a host firewall (`ufw`: 22, 80 and 443, IPv4 and IPv6). It stops, naming the cause, on a host that is not Ubuntu 24.04 on its 6.8 kernel, which mongod 8 needs. Run it again as `ops` with `sudo` after changing it; a run on a host that already matches changes nothing.
4. Create a Cloud Firewall (Networking > Firewalls) with inbound SSH, HTTP and HTTPS from all IPv4 and IPv6 and the default outbound rules, applied to the Droplet's tag. It is stateful, so replies to the host's own connections need no rule.
5. Ask Jael for the DNS record of the subdomain, an `A` to the Droplet's IPv4.
6. Create the `production` environment in the repository's settings (Environments), allowed to deploy from `main` only, with these secrets and variables. Only the deploy job reads them.

   | Name | Kind | Value |
   |---|---|---|
   | `DEPLOY_SSH_KEY` | secret | the deploy key's private half, in OpenSSH format |
   | `DEPLOY_KNOWN_HOSTS` | secret | the server's host key line, from `ssh-keyscan -t ed25519 <address>`; check its fingerprint against the one your first login accepted |
   | `POSTGRES_PASSWORD`, `MONGO_ROOT_PASSWORD` | secret | letters and digits only; the databases keep the password of their first start |
   | `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY` | secret | the assistant's and the embeddings' keys |
   | `DEPLOY_HOST` | variable | the Droplet's IPv4 |
   | `SITE_ADDRESS` | variable | the subdomain, which turns on HTTPS |
   | `ASSISTANT_ENABLED` | variable | `true` or `false` |
   | `GRAFANA_CLOUD_TOKEN` | secret | a token of a Grafana Cloud access policy with `logs:write` and `metrics:write` on the stack, for Alloy |
   | `GRAFANA_DASHBOARDS_TOKEN` | secret | a token of a service account of the stack with the Editor role and the fixed role "Write via Provisioning API", for the dashboards and the alerting |
   | `ALERT_EMAIL` | secret | where the alerts are mailed |
   | `GRAFANA_SM_TOKEN` | secret | a Synthetic Monitoring access token (Testing and synthetics > Synthetics > Configuration > Access tokens, after initializing the app once) |
   | `GRAFANA_SM_URL` | variable | Synthetic Monitoring's backend address, from the same app's Configuration page, with `https://` |
   | `GRAFANA_LOKI_URL`, `GRAFANA_LOKI_USER` | variable | the stack's Loki push URL (`.../loki/api/v1/push`) and its user id, from the stack's details in the Grafana Cloud portal |
   | `GRAFANA_PROM_URL`, `GRAFANA_PROM_USER` | variable | the stack's Prometheus remote write URL (`.../api/prom/push`) and its user id, from the same page |
   | `GRAFANA_URL` | variable | the stack's address, such as `https://<stack>.grafana.net` |

From then on every commit on `main` whose CI passes is deployed by `.github/workflows/deploy.yml`: it extracts the commit's `infra/` into `/srv/f1/releases/<sha>`, writes `/srv/f1/.env` from the commit's `.env.example` with the values above, and runs `infra/server/release.sh`, which runs `infra/deploy.sh` (migrations, start, smoke test through the public address, rollback) and keeps the releases of the deployed commit and the one before it. A deploy that fails, or rolls back, fails the workflow, and GitHub mails the author. To apply a changed secret or variable, re-run the last deploy in Actions.

