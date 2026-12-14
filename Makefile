.PHONY: bootstrap dev down migrate migration-check test integration lint format check eval

bootstrap:
	uv sync --project backend
	pnpm --dir web install --frozen-lockfile

dev:
	docker compose up --build

down:
	docker compose down

migrate:
	uv run --project backend alembic -c backend/alembic.ini upgrade head

migration-check:
	uv run --project backend alembic -c backend/alembic.ini check

test:
	uv run --project backend pytest -c backend/pyproject.toml
	pnpm --dir web typecheck

integration:
	uv run --project backend pytest -c backend/pyproject.toml -m integration

lint:
	uv run --project backend ruff check .
	pnpm --dir web lint

format:
	uv run --project backend ruff format .

check: lint test

eval:
	cd backend && uv run python -m evals.run
