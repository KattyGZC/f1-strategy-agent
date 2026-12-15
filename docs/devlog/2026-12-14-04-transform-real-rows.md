# 2026-12-14 · 04. Phase 7 T2: what the rows of 2023 to 2026 mean

**Goal:** load the 14 sessions of 2023, 2025 and 2026 that failed the transform (#57), each case read with a rule the author approved, not skipped.

## What happened

- The author asked to investigate first, to know what cleaning the data needs before any code. The agent read the raw store with read-only mongosh scripts: every case of #57 in all 234 sessions, then every raw row against every check of the clean schema and every closed set, since a session that fails on its first error hides the next. Five cases, and nothing else:
  - 26 stints end on the lap before they start (stints of no lap: pit-lane starts, changes under red flags, stops on consecutive laps), and one ends two laps before (9693, driver 30, seven stints for four stops);
  - 8 stints have a null compound, where 6 others say `UNKNOWN`;
  - 21 race control messages of two 2026 sessions are on lap 0, where 1,561 pre-start messages elsewhere are on lap 1;
  - one result has the position `"RT"` (11384, driver 6);
  - 13 rows belong to drivers who did not take part: 12 one-lap stints in 9951 of numbers not on the 2025 grid, one pit of "driver 236" in 11400.
- The investigation also found what #57 did not list: 9951 failed on its null compound before reaching the 12 stray stints, and `"UNKNOWN"` already existed as a compound.
- The agent proposed a rule per case and the author approved all five. Tests with the real rows came first and failed before the domain changed.

## Decisions

- A stint of no lap is kept; migration 0008 widens `stint_laps_ordered` to `lap_start <= lap_end + 1`. A stint ending more than one lap before it starts keeps its compound and loses its lap range.
- A null compound is `UNKNOWN`; race control lap 0 is lap 1; `"RT"` is no position, with dnf, dns and dsq as the source writes them, and any other code still fails.
- A per-driver row of a driver missing from the drivers, with no lap and no result, is dropped and printed by the transform; a driver with a lap or a result missing from the drivers still fails the session.
- All five are one dated note in ADR 0008. `TRANSFORM_VERSION` goes to 2; the golden sample's hashes are the same as version 1's, since the 2024 sample holds none of these rows.

## Verification

- `make transform` for 2023 to 2026 on the local stack: 56 + 60 + 60 + 58 loaded, 0 failed (before: 14 failed). It printed the 12 stints of 9951 and the pit of 11400 it dropped. 2026 needed `make ingest YEAR=2026` first, for a season index at the current cutoff (ADR 0006).
- `make calibrate` for 2023 to 2026: 22 + 24 + 23 + 22 calibrated, 0 failed; Spa 2025 and Zandvoort 2026 not calibrated, with their reasons (#59).
- `make check` exit 0 (1140 backend tests, coverage 100 %; 283 frontend tests).

## Next

- Phase 7 T3: the regulations of 2023.
