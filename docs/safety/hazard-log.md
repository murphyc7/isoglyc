# Hazard log

Isoglyc is not a medical device and makes no compliance claim. This log borrows the discipline of risk management (as in ISO 14971) so that foreseeable misuse and error are considered and tested.

| ID | Hazard | Cause | Mitigation | Status |
|---|---|---|---|---|
| H1 | Output taken as dosing advice | Users read estimates as recommendations | Descriptive wording, standing disclaimer in CLI and reports, no setting recommendations (ADR-0001) | Open |
| H2 | Unit confusion (mg/dL vs mmol/L) | Mixed units, conversion errors | mg/dL canonical, original units preserved, property tests on conversion, unit shown on every output | Mitigated for conversion |
| H3 | Misaligned timestamps | DST, travel, clock drift, naive datetimes | UTC plus offset, naive datetimes banned, explicit DST tests | Open |
| H4 | Importer mis-maps insulin or carbs | Vendor format quirks or changes | Contract tests, verification status, versioned format detection, provenance | Open |
| H5 | Simulation read as clinical evidence | Over-interpretation of in-silico results | Docs label results as in-silico and model-dependent, validation docs | Open |
| H6 | Health data leaked | Data committed or pasted into issues | Gitignore, pre-commit and CI data guard, SECURITY.md, issue templates | Mitigated |
| H7 | Inferred insulin or meals treated as truth | Latent-variable estimates presented without uncertainty | Provenance `inferred`, uncertainty intervals, evidence notes | Open |
| H8 | Sensor sessions mixed | Different devices combined without accounting for bias | Per-session reporting, sensor session as first-class entity | Open |
| H9 | Automatic insulin available as daily totals only | The pump export gives automatic insulin as one total per local date, not as time-resolved delivery, so a bolus-only insulin-on-board estimate understates active insulin in auto mode | Capability named `AUTO_INSULIN_DAILY` and kept separate from `BOLUS_DOSES`; analyses that need insulin on board must state this limit in their evidence note | Open |
| H10 | Basal schedule mistaken for delivered insulin | Programmed basal rate rows in an export are summed or plotted as if they were insulin delivered, which is wrong in auto mode where delivery differs from the programmed rate | `basal_schedule` table has a rate column (`rate_u_per_h`) and no `units` column, its docstring says it is not delivered insulin, and a test asserts the column is absent; importer must never sum these rows | Open |
| H11 | Glucose unit misread in a generic CSV | A file without a unit in its header is read as mmol/L or mg/dL from the values, and a wrong guess scales every reading by about 18 | Header and the `unit` setting take priority; the values decide only by median against a cut-off of 35; an `unit_inferred` issue is always raised and reports must show the unit | Open |
| H12 | Daylight saving or hand-set clock misread | Wall times are read in the assumed zone, so a hand-set clock, a file that starts in a repeated hour, or readings spaced wider than the clock change can place readings an hour out | The resolver reports repeated, skipped, unexplained and ambiguous-start cases as import issues; property tests cover five zones including a 30 minute change; CareLink gets its own hand-set-clock resolver | Open |