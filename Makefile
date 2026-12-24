.PHONY: up migrate ingest embed status search ask eval test check

up:
	docker compose up -d

migrate:
	uv run alembic upgrade head

ingest:
	uv run immicite ingest

embed:
	uv run immicite embed

status:
	uv run immicite status

search:
	uv run immicite search "$(Q)"

ask:
	uv run immicite ask "$(Q)"

eval:
	uv run immicite eval $(ARGS)

test:
	uv run pytest

check:
	uv run ruff check .
	uv run ruff format --check .
	uv run lint-imports
	uv run pytest
	test -z "$$(git ls-files data)"
