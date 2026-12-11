.PHONY: bootstrap dev down test lint format check

bootstrap:
	uv sync --project backend
	pnpm --dir web install --frozen-lockfile

dev:
	docker compose up --build

down:
	docker compose down

test:
	uv run --project backend pytest
	pnpm --dir web typecheck

lint:
	uv run --project backend ruff check .
	pnpm --dir web lint

format:
	uv run --project backend ruff format .

check: lint test
