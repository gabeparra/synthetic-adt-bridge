.PHONY: test
ENGINE ?= podman
RUN = uv run --locked
test:
	$(RUN) ruff check bridge tests
	$(RUN) ruff format --check bridge tests
	ENGINE=$(ENGINE) $(RUN) python -m pytest -q
