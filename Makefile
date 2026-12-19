export PATH := $(CURDIR)/.venv/bin:$(CURDIR)/.bin:$(PATH)
.PHONY: check e2e bench-smoke dev gen-client demo demo-correct demo-defective demo-v2

PORT ?= 8081
DEMO_VARIANT ?= correct

check:
	ruff check src tests demo
	ruff format --check src tests demo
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
	scripts/bench.sh

dev:
	scripts/dev.sh

gen-client:
	scripts/gen_client.sh

demo-correct: DEMO_VARIANT = correct
demo-defective: DEMO_VARIANT = defective
demo-v2: DEMO_VARIANT = v2

demo demo-correct demo-defective demo-v2:
	DEMO_VARIANT="$(DEMO_VARIANT)" uv run uvicorn demo.bookstore.app:app --host 127.0.0.1 --port "$(PORT)"
