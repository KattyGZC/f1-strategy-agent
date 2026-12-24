# 2026-12-23 · 05. The first deploy's TLS failure

**Goal:** see why the first deploy failed.

## What happened

- The re-run after #76 still stopped at the key check: `DEPLOY_SSH_KEY` held the key on one line, header, body and footer joined. The author rebuilt it in 70-column lines, checked it locally with `ssh-keygen -y`, and set it again.
- With a readable key, the Deploy run pulled the images, migrated and started the stack. The smoke test then got `tlsv1 alert internal error` from Caddy 20 times; with no previous commit, the stack was stopped.
- DNS checked: one A record to the Droplet, no AAAA, no CAA.
- `down` had removed Caddy's container and its logs, so the cause was not visible.

## Decisions

- `deploy.sh` prints the failed commit's edge and app logs before it stops or rolls back the stack, instead of starting the stack by hand on the server: the spec forbids a manual change there, and the next failure of any deploy needs the same lines.

## Verification

- `make deploy-check` on the local production stack: passes.
- Sabotage: with the call removed, 3 checks red (the header on a first deploy, Caddy's own lines, the header on a rollback); restored.
- shellcheck exit 0.
- Skipped until merge: the deploy itself.

## Next

- Merge, read Caddy's lines in the Deploy run, fix the cause, then check HTTPS and the SHA on the live address.
