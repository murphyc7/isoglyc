# Development

## Setup

Requires Python 3.13 or newer and [uv](https://docs.astral.sh/uv/).

```bash
make sync
uv run pre-commit install
make check
```

`make check` runs lint, formatting, `mypy --strict`, architecture contracts, tests and the docs build, the same as CI.

## Conventions

- Small commits with descriptive commit comments.
- Significant decisions get an ADR in `docs/adr/`.
- Real health data never enters the repository. Use `tests/fixtures/synthetic/`.

## Releasing

Update `CHANGELOG.md` and the version in `pyproject.toml` and `CITATION.cff`, merge to `main`, then push a `vX.Y.Z` tag. The release workflow builds and publishes through trusted publishing.
