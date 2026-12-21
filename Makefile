POETRY := poetry run

.PHONY: help check lint typecheck security licenses test coverage format generate generate-models generate-client \
        generate-working-models clean install update-deps \
        secrets-scan secrets-update secrets-audit ci-requirements

help:
	@echo "Available targets:"
	@echo "  check          Run all checks (lint, typecheck, poetry, tests)"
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
	@echo "  secrets-scan   Scan for secrets using baseline (non-zero exit if new secrets found)"
	@echo "  secrets-update Create or update the .secrets.baseline file"
	@echo "  secrets-audit  Interactively audit the .secrets.baseline file"

check: lint typecheck secrets-scan security licenses
	poetry check
	$(POETRY) pytest -v

lint:
	$(POETRY) ruff check
	$(POETRY) ruff format --check

typecheck:
	$(POETRY) mypy pazufa_corelib

security:
	# Ignored vulnerabilities are listed in pip-audit-ignore.yaml
	$(POETRY) python -m tools.run_pip_audit
	$(POETRY) python -m tools.run_pip_audit -r tools/ci-requirements.txt --require-hashes --disable-pip

licenses:
	# cffi pulls in MIT-0 on Linux only; macOS would fail on the unused safe license
	$(POETRY) pylic check $(if $(filter Darwin,$(shell uname -s)),--allow-extra-safe-licenses)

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
	$(POETRY) detect-secrets scan --baseline .secrets.baseline

secrets-update:
	$(POETRY) detect-secrets scan --update .secrets.baseline || \
	  $(POETRY) detect-secrets scan > .secrets.baseline

secrets-audit:
	$(POETRY) detect-secrets audit .secrets.baseline