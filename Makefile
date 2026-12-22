.PHONY: install seed test benchmark api worker compose-up compose-down

install:
	uv sync

seed:
	uv run python scripts/seed_samples.py

test:
	uv run pytest

benchmark:
	uv run python scripts/run_benchmark.py

api:
	uv run docufoundry serve --host 127.0.0.1 --port 8000

worker:
	uv run docufoundry worker --once

compose-up:
	docker compose up -d

compose-down:
	docker compose down
