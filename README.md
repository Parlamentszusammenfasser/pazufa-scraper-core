[![PyPI](https://img.shields.io/pypi/v/pazufa-corelib)](https://pypi.org/project/pazufa-corelib/)
![PyPI - Python Version](https://img.shields.io/pypi/pyversions/pazufa-corelib)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![Pydantic v2](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/pydantic/pydantic/main/docs/badge/v2.json)](https://docs.pydantic.dev/latest/concepts/pydantic_v2/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![ty](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ty/main/assets/badge/v0.json)](https://github.com/astral-sh/ty)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![pytest](https://img.shields.io/badge/tested%20with-pytest-0A9EDC)](https://pytest.org)


# Scraper-core

Core library for collectors/scrapers of [PaZuFa](https://codeberg.org/PaZuFa/parlamentszusammenfasser.git), providing shared functionality and base classes.

> **Status:** Work in Progress (WIP). For a detailed status overview, see the [status page in the wiki](https://wiki.pazufa.de/books/scraper-core/page/aktueller-stand) (German).



The detailed documentation can be found in the [wiki](https://wiki.pazufa.de/books/scraper-core) (German).



## Requests

If you have a request for the Scraper-core, the best way to voice it is to write a Codeberg issue. Please add the label `external-request` to it.

If it is a bug you can alternatively use the label `Bug`.

For requests and questions, you can, of course, contact us on [Mattermost](https://chat.pazufa.de).

## Structure

The library consists of three parts:

1. **CoreLib:** shared classes and utilities used by all scrapers regardless of implementation approach. This includes [Pydantic](https://docs.pydantic.dev/latest/) validation models, API client helpers, common data transformation functions, standardised phrases and tag mappings (e.g. normalising committee names, document types, and Schlagworte across parliaments), and reusable components for tasks like LLM enrichment.
2. **[Scrapy](https://www.scrapy.org/)-based:** Opinionated implementation of Corelib in Scrapy based classes.
3. **Collector-based:** Our project's scaffolding for scrapers, implemented in an opinionated manner using Corelib. 
## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) for development

 For the full dependency list, see [pyproject.toml](https://codeberg.org/PaZuFa/pazufa-scraper-core/src/branch/main/pyproject.toml). 

## Setup 

See [SETUP.md](https://codeberg.org/PaZuFa/pazufa-scraper-core/src/branch/main/SETUP.md) for the full setup guide, which is versioned alongside the code.

## Contribution

See [CONTRIBUTING.md](https://codeberg.org/PaZuFa/pazufa-scraper-core/src/branch/main/CONTRIBUTING.md) for development setup, git workflow, code generation, documentation and project context.

We develop trunk-based: short-lived branches from `main`, merged back into `main` by pull request. The `develop` branch is deprecated. Releases are cut by hand with a manual pipeline run on `main`, see [Releasing](https://codeberg.org/PaZuFa/pazufa-scraper-core/src/branch/main/CONTRIBUTING.md#releasing).

## License

GPL-3.0
