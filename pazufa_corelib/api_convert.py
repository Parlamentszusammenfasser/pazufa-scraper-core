"""Conversion of working models and API client objects to `api_model`."""

from __future__ import annotations

from typing import Any, overload

from pazufa_corelib.api_client import models as client_models
from pazufa_corelib.api_model import Sitzung, Vorgang
from pazufa_corelib.api_model_working import WorkingSitzung, WorkingVorgang

# The list endpoints return classes of their own, with the same fields.
type ClientVorgang = client_models.Vorgang | client_models.VorgangGetResponse200Item
type ClientSitzung = (
    client_models.Sitzung
    | client_models.SGetResponse200Item
    | client_models.KalGetResponse200Item
    | client_models.KalDateGetResponse200Item
)

_CLIENT_VORGANG_CLASSES = (
    client_models.Vorgang,
    client_models.VorgangGetResponse200Item,
)
_CLIENT_SITZUNG_CLASSES = (
    client_models.Sitzung,
    client_models.SGetResponse200Item,
    client_models.KalGetResponse200Item,
    client_models.KalDateGetResponse200Item,
)


@overload
def to_api_model(working: WorkingVorgang) -> Vorgang: ...


@overload
def to_api_model(working: WorkingSitzung) -> Sitzung: ...


def to_api_model(working: WorkingVorgang | WorkingSitzung) -> Vorgang | Sitzung:
    """Convert a finished working model to the strict model that is uploaded.

    The result is an independent copy, ``working`` stays unchanged. Instances of
    subclasses are converted too; fields the strict model does not know are dropped.

    This only checks what `api_model` itself requires. The backend's additional
    upload rules, such as missing dates, are checked by `validate_for_upload` and
    `validate_sitzungstag_for_upload`.

    Args:
        working: The collected data.

    Returns:
        The strict counterpart, a `Vorgang` or a `Sitzung`.

    Raises:
        pydantic.ValidationError: If required fields are missing or values are
            invalid. It lists all problems with their location.
        TypeError: If ``working`` is neither a `WorkingVorgang` nor a
            `WorkingSitzung`. Only these two can be uploaded on their own.
    """
    # The default dump leaves out None, so that an unfilled required field is
    # reported as "missing" instead of as a value of the wrong type.
    if isinstance(working, WorkingVorgang):
        return Vorgang.model_validate(working.model_dump())
    if isinstance(working, WorkingSitzung):
        return Sitzung.model_validate(working.model_dump())
    raise TypeError(
        f"Expected WorkingVorgang or WorkingSitzung, got {type(working).__name__}"
    )


@overload
def from_client_model(obj: ClientVorgang) -> Vorgang: ...


@overload
def from_client_model(obj: ClientSitzung) -> Sitzung: ...


def from_client_model(obj: ClientVorgang | ClientSitzung) -> Vorgang | Sitzung:
    """Convert an object of the generated API client to its pydantic counterpart.

    All nested objects are converted too, ``obj`` stays unchanged. Fields that
    `api_model` does not know are dropped, except for the deprecated
    ``schlagworte`` of a Station: they are added to those of the Vorgang, as the
    backend does it.

    With the raw response at hand, ``Vorgang.model_validate_json(response.content)``
    is shorter, but drops the ``schlagworte`` of Stationen.

    Args:
        obj: A Vorgang or Sitzung of `api_client`, also from a list endpoint.

    Returns:
        The pydantic counterpart, a `Vorgang` or a `Sitzung`.

    Raises:
        pydantic.ValidationError: If a value is not allowed in `api_model`, which
            is stricter than the client.
        TypeError: If ``obj`` is not a Vorgang or Sitzung of the client.
    """
    if isinstance(obj, _CLIENT_VORGANG_CLASSES):
        return Vorgang.model_validate(_vorgang_data(obj))
    if isinstance(obj, _CLIENT_SITZUNG_CLASSES):
        return Sitzung.model_validate(obj.to_dict())
    raise _not_a_client_model(obj)


@overload
def working_from_client_model(obj: ClientVorgang) -> WorkingVorgang: ...


@overload
def working_from_client_model(obj: ClientSitzung) -> WorkingSitzung: ...


def working_from_client_model(
    obj: ClientVorgang | ClientSitzung,
) -> WorkingVorgang | WorkingSitzung:
    """Convert an object of the generated API client to a working model.

    For continuing to work on data from the backend: change the result, then
    convert it with `to_api_model` to upload it. Otherwise like
    `from_client_model`, including the ``schlagworte`` of Stationen.

    The backend returns Dokumente only as api ids unless asked to expand them.
    They stay api ids here, and the upload checks reject them.

    Args:
        obj: A Vorgang or Sitzung of `api_client`, also from a list endpoint.

    Returns:
        The working counterpart, a `WorkingVorgang` or a `WorkingSitzung`.

    Raises:
        pydantic.ValidationError: If a value has the wrong type or is not in an
            enumeration. Further rules only apply in `to_api_model`.
        TypeError: If ``obj`` is not a Vorgang or Sitzung of the client.
    """
    if isinstance(obj, _CLIENT_VORGANG_CLASSES):
        return WorkingVorgang.model_validate(_vorgang_data(obj))
    if isinstance(obj, _CLIENT_SITZUNG_CLASSES):
        return WorkingSitzung.model_validate(obj.to_dict())
    raise _not_a_client_model(obj)


def _vorgang_data(obj: ClientVorgang) -> dict[str, Any]:
    """Return the JSON data of a client Vorgang in the form `api_model` expects."""
    # to_dict() converts nested objects as well and leaves out UNSET fields.
    data = obj.to_dict()
    _move_station_schlagworte(data)
    return data


def _not_a_client_model(obj: object) -> TypeError:
    return TypeError(
        f"Expected a Vorgang or Sitzung of the API client, got {type(obj).__name__}"
    )


def _move_station_schlagworte(vorgang: dict[str, Any]) -> None:
    """Add the Schlagworte of all Stationen to the Vorgang, without duplicates."""
    moved = [
        schlagwort
        for station in vorgang["stationen"]
        for schlagwort in station.pop("schlagworte", None) or ()
    ]
    if moved:
        existing = vorgang.get("schlagworte") or ()
        vorgang["schlagworte"] = list(dict.fromkeys([*existing, *moved]))
