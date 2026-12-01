# Isoglyc

Research and education toolkit for hybrid closed loop (HCL) insulin delivery simulation and diabetes data analysis.

!!! warning "Not a medical device"
    Isoglyc must not be used to make dosing or treatment decisions and never connects to a pump, sensor or other device. Results are descriptive and carry uncertainty. See [ADR-0001](adr/0001-scope-and-non-goals.md).

## Two purposes, one data model

- **Simulation:** plant, sensor, pump and insulin models with clean-room generic controllers.
- **Analysis:** continuous glucose monitor (CGM), insulin (pump and pen) and event data from one or many sensor vendors.

Simulated runs and real exports share one canonical schema, so metrics and reports work on both.

## Roadmap

Each slice is demonstrable and independently mergeable.

1. **Foundation** (current): repository, CI, ADRs, architecture contracts, governance.
2. **First useful slice:** `Dataset` and `SensorSession`, CareLink importer, time-weighted CGM metrics, HTML report with a mmol/L toggle.
3. **Second importer:** Dexcom Clarity if data is available, otherwise the generic CSV mapper.
4. **Forecasting benchmark:** baselines, leakage-safe evaluation, first ML model.
5. **Simulator:** Hovorka plant, sensor profiles, insulin models, batched stepping.
6. **Controllers:** generic PID with a safety layer; behavioural-fingerprint comparison.
7. **Inference and identification:** latent insulin and meal estimation.
8. **Advanced:** MPC, ML-in-the-loop control, vectorised or JAX plant, cohort studies.
