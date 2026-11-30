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
