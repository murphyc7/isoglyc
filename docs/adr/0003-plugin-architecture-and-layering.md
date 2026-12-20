# ADR-0003: Plugin architecture and layering

**Status:** Accepted

## Context

The project aims to support many data sources, plant models, insulin models and controllers over time, from one maintainer and later contributors. It also needs a hard separation between what a controller may see and the simulated truth.

## Decision

1. **Plugins behind stable Protocols,** discovered through entry points: `isoglyc.importers`,  `isoglyc.sensor_models`, `isoglyc.insulin_models`, `isoglyc.plants`, `isoglyc.controllers`, `isoglyc.analyses`. Third-party packages can register implementations without core changes.
2. **Contract test suites** ship in `isoglyc.testing`. Every implementation of an extension point must pass the shared suite (for importers: UTC correctness, idempotent re-import, deduplication, provenance, DST edge cases).
3. **Importer layering:** reader (parse), mapper (vendor to canonical), validator. Importers declare a verification status: `verified` (tested on real exports) or `experimental`.
4. **Layering enforced by `import-linter`** in CI:
    - Controllers never import `plant`, `datamodel` or `simulation` (information barrier).
    - `ingest`, `metrics` and `analysis` never import `plant`, `controllers` or `simulation`.
    - `core` imports nothing else from the package.
5. **One repository, one distribution** with extras (`analysis`, `sim`, later `ml`, `report`, `jax`). The core stays dependency-free. Splitting into several distributions via a `uv` workspace remains possible and would not change import paths.
6. **Python 3.13 minimum,** with 3.14 in the CI matrix.
7. Every importer must pass `isoglyc.testing.contract.run_contract`. Importers installed in the environment are checked automatically by tests/contract. Test data comes from the synthetic generators, which depend on nothing in the library.
8. The generic registry lives in `plugins`. Each plugin Protocol lives beside the code that uses it, for example `Importer` in `ingest`, so `plugins` never imports the data model. An import-linter contract enforces this.
9. Importers receive free-form text settings through `ImportOptions.settings` and document the keys they read. Registries accept `discover=False` so tests see only the importers they register.
10. The CareLink importer reads any section layout (one shared header or one per section) and never uses `Index`.

## Consequences

- Adding a data source is one module, fixtures and passing contract tests.
- The information barrier is a build failure, not a convention.
- Contract suites and Protocols must stay stable, so they need care before 1.0.
