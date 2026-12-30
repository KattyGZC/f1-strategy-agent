# 2026-12-29 · 04. The vite and parse5 advisories

**Goal:** `npm audit` in the frontend reports no high or critical advisory, and `make check`, the dev server and `vite build` still work.

## What happened

- The previous entry left `npm audit` reporting two advisories. The request named both as vite's; the audit showed one in vite (critical, GHSA-p4f5-76q4-ffq7: a network-exposed dev server can run injected code) and one in parse5 (high, GHSA-wp8c-jm64-5g84: denial of service), which reaches us through jsdom in the tests. Both were fixed, in separate commits.
- The vite advisory needs `--host` or `server.host`; this repo's dev server sets neither, so the exposure was low. The range `^8.3.4` still let the lockfile resolve 8.3.5.
- `npm install vite@^8.3.7` resolved 8.4.6, a new minor. The agent reverted it and pinned the last patch of the 8.3 line, `^8.3.8`, which brings rolldown 1.2.19 (the fix needs 1.2.17). parse5 moved in the lockfile only: jsdom's range `^8.0.1` already accepts 8.1.1.
- A dev server of this frontend, left from an earlier session, held rolldown's native binary, so the install failed with `EBUSY`. The agent did not stop a process it had not started; the author asked it to.
- While the checks ran, #97 (the usage guide) merged into `main` and changed the lockfile. The branch was moved to the new `main` and the lockfile regenerated with the same npm commands instead of resolving a lockfile conflict by hand; every check ran again.
- The advisory's proof of concept was replayed against 8.3.5 and 8.3.8 on Windows. It did not reproduce on either version, so it is not counted as evidence.

## Verification

- `npm audit`: found 0 vulnerabilities. `npm ls`: vite 8.3.8, rolldown 1.2.19, parse5 8.1.1.
- `make check` on top of #97: exit 0 (backend 1174 passed; frontend 314 passed; `vite v8.3.8` build).
- `npx vite`: `/`, the modules and the `/api/health` proxy answered 200.
- `docker build` of the frontend image (node:22-alpine, the musl binding 1.2.19): exit 0.
- Skipped: a reproduction of the exploit (see above).

## Next

- CI runs `npm ci` but no dependency audit, which is how this advisory reached `main`. A scheduled job or Dependabot, outside `make check` so the build stays offline and deterministic, needs its own change.
