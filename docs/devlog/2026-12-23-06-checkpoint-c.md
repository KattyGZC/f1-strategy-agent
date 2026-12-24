# 2026-12-23 · 06. Checkpoint C: live by a merge

**Goal:** the merge of #77 reaches the live address with no person in between, and checkpoint C is reviewed.

## What happened

- CI on `main` passed and the Deploy run of `1f31e05` started by itself. The smoke test's first attempt got the same `tlsv1 alert internal error` as the failed deploy before; the second, about 4 s later, passed, and the release was recorded. From the merge to "is live": about 4.5 minutes.
- Why Caddy had no certificate for the whole window of the previous deploy is still unknown: its logs were removed with the stack, and this deploy, which would have printed them (#77), succeeded. The certificate now lives on Caddy's volume, so later deploys do not wait for one.
- On the live site no race is loaded yet: the database is empty until the first full load, which is T14.

## Decisions

- Checkpoint C approved by the author. The rollback of a broken deploy is accepted on the evidence of `make deploy-check`, which runs the same `deploy.sh` on every push to `main`, instead of merging a broken commit to `main` to see it on the server.

## Verification

- `curl https://fanf1strategy.jakoda.app/api/health`: `{"status":"ok","image_sha":"1f31e053be4a2eb2edf35f1513cfecaa7c655d82"}`.
- `http://` answers 308 to `https://`; `https://` answers 200, certificate verified, issued by Let's Encrypt for the subdomain.
- Skipped: a rollback on the live host (see Decisions).

## Next

- T12 to T14; the first full load (T14) is the one that puts races on the site.
