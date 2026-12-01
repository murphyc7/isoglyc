# ADR-0001: Scope and non-goals

**Status:** Proposed

## Context

Isoglyc simulates insulin delivery and analyses glucose and insulin data. Software that analyses a person's data and suggests changes can fall under medical-device regulation (in the UK, the MHRA's rules on software as a medical device). The project is a learning and research effort and must not drift there by accident.

## Decision

1. **Research and education only.** Isoglyc is not a medical device and makes no clinical claims.
2. **Descriptive, not prescriptive.** Outputs never recommend doses, settings, targets or treatment changes. Retrospective estimates (for example effective sensitivity) are descriptive statistics with uncertainty intervals and an evidence note, never settings.
3. **No device I/O.** No Bluetooth, pump or sensor communication, no real-time use, and no control of real insulin delivery.
4. **Clean-room controllers.** Controllers are implemented from the open literature. Behaviour inferred from a manufacturer's system is compared through behavioural fingerprints and is always labelled hypothesis-generating.
5. **Privacy by design.** Local processing only, no telemetry, no real health data in git, synthetic fixtures for tests.
6. **Enforcement in code.** The standing disclaimer is attached to CLI output and report footers and is covered by tests.
7. **Changing scope** requires a new ADR superseding this one and a regulatory review before any code is written.

## Consequences

- Reports and APIs need wording and structure that avoid advice, which constrains some features.
- Some useful analyses (for example setting optimisation) are deliberately out of scope.
- Importers and fixtures need extra care to avoid personal data.
- Follow-up: add lint rules banning networking and Bluetooth imports in the library.
