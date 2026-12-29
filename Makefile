PY ?= python3
VENV ?= .venv
SCENARIO ?= hero
SEED ?= 1
BIN := $(VENV)/bin

.PHONY: setup demo ui demo-ui demo-token-check test bench clean

# Same pinned install as CI. The stamp is written only after pip succeeds, so a failed or
# interrupted install is simply retried by the next `make setup`.
$(VENV)/.installed: requirements.lock
	@$(PY) -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Chronicle needs Python 3.11 or newer")'
	@test -x $(BIN)/python || $(PY) -m venv $(VENV)
	$(BIN)/pip install -q -r requirements.lock
	$(BIN)/python -c "import duckdb, langgraph, fastapi, dbt.adapters.duckdb"
	@touch $@

setup: $(VENV)/.installed

# One command: synthetic incident -> verified report -> verified advisory proposal; no decision.
demo: setup
	DO_NOT_TRACK=1 $(BIN)/python scripts/level2_demo.py --scenario "$(SCENARIO)" --seed "$(SEED)"

# Read-only investigator UI. Loopback only; the demo harness routes answer 404.
ui: setup
	DO_NOT_TRACK=1 $(BIN)/uvicorn api.app:app --host 127.0.0.1 --port 8000

# Investigator UI plus the demo harness (run scenarios from the browser).
# Needs CHRONICLE_DEMO_TOKEN (16+ chars); the UI asks for it and sends it as X-Chronicle-Token.
demo-ui: demo-token-check setup
	CHRONICLE_DEMO=1 DO_NOT_TRACK=1 $(BIN)/uvicorn api.app:app --host 127.0.0.1 --port 8000

demo-token-check:
	@if [ -z "$$CHRONICLE_DEMO_TOKEN" ]; then \
		echo "error: CHRONICLE_DEMO_TOKEN is not set. Export a random string of 16+ characters, then run make demo-ui." >&2; \
		exit 1; \
	fi
	@if [ $${#CHRONICLE_DEMO_TOKEN} -lt 16 ]; then \
		echo "error: CHRONICLE_DEMO_TOKEN must be at least 16 characters." >&2; \
		exit 1; \
	fi

test: setup
	DO_NOT_TRACK=1 $(BIN)/python -m pytest -q

bench: setup
	DO_NOT_TRACK=1 $(BIN)/python bench/run_benchmark.py 20

clean:
	rm -rf runtime runtime_bench
