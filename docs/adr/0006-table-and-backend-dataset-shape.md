# ADR-0006: Table backend and Dataset shape

**Status:** Proposed (2026-12-19). Supersedes the 2026-12-13 [draft](https://github.com/murphyc7/isoglyc/blob/4bf6007b64409c4570bdac6bab553d68c5c6b646/docs/adr/0006-table-and-backend-dataset-shape.md).

## Context

ADR-0002 defines one canonical schema for real exports and simulator output, but it leaves open the table backend, the column layout, persistence and the treatment of original units. PR 1 of slice 2 chose provisional answers. Inspecting a real CareLink export (780G with a Simplera sensor, structure only, no values recorded here) showed that the provisional insulin table did not match what the export contains. This revision records the corrected decisions.

## What the export showed

- Insulin appears as three different kinds of record, not one:
  - boluses, two rows each (a request row and a completion row)
  - a programmed basal rate that changes at fixed times, which is a schedule and not delivered insulin
  - automatic insulin as one total per local date, with no time-resolved delivery
- The glucose values are on a 0.1 mmol/L grid and are not whole mg/dL.
- Timestamps are local pump time with no offset. One manual clock set-back appears in the data, and the file mixes newest-first ordering across blocks.

## Decision

1. **pandas is the table backend.** It is confined to `datamodel/tables.py` and `datamodel/dataset.py`. The `core` package stays standard library only, and import-linter enforces both rules.
2. **Canonical tables.** Every table has `utc` (timezone-aware UTC, sorted ascending) and `offset_minutes` (integer, the recording clock's UTC offset). Required columns may not be empty, extra columns are allowed and kept.

   | Table | One row is | Further required columns |
   |---|---|---|
   | glucose | one reading | `glucose_mgdl` (positive, finite), `session_id`; unique per `(session_id, utc)` |
   | boluses | one bolus, timed at the request | `units_requested`, `units_delivered` (may be empty unless status is delivered), `source`, `provenance`, `status` |
   | carbs | one carbohydrate entry | `grams` (non-negative, finite) |
   | basal_schedule | a programmed rate starting at `utc` | `rate_u_per_h` (non-negative). This is not delivered insulin |
   | auto_insulin_daily | one local date's total | `local_date` (ISO, unique), `units`. This is not time-resolved |

   `status` is `delivered`, `cancelled` or `not_delivered`. Provenance is the ADR-0002 enum.
3. **Capabilities.** `BASAL_DELIVERY` is removed. `BASAL_SCHEDULE` and `AUTO_INSULIN_DAILY` are added. Each table maps to exactly one capability, and a table and its capability must agree in both directions. `BASAL_INJECTIONS`, `PUMP_SETTINGS` and `LOOP_STATE` are rejected until they have tables.
4. **Original units are kept per session** (`SensorSession.original_unit`), not per record. The export's values sit on a 0.1 mmol/L grid, so converting to mg/dL loses nothing the source had. This amends ADR-0002, which said per record.
5. **`Dataset` is validated on construction.** It is a frozen dataclass compared by identity. `schema_version` is 2 and the manifest carries per-table row counts.
6. **Importer rules (for the CareLink importer PR, recorded here so the schema is justified):**
   - a bolus is identified by its number plus a one-hour window, because numbers are reused more than a day apart; request and completion rows are paired, and cancellations are attached by time
   - a wizard row is linked by identical timestamp, with a nearest-time fallback
   - basal rows are loaded into `basal_schedule` and never summed as insulin
   - the clock is resolved with a configured zone plus the file-order boundary of a manual clock change; DST handling uses `fold` per segment
   - overlapping exports are de-duplicated by content, not by the per-file `Index`
   - for devices that follow a zone, wall times are resolved in chronological order: a repeated wall time is read as its first occurrence unless time has stepped backwards into it. Resolution is exact when readings are closer together than the clock change. Hand-set clocks are reported as `clock_step_unexplained` and need a vendor-specific resolver.
   - Sensor sessions: all glucose from one file goes in one session. Detecting sensor changes is deferred, so H8 stays Open.

## Open items

| Item | Options | Needed before |
|---|---|---|
| `events` table (alerts, suspends, fills, rewinds, fingersticks, calibrations) | Add as a separate table and capability | Any loop-behaviour analysis |
| Wizard fields (carb ratio, correction, targets) | A `wizard` table, or `PUMP_SETTINGS` | Bolus-calculator analyses |
| Persistence | Parquet directory plus `manifest.json` with a sha256 per table | The first save or load command |
| Validation library | Keep hand-written validators, or adopt `pandera` | More tables |
| Backend | Stay with pandas, or Polars if profiling demands it | Slice 3 |
| `not_delivered` status | Confirm it occurs in real data, otherwise remove | The CareLink importer |

## Consequences

- Insulin-on-board from this export can only use boluses. Automatic insulin is daily totals, so any bolus-only estimate understates the real value. Analyses must carry an evidence note saying so (hazard log H8).
- Swapping the backend later means changing two modules, as long as DataFrame use outside `datamodel` stays thin.
- Validation runs on every construction. Revisit if profiling shows a cost.
- `Timestamp` equality ignores the offset, so tests assert offsets explicitly.
- Per-session units are lossy for a source that mixes units. Such a source would need a schema change, which `schema_version` allows.