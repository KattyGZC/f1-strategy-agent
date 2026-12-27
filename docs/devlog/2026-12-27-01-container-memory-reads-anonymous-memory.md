# 2026-12-27 · 01. The container memory rule reads anonymous memory

**Goal:** check the container memory rule on the stack after #84's deploy, and fix what it measured.

## What happened

- The rule evaluated with health ok and every service Normal. But Alloy's working set had jumped from 123 to 236 MiB, 92% of its 256 MiB cap, between 03:33 and 03:38 UTC, when the deploy recreated its container; the three days before showed the same jumps and drops.
- The agent's first guess was the journal Alloy reads back on start (`max_age = "12h"`). With the author's OK, it read the cgroup on the server over SSH, changing nothing: anonymous memory 84 MiB, file cache 155 MiB, 118 MiB of it mapped, and `memory.events` with `max 0` and `oom_kill 0`. The mappings in `smaps` showed 175 MiB of `/usr/bin/alloy`, a 440 MiB binary; the journal's files added up to about 2 MB. The guess was wrong.
- The working set counts active file cache, which the kernel drops before it kills a container: the rule chosen on 2026-12-25 would have mailed false alarms after every deploy.

## Decisions

- The rule reads `container_memory_rss` (anonymous memory) over the cap; Alloy keeps that metric, one series per service.
- Neither the cap nor the threshold changes: the measure was wrong, not the number (the author's call to find the root cause first).
- The dashboard keeps the working set and says what it counts.

## Verification

- `make check` and `make alloy-check`: exit 0.
- Skipped until merge: the new series on the stack and the rule Normal; no offline check sees whether a metric exists.

## Next

- Merge, check 8 series of `container_memory_rss` and Alloy near 33% of its cap, then T14.
