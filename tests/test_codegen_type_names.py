"""Tests for the formatter hook of the generated reference models."""

from __future__ import annotations

import pytest


def test_type_names_match_api_model() -> None:
    # The weekly CI run installs only what the package itself needs.
    pytest.importorskip("datamodel_code_generator")
    from tools.codegen_type_names import CodeFormatter

    code = (
        "from pydantic import AnyUrl, Field\n"
        "from pazufa_corelib._api_model_hardening import AwareDatetime, PaZuFaBaseModel\n"
        "link: AnyUrl | None = None\n"
        "termin: AwareDatetime | None = None\n"
    )

    assert CodeFormatter({}).apply(code) == (
        "from pydantic import AnyHttpUrl, Field\n"
        "from pazufa_corelib._api_model_hardening import PaZuFaBaseModel, TzDatetime\n"
        "link: AnyHttpUrl | None = None\n"
        "termin: TzDatetime | None = None\n"
    )
