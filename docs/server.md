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


## The weekly refresh

Every deploy installs `infra/server/systemd/` as user units of `deploy` ([ADR 0028](adr/0028-a-systemd-timer-runs-the-weekly-refresh.md)): `f1-refresh.timer` starts `f1-refresh.service` every Monday at 12:00 UTC, which runs `infra/refresh.sh` for the season in progress on the deployed commit's images. `provision.sh` keeps `deploy`'s user manager running with nobody logged in (lingering), so run it again on a server provisioned before it did. A deploy waits for a running refresh, for up to 40 minutes, then fails and names it. From `ops`:

```sh
sudo systemctl --user -M deploy@ list-timers                         # the next run
sudo systemctl --user -M deploy@ start --no-block f1-refresh.service # a refresh now
sudo journalctl _SYSTEMD_USER_UNIT=f1-refresh.service --since -1d    # its lines
```

The rebuild of every season from 2023 is the same script with a first season, started as a unit of its own so it outlives the SSH session and its lines reach Grafana Cloud:

```sh
sha="$(sudo cat /srv/f1/deployed-sha)"
sudo systemd-run --user -M deploy@ --unit f1-rebuild \
  sh "/srv/f1/releases/$sha/infra/server/refresh-deployed.sh" /srv/f1 2023
sudo journalctl _SYSTEMD_USER_UNIT=f1-rebuild.service --follow
```

## A new calibration version

After a good deploy, `release.sh` calibrates every season that holds a loaded Grand Prix with the deployed images, and the weekly refresh does the same after its seasons' steps ([ADR 0028](adr/0028-a-systemd-timer-runs-the-weekly-refresh.md)). A race whose clean rows and `CALIBRATION_VERSION` did not change is skipped, so a deploy that keeps the version prints `unchanged` for every race. The deploy job's log holds one line per season. A calibration that fails leaves the commit live and fails the job: read the race it names, fix it, and the next deploy or refresh calibrates it again; to calibrate without waiting, start a refresh now (above).

Grafana Cloud mails a failed refresh, no successful one in 8 days, and a session waiting for its raw data past `TRANSFORM_WAITING_LIMIT_H` (`infra/grafana/alerting/rules.json`).
