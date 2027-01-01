# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- **`api_model.FTMDokumentPages`** (spec 0.2.11), the FTM form of a document that the new `GET /api/v2/dokument` returns for `format=ftm`, and its counterpart `WorkingFTMDokumentPages`. Unlike other models, both accept empty strings and do not strip whitespace; a blank optional field, which in `WorkingFTMDokumentPages` is every text field, still becomes `None`.
- **New client endpoints `dokumente_get`, `ping` and `status`** (spec 0.2.11). `dokumente_get` lists documents; pass `format_=DokumentFormat.FTM` for the FTM form. FTM is not availabile yet in the backend. `ping` and `status` only have `sync_detailed` and `asyncio_detailed`; `status` leaves `.parsed` empty, so read the versions from `.content`.
- **`order` parameter** on `autoren_get`, `gremien_get`, `enum_get`, `kal_get` and `kal_date_get`, plus `page` and `per_page` on `kal_date_get`.
- **`api_convert.to_api_model(working)`** converts a `WorkingVorgang` to a `Vorgang` and a `WorkingSitzung` to a `Sitzung`. Incomplete or invalid data raises pydantic's `ValidationError`, which lists all problems. Missing dates are left to the upload checks.
- **`api_convert.from_client_model(obj)`** converts a Vorgang or Sitzung of the generated `api_client`, also from the list endpoints, to `api_model`. The deprecated `schlagworte` of Stationen are added to those of the Vorgang. **`working_from_client_model(obj)`** does the same but returns a `WorkingVorgang` or `WorkingSitzung`, for changing data from the backend.
- **`validate_sitzungstag_for_upload(parlament, datum, sitzungen, now=None)`** checks all Sitzungen of one day before a calendar `PUT`. The backend answers 201 even if it ignores the day or a Sitzung, so this rejects what it would ignore: an empty list, days before yesterday (`PastSitzungstagError`), and Sitzungen without `termin`, of another day (UTC) or of another parliament.
- **`pazufa_corelib.uploader`** uploads to the backend. `Uploader` is async and used with `async with` or `open()` and `close()`. `upload_vorgang(vorgang)` and `upload_sitzungstag(parlament, datum, sitzungen)` accept `api_model`, working and API client objects. They convert and check them, compress the JSON (zstd from Python 3.14 on, gzip before) and retry temporary failures. During an outage, uploads wait up to `max_outage_seconds` for the backend; after a 429, all uploads pause together. `validation_stats` and `upload_stats` count the results. `classify_response(status_code, body)` turns a backend response into an `UploadOutcome`, including the permanent errors the backend reports as 500. `UploadResult` holds what a scraper records per upload, with the time spent on requests (`request_seconds`) apart from the total with waiting (`duration_seconds`); `UploadError`, `UploadAuthError` and `UploadConflictError` carry it for failed ones. `ValidationOutcome` names the possible results of the checks before an upload. `BackendUnavailableError` reports that the backend can't take uploads at all; its `BackendStatus` tells whether it is unavailable or rejects the API key. For monitoring, `backend_status` and `api_key_expires_at` are current values, and the retry logs name the object in `extra`; SETUP.md "Observability" shows how to record uploads with OpenTelemetry.

### Changed
- **BREAKING: three root models are now type aliases, and two have new names.** `HashWrapper` is `DokumentHashes`, `ZusammenfassungWrapper` is `Zusammenfassung`, `DokumentOrApiId` keeps its name. The same goes for their `Working…` counterparts in `api_model_working`. The JSON the models read and write stays the same. To migrate:
  - Drop `.root`: `dokument.hash.root` becomes `dokument.hash`, `station.dokumente[0].root` becomes `station.dokumente[0]`.
  - Pass the value itself instead of wrapping it: `hash=digest`, not `hash=HashWrapper(digest)`.
  - Check for the actual type: `isinstance(x, Dokument)`, not `isinstance(x, DokumentOrApiId)`.
  - To validate a value on its own, use `TypeAdapter(DokumentHashes).validate_python(value)` instead of `HashWrapper.model_validate(value)`.
- **BREAKING: assignments are validated**, in `api_model` and `api_model_working`. `dokument.titel = ""` now raises a `ValidationError` and leaves the object unchanged; naive dates become UTC and blank strings `None`, as in the constructor. What to watch out for:
  - Set `typ` before `meinung`, and clear `meinung` before switching to a `typ` that does not allow it.
  - Assigning a list stores a copy. `draft.autoren = autoren; autoren.append(...)` no longer changes `draft`; fill the list first, or append to `draft.autoren`.
  - `Working…` models only take `Working…` objects: assign `WorkingGremium(...)`, not `Gremium(...)`. The constructor already required this.
  - Not validated: changing a list in place (`dokument.autoren.append(...)`) and `model_copy(update=...)`.
- **BREAKING: `validate_for_upload` rejects missing dates** with `MissingDateError`: `zp_start` of a Station, `zp_modifiziert` and `zp_referenz` of a Dokument. The spec lists them as optional, but the backend stores 1970-01-01 if they are missing. `.missing` lists all of them with their location, so they can be filled in or dropped in one pass. The models still accept such data.
- **BREAKING: `validate_for_upload` rejects Dokumente given only by their api id** in `dokumente` and `stellungnahmen` of a Station, with `IncompleteDokumentError`. The backend answers 422 to them. `.locations` lists all of them. `validate_sitzungstag_for_upload` does the same for Sitzungen and TOPs.
- **BREAKING: `validate_for_upload` checks more rules of the backend,** with `BackendRuleError`. `.violations` lists all cases with their location. New are rules for Stationen (e.g. no `sonstig`, `zp_modifiziert` not before `zp_start`), no duplicates in lists, and no HTML or NUL characters in texts. The backend rejects the whole Vorgang if one of them is broken. The rules for lists and texts also apply to `validate_sitzungstag_for_upload`.
- **Whitespace around a bare `Dokument.hash` digest is stripped**, as in every other string field. It used to be rejected.
- **BREAKING: `s_get`, `kal_get` and `kal_date_get` return a list**, e.g. `list[SGetResponse200Item]` instead of `SGetResponse200`. The items have the fields of the client's `Sitzung` but are not instances of it, so `isinstance(x, Sitzung)` is `False`. To get an `api_model.Sitzung`, use `Sitzung.model_validate(item.to_dict())`.
- **The same three endpoints no longer know status 416.** With `raise_on_unexpected_status=True` it now raises `UnexpectedStatus`; otherwise the result is still `None`.
- **Release candidates are published on PyPI,** e.g. to try out 1.0 early. They get no Codeberg release and no announcement. Nothing changes for scrapers: pip, uv and Poetry skip them unless you pin one, e.g. `pazufa_corelib==1.0.0rc1`.
- **TestPyPI is only used for trial runs of the release pipeline** (`RELEASE_TARGET=testpypi`), without a commit or tag.

### Removed
- **BREAKING: `api_model.Station.schlagworte`.** Use `Vorgang.schlagworte`. Careful: like any unknown field, `schlagworte` in the data of a Station is ignored without an error, so move the values before you upgrade.
- **BREAKING: `Vorgangstyp.bw_einsatz`.** Use `bu_antrag_bweinsatz`. The backend no longer accepts the old value and has migrated its data. `validate_for_upload` no longer checks for it, because the model already rejects it.
- **BREAKING: the old names `Scope`, `TouchedByItem` and `Lobbyregeintrag`,** deprecated since 0.2.0. Use `ApiKeyScope`, `TouchedByEntry` and `Lobbyregistereintrag`.
- **BREAKING: `order`, `page` and `per_page` of `vorgang_bulk_delete`.** They never limited the deletion, but bypassed the protection against empty filters. Passing them now raises a `TypeError`.

### Fixed
- **`s_get`, `kal_get` and `kal_date_get` parse non-empty responses again.** They raised `ValueError` since spec 0.2.5 ([pazufa-backend#299](https://codeberg.org/PaZuFa/pazufa-backend/issues/299)).

## [0.4.0] - 01.01.2027

### Changed
- **Release candidates must be on `main` too,** and a failed release is reported in Mattermost.
- **Each release gets an entry on Codeberg,** with its section of this changelog, and is announced in Mattermost.

## [0.3.8] - 01.01.2027

### Added
- **`LLMContextLengthError`** when a document is too long for the model, with the provider's message. A subclass of `LLMProviderError`, so existing `except` clauses still catch it (#174).

### Changed
- **`make check`** checking is now more robust in that all checks are run even if one of them fails. Also instead of the raw output of the checks a summary is provided in the end.
- **The connector logs the original provider error as a warning,** no longer only at debug level (#171).
- **`max_retries` is the total number of retries for OpenAI models too.** The OpenAI client used to retry twice more on its own for each attempt.
- **Development, CI and releases use uv instead of Poetry.** Nothing changes for scrapers: the dependencies are the same, and installing with Poetry, uv or pip works as before. Contributors: install [uv](https://docs.astral.sh/uv/), then run `make install`. `uv.lock` replaces `poetry.lock` with the same versions.
- **Local development uses Python 3.15** (`.python-version`); uv downloads it if it is missing. Python 3.12 to 3.14 stay supported and tested in CI.
- **`make` targets stop if `uv.lock` is outdated,** instead of changing it. Run `uv lock` after editing dependencies in `pyproject.toml`. In `make check`, the step `lock-check` replaces `poetry-check`.
- **The 7-day minimum age for releases applies to every `uv lock`,** not only to `make update-deps`. For an urgent security fix, exempt the package with `exclude-newer-package` in `pyproject.toml`.
- **The package is built with `uv_build` instead of `poetry-core`.** The wheel contains the same files.
- **The release job also updates the version in `uv.lock`,** and only its push step gets the deploy key.
- **Type checking uses ty instead of mypy.** Nothing changes for scrapers: the package still ships its type hints for any type checker. `make typecheck` now also checks `tests/` and `tools/`, as CI does. Suppress a finding with `# ty: ignore[rule-name]`; ruff reports missing type annotations.

### Fixed
- **An exhausted API balance raises `LLMQuotaExceededError`** with the provider's message and is no longer retried. It used to be reported as `LLMRateLimitError` (#158, #172), or for OpenRouter's 402 as a generic `LLMProviderError`.
- **`{{`, `{%` and `{#` in a document reach the model unchanged.** With a `validation_context`, e.g. in `extract_relevant_section`, they failed with "provider request failed" or changed the prompt (#171).

## [0.3.7] - 21.12.2026
### Added
- **Python 3.15 is supported.** CI now runs the tests on Python 3.12 to 3.15.
- **`order` parameter (`ListOrder.ASC` / `DESC`)** on `vorgang_get`, `s_get` and `auth_listing` (spec 0.2.10). Needs backend 0.3.7. If you omit `order`, `vorgang_get` and `s_get` sort as before, but `auth_listing` on 0.3.7 starts with the key that expires first; pass `DESC` for the old order.
- **`api_model.ListOrder`** (`asc` / `desc`), the same values as the client's `ListOrder`, for code that builds requests from `api_model` types.
- **Never pass `order` to `vorgang_bulk_delete`:** the client accepts it, but it does not affect the deletion. `order=ListOrder.DESC` without a filter bypasses the backend's protection against empty filters and deletes every Vorgang. `page`, `per_page` and empty values such as `org=""` do the same, also before 0.3.7 ([pazufa-backend#300](https://codeberg.org/PaZuFa/pazufa-backend/issues/300)).

### Changed
- **Client updated to spec 0.2.10** (backend 0.3.7). Still broken since spec 0.2.5: `s_get`, `kal_get` and `kal_date_get` raise `ValueError` on every non-empty response, because the spec declares an object where the backend sends a list ([pazufa-backend#299](https://codeberg.org/PaZuFa/pazufa-backend/issues/299)).
- **`validate_for_upload` rejects `Vorgangstyp.bw_einsatz`** with `UploadValidationError`, because backend 0.3.7 does. Use `bu_antrag_bweinsatz`. Downloaded data with the old value still parses.
- **Dependencies updated.**
- **`make update-deps`** updates `poetry.lock`, only taking releases at least 7 days old.
- **`normalize_url` can return a different URL for hosts with `ß`:** w3lib 2.6 turns `faß.de` into `xn--fa-hia.de`, not `fass.de`. Only relevant if you compare such URLs with stored ones.
- **`validation_retries` counts retries after the first call,** as documented. With Instructor 1.14 there was one call fewer, so a failing extraction now costs one more call by default.
- **`make check`** checking is now more robust in that all checks are run even if one of them fails. Also instead of the raw output of the checks a summary is provided in the end.

### Fixed
- **`httpx` and `attrs` are declared as dependencies.** The API client imports both, but they were only installed because other packages need them.
- **`api_model_working` no longer contains duplicate root models.** Since pydantic 2.14.4 the mirror held unused copies of the three wrappers (`WorkingRootModelUnionDokumentUUID` and two more with similar names). They are gone; use `WorkingHashWrapper`, `WorkingZusammenfassungWrapper` and `WorkingDokumentOrApiId`.
- **`validation_context` reaches the validators with Instructor 1.18 too.** pip and uv already installed 1.18, which ignored it without an error, so e.g. `extract_relevant_section` did not reject lines outside the chunk.

### Security
- **pip and uv no longer install a vulnerable filelock** (40 advisories). Instructor's `litellm` extra caps litellm at 1.106.6, which needs filelock 3, so the corelib now requires Instructor 1.18 without it.
- **diskcache is gone** (CVE-2025-69872): Instructor 1.18 no longer needs it, so `pip-audit` ignores nothing anymore (#97).

## [0.3.6] - 19.12.2026
### Changed
- **Unreleased code is installed from `main`, not `develop`.** Development is trunk-based now; `develop` is deprecated and no longer updated.

### Security
- **filelock CVEs:** filelock is updated from 4.2.9 to 4.6.1, which fixes the 30 advisories pip-audit reports for 4.2.9.

## [0.3.5] - 19.11.2026
### Added
- **`LLMConnector.cost_usd`** sums the cost the provider reports (OpenRouter does), e.g. for run metrics. It stays `None` until a provider reports a cost, so "not reported" isn't mistaken for "free". Additive, no changes needed in scrapers.
- **SETUP.md "Observability"**: what the corelib reports (logs, LLM usage, resolution scores) and how a scraper traces API and LLM calls with existing OpenTelemetry instrumentation (#164).

### Changed
- **Token counters and `cost_usd` count every provider response,** including validation retries and failed extractions, via Instructor's `completion:response` hook. Before, tokens and cost could count different responses.

### Fixed
- **A model answer that fails validation raises `LLMValidationError` again.** With Instructor 1.14 it raised `LLMProviderError("provider request failed")`, because tenacity's `RetryError` in the exception chain was read as a provider error. Scrapers that catch `LLMValidationError`, e.g. for a fallback, now get it.


## [0.3.4] - 13.11.2026
### Fixed
- **`validate_for_upload` checked the No-Past-Stations-Rule the wrong way round.** It rejected Stationen that start before now, so every real Station. The backend rejects those that start after now. `PastStationError` is renamed to `FutureStationError`.
- **working_model supports new put functions.**

## [0.3.3] - 12.11.2026
### Changed
- **Models updated to spec 0.2.9.** `Station.zp_start` and `Sitzung.termin` (both in PUT bodies) and `Dokument.zp_modifiziert` / `zp_referenz` are now optional (`None` by default). Code that reads these fields has to handle `None`; collectors without a date no longer need to invent one.


### Added
- **LLM token usage** `LLMConnector.prompt_tokens`, `completion_tokens` and `reasoning_tokens` (part of completion) sum the provider-reported tokens of all calls, including those that fail validation, e.g. for run metrics. Additive, no changes needed in scrapers.
 **`Doktyp.berichtigung`**, **`Vorgangstyp.gg_land_parl_staatsvertrag`** and **`Vorgangstyp.gg_land_parl_nachtragshaushalt`** (spec 0.2.9).
- **`validate_for_upload(vorgang, now=None)`** checks upload-only backend rules right before a `PUT`. It currently enforces the No-Past-Stations-Rule: a Station whose `zp_start` is before now raises `PastStationError` (a `ValueError`), and `.stationen` lists the offending Stationen so they can be dropped. The check is deliberately not a model validator, so downloaded data with past Stationen still parses. Opt-in: scrapers have to call it before uploading.

### Fixed
- **The BSW resolves under its new name.** The party renamed itself to `Bündnis Soziale Gerechtigkeit und Wirtschaftliche Vernunft`, which is now an alias of `bsw`.

### Security
- **filelock CVEs** litellm 1.108.3 allows filelock 4, so filelock is updated to 4.2.9 and its ignored CVEs are removed from `pip-audit-ignore.yaml` (#151).

## [0.3.2] - 26.10.2026

### Changed
- **Models and client updated to spec 0.2.8** (backend v0.3.4). No spec tag exists yet, so `openapi.yaml` is the staging `/openapi.json` (still labelled `0.2.7` upstream) converted to YAML, and `tool.datamodel-codegen` reads it via `input = "openapi.yaml"` instead of a tag URL. Switch back to the tag once published.
- `GET` endpoints accept `if_none_match` (ETag). The spec renamed `CreateApiKey` to `APIKeyCreate` and inlined `ApiKeyStatus`; `api_model.py` keeps the old names.

### Added
- **`Station.meta_tiebreaker`** (`int | None`, >= 0) — orders Stationen with equal `zp_start`; replaces shifting `zp_start` by a second.
- **`Vorgang.zusammenfassung`** (`list[Zusammenfassungstupel] | None`) — Vorgang-level summary.
- **`Stationstyp.parl_anhoerung`**, **`Doktyp.beschlussprotokoll`** / **`inhaltsprotokoll`**, **`Vorgangstyp.gg_land_parl_haushalt`** (Land budget laws; the changelog's `gg-land-haushalt-parl` is not in the spec).

## [0.3.1] - 17.10.2026

### Added
- **caching** The corelib now supports caching.

### Changed
- **litellm lazy import** litellm is now lazy imported so for example when only using the llm classes of the corelib it is no longer imported.
- **ignored CVEs** With 'pip-audit-ignore.yaml' there exsits now one point of handeling the ignored CVEs both for the makefile and the CI.

### Fixed
- **yaml import under windows** now utf 8 is enforced in the read process with enabled the import of yaml files under windows without any workarounds.


## [0.3.0] - 23.09.2026
### Added
- **`normalize_volltext` now removes HTML markup** — block elements become paragraph breaks, `<br>`/`<li>`/`<tr>` line breaks, table cells spaces; `script`, `style`, `head`, comments and Word markup (`<o:p>`, conditional comments) are dropped, and angle brackets that are not tags (`a < b`, e-mail addresses) are kept as before. HTML whitespace rules (source line breaks and indentation are not text) are applied only when the input looks like an HTML document, so text from a PDF keeps its paragraphs. A hyphenated name in angle brackets counts as a custom element only when the document backs it up — the tag has attributes, or the text closes it — so `<my-widget>…</my-widget>` is removed while text such as `<Baden-Württemberg>` or `<vor-nachname>` is kept.
- **`normalize_volltext` keeps real hyphens when rejoining words split at a line end** — `Baden-\nWürttemberg` → `Baden-Württemberg` (previously `BadenWürttemberg`), likewise `CDU-Fraktion` and `20-jährige`; suspended hyphens are kept (`Bundes-\nund Landesmittel` → `Bundes- und Landesmittel`). A hyphen after an acronym also stays, even before a lowercase word (`CDU-\ngeführte` → `CDU-geführte`, `EU-weit`, `US-amerikanische`), as does one before a short all-caps part (`Vitamin-D`, `Typ-A`); all-caps words split across a line are still joined (`BESCHLUSS-\nEMPFEHLUNG`, `ZUSAMMEN-\nfassung`). Line ends with a soft hyphen or the typographic hyphens U+2010/U+2011, previously left split, are rejoined too. Compounds of two lowercase words (`deutsch-\nfranzösische`) are still joined.
- **`normalize_volltext` strips every Unicode format character and maps U+2028/U+2029 onto line breaks** — previously only soft hyphen, zero-width space/joiners and the BOM were removed (5 of 170 format characters). The bidi controls (U+202A–U+202E, U+2066–U+2069, LRM/RLM, ALM) now go as well: they reorder the rendering, so a volltext could display differently from what it contains and from what was hashed — on the website and in the text handed to the summarizing model. Unicode tag characters (U+E0000 block) and the invisible maths operators are removed too, while U+2028 becomes a line break and U+2029 a paragraph break instead of surviving into the output, where they break naive JSON/JS serializers. The ranges are pinned against `unicodedata` by a test, so a Unicode upgrade that adds format characters fails the suite.

### Changed
- **hash_text** no longer calls normalize_text function on given text.
- **normalize_datum** and accompaning regex moved into new file 'date.py'. This was done to shorten 'text.py'.
- **normalize_name** and **normalize_name_key** and their regexes moved into new file 'names.py', also to shorten 'text.py'.
- **The HTML-to-plain-text conversion moved into new file 'html_text.py'**, again to shorten 'text.py'.

### Known limitations
- **Only known element names count as tags** — `normalize_volltext` treats as a tag what matches the element names in `_HTML_ELEMENTS` (`html_text.py`), plus namespaced (`<o:p>`) and custom (`<my-widget>`) elements. Obsolete elements that are not on the list stay in the text and show up as `‹marquee›Inhalt‹/marquee›`; known cases are `<marquee>`, `<blink>`, `<spacer>`, `<applet>`, `<isindex>` and `<plaintext>`. This is the price of the allow-list, which is what keeps angle-bracket text such as `<poststelle@lfdi.bwl.de>` or `a < b` from being deleted. Older Wahlperioden and older Landtag pages may still use such tags — when one turns up, add its name to the matching role set in `html_text.py`. Legacy elements that are already covered: `center`, `font`, `nobr`, `noframes`, `frame`, `frameset`, `dir`, `big`, `strike`, `tt` and `acronym`.
- **A custom element without attributes that is never closed stays in the text** — a lone `<my-widget>` with no `</my-widget>` anywhere shows up as `‹my-widget›`. Nothing in the line distinguishes it from text in angle brackets, and leaving markup behind is the harmless direction; deleting it would swallow whatever follows up to the next `>`.
- **A line-end hyphen between two lowercase words is removed** — `deutsch-\nfranzösische` → `deutschfranzösische`, `rot-\ngrüne` → `rotgrüne`, `sozial-\nökologische` → `sozialökologische`. A lowercase continuation is exactly what a syllable break looks like (`Landes-\nregierung`), so the two cannot be told apart from the line alone. Compounds of two adjectives and colour pairs are the common victims.
- **Acronyms longer than `_MAX_ACRONYM_LENGTH` are not recognised as such** — `UNESCO-\nweit` → `UNESCOweit`, while `BAFÖG-antrag`, `BAMF-entscheidung` and `ÖPNV-nah` come out right. The limit is what keeps split all-caps words joined (`ZUSAMMEN-\nfassung` → `ZUSAMMENfassung`), so raising it trades one error for the other.



---
## [0.2.2] - 14-09-2026
### Changed
- **Models updated to spec 0.2.7** (tag `v0.2.7+v0.1.0`, from `v0.2.5+v0.0.7`). `_api_model_generated.py` was regenerated from the new spec URL, the handwritten `api_model.py` was updated on top of it, and `api_model_working.py` was regenerated from that.
- **`Vorgangstyp` — breaking.** `gg-einspruch` and `gg-zustimmung` are gone, replaced by eleven Bundes-level members that encode initiator and subject matter: `bu-einspruch-inibreg`, `bu-einspruch-inibreg-haushalt`, `bu-zustimmung-inibreg`, `bu-zustimmung-inibreg-haushalt`, `bu-einspruch-inibreg-intvertrag`, `bu-zustimmung-inibreg-intvertrag`, `bu-einspruch-inisonst`, `bu-einspruch-inisonst-intvertrag`, `bu-zustimmung-inisonst`, `bu-zustimmung-inisonst-intvertrag`, `bu-antrag-bweinsatz`. Collectors that emitted either old value must pick a new one.
- **`Lobbyregeintrag` is spelled `Lobbyregistereintrag` in the generated module too.** `api_model.py` already used the corrected name since 0.2.0, so the public surface is unchanged.
- **`Stationstyp.parl_verfgstop` renamed to `postparl_vgstp`** (`parl-verfgstop` → `postparl-vgstp`) — breaking for anyone who wrote the old wire value. It was only introduced in 0.2.0.
- **`Station.schlagworte` is deprecated** — moved to the Vorgang level. Data submitted here is merged into the Vorgangs-Schlagworte by the backend; see [parlamentszusammenfasser#54](https://codeberg.org/PaZuFa/parlamentszusammenfasser/issues/54). The field still exists and still validates, so nothing breaks today, but collectors should move their tags to `Vorgang.schlagworte`.
- **date normalization support more formats**
- **`openapi.yaml` updated to spec 0.2.7** (from 0.2.5, tag `v0.2.7+v0.1.0`) and `pazufa_corelib/api_client/` regenerated from it.
- **The `If-Modified-Since` header is spelled `If-Modified-Since` again.** 0.2.5 had declared it as `if_modified_since`, which is a genuinely different header on the wire rather than a case variant; 0.2.7 restores the standard spelling. Callers pass the same `if_modified_since=` argument either way, so only the wire format changed.
- **`PUT /api/v2/kalender/{parlament}/{datum}` requires `X-Scraper-Id` again.** 0.2.5 had dropped it while `PUT /api/v2/vorgang` kept it; 0.2.7 confirms that was accidental. `kal_date_put()` takes `x_scraper_id` as a required argument once more.

### Added
- **`Vorgang.schlagworte`** (`list[str] | None`) — the new home for Schlagworte, replacing `Station.schlagworte`.
- **`CreateApiKey.keytag_prefix`** (`str | None`) — optional name of at most 10 characters, prefixed to the generated keytag so keys can be identified later; the remainder stays random.
- **`DELETE /api/v2/vorgang` (bulk delete)** — new endpoint in the generated client (`vorgang_bulk_delete`).
- **Field descriptions** on `CreateApiKey.scope`, `Vorgang.lobbyregister`, `Vorgang.sachgebiete`, and `Vorgang.stationen`, carried over from the spec.

### Removed
- **`AuthDeleteHeaderParams`** — the spec no longer wraps the `DELETE /api/v2/auth` header in an object. This was one of the two 0.2.5 spec defects `tools/generate_openapi_client.py` normalizes at generation time; the workaround is now redundant for this endpoint.

## [0.2.1] - 07-08-2026
### Changed
- **normalization: Hashfunctions** — Instead of tuple(string,string) now returns tuple(string,HashStrategy).

### Fixed
- **Zusammenfassungen** — Empty Zusammenfassungen are now currectly rejected by pydanticmodel.



## [0.2.0] - 06-08-2026
### Changed
- **api_model.py** — Is no longer completely automatically generated. It no contains Handwritten extensions
- **api_model.py** — Is now updated to spec 0.2.5
- **api_model.py** — Links are now expected to be in http format
- **Naming of Some Pydantic models** — In line with new naming in the API: `Scope` zu `ApiKeyScope`,`TouchedByItem` zu `TouchedByEntry`,`Lobbyregeintrag` zu `Lobbyregistereintrag`,
- **`openapi.yaml` updated to spec 0.2.5** (from 0.2.3, tag `v0.2.5+v0.0.7`) and `pazufa_corelib/api_client/` regenerated from it. The spec moved to OpenAPI 3.1.0 and renamed every schema to PascalCase; generated module and class names are unaffected because the generator normalises them.
- **`Dokument.hash` is now `oneOf[string, DokumentHash[]]`** — the plain hex string collectors already send stays valid, so this is additive for them. The structured arm carries `value` + `strategy` + `mime`, matching the variants `pazufa_corelib.normalization.hash` already returns.
- **Path parameters `{sid}` and `{vorgang_id}` are now `{api_id}`** — `sitzung`/`vorgang` by-id endpoints take `api_id=` instead.
- **The `If-Modified-Since` header is now spelled `if_modified_since`** on the wire. Underscores make this a different header, not a case variant; mirrored as the spec declares it and pinned by a test.
- **`GET /ping` and `GET /status`** — /ping and /status are now below /api/v2/

### Fixed
- **Serialization errors** — fixed multiple serialization errors, especially when exporting to JSON. 
- **Empty Strings exported** model_drop and model_drop_json no longer export empty strings by default.
- **Two endpoints no longer disappear from the generated client.** Spec 0.2.5 declares the `GET /api/v2/autoren` filters as `in: path` even though `/api/v2/autoren` has no path placeholders, and types the `DELETE /api/v2/auth` header as an object wrapper. Both are invalid as written and made `openapi-python-client` skip the whole endpoint. `tools/generate_openapi_client.py` now normalizes them (query parameters / unwrapped scalar header) at generation time; the file on disk is untouched. Both should be fixed upstream.

### Added
- **api_model_working.py** — shipped, generated mirror of `api_model.py` with a `Working` prefix and every field optional, for carrying partially collected data through a scraper while staying type-checked. Enums are imported from `api_model`, the models inherit `PaZuFaBaseModel`, and `TzDatetime`/`AnyHttpUrl` fields keep their types; required fields, constraints, and validators are intentionally dropped. Regenerate with `make generate-working-models`.
- **_api_model_generated.py** — private new location of automatically generated Pydantic models
- **_api_model_hardening.py** — private module used for hardening in api_model.py 
- **`PaZuFaBaseModel`** — PaZuFa specific child of the Pydantic BaseModel
- **New 0.2.5 model surface** — `Vorgang.ressort` (`Ressort`) and `Vorgang.sachgebiete` (`Sachgebiet`), `Dokument.subdoc_id` for sections that legitimately share a hash, `DokumentHash`/`HashStrategy`/`Mime`, and `Zusammenfassungstupel` for typed partial summaries.
- **New enum values** — `Doktyp`: `eckpunktepapier`, `gesetz`. `Stationstyp`: `parl-antragsst`, `parl-verfgstop`, `parl-vermittas`, `preparl-formvs`.
- **hash_bytes function** — now also outputs SHA1 hashes in addition to SHA256.
- **Sachgebiete.yaml** — Two previously omitted Sachgebiete added (9900: Unbekannt; 9999: ohne@-Systematik)
- **Working-Models** — Pydantic Models with all fields optional to allow for step by step filling, without ValidationErrors.

### Removed
- **`Station.trojanergefahr`** — dropped by spec 0.2.5. Collectors that scored documents for it (the BW scraper does) have nowhere to put the value.
- **`X-Scraper-Id` on `PUT /api/v2/kalender/{parlament}/{datum}`** — dropped by spec 0.2.5 while `PUT /api/v2/vorgang` kept it, so `kal_date_put()` no longer accepts `x_scraper_id`. Looks accidental upstream.


## [0.1.2] - 2026-06-16

### Changed

- **Summarization prompts reframed for the public** — `ZUSAMMENFASSUNG_PROMPT` and `ZUSAMMENFASSUNG_GESETZENTWURF_PROMPT` now state that the summary is shown on a public website that makes parliamentary proceedings accessible to citizens without legal/political background, ask for plain language with brief explanations of technical terms, and instruct the model to output only the summary itself. The explicit word-count target was dropped in favour of structural guidance (`focus on the essentials; as short as possible, as detailed as necessary`), since LLMs follow type/audience framing more reliably than numeric length targets.

### Fixed

- **`normalize_volltext` now strips C0 control characters and DEL** (`\x00`–`\x1f` except `\t \n \r`, plus `\x7f`). A stray NUL byte (`0x00`) previously survived into the output and caused the backend's PostgreSQL `text` insert to fail with `invalid byte sequence for encoding `UTF8`: 0x00` (#101).
- **Summary prompt/schema leakage** ([#104](https://codeberg.org/PaZuFa/pazufa-scraper-core/issues/104)) — `ZusammenfassungResult` no longer accepts output that merely echoes the task or response schema (e.g. summaries containing the `150-250 Wörter` length hint). A new `field_validator` rejects such prompt-echo output so Instructor re-prompts the model. A minimum summary length of 50 characters now drops truncated output, but it is relaxed when the caller requested short output via `LLMConnector.summarize`'s count parameters (signalled through the validation context), so length-bounded summaries keep working. The `150-250 word` instruction was removed from the schema field description (the most-parroted source); the defensive echo patterns are scoped (the length-hint pattern requires the `Wörter` unit, the meta-framing pattern is anchored to the start) so genuine numeric ranges and phrasings inside a real summary are not falsely rejected.

### Security

- **Bumped vulnerable transitive dependencies** to their fixed releases so `pip-audit` passes again: `aiohttp` 3.13.5 → 3.14.1 (multiple CVEs), `cryptography` 48.0.0 → 49.0.0 (`GHSA-537c-gmf6-5ccf`), and `pip` 26.1.1 → 26.1.2 (`PYSEC-2026-196`). The remaining `diskcache` advisory (`CVE-2025-69872`) has no upstream fix and stays ignored, tracked in issue #97.

## [0.1.1] - 2026-05-30

### Added

- **`AuthorResolver`** (`pazufa_corelib/normalization/names.py`) — fuzzy author-name resolver backed by a YAML vocabulary. Supports `resolve()`, `resolve_batch()`, `get_author_by_id()`, `check_author()`, `fuzzy_check_author()`, and `explain()` for diagnostics. Configurable `match_threshold`; aliases and umlaut folding handled automatically.
- **`OrganizationResolver`** — cosine-similarity resolver for organization names, with configurable `match_threshold` and `near_tie_epsilon`. Exposes `resolve()`, `resolve_batch()`, `get_organization_by_id()`, `check_organization()`, and `explain()`.
- **`names_model`** (`pazufa_corelib/names_model.py`) — Pydantic models `Author`, `Organization`, `AuthorFile`, `AuthorIDResolution`, and `NameIDResolution` for the author/organization normalization chain.
- **Global YAML vocabularies** under `pazufa_corelib/normalization/mappings/`: `authors.yaml`, `organizations.yaml`, and `parteien.yaml` (political parties).
- **`normalize_autor`** — experimental high-level function that combines `AuthorResolver` and `OrganizationResolver` to resolve a raw author string to a canonical name and ID.
- **`SchlagwortResolver.canonicalise_tag`** — single-value tag canonicalization helper. Returns `str | None`; unresolved or blank results are coerced to `None` and logged as a warning.
- **`SchlagwortResolver.canonicalise_sachgebiet`** — single-value Sachgebiet canonicalization helper. Returns `str | None` with the same blank-to-`None` coercion and warning behavior.
- **`SchlagwortResolver.explain`** — diagnostic trace of a tag query (processed query, exact-match flag, threshold, near-tie epsilon, top-K fuzzy candidates).
- **YAML validator tools** (`tools/`) — three CLI scripts for pre-merge conflict detection:
  - `yaml_validator_authors.py` — checks ID collisions, exact `canonical_name` collisions, and fuzzy near-matches against the global author vocabulary.
  - `yaml_validator_organizations.py` — same checks for organizations using cosine similarity.
  - `yaml_validator_tags.py` — checks tag ID collisions and fuzzy ID near-matches against the global tag vocabulary.
  - All tools accept positional `extra_files` for unreleased context files and support `--match-threshold` / `--near-tie-epsilon` flags.
- **`SETUP_NORMALIZATION.md`** — step-by-step guide for extending the author, organization, and tag/Sachgebiet vocabularies, including YAML format reference, usage examples, and validator instructions.
- **`Makefile`** — common development commands (`make check`, `make test`, `make lint`, etc.).
- **Compliance** — licenses of the packages are now automatically checked in CI.

### Changed
- **`SchlagwortResolver` — configurable thresholds** — `__init__` now accepts `match_threshold` (default 90) and `near_tie_epsilon` (default 1.0), forwarded to all internal fuzzy operations and reflected in `explain()` traces.
- **`_canonicalise_ids` — configurable `near_tie_epsilon`** — the private helper now accepts a `near_tie_epsilon` parameter (default `_NEAR_TIE_EPSILON`) instead of always using the module constant.
- **Supported Python versions** — dropped support for Python 3.14, as the new LiteLLM Versions do not support it.

### Experimental
- **'normalize_autor'** — Normalize the ``organisation`` and ``person`` fields of an Autor in-place. Resolves each field against the provided resolvers and updates it to the
    canonical name if a match is found; logs debug information otherwise. (Experimental, due to open decion if such a function should be part of the Corelib or only of the -based Implementations [planned for v0.2])

### Fixed

- Bug fixes in author normalization logic and associated tests.
- Bug fix, python-dateutil now explicitly named as a dependency.
- Multiple CVEs for LiteLLM.


## [0.1.0] - 2026-04-29

Initial release of pazufa_corelib as a shared library for PaZuFa scrapers.

### Added

- **Project scaffold** — basic Python library structure with Poetry, dev tooling, and GitHub Actions CI (#2)
- **OpenAPI model** — auto-generated Pydantic v2 models from the PaZuFa OpenAPI v0.2.3 spec; pinned independently of project version (#3, #4)
- **LLMConnector** — base class for LLM interaction via LiteLLM, with retry logic, jitter, timeout handling, and detailed logging
- **Structured extraction** — `extract()` method for structured LLM output using Instructor (#15)
- **Enrichment models** — Pydantic models for enriched parliamentary data (#17)
- **Woodpecker CI** — CI pipeline for automated testing (#19)
- **Section extraction** — `extract_relevant_section()` method for targeted LLM extraction (#25)
- **Error classification** — provider errors classified inside `InstructorRetryException` (#27)
- **Token-based rate limiting** — TPM rate limiter in LLMConnector (#31)
- **Expert extraction** — `ExtractedExpert` / `ExpertenResult` models and `EXPERTEN_PROMPT` (#52)
- **Structured summarisation** — aligned Instructor calling with `from_provider`, wired summarise methods to `extract()` (#49)
- **Normalization module** (`pazufa_corelib/normalization`) — functions for normalising dates, URLs, free-text fields, hashes, and Schlagworte (tags + Sachgebiete) with fuzzy matching via RapidFuzz (#59)
- `pazufa_corelib.format_if_modified_since(dt)` — helper that formats a timezone-aware `datetime` into the exact string shape the API expects in the `If-Modified-Since` header (#73).


### Fixed

- Removed `generate_text()` regression; wired summarise methods correctly to `extract()` to restore CI (#69)
- Synced line-length config between Black and isort (#18)

### Changed

- Renamed internal modules for consistency (`chore/renaming`, #64)
- Renamed import name `corelib` → `pazufa_corelib` to align with the PyPI distribution name. Update imports from `from corelib...` to `from pazufa_corelib...`. PEP 503 normalization keeps `pip install pazufa-corelib` working alongside the canonical underscore form (#77).
- **`vg_ident_typ` is no longer an enum.** The previously-allowed values (`initdrucks`, `vorgnr`, `api-id`, `sonstig`) are now enforced socially via the schema description only; the API will accept any string. Downstream consumers that switched on these values should treat unknown identifier types as `sonstig` (#73).
