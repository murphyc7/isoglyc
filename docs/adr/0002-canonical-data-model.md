# ADR-0002: Canonical data model and capability tiers

**Status:** Accepted

## Context

Isoglyc must analyse real exports from several CGM, pump and pen sources over time, and also
analyse simulator output. Sources differ in sampling interval, units, completeness and what they
record. Silent assumptions (resampling, unit guesses, time zones) are the main source of error.

## Decision

1. **One canonical schema** (`Dataset`) for real and simulated data. A simulated run is a synthetic dataset.
2. **Capability tiers.** Datasets declare capabilities: `CGM`, `CARBS`, `BOLUS_DOSES`,  `BASAL_INJECTIONS`, `BASAL_DELIVERY`, `PUMP_SETTINGS`, `LOOP_STATE`. Tiers: T0 CGM only, T1 plus carbs or events, T2 plus pen doses, T3 plus pump delivery, settings and loop state. Analyses declare `requires=` and `optional=` capabilities and degrade gracefully.
3. **Evidence notes.** Results state what they rest on (for example "IOB estimated from logged doses; 14% of days have no logged bolus").
4. **Sensor sessions are first-class:** manufacturer, model, nominal sampling interval, original units, warm-up, calibration events, start and end. Analyses report per session.
5. **Provenance on every insulin record:** `pump_auto`, `pump_manual`, `pen_smart`, `pen_logged`, `inferred`, plus a completeness score and the raw source record identifier.
6. **Time:** timestamps are UTC with the original local offset retained. Naive datetimes are rejected. DST, travel and clock drift have explicit tests.
7. **Units:** glucose is mg/dL internally, the original unit and value are preserved per session (see [ADR-0006](./0006-table-and-backend-dataset-shape.md)), and display units (mg/dL or mmol/L) are chosen per report. Insulin in units (U), carbohydrate in grams.
8. **No silent resampling.** Metrics are time-weighted over irregular sampling. Interpolation is explicit and logged.
9. **Data-sufficiency gating** precedes headline metrics, following the consensus CGM guidance.
10. **Latent data:** when insulin or meals are absent, they are latent and inferred values are labelled hypotheses with uncertainty.

## Consequences

- Importers do more work (sessions, provenance, completeness) but downstream code is simpler.
- Every analysis must state its required capabilities, which makes degradation explicit.
- Open for slice 2: serialisation format (likely Parquet plus a JSON manifest) and the dataframe library (pandas first, with the option to revisit).
