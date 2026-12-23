# 2026-12-23 · 04. The deploy key's line endings

**Goal:** the first deploy, after #75 merged, connects to the server.

## What happened

- CI on main passed and the Deploy workflow started, then failed at the first SSH call: `Load key "deploy_key": error in libcrypto`, then `Permission denied (publickey)`. Nothing on the server was touched.
- The author had set `DEPLOY_SSH_KEY` from the Windows clipboard, which keeps CRLF line endings.
- Reproduced with a throwaway Ed25519 key: with LF it loads; with CRLF `ssh-keygen -y` fails with the same `error in libcrypto`; with the carriage returns removed it loads again.

## Decisions

- The workflow strips carriage returns from the key and the host key when it writes them, instead of asking for the secret to be pasted again from another shell: any secret set from Windows would break the same way.
- `ssh-keygen -y` checks the key before the first connection, so an unreadable key fails naming `DEPLOY_SSH_KEY` rather than as a refused login.

## Verification

- The reproduction above; actionlint exit 0.
- Skipped until merge: the deploy itself.

## Next

- Merge, watch the Deploy run, check HTTPS and the SHA on the live address, then checkpoint C.
