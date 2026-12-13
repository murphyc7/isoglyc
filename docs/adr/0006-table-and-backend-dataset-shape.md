# ADR-0006: Table backend and Dataset shape

**Status:** Proposed

## Context

ADR-0002 defines one canonical schema for real exports and simulator output, but it leaves open the table backend, the exact column layout, how a `Dataset` is persisted, and how original glucose units are kept. The first data model code has to make these choices to be usable. This ADR records what the code does and lists what is still open.

## Decision

1. **pandas is the table backend.** It comes in through the `analysis` extra and fits the scikit-learn and plotting tools planned for the ML and reporting work. It is confined to `datamodel/tables.py` and `datamodel/dataset.py`. The `core` package stays standard
   library only, and an import-linter contract enforces both rules.
2. **Three canonical tables,** glucose, insulin and carbohydrate. Every table has:
   - `utc`: timezone-aware UTC instants, sorted ascending. Validators check the time zone, not the resolution, because pandas 2.x and 3.x differ on it.
   - `offset_minutes`: integer, the UTC offset of the recording clock.

   | Table | Further required columns |
   |---|---|
   | glucose | `glucose_mgdl` (positive, finite), `session_id` |
   | insulin | `units` (non-negative, finite), `kind`, `provenance` |
   | carbs | `grams` (non-negative, finite) |

   Required columns may not contain missing values, and extra columns are allowed and kept. Glucose rows must be unique per `(session_id, utc)`. Ids, kinds and provenance use the pandas `string` dtype in the builders, and an empty frame is accepted whatever its dtype.
3. **Insulin kinds** are `bolus`, `basal_delivery` (the small automatic amounts a pump delivers each cycle, in units) and `basal_injection`. Each maps to a capability, and a table may not contain a kind whose capability is undeclared. These kinds are provisional until a real CareLink export has been inspected.
4. **`Dataset` is validated on construction.** It is a frozen dataclass compared by identity. It checks session ids, that every glucose row refers to a known session, and that the declared capabilities and the tables agree in both directions. `PUMP_SETTINGS` and
   `LOOP_STATE` are rejected until they have tables.
5. **The manifest** carries `schema_version`, `dataset_id`, `source`, capability names, sessions and per-table row counts. `Dataset.from_manifest` checks the version and the row counts against the tables it is given. Writing and reading the tables themselves is not part of this decision.

## Open items

| Item | Options | Needed before |
|---|---|---|
| Original glucose units | ADR-0002 says original units and values are kept per record, but the model keeps only `original_unit` per session. Either accept this, or add an optional `original_value` column | The CareLink importer |
| Persistence | A directory of Parquet files (via `pyarrow`, once its 3.14 wheel support is confirmed) plus `manifest.json` with a sha256 per table | The first command that saves or loads a dataset |
| Validation library | Keep the hand-written validators, or adopt `pandera` | Adding more tables |
| Backend | Stay with pandas, or move to Polars if real-data volume or speed demands it | Slice 3, after profiling |

## Consequences

- Swapping the backend later means changing two modules, but any code that uses DataFrame methods outside `datamodel` would also need changing, so keep such use thin.
- Validation runs on every construction, which is safe and has a cost at large row counts. Revisit this if profiling shows it matters.
- Because `Timestamp` equality ignores the offset, tests assert offsets explicitly, and anything that deduplicates by time must decide how to treat differing offsets.
- Keeping original units only per session is lossy for sources that mix units or round values, so the importer work may force the `original_value` decision early.
- The three table schemas and the insulin kinds may change once the real export is inspected, and `schema_version` exists so that such a change can be versioned.