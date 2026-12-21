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


def test_source_models_skip_parametrised_root_model_bases() -> None:
    """``RootModel[...]`` bases would come out as duplicate working models."""
    names = [model.__name__ for model in _module._source_models()]

    assert "HashWrapper" in names
    assert not [name for name in names if name.startswith("RootModel[")]
    assert not [
        name for name in _module._build_schema()["$defs"] if "RootModel" in name
    ]
