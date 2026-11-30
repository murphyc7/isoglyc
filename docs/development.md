# Development

## Setup

Requires Python 3.13 or newer and [uv](https://docs.astral.sh/uv/).

```bash
make sync
uv run pre-commit install --hook-type pre-commit --hook-type commit-msg
make check
```

`make check` runs lint, formatting, `mypy --strict`, architecture contracts, tests and the docs build, the same as CI.

## Conventions

- Conventional Commits, signed off with `git commit -s`.
- Significant decisions get an ADR in `docs/adr/`.
- Real health data never enters the repository. Use `tests/fixtures/synthetic/`.

## First-time repository setup (GitHub)

1. Protect `main`: require pull requests, one approving review, code owner review, the CI jobs (`quality`, `test`, `docs`, `build`), linear history, no force pushes.
2. Require signed commits (optional but recommended).
3. Enable private vulnerability reporting and Dependabot alerts.
4. Create an environment named `pypi` and add a PyPI trusted publisher for owner `murphyc7`, repository `isoglyc`, workflow `release.yml`, environment `pypi`.
5. Adopt the Contributor Covenant as the code of conduct via GitHub's community standards page.
6. Tag `v0.0.1` to publish the placeholder release and secure the PyPI name.

## Releasing

Update `CHANGELOG.md` and the version in `pyproject.toml` and `CITATION.cff`, merge to `main`, then push a `vX.Y.Z` tag. The release workflow builds and publishes through trusted publishing.
