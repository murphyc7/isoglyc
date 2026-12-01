# ADR-0005: Numerics and determinism

**Status:** Proposed

## Context

Closed-loop simulation mixes a 5-minute control cadence with continuous-time physiology. Reproducibility, regression testing and later scaling to many virtual patients depend on early choices about time, randomness and array layout.

## Decision

1. **Integer-minute canonical clock.** Time in the simulator is an integer number of minutes. The control step is 5 minutes and the plant sub-steps at 1 minute or finer, so there is no float drift in regression tests.
2. **Keyed RNG streams.** One master seed spawns named `numpy.random.Generator` streams per component (for example `sensor.noise`, `scenario.meals`) from `SeedSequence` with a stable key derived from the name. Adding a component never changes another component's draws.
3. **Batch-first arrays.** Plant, sensor and controller steps take and return arrays with a leading batch axis, even for a batch of one. NumPy is the baseline and JAX can be added as an optional backend later.
4. **Float64 by default,** with explicit tolerances in regression tests instead of exact float equality.
5. **Pure step functions** with explicit, immutable state, so tests are deterministic and vectorisation is straightforward.
6. **Manifest per run:** git commit, seed, package and NumPy versions and the config hash, so any result can be reproduced.

## Consequences

- Slightly more ceremony for single-patient runs, in exchange for a clean path to cohorts.
- Controllers must be written against arrays, which constrains stateful designs.
- Golden-output tests need tolerance bands and versioned reference data.
