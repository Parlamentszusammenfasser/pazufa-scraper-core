"""Tests for the working-model generation helpers."""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
_MODULE_PATH = REPO_ROOT / "tools" / "generate_working_models.py"

_spec = importlib.util.spec_from_file_location("generate_working_models", _MODULE_PATH)
assert _spec is not None and _spec.loader is not None
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)


def test_enum_overrides_only_cover_referenced_enums() -> None:
    """Unused enums would make datamodel-codegen warn about unmatched keys."""
    schema = _module._build_schema()
    overrides = _module._enum_overrides(schema)

    assert set(overrides) <= set(schema["$defs"])
    assert overrides["Vorgangstyp"] == "pazufa_corelib.api_model.Vorgangstyp"
    for unused in ("ListOrder", "DokumentFormat", "EnumerationNames"):
        assert unused not in overrides


def test_type_aliases_reach_the_schema() -> None:
    """Aliases are not models, so they only get there through the fields using them."""
    names = [model.__name__ for model in _module._source_models()]
    defs = _module._build_schema()["$defs"]

    for alias in ("DokumentHashes", "Zusammenfassung", "DokumentOrApiId"):
        assert alias not in names
        assert alias in defs


def test_strip_keeps_fields_named_like_schema_keywords() -> None:
    """`FTMDokumentPages.title` used to be dropped as an auto-generated title."""
    schema = {
        "title": "Model",
        "properties": {
            "title": {"title": "Title", "type": "string", "minLength": 1},
            "pattern": {"title": "Pattern", "type": "string"},
        },
    }
    _module._strip(schema)

    assert schema == {
        "properties": {"title": {"type": "string"}, "pattern": {"type": "string"}}
    }
