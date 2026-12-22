# 2026-12-22 · 03. The GHCR push, traced to its cause

**Goal:** CI on `main` publishes both images. #68 (one image at a time) did not fix `unknown blob`, and the author asked for the root cause.

## What happened

- After #68 merged, the backend went up whole and the frontend failed alone, so parallel pushes were never the cause. The author asked the agent to find the root instead of trying fixes.
- A temporary workflow on a `debug/ghcr-push` branch reproduced the failure in the same runner, including on a package that never existed, so leftover state was ruled out too.
- A mitmproxy trace of the daemon's requests showed the mechanism: GHCR answers `201` to the `PUT` that completes a blob, and a `HEAD` of the same blob right after can answer `404`. The classic image store's pusher, the distribution client's `Commit`, sends that `HEAD` and fails; containerd's pusher reads nothing back. Both checked in the source.
- Measured: the classic store failed 5 of 6 pushes with many new blobs and passed 6 of 6 with only the config new; the containerd store passed every push that reached the upload.

## Decisions

- CI's `stack` job turns on the containerd image store: the store Docker Desktop and a fresh Docker 29 install use. No retry. `--parallel 1` removed. Dated note in ADR 0026.

## Verification

- The PR's CI runs the whole stack on the containerd store; the push itself is verified by the run on `main` after the merge.

## Next

- After the merge: check that run publishes both images, delete the probe packages, set the two real ones public, then T9.
