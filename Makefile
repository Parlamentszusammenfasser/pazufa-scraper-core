POETRY := poetry run
RUN_CHECKS := $(POETRY) python -m tools.run_checks
# Steps `make check` runs in parallel; the runner needs 1 for verbose output.
J ?= 4

.PHONY: help check lint typecheck security licenses test coverage format generate generate-models generate-client \
        generate-working-models clean install update-deps \
        secrets-scan secrets-update secrets-audit ci-requirements

help:
	@echo "Available targets:"
	@echo "  check          Run all checks, keep going on failure, print a summary"
	@echo "                 (runs J=4 steps in parallel; V=1 streams all output, one step at a time;"
	@echo "                  ERRORS=short|none limits the output of failed steps, WARNINGS=1 prints warnings)"
	@echo "  lint           Run ruff linter and formatter check"
	@echo "  typecheck      Run mypy"
	@echo "  security       Run pip-audit"
	@echo "  licenses       Run pylic license compliance check"
	@echo "  test           Run pytest"
	@echo "  coverage       Run pytest with coverage report"
	@echo "  format         Auto-fix lint issues and reformat"
	@echo "  generate       Regenerate API models, working models and client"
	@echo "  generate-models Regenerate Pydantic API models with datamodel-codegen"
	@echo "  generate-working-models Regenerate the all-optional mirror of api_model.py"
	@echo "  generate-client Regenerate the OpenAPI client"
	@echo "  clean          Remove build artifacts and caches"
	@echo "  install        Install dev dependencies"
	@echo "  update-deps    Update poetry.lock to releases at least 7 days old"
	@echo "  ci-requirements Update the hash-pinned CI tools (needs uv)"
	@echo "  secrets-scan   Check the tracked files against the baseline (non-zero exit if new secrets found)"
	@echo "  secrets-update Create or update the .secrets.baseline file"
	@echo "  secrets-audit  Interactively audit the .secrets.baseline file"

# The steps and their commands live in tools/run_checks.py (also usable without
# make: poetry run python -m tools.run_checks). `make -v` is Make's own flag,
# hence V=1 for verbose.
check:
	$(RUN_CHECKS) $(if $(V),-v,-j $(J)) $(if $(ERRORS),--errors $(ERRORS)) $(if $(WARNINGS),--show-warnings)

# Single steps stream their output live.
lint:
	$(RUN_CHECKS) -v lint format-check

typecheck:
	$(RUN_CHECKS) -v typecheck

security:
	# Ignored vulnerabilities are listed in pip-audit-ignore.yaml
	$(RUN_CHECKS) -v security security-ci

licenses:
	$(RUN_CHECKS) -v licenses

test:
	$(POETRY) pytest -v

coverage:
	$(POETRY) pytest --cov=pazufa_corelib --cov-report=term-missing --cov-report=xml

format:
	$(POETRY) ruff check --fix
	$(POETRY) ruff format

generate: generate-models generate-working-models generate-client

generate-models:
	$(POETRY) datamodel-codegen

# Runs after generate-models only by convention; its source is the handcrafted
# api_model.py, not the spec, so update that first when the API changes.
generate-working-models:
	$(POETRY) python tools/generate_working_models.py

generate-client:
	$(POETRY) python tools/generate_openapi_client.py

clean:
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type d -name .mypy_cache -exec rm -rf {} +
	find . -type d -name .pytest_cache -exec rm -rf {} +
	rm -rf dist/ coverage.xml

install:
	poetry install --with dev

# Only releases at least a week old, so a compromised one has time to be pulled.
# A fixed vulnerability beats that rule; exempt the package to get the fix:
#   POETRY_SOLVER_MIN_RELEASE_AGE_EXCLUDE=filelock make update-deps
update-deps:
	@poetry config solver.min-release-age > /dev/null  # fails on Poetry < 2.4, which would ignore the rule
	POETRY_SOLVER_MIN_RELEASE_AGE=7 poetry update --with dev

# Only releases at least 7 days old, so a compromised one has time to be pulled.
ci-requirements:
	uv pip compile tools/ci-requirements.in -o tools/ci-requirements.txt --upgrade --quiet \
	  --generate-hashes --universal --python-version 3.12 --only-binary :all: --exclude-newer "7 days"

secrets-scan:
	$(RUN_CHECKS) -v secrets-scan

secrets-update:
	$(POETRY) detect-secrets scan --update .secrets.baseline || \
	  $(POETRY) detect-secrets scan > .secrets.baseline

secrets-audit:
	$(POETRY) detect-secrets audit .secrets.baseline