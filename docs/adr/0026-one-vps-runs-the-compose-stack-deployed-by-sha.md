# 0026. One VPS runs the compose stack, deployed by commit SHA over SSH

- Status: Accepted
- Date: 2026-12-14

## Context

ADR 0003 asks for a deploy on every green merge, the same images locally and in production, and leaves the provider to its own ADR. The phase 7 spec sets about 10 USD a month for hosting, a server the author manages because she wants to learn how one is run, and no staging.

Facts, measured or read on 2026-12-14:

- **Memory.** Every season from 2023 to 2026 loaded locally: 349 MB in PostgreSQL, 643 MB of BSON in MongoDB. Ten replays at 60x from four seasons plus 25 simulations at once, with each service capped (PostgreSQL 512 MB, MongoDB 1 GB, Redis 256 MB, backend 768 MB, nginx 64 MB): peak 0.8 GB in total, no OOM kill, no restart, every replay streamed. Without caps the peak was 1.43 GB, most of it MongoDB's cache, which sizes itself from the memory it sees.
- **Price.** Hetzner raised its cloud prices twice in 2026; the CX23 (2 vCPU, 4 GB, 40 GB disk, 20 TB traffic) is 5.49 EUR a month plus a primary IPv4 since 15 June 2026, in Germany and Finland only. Its US plans and 4 GB plans at DigitalOcean, Vultr and Linode cost about 20 to 24 USD ([trackvps.com](https://trackvps.com/hetzner-cloud-pricing), [tech-insider.org](https://tech-insider.org/hetzner-cloud-vs-digitalocean-vultr-linode-4gb-pricing-2026/)). Reports say the cheap tier is sometimes out of stock ([vincentschmalbach.com](https://www.vincentschmalbach.com/hetzner-cheap-cloud-unavailable-price-increases/)).
- **Kernel.** mongod 8 refuses kernels 6.19 to 7.0.13 (SERVER-121912), which is why CI pins `ubuntu-22.04`.

## Options

1. **A managed platform** (a container PaaS). No server to run, but it hides what the author wants to learn, and four stateful services cost far more than 10 USD.
2. **A VPS in the US** (Hetzner US, DigitalOcean, Vultr, Linode). Lower latency for visitors in the Americas, at two to four times the budget.
3. **A Hetzner CX23 in Germany.** Inside the budget; about 120 to 180 ms from the Americas, which a replay, a simulation or a streamed answer does not show.

## Decision

Option 3, with these rules:

- **Server.** One Hetzner CX23 in Falkenstein or Nuremberg, whichever has it in stock; if neither does, another EU provider with 4 GB under the same budget, recorded in this ADR as a dated note. Ubuntu 24.04 LTS on its GA kernel (6.8), kept off the HWE track so it never reaches the kernels mongod 8 refuses. A 1 GB swap file as a cushion, not as working memory.
- **Memory.** `infra/compose.prod.yaml` gives every service a `mem_limit` (the caps above, plus the TLS edge, Alloy and the assistant's Redis of ADRs 0027, 0030 and 0029), so no service grows into the others' memory. If a cap is hit in production, the 8 GB plan replaces the host; this ADR gets the measurement as a dated note.
- **Provisioning lives in the repository.** `infra/server/cloud-init.yaml` creates the deploy user, installs Docker Engine with the compose plugin, turns off root login and password SSH, enables unattended security upgrades and installs the systemd units. A new server is that file plus the deploy, then `make rebuild`.
- **Network.** A Hetzner Cloud Firewall allows 22, 80 and 443 only. It sits outside the host on purpose: ports published by Docker bypass `ufw`. The production compose publishes no database port.
- **Images.** CI builds the backend and frontend once per green commit on `main`, tags them with the commit SHA (never `latest`) and pushes them to GitHub Container Registry as public packages: the repository is public and the images hold no secret, so the host needs no registry credential.
- **Deploy.** `.github/workflows/deploy.yml` runs after CI is green on `main`. Over SSH, with the host key pinned, it copies the compose files and `infra/deploy.sh` of that commit, writes `.env` from GitHub Secrets (mode 600), and runs the script: pull the SHA's images, run the migrations as a release step, start the new images, smoke test. The smoke test checks that `GET /api/health` reports the deployed SHA and `GET /api/health/ready` answers 200, through the public address.
- **Rollback.** The host keeps the last good SHA in a file. When the smoke test fails, the script starts that SHA again, checks it, and exits non-zero naming both SHAs; the failed job is the alert (GitHub mails the author on a failed workflow). Migrations stay expand-then-contract, so the previous image still runs on the new schema. The first deploy has no previous SHA: a failed first smoke test stops the stack and fails the job.
- **Secrets.** GitHub Secrets hold the application's secrets, the SSH key and the pinned host key. This replaces "secrets come from the host's secret store" in ADR 0003: the host is rebuilt from the repository, so a secret kept only on it would be lost with it.

## Consequences

- No step of a deploy runs from a laptop or by hand; a change to the server is a change to `cloud-init.yaml`, the compose files or `deploy.sh`.
- `GET /api/health` gains the running image's SHA, passed as a build argument.
- The deploy user is in the `docker` group, which is root on the host in practice. Accepted: it is the only user, reached by key only.
- The host is one point of failure and has no backup; recovery is a rebuild from the sources (spec, Recovery).
- Visitors far from Europe pay the round trip on every request; a second region is out of scope.
- **The production compose file** (added 2026-12-17, phase 7 plan T7). `infra/compose.prod.yaml` overrides `infra/compose.yaml`. It keeps the backend's and the frontend's `build`, so CI builds the production names locally, and the server starts them with `--no-build`. Caps not measured above: the assistant's Redis 64 MB, which holds a few keys, and Caddy 128 MB. Every service has `restart: unless-stopped`, so a reboot brings the stack back. `make compose-check` checks the ports, caps and restart policy from the configuration; `make <target> STACK=prod` runs any target against this stack.
- **Images by SHA** (added 2026-12-22, phase 7 plan T8). CI's `stack` job runs on every commit pushed to `main`, whatever it changed, and publishes the backend and frontend images it built and checked with `make push STACK=prod`. Pushing from that job, rather than rebuilding after every job passes, means the published image is the one the production stack ran in CI. A commit whose other jobs fail can still have published images. The "green" gate is in the deploy: it runs only after the whole CI run passes. The backend image takes the SHA as the `IMAGE_SHA` build argument and refuses to build without one; the local stack passes `local`. With `STACK=prod`, one-off runs (`make migrate`, the sweeps) start the image `up` built instead of building it again.
- **CI pushes from the containerd image store** (added 2026-12-22). The first pushes to GHCR failed with `unknown blob`. A trace of the daemon's requests showed the cause: GHCR answers `201` to the `PUT` that completes a blob upload, and a `HEAD` of the same blob right after can still answer `404`. The classic image store pushes through the distribution client, whose `Commit` reads the blob back with that `HEAD`, so the push fails. containerd's pusher checks the `PUT`'s status and `Docker-Content-Digest` header and reads nothing back. Measured on 2026-12-22: the classic store failed 5 of 6 pushes that carried many new blobs, and passed 6 of 6 when only the config blob was new. CI's `stack` job therefore turns on the containerd image store before it builds, the store Docker Desktop and a fresh Docker 29 install already use. Pushing one image at a time (#68) did not help and was removed.
- **The deploy script** (added 2026-12-22, phase 7 plan T9). `infra/deploy.sh COMPOSE SHA URL STATE_FILE` pulls only the images it lacks (`pull --policy missing`), so the same script runs on the server and in CI with local images. A failed pull or migration exits before the running stack is touched. A wrong SHA from `/api/health` fails the smoke test at once; only a stack that does not answer yet is retried, 20 times 3 seconds, which covers Caddy's first certificate. The rollback starts the previous images with the compose files of the new commit, which the deploy job copied: a compose change that the previous images cannot run with must be deployed on its own first. `make deploy-check STACK=prod`, in CI's `stack` job, runs the three endings: a failed first deploy stops the stack, a good deploy is recorded, a failed one after it is rolled back and the running containers are checked by tag, since the failing images report the good commit's SHA.
