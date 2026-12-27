"""Formatter hook for `make generate-models`, set in `pyproject.toml`.

Writes the types `api_model.py` uses instead of the ones the generator picks, so
that the diff between the two files only shows real differences. The generator
itself can only replace types field by field.
"""

from __future__ import annotations

import re

from datamodel_code_generator.format import CustomCodeFormatter

_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    # `import-overrides` already points this import at `_api_model_hardening`.
    # It is replaced as a whole because the new name sorts differently.
    (
        r"\bimport AwareDatetime, PaZuFaBaseModel\b",
        "import PaZuFaBaseModel, TzDatetime",
    ),
    (r"\bAwareDatetime\b", "TzDatetime"),
    (r"\bAnyUrl\b", "AnyHttpUrl"),
)


class CodeFormatter(CustomCodeFormatter):
    """Replace the generator's type names with those of `api_model.py`."""

    def apply(self, code: str) -> str:
        for pattern, replacement in _REPLACEMENTS:
            code = re.sub(pattern, replacement, code)
        return code
