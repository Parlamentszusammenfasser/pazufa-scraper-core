"""Parity checks between api_model and the reference generated from the spec.

`api_model.py` is handcrafted, so a field, limit or enum value that a spec update
adds or changes has to be carried over by hand. These tests report what was
forgotten. Intentional differences are listed below; an entry the spec has caught
up with fails as well, so the lists cannot go stale.
"""

from __future__ import annotations

import inspect
import re
from enum import Enum
from typing import Any, TypeAliasType, get_args

import pytest
from pydantic import BaseModel

from pazufa_corelib import _api_model_generated as spec
from pazufa_corelib import api_model
from pazufa_corelib._api_model_hardening import Sha256Hex
from pazufa_corelib.api_model import Autor, DokumentHash, Gremium, ReplacingEntry

# =====================================================================
# Intentional differences
# =====================================================================

# Still in the spec, but removed from the backend.
DROPPED_FIELDS = {"Station": {"schlagworte"}}
DROPPED_ENUM_VALUES = {"Vorgangstyp": {"bw-einsatz"}}

# The spec defines these inline at the endpoint or drops them on generation, so
# the reference has nothing to compare them with.
WITHOUT_REFERENCE = {"ApiKeyStatus", "AuthDeleteHeaderParams", "RotationResponse"}

# The generator copies nested schemas under made-up names; api_model reuses one
# class instead.
COUNTERPARTS: dict[str, type[BaseModel]] = {
    "Object": Autor,
    "Object1": Gremium,
    "ReplacementPutRequestInnerAutor": ReplacingEntry[Autor],
    "ReplacementPutRequestInnerGremium": ReplacingEntry[Gremium],
    "ReplacementPutRequestInnerString": ReplacingEntry[str],
    "Value": Autor,
    "Value1": Gremium,
}

# =====================================================================
# Helpers
# =====================================================================


def _classes(module: Any, base: type) -> dict[str, Any]:
    """Collect the classes a module defines itself, without generic templates."""
    return {
        name: obj
        for name, obj in vars(module).items()
        if inspect.isclass(obj)
        and issubclass(obj, base)
        and obj.__module__ == module.__name__
        and not getattr(obj, "__pydantic_generic_metadata__", {}).get("parameters")
    }


def _describe(annotation: Any) -> str:
    """Spell an annotation with the class names of `api_model`."""

    def counterpart(match: re.Match[str]) -> str:
        name = match[1]
        model = COUNTERPARTS.get(name)
        return f"{api_model.__name__}.{model.__name__ if model else name}"

    return re.sub(rf"{re.escape(spec.__name__)}\.(\w+)", counterpart, repr(annotation))


def _fields(model: type[BaseModel]) -> dict[str, tuple[bool, str, list[Any]]]:
    """Map each field to whether it is required, its type and its constraints."""
    return {
        name: (field.is_required(), _describe(field.annotation), field.metadata)
        for name, field in model.model_fields.items()
    }


SPEC_MODELS = _classes(spec, BaseModel)
SPEC_ENUMS = _classes(spec, Enum)
SPEC_ALIASES = {n: o for n, o in vars(spec).items() if isinstance(o, TypeAliasType)}

# =====================================================================
# Tests
# =====================================================================


@pytest.mark.parametrize("name", sorted(SPEC_MODELS))
def test_fields_match_the_spec(name: str) -> None:
    model = COUNTERPARTS.get(name) or getattr(api_model, name)
    expected = _fields(SPEC_MODELS[name])
    actual = _fields(model)

    assert expected.keys() - actual.keys() == DROPPED_FIELDS.get(name, set())
    for dropped in DROPPED_FIELDS.get(name, set()):
        del expected[dropped]
    assert actual == expected


@pytest.mark.parametrize("name", sorted(SPEC_ENUMS))
def test_enum_values_match_the_spec(name: str) -> None:
    """Only the values: `Sachgebiet` has readable names in `api_model`."""
    expected = {member.value for member in SPEC_ENUMS[name]}
    actual = {member.value for member in getattr(api_model, name)}

    assert expected - actual == DROPPED_ENUM_VALUES.get(name, set())
    assert actual <= expected


@pytest.mark.parametrize("name", sorted(SPEC_ALIASES))
def test_type_aliases_match_the_spec(name: str) -> None:
    expected = _describe(SPEC_ALIASES[name].__value__)
    if name == "DokumentHashes":
        # Stricter on purpose: the spec only asks for a string.
        assert expected == repr(str | list[DokumentHash])
        expected = repr(Sha256Hex | list[DokumentHash])

    # api_model wraps the type in Annotated to attach a description.
    assert repr(get_args(getattr(api_model, name).__value__)[0]) == expected


def test_every_model_and_enum_has_a_reference() -> None:
    """A class missing in the reference would otherwise go unchecked."""
    models = _classes(api_model, BaseModel).keys()
    assert models - SPEC_MODELS.keys() == WITHOUT_REFERENCE
    assert _classes(api_model, Enum).keys() == SPEC_ENUMS.keys()
