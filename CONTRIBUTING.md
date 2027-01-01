# Contributing to pazufa-scraper-core

Thanks for your interest in the PaZuFa scraper core.

## Quick Start

Use [SETUP.md](SETUP.md) for installation. Place in-depth documentation in the [wiki](https://wiki.pazufa.de/de/scraper-core).

Contributor and maintainer commands live here.

Install uv first if it is not already available:
[https://docs.astral.sh/uv/getting-started/installation/](https://docs.astral.sh/uv/getting-started/installation/)

```bash
git clone https://codeberg.org/PaZuFa/pazufa-scraper-core.git
cd pazufa-scraper-core
make install
```

Verify everything passes before opening a PR:

```bash
make check
```

It runs every check even if one fails and prints a summary: tests, lint, formatting, types, secrets, vulnerabilities,
licenses and `uv lock --check`. `make check V=1` streams the full output.

## Tooling

| Tool                | Purpose                               | Make target             |
|---------------------|---------------------------------------|-------------------------|
| `ruff check`        | Linting                               | `make lint`             |
| `ruff format`       | Formatting check                      | `make lint`             |
| `ty`                | Static type checking                  | `make typecheck`        |
| `pytest`            | Tests                                 | `make test`             |
| `pytest --cov`      | Tests with coverage report            | `make coverage`         |
| `pip-audit`         | Dependency vulnerability scan         | `make security`         |
| `pylic`             | Dependency license compliance check   | `make licenses`         |
| `uv`                | Update `uv.lock`, min. 7 days old     | `make update-deps`      |
| `datamodel-codegen`, `openapi-python-client` | Regenerate API models, working models and client | `make generate` |
| `uv`                | Update the hash-pinned CI tools       | `make ci-requirements`  |
| `detect-secrets`    | Fail on secrets not in the baseline   | `make secrets-scan`     |
| `detect-secrets`    | Create or update `.secrets.baseline`  | `make secrets-update`   |
| `detect-secrets`    | Interactively audit baseline findings | `make secrets-audit`    |

Run `make` with no target to list all available targets.

**ty** checks the whole repository, including `tests/` and `tools/`; its rules are set in `pyproject.toml` under `[tool.ty.rules]`. All code must pass, including the generated files. ty does not report missing type annotations, so ruff's `ANN` rules do (except in the generated `api_client/`). To suppress a finding, name the rule: `# ty: ignore[invalid-argument-type]`. ty does not apply mypy codes such as `# type: ignore[arg-type]`.

**pytest** fails if the coverage of `pazufa_corelib` drops below 85 %. Generated files do not count.

**pylic** enforces dependency license compliance. The allowed license list and any `unsafe_packages` exceptions live under `[tool.pylic]` in `pyproject.toml`. When adding a dependency whose license is not yet in `safe_licenses`, either add the license (if acceptable for the project) or add the package to `unsafe_packages` with a comment explaining why.

## Documentation

### Repo/Wiki Split

Documentation for this repository is split between the repo itself and the project wiki. The repo contains documentation that is tightly coupled to the code and must remain correct for any given commit: README.md (project overview and orientation), CONTRIBUTING.md (this file), SETUP.md (installation and development environment) with SETUP_LLM.md and SETUP_NORMALIZATION.md for single modules, AGENTS.md (instructions for AI coding agents), and CHANGELOG.md (notable changes per release). Changes to these files should accompany the code changes they describe, in the same pull request. All other documentation (e.g., design rationale, glossaries) lives in the project wiki. When wiki content describes current code behavior, please include a note indicating which version or commit it was last verified against.

### Docstrings

Docstrings are enforced by ruff (pydocstyle rules) using the **Google convention**. All public functions, methods, and classes in `pazufa_corelib/` require a docstring. Example:

```python
def my_function(arg: str) -> int:
    """Short one-line summary.

    Args:
        arg: Description of the argument.

    Returns:
        Description of the return value.
    """
```

Exceptions:
- `__init__` methods (D107 — document the class instead)
- Public modules and packages (D100, D104)
- `tests/`, `tools/`, `api_model.py` and the [generated files](#generated-code) are fully excluded

### Running single tests

To run tests for a specific file or directory:

```bash
uv run pytest tests/test_specific.py
uv run pytest tests/test_specific.py::test_function
```

## Language

- **Code, comments, commits, PR descriptions:** English, American English is preferred but not enforced.
- **LLM prompts, structured output fields, parliamentary examples:** German where the domain requires it
- German domain terms (Vorgang, Station, Sitzung, Landtag, Ausschuss, etc.) are fine everywhere
- **Wiki:** German
- A glossary for this project can be found in the [relevant Wiki page](https://wiki.pazufa.de/de/scraper-core/glossar).

## Trunk-Based Development

We use trunk-based development instead of Git Flow: `main` is the only long-lived branch and stays releasable.
`develop` is deprecated; don't branch from it or open PRs against it.

1. Branch from an up-to-date `main`: `feat/short-description`, `fix/…`, `chore/…`, `docs/…`
2. Keep the branch short-lived (days, not weeks) and rebase it onto `main` when `main` moves
3. Make small, focused commits in [conventional-commit](https://www.conventionalcommits.org/en/v1.0.0/) style (`feat:`, `fix:`, `refactor:`, `docs:`, `chore:`).
   Mark breaking changes with `!` (`feat!:`) or a `BREAKING CHANGE:` footer; the release job reads them to pick the version
4. Note user-facing changes under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md), in the same PR
5. Open a PR against `main`; CI must be green. The author merges after approval
6. **Never push directly to `main`**; only the release job does, for its version-bump commit

## Releasing

Merging to `main` publishes nothing. A maintainer cuts a release by hand:

1. Check that `## [Unreleased]` in CHANGELOG.md is complete.
2. In Woodpecker, run the pipeline manually on `main`, optionally with the variable `RELEASE_VERSION`
   (`1.1.0`, or `1.1.0rc1` for a pre-release that scrapers can try out).
3. After all checks pass, the `prepare-release` step runs [tools/release.py](tools/release.py): it sets the version in
   `pyproject.toml` and `uv.lock` (`uv version`), turns `[Unreleased]` into `[X.Y.Z] - DD.MM.YYYY` (final releases only), commits
   `chore(release): vX.Y.Z` and tags `vX.Y.Z`. The `push-release` step pushes both to `main`.
4. The tag pipeline checks that the tag matches `pyproject.toml`, the tagged commit is on `main` and the version is not
   published yet, then uploads to PyPI.
5. For `vX.Y.Z`, [tools/codeberg_release.py](tools/codeberg_release.py) then creates the release on Codeberg, with the
   version's section of CHANGELOG.md as its text.
6. Last, `announce-release` posts a link to that Codeberg release in Mattermost, also for `vX.Y.Z` only.

Without `RELEASE_VERSION` the version follows the commits since the last tag: breaking change → major, `feat` → minor,
anything else → patch. An rc version is finalised (`1.1.0rc1` → `1.1.0`). Never bump the version in `pyproject.toml` by
hand: the job only releases versions above the one it finds there. The job refuses to run on any branch but `main`, with an empty `[Unreleased]` (final releases),
for a `RELEASE_VERSION` not above the current version, or for a version that is already tagged. If `main` moved during the run, the push is rejected; run it again.

To try out the pipeline without releasing anything, start it with `RELEASE_TARGET=testpypi` and without
`RELEASE_VERSION`. It builds `X.Y.Z.devN` (`N` is the pipeline number) and uploads it to TestPyPI, without a commit, a
tag, a Codeberg release or a message. This works on every branch, so also for a change to the pipeline itself.

If either pipeline fails, `notify.yml` posts a link in Mattermost. Start all workflows for that: Woodpecker leaves
`notify` out if you select only `release`.

If the tag pipeline fails after the push, `main` already carries the version and its tag. A transient failure (upload
error, token setting): restart the tag pipeline in Woodpecker. Anything that needs a fix on `main`: merge the fix and
run the release again; it picks the next version, and the unpublished tag can be deleted.
If only `codeberg-release` failed, the package is already on PyPI and a restart would stop at `check-not-published`.
Run `CODEBERG_TOKEN=… python tools/codeberg_release.py vX.Y.Z` instead, or create the release on Codeberg by hand.
`announce-release` is skipped then, so also post the link in Mattermost yourself.

One-time setup by a repo admin:

1. Create a key pair: `ssh-keygen -t ed25519 -N "" -C "pazufa-scraper-core release" -f release_key`.
2. Codeberg → Settings → Deploy keys: add `release_key.pub` with write access.
3. Codeberg → Settings → Branches → protection of `main`: allow deploy keys with write access to push.
4. Woodpecker → Settings → Secrets: `release_ssh_key` = the content of `release_key`, limited to the `manual` event. <!-- pragma: allowlist secret -->
   `pypi_token` stays limited to the `tag` event, `testpypi_token` to `manual`.
5. Delete both key files.
6. Codeberg → create an access token for this repo only, with the scope `repository` (read and write), from an account
   with write access. Woodpecker → Settings → Secrets: `codeberg_release_token` = that token, limited to the `tag` event. <!-- pragma: allowlist secret -->
7. Mattermost → create an incoming webhook for the channel that gets the release messages; its name and picture are
   those of the bot. Woodpecker → Settings → Secrets: `mattermost_release_webhook` = its URL, limited to the `tag` event. <!-- pragma: allowlist secret -->

Without the secrets from steps 6 and 7, the tag pipeline stops with a config error and publishes nothing.

Leave `v*` tags unprotected: Forgejo checks a deploy key's tag push against the org, which no tag allowlist can name,
so the release push would be rejected.

Known risk: Woodpecker reads the pipeline config from the commit it runs on and gives a manual run its secrets on any
branch. Anyone with push access can therefore read `release_ssh_key` from a branch with an edited pipeline config
and push to `main` without review; the `main` check in the config does not prevent this. Without tag protection they
can also push a `vX.Y.Z` tag from such a branch and reach `pypi_token` and `codeberg_release_token`. The deploy key and
the Codeberg token only grant this repo. Give push
access only to maintainers, and replace the key and the tokens when one leaves.

## Versioning

From 1.0 on, the corelib follows [Semantic Versioning](https://semver.org/):

- **Major** (`X`): breaking changes to the public API. If a new version of the backend API breaks scrapers, that counts too.
- **Minor** (`Y`): new, backwards-compatible features.
- **Patch** (`Z`): fixes and everything else.

The version is independent of the OpenAPI spec version; CHANGELOG.md says which spec a release uses.
Functions marked experimental (they emit a `DeprecationWarning`) are exempt and can change in any release.

## What to Work On

For what to work on, please look at the issues in this repo. A longer term view can be found in the [roadmap](https://chat.pazufa.de/plugins/focalboard/team/ezxrtk8zpbn7bpng1wtrwm7bgy/shared/bu381tjbenbbrimbffxzifnnydo/vowgjhhs3djrh78wot8zfaqminr?r=kwb168rkz7ow15tupzsemn7i44a) for this project.

## OpenAPI

The OpenAPI spec is maintained in the main project at
[codeberg.org/PaZuFa/parlamentszusammenfasser/src/branch/main/openapi.yml](https://codeberg.org/PaZuFa/parlamentszusammenfasser/src/branch/main/openapi.yml),
and released under tags of the form `v<spec>+v<tracks>`.

A copy is vendored into this repo as [openapi.yaml](openapi.yaml).
Keep it byte-identical to the tag it came from so that regeneration is reproducible and the diff of a spec bump is readable:

```bash
SPEC_TAG="v<spec>+v<tracks>"  # the tag to download
# --data-urlencode encodes the "+" in the tag
curl --fail -G -o openapi.yaml --data-urlencode "ref=$SPEC_TAG" \
  "https://codeberg.org/api/v1/repos/PaZuFa/parlamentszusammenfasser/raw/openapi.yml"
make generate-client
```

Use the API route above, not the web `/<owner>/<repo>/raw/...` one: the web
route answers `303 See Other` pointing at `branch/main` and drops the `?ref=`,
so it quietly hands you `main` instead of the tag you asked for. Verify what
you fetched before regenerating:

```bash
grep '^  version:' openapi.yaml   # must match <spec> in the tag
```

Do not fix spec problems by editing `openapi.yaml` or the generated client. If
the spec contains something the generator cannot consume, normalise it in
`_patch_spec` (see [Generated Code](#generated-code)) and report it upstream.

The current API version is effectively fixed. Suggestions can be incorporated
for a later API revision, usually with a larger time lag.

## Generated Code

These files are generated and must not be edited by hand — regenerating
silently overwrites any changes:

- [pazufa_corelib/_api_model_generated.py](pazufa_corelib/_api_model_generated.py) from `datamodel-codegen`
- [pazufa_corelib/api_model_working.py](pazufa_corelib/api_model_working.py) from `datamodel-codegen`
- [pazufa_corelib/api_client/](pazufa_corelib/api_client/) from `openapi-python-client`

[pazufa_corelib/api_model.py](pazufa_corelib/api_model.py) is **not** in that
list. It started as generated output but now carries handcrafted additions on
top of `_api_model_generated.py` and
[_api_model_hardening.py](pazufa_corelib/_api_model_hardening.py), so edit it
directly and keep the diff against the generated module readable.

`_api_model_generated.py` is only a reference: nothing imports it. After a spec
bump, its diff shows what to carry over into `api_model.py`. To keep that diff
small, the `reference` profile of `tool.datamodel-codegen` in
[pyproject.toml](pyproject.toml) makes the generator use the names, base class
and types of `api_model.py`:

- `model-name-map` maps spec names to ours. Add an entry when you rename a model.
- [tools/codegen_type_names.py](tools/codegen_type_names.py) replaces `AnyUrl`
  with `AnyHttpUrl` and `AwareDatetime` with `TzDatetime`.

Real differences stay visible on purpose, e.g. `Station.schlagworte` and
`bw-einsatz`, which the spec still lists.

The generators read from **different sources**, which is easy to trip over:

| Target                    | Generator               | Source                                                                              |
|---------------------------|-------------------------|-------------------------------------------------------------------------------------|
| `_api_model_generated.py` | `datamodel-codegen`     | the vendored [openapi.yaml](openapi.yaml), `input` in the `reference` profile           |
| `api_model_working.py`    | `datamodel-codegen`     | the handcrafted [api_model.py](pazufa_corelib/api_model.py)                         |
| `api_client/`             | `openapi-python-client` | the vendored [openapi.yaml](openapi.yaml)                                           |

So regenerating the Pydantic models can pick up API changes that the client
does not, and vice versa. After a spec bump, regenerate all three and check they
agree.

[tests/test_api_model_spec_parity.py](tests/test_api_model_spec_parity.py) then
reports what `api_model.py` still lacks: fields, types, limits and enum values.
Carry them over by hand, or list an intentional difference in that test.

```bash
make generate                 # all three
make generate-models          # datamodel-codegen from the spec
make generate-working-models  # datamodel-codegen from api_model.py
make generate-client          # openapi-python-client only
```

### Working models

[api_model_working.py](pazufa_corelib/api_model_working.py) mirrors every model
in `api_model.py` with a `Working` prefix and **all fields optional**, so a
scraper can build up an object across several passes and still be type-checked:

```python
from pazufa_corelib.api_model import Dokument
from pazufa_corelib.api_model_working import WorkingDokument

draft = WorkingDokument(titel="…")          # nothing else known yet
draft.volltext = "…"                        # filled in by a later pass
dokument = Dokument.model_validate(draft.model_dump(exclude_none=True))
```

The mirror stays as close to the handcrafted models as generation allows:

- **Enums are imported, not copied** — `WorkingDokument.typ` and `Dokument.typ`
  hold the very same `Doktyp` members.
- **The hardening base is inherited** — the models subclass `PaZuFaBaseModel`,
  so blank strings still become `None`, strings are still stripped, and
  assignments are validated.
  `str_min_length=1` cannot bite here because every field is optional.
- **Custom scalars are restored** — `TzDatetime` and `AnyHttpUrl` do not survive
  a JSON Schema roundtrip, so `tools/generate_working_models.py` reads the
  source annotations and re-applies them per field. This only happens when the
  custom type is the *whole* field type: `list[AnyHttpUrl]`
  (`Station.additional_links`, `Vorgang.links`) and the `Sha256Hex` arm of
  `DokumentHashes` stay weakened, because an override replaces the entire
  annotation and would silently drop the `list[...]`.
- **Class docstrings carry over** from the source models.
- **`type` aliases stay aliases** — `DokumentHashes`, `Zusammenfassung` and
  `DokumentOrApiId` are `type` statements, not `RootModel`s. Document them with
  `Annotated[..., Field(description=...)]`: pydantic ignores a docstring below a
  `type` statement, so it would be missing here.

What is deliberately dropped: required fields, value constraints, and the
rules spanning several fields. `api_model` remains the only place that decides
whether an object is valid.

The file is checked in (not a CI artifact) so downstream users get it from the
released package; [tests/test_api_model_working.py](tests/test_api_model_working.py)
fails if it drifts out of sync with `api_model.py`.

Relevant generator configuration lives in
[pyproject.toml](pyproject.toml),
[tools/openapi-python-client.yaml](tools/openapi-python-client.yaml) and
[tools/generate_openapi_client.py](tools/generate_openapi_client.py).

### Working around spec problems

`openapi-python-client` rejects some constructs the spec uses, and it does so
by **skipping the affected endpoint** with a warning rather than failing — an
endpoint can disappear from the client without the build going red. Check the
`make generate-client` output for `Endpoint will not be generated`, and diff
the endpoint modules under `pazufa_corelib/api_client/api/` after a bump.

`_patch_spec` in [tools/generate_openapi_client.py](tools/generate_openapi_client.py)
rewrites such constructs on the loaded dict at generation time; `openapi.yaml`
on disk is never modified. It currently strips header `format`s the generator
mis-renders, moves query parameters mislabelled `in: path`, and unwraps
object-typed header schemas.

Keep that hook narrow: it is for declarations that are *invalid* or
unusable as written, not for changes that are merely surprising. Anything that
is valid OpenAPI should be mirrored as-is so the client stays a faithful image
of the tagged spec — pin it with a test instead, and raise it upstream. Every
`_patch_spec` rule needs a test in
[tests/test_generate_openapi_client.py](tests/test_generate_openapi_client.py).

### Customising generated output

Hand-edits to `pazufa_corelib/api_client/` are wiped by the next
`make generate-client`. Changes that must survive belong in a Jinja override in
[tools/openapi_templates/](tools/openapi_templates/), which the generator loads
via `--custom-template-path`: files placed there replace the generator's own of
the same name, everything else still comes from the installed package.

The only override today is `types.py.jinja`, which gives `Unset` a `__repr__` so
`UNSET` prints as `UNSET` rather than an object address.

An override is a frozen copy of an upstream template, so a generator bump can
silently strip improvements it made to that file.
`test_custom_types_template_matches_upstream_apart_from_the_repr` fails when the
installed `types.py.jinja` stops matching ours minus the added block — re-fork
the new upstream file and re-apply the change when it does.

## Project Context

This library is one part of the broader [PaZuFa](https://codeberg.org/PaZuFa/parlamentszusammenfasser) system:

- **Backend** (`pazufa-backend`): Rust API serving and validating the data
- **Scrapers / Collectors**: Parliament-specific importers using shared logic from this repo
- **Website** (`pazufa-website`): Frontend presenting the collected data
- **This repo**: Shared Python library for collector integrations, validation, enrichment, and API access

Since 1.0, breaking changes to the public API need a new major version, so plan them together with the backend. If you notice mismatches between this library, the API, and scraper needs, flag them early.

## AI Coding Agents

This project includes an `AGENTS.md` with instructions for AI coding tools (Codex, Claude Code, Cursor, etc.). If you use an AI agent:

- The agent should follow `AGENTS.md` automatically
- Review all generated changes before committing
- Keep PRs small and focused
- Include test evidence for behavior changes
- Pay extra attention to generated code and avoid hand-editing it unless necessary

## Communication

Please update your own status on the [status page in the wiki](https://wiki.pazufa.de/books/scraper-core/page/aktueller-stand) when you start or finish work on a feature or fix.

## Questions?

Open an issue on [Codeberg](https://codeberg.org/PaZuFa/pazufa-scraper-core/issues) or reach out to the team.
