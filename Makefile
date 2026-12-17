# The gate the repo points at. pyproject.toml, clients/rustfmt.toml and
# clients/deny.toml all name a make target, and there was no Makefile, so the
# command a reader was sent to run failed with "No rule to make target".
#
# ci runs what ci.yml runs, in the same order, so a green make ci here means the
# same thing it means on a runner.

PY := python3
RUFF := $(PY) -m ruff
MYPY := $(PY) -m mypy

.PHONY: ci ci-lint ci-types ci-python fmt ci-deps

ci: ci-lint ci-python

# Ruff first: a syntax error makes mypy's output noise.
ci-lint:
	$(RUFF) check src/drishti tests
	$(MYPY) --strict src/drishti

ci-types:
	$(MYPY) --strict src/drishti

# The floor and the empty-report guard are the two things ci.yml checks, so they
# are the two things this target checks: a run that imports nothing reports 100
# percent of nothing.
ci-python:
	$(PY) -m pytest -q -rs --cov=drishti --cov-report=term --cov-fail-under=80
	@$(PY) -c "import pathlib,sys; f=pathlib.Path('.coverage'); sys.exit('coverage measured nothing: .coverage is missing') if not f.is_file() else print('coverage data written')"

fmt:
	$(RUFF) format src/drishti tests

# The Rust clients keep their own policy (clients/deny.toml). Missing cargo is a
# failure with a sentence, not a silent skip.
ci-deps:
	@command -v cargo >/dev/null 2>&1 || { echo "cargo is not installed: ci-deps needs a Rust toolchain"; exit 1; }
	cd clients && cargo deny check
