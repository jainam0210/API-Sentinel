export PATH := $(CURDIR)/.venv/bin:$(CURDIR)/.bin:$(PATH)
.PHONY: check e2e bench-smoke dev gen-client gen-compat media demo demo-correct demo-defective demo-v2 demo-library petstore

PORT ?= 8081
DEMO_VARIANT ?= correct
PETSTORE_PORT ?= 8083

check:
	ruff check src tests
	ruff format --check src tests
	mypy src
	pytest -m "not e2e and not slow"
	pnpm -C web lint
	pnpm -C web typecheck
	pnpm -C web test
	pnpm -C web build
	@set -eu; tmp=$$(mktemp --suffix=.d.ts); trap 'rm -f "$$tmp"' EXIT; scripts/gen_client.sh "$$tmp"; cmp "$$tmp" web/src/api/schema.d.ts

e2e:
	pytest -m e2e
	pnpm -C web e2e

bench-smoke:
	python bench/run_bench.py --suite all --seeds 1 --budget 48 --smoke

dev:
	scripts/dev.sh

gen-client:
	scripts/gen_client.sh

gen-compat:
	python -m tests.unit.spec.compatibility > docs/COMPATIBILITY.md

media:
	scripts/record_media.sh

demo-correct: DEMO_VARIANT = correct
demo-defective: DEMO_VARIANT = defective
demo-v2: DEMO_VARIANT = v2

demo demo-correct demo-defective demo-v2:
	DEMO_VARIANT="$(DEMO_VARIANT)" uv run uvicorn demo.bookstore.app:app --host 127.0.0.1 --port "$(PORT)"

demo-library:
	DEMO_VARIANT="$(DEMO_VARIANT)" python -m uvicorn demo.library.app:app --host 127.0.0.1 --port "$(PORT)"

petstore:
	PETSTORE_PORT="$(PETSTORE_PORT)" docker compose --profile demo up -d petstore
