# Isoglyc

| | |
|---|---|
| **Build** | [![CI](https://github.com/murphyc7/isoglyc/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/murphyc7/isoglyc/actions/workflows/ci.yml) [![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://github.com/murphyc7/isoglyc/blob/main/.pre-commit-config.yaml) |
| **Package** | [![PyPI](https://img.shields.io/pypi/v/isoglyc)](https://pypi.org/project/isoglyc/) [![Python](https://img.shields.io/pypi/pyversions/isoglyc)](https://pypi.org/project/isoglyc/) [![Release](https://img.shields.io/github/v/release/murphyc7/isoglyc)](https://github.com/murphyc7/isoglyc/releases) |
| **Quality** | [![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv) [![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff) [![mypy](https://www.mypy-lang.org/static/mypy_badge.svg)](https://mypy-lang.org/) ![Typed](https://img.shields.io/badge/typing-py.typed-blue) |
| **Project** | [![Licence](https://img.shields.io/github/license/murphyc7/isoglyc)](https://github.com/murphyc7/isoglyc/blob/main/LICENSE) [![Last commit](https://img.shields.io/github/last-commit/murphyc7/isoglyc)](https://github.com/murphyc7/isoglyc/commits/main) ![Status](https://img.shields.io/badge/status-pre--alpha-orange) |
| **Scope** | ![Not a medical device](https://img.shields.io/badge/not%20a%20medical%20device-research%20only-red) |

**Research and education toolkit for hybrid closed loop (HCL) insulin delivery simulation and diabetes data analysis.**

> **Not a medical device.** Isoglyc must not be used to make dosing or treatment decisions, and it never connects to a pump, sensor or any other device. Results are descriptive and carry uncertainty. Talk to your healthcare team about your care. See [ADR-0001](docs/adr/0001-scope-and-non-goals.md).

## What it is for

- **Simulation:** plant models, continuous glucose monitor (CGM) sensor models, insulin models and clean-room generic controllers for in-silico studies.
- **Analysis:** CGM, insulin (pump and pen) and event data from one person's exports or many, with support for several sensor vendors over time.

Simulated runs and real exports share one canonical data model, so the same metrics and reports work on both.

## Status

Pre-alpha (`0.0.x`). Slice 1 (foundation) is in place: packaging, CI, architecture contracts and design decisions. There is no analysis or simulation functionality yet. See the [roadmap](docs/index.md#roadmap).

## Development

Requires Python 3.13 or newer and [uv](https://docs.astral.sh/uv/).

```bash
make sync     # install all extras and dev tools
make check    # lint, type-check, architecture contracts, tests, docs
```

Install the git hooks once:

```bash
uv run pre-commit install
```

See [CONTRIBUTING](CONTRIBUTING.md) before opening a pull request.

## Privacy

Isoglyc processes data locally and has no telemetry. Never commit real health data or paste it into issues. See [SECURITY](SECURITY.md).

## Licence

Apache-2.0. See [LICENSE](LICENSE).
