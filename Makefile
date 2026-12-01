.PHONY: sync lint format type arch test docs check

sync:
	uv sync --all-extras --group dev --group docs

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff check --fix .
	uv run ruff format .

type:
	uv run mypy

arch:
	uv run lint-imports

test:
	uv run pytest

docs:
	uv run mkdocs build --strict

check: lint type arch test docs
