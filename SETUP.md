# Setup

This document describes how to install and set up the corelib, currently the only library in this monorepo.

Module-specific setup has its own files: [SETUP_LLM.md](SETUP_LLM.md) and
[SETUP_NORMALIZATION.md](SETUP_NORMALIZATION.md).

## Requirements

- Python 3.12 to 3.15
- [uv](https://docs.astral.sh/uv/getting-started/installation/) for development

For the full dependency list, see [pyproject.toml](pyproject.toml).

## Installation

### Stable

Install from [PyPI](https://pypi.org/project/pazufa-corelib/) using uv, Poetry, or pip.

From 1.0 on, only a new major version contains breaking changes (see [Versioning](CONTRIBUTING.md#versioning)), so pin
below the next major release. The examples below allow version `1.0` and above, but under `2.0`.

If you are upgrading from 0.3 or 0.4, follow the [migration guide](https://wiki.pazufa.de/de/scraper-core/corelib/migration_1) (German).

**Poetry:**

```bash
poetry add "pazufa_corelib~=1.0"
```

**uv:**

```bash
uv add "pazufa_corelib~=1.0"
```

**pip:**

```bash
pip install "pazufa_corelib~=1.0"
```

### Release candidates

Before larger changes, a release candidate such as `1.0.0rc1` may be on PyPI. pip, uv and Poetry only install it if you
ask for it, so pin it exactly to try it out:

```bash
uv add "pazufa_corelib==1.0.0rc1"
```

### Development

Clone the repository and install it with dev dependencies:

```bash
git clone https://codeberg.org/PaZuFa/pazufa-scraper-core.git
cd pazufa-scraper-core
make install  # uv sync
```

This uses Python 3.15 (`.python-version`); uv downloads it if it is missing. To try another supported version, run e.g.
`uv run --isolated --python 3.12 pytest`, which leaves your `.venv` alone.

Or install the latest unreleased state of `main` directly into another project:

**Poetry:**

```bash
poetry add "git+https://codeberg.org/PaZuFa/pazufa-scraper-core.git@main"
```

**uv:**

```bash
uv add "git+https://codeberg.org/PaZuFa/pazufa-scraper-core.git@main"
```

**pip:**

```bash
pip install "git+https://codeberg.org/PaZuFa/pazufa-scraper-core.git@main"
```

## Importing pazufa_corelib

The package is installed and imported as `pazufa_corelib`. (PEP 503 normalization means `pip install pazufa-corelib` is
also accepted.)

**API client** — authenticated HTTP client for the PaZuFa backend API:

```python
from pazufa_corelib.api_client import AuthenticatedClient, Client
```

**API models** — Pydantic models for the data sent to the backend, and their all-optional mirror for building objects step
by step (see [Working models](CONTRIBUTING.md#working-models)):

```python
from pazufa_corelib.api_model import Dokument, Station, Vorgang
from pazufa_corelib.api_model_working import WorkingVorgang
from pazufa_corelib import validate_for_upload
```

**Conversion** — from working models to the models that are uploaded, and from objects of the API client to either:

```python
from pazufa_corelib.api_convert import to_api_model, from_client_model, working_from_client_model
```

**Uploader** — checks Vorgänge and Sitzungen, uploads them to the backend and retries temporary failures. It converts
working models and objects of the API client itself:

```python
import logging

from pydantic import ValidationError

from pazufa_corelib import UploadValidationError
from pazufa_corelib.uploader import Uploader, UploadAuthError, UploadError

LOGGER = logging.getLogger(__name__)


async def upload_all(vorgaenge, api_url, api_key, scraper_id):
    async with Uploader(api_url, api_key, scraper_id) as uploader:
        for vorgang in vorgaenge:
            try:
                await uploader.upload_vorgang(vorgang)
            except (ValidationError, UploadValidationError) as error:
                LOGGER.warning("Not sent, the data is invalid: %s", error)
            except UploadAuthError:
                raise  # the API key is rejected, so every further upload would fail
            except UploadError as error:
                LOGGER.error("Not stored by the backend: %s", error)
```

The API key needs the scope `collector`. `async with` raises `BackendUnavailableError` if the backend can't be reached or
rejects the key. Careful with `upload_sitzungstag(parlament, datum, sitzungen)`: it replaces the whole day, so the
backend deletes stored Sitzungen that are missing from the list. Tutorial, configuration and error handling are in the
[wiki](https://wiki.pazufa.de/de/scraper-core/corelib/Uploader) (German).

**Normalization** — text, date, URL, and hash helpers, and resolvers for names and Schlagworte:

```python
from pazufa_corelib.normalization import normalize_datum, normalize_volltext, normalize_url
from pazufa_corelib.normalization import hash_text, hash_bytes
from pazufa_corelib.normalization import AuthorResolver, OrganizationResolver, SchlagwortResolver
```

**LLM enrichment** — connector, Pydantic result models, and prompt templates:

```python
from pazufa_corelib.llm import LLMConnector
from pazufa_corelib.llm import ZusammenfassungResult, SchlagworteResult
from pazufa_corelib.llm import ZUSAMMENFASSUNG_PROMPT, SCHLAGWORTE_PROMPT
```

**Cache** — key-value cache with a file system backend:

```python
from pazufa_corelib.cache import Cache, FileSystemBackend
```

## Observability

**Decision (#164): the corelib stays out of observability.** It is a library, not an application, so it neither
integrates OpenTelemetry nor depends on any metrics, logging or tracing stack. The scraper that uses it chooses and sets
up its own (Loki, Prometheus, OTel, …). The corelib only hands over what it knows: plain log records and the numbers
below, which the scraper pushes wherever it likes.

- **Logs:** every module logs to `logging.getLogger(__name__)` (`pazufa_corelib.*`). Records reach whatever handlers the
  scraper puts on the root logger.
- **LLM usage:** `LLMConnector.prompt_tokens`, `completion_tokens`, `reasoning_tokens` (part of completion) and
  `cost_usd` add up over every provider response of one connector, including validation retries and failed
  extractions. `cost_usd` is the cost the provider reports (OpenRouter does). It stays `None` until a provider reports a
  cost, so "not reported" can't be mistaken for "free". Calls that fail without a response (timeouts, connection errors)
  count neither tokens nor cost.
- **Uploads:** every upload yields an `UploadResult`, a failed one in `UploadError.result`. `request_seconds` is the time
  spent on requests, `duration_seconds` also includes waiting (rate limit, outage, retries), so measure the backend with
  the first. `error_type` names the httpx exception if there was no response. `Uploader.upload_stats` and
  `validation_stats` only ever grow, `backend_status` and `api_key_expires_at` are current values. The retry logs name the
  object in `extra` (`endpoint` with `api_id`, or with `parlament` and `datum`).
- **Normalization:** the resolution objects carry `score`, `matched` and `changed`, so a scraper can count outcomes
  itself.

**Tracing needs no corelib code.** OpenTelemetry carries the trace context in `contextvars`, not in function
arguments. Setting up the OTel SDK alone is not enough, though: the `traceparent` header is added by the httpx
instrumentation, which the scraper has to enable once, after setting up its tracer provider. Because the API client uses
httpx, its requests to the backend then become child spans of the scraper's current span and carry the header.
The litellm callback does the same for LLM calls:

```python
import os

import litellm
from litellm.integrations.opentelemetry import OpenTelemetry, OpenTelemetryConfig
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

HTTPXClientInstrumentor().instrument()  # API client: client spans and traceparent header
# Without it, litellm writes onto the parent span, which has ended when its callback runs.
os.environ.setdefault("USE_OTEL_LITELLM_REQUEST_SPAN", "true")
# An instance, not the string "otel", so litellm reuses the global tracer provider.
# NO_CONTENT: otherwise litellm records prompts and responses.
litellm.callbacks.append(
    OpenTelemetry(config=OpenTelemetryConfig(capture_message_content="NO_CONTENT"))
)
```

The httpx instrumentation covers the `Uploader` too: each attempt and each check of the backend becomes a child span of the
span in which the scraper starts the upload. To record the result of an upload as a metric:

```python
from opentelemetry import metrics

from pazufa_corelib.uploader import UploadError, UploadResult

# With explicit buckets: the default ones are made for milliseconds.
UPLOAD_SECONDS = metrics.get_meter("my_scraper").create_histogram(
    "scraper.api.upload.duration",
    unit="s",
    explicit_bucket_boundaries_advisory=[0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30],
)


def record(result: UploadResult) -> None:
    attributes = {"endpoint": result.endpoint, "outcome": result.outcome.value}
    if result.error_type is not None:
        attributes["error.type"] = result.error_type
    UPLOAD_SECONDS.record(result.request_seconds, attributes)


async def upload(uploader, vorgang):
    try:
        result = await uploader.upload_vorgang(vorgang)
    except UploadError as error:
        record(error.result)
        raise
    record(result)
```

Don't use `api_id` as a metric attribute, each value creates a new time series. It belongs on spans and in logs.

For this to keep working, the API client stays open to instrumentation (`httpx_args`, `set_async_httpx_client`,
`with_headers`) and LLM calls keep going through litellm.

## CI Workflow

The project uses [Woodpecker CI](https://woodpecker-ci.org/). The pipeline is defined in `.woodpecker/` and runs on
pull requests, pushes to `main`, tags, manual runs, and once a week.

**Always** — `checks.yml` and `test.yml` run in parallel:

| Step                    | What it does                                                        |
|-------------------------|---------------------------------------------------------------------|
| `setup`                 | Installs uv and all dependencies (including dev) into a `.venv`     |
| `check-lock`            | Verifies the `uv.lock` file is consistent with `pyproject.toml`     |
| `format-and-type-check` | Runs `ruff format --check`, `ruff check`, and `ty check`            |
| `audit`                 | Scans dependencies for known vulnerabilities via `pip-audit`        |
| `secrets-scan`          | Fails on secrets not in `.secrets.baseline`; mark a false positive with `pragma: allowlist secret` |
| `licenses`              | Checks dependency license compliance via `pylic`                    |
| `package`               | Builds the wheel, installs it without dev dependencies, imports it  |
| `test`                  | Runs `pytest`                                                       |

`package` and `test` are in `test.yml` and run on Python 3.12 to 3.15.

**Weekly run** (cron) — the steps above, plus `newest-dependencies`: the tests against the newest releases that
`pyproject.toml` allows (at least 7 days old) instead of those in `uv.lock`.

It also starts [Renovate](https://docs.renovatebot.com/) (`renovate.yml`), which opens PRs for dependency updates:
`uv.lock`, `tools/ci-requirements.txt`, the CI images, and `pyproject.toml` if a release is outside its range. Only
releases at least 7 days old; the rules are in `renovate.json5`. Security fixes that can't wait: exempt the
package in `[tool.uv]` in `pyproject.toml`, then `make update-deps`.

If a check fails there or on `main`, or a release fails, `notify.yml` posts a link to the run in Mattermost. One-time setup in Woodpecker →
Settings, by a repo admin:

1. Secrets: `mattermost_webhook` = the URL of an incoming webhook, for the events `push`, `cron`, `manual` and `tag` only. <!-- pragma: allowlist secret -->
   Without it, runs on `main`, the weekly run and releases stop with a config error.
2. Secrets: `renovate_token` = access token of the bot account, for the event `cron` only. <!-- pragma: allowlist secret -->
   The account needs a full name, an email address and write access to this repo; the token needs the scopes
   `repository` and `issue` (read and write), `user` and `organization` (read). Without it, the weekly run stops with a
   config error.
3. Crons: name `weekly`, branch `main`, schedule `0 6 * * 1`.

If `audit` fails, follow
the [vulnerability response guide](https://wiki.pazufa.de/de/scraper-core/organisation/cve-handeling) (German).

**On manual run** (`release.yml`) — after all CI steps pass, `prepare-release` bumps the version, commits
and tags, and `push-release` pushes to `main` (see [Releasing](CONTRIBUTING.md#releasing)). Runs on other branches fail.

**On manual run with `RELEASE_TARGET=testpypi`** (`release.yml`, any branch) — a trial run: `prepare-release` only sets
a `.dev` version, then `build`, `check-dist` and `publish-testpypi` upload it to TestPyPI.

**On tag push** (`release.yml`) — publish steps run after all CI steps pass:

| Step               | What it does                                            |
|--------------------|---------------------------------------------------------|
| `check-version`    | Tag matches the version in `pyproject.toml`             |
| `check-on-main`    | The tag must point at a commit on `main`, also for rcs  |
| `check-not-published` | The version is not on PyPI yet                       |
| `build`            | `uv build --offline` — produces wheel and sdist         |
| `check-dist`       | `twine check` — validates metadata                      |
| `publish-pypi`     | Uploads to PyPI (`vX.Y.Z` and `vX.Y.ZrcN`)              |
| `codeberg-release` | Creates the Codeberg release from CHANGELOG.md (`vX.Y.Z`) |
| `announce-release` | Posts a link to the Codeberg release in Mattermost (`vX.Y.Z`) |

All steps except those in `test.yml` (one image per version) and `check-on-main` (git image) use the Python 3.12 image;
all images are pinned by digest at the top of each file. uv and twine are installed from `tools/ci-requirements.txt` with
enforced hashes; `make ci-requirements` updates them. The virtualenv is created inside the project (`.venv/`) so later
steps of `checks.yml` can use it directly without reinstalling.

## Usage

- For usage documentation see the [wiki](https://wiki.pazufa.de/de/scraper-core) (German).
- For publishing a new version see [Releasing](CONTRIBUTING.md#releasing).
