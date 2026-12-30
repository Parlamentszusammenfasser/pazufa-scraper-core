"""Tests for converting working models and client objects to API models."""

import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from pazufa_corelib.api_client import models as client_models
from pazufa_corelib.api_convert import (
    from_client_model,
    to_api_model,
    working_from_client_model,
)
from pazufa_corelib.api_model import (
    Doktyp,
    Dokument,
    DokumentHash,
    HashStrategy,
    Mime,
    Parlament,
    Sachgebiet,
    Sitzung,
    Stationstyp,
    Vorgang,
    Vorgangstyp,
)
from pazufa_corelib.api_model_working import (
    WorkingAutor,
    WorkingDokument,
    WorkingDokumentHash,
    WorkingGremium,
    WorkingSitzung,
    WorkingStation,
    WorkingTop,
    WorkingVorgang,
)

START = datetime(2026, 11, 12, 9, 30, 15, 123456, tzinfo=timezone.utc)
DIGEST = "a" * 64


def _gremium() -> WorkingGremium:
    return WorkingGremium(name="plenum", parlament=Parlament.NW, wahlperiode=18)


def _dokument(**changes: Any) -> WorkingDokument:
    fields: dict[str, Any] = {
        "autoren": [WorkingAutor(organisation="Landesregierung")],
        "hash": DIGEST,
        "link": "https://example.com/dokument.pdf",
        "titel": "Drucksache 18/1",
        "typ": Doktyp.entwurf,
        "volltext": "Text",
        "zp_modifiziert": START,
        "zp_referenz": START,
    }
    return WorkingDokument(**fields | changes)


def _vorgang(*dokumente: WorkingDokument | UUID, **changes: Any) -> WorkingVorgang:
    fields: dict[str, Any] = {
        "api_id": uuid4(),
        "initiatoren": [WorkingAutor(organisation="Landesregierung")],
        "stationen": [
            WorkingStation(
                typ=Stationstyp.preparl_formvs,
                gremium=_gremium(),
                zp_start=START,
                dokumente=list(dokumente),
            )
        ],
        "titel": "Gesetz zur Testung",
        "typ": Vorgangstyp.bu_einspruch_inibreg,
        "verfassungsaendernd": False,
        "wahlperiode": 18,
    }
    return WorkingVorgang(**fields | changes)


def _sitzung(**changes: Any) -> WorkingSitzung:
    fields: dict[str, Any] = {
        "gremium": _gremium(),
        "nummer": 7,
        "public": True,
        "termin": START,
        "tops": [WorkingTop(nummer=1, titel="TOP 1", dokumente=[_dokument()])],
    }
    return WorkingSitzung(**fields | changes)


def test_converts_vorgang_without_losing_data() -> None:
    working = _vorgang(_dokument(), sachgebiete=[next(iter(Sachgebiet))])
    vorgang = to_api_model(working)

    assert type(vorgang) is Vorgang
    assert vorgang.model_dump() == working.model_dump()
    assert vorgang.api_id == working.api_id
    assert vorgang.stationen[0].zp_start == START
    assert isinstance(vorgang.stationen[0].dokumente[0], Dokument)


def test_converts_sitzung_without_losing_data() -> None:
    working = _sitzung()
    sitzung = to_api_model(working)

    assert type(sitzung) is Sitzung
    assert sitzung.model_dump() == working.model_dump()
    assert sitzung.tops[0].dokumente is not None
    assert isinstance(sitzung.tops[0].dokumente[0], Dokument)


def test_keeps_typed_hashes() -> None:
    typed = WorkingDokumentHash(
        mime=Mime.application_pdf, strategy=HashStrategy.sha256_bytes, value=DIGEST
    )
    vorgang = to_api_model(_vorgang(_dokument(hash=[typed])))

    dokument = vorgang.stationen[0].dokumente[0]
    assert isinstance(dokument, Dokument)
    assert isinstance(dokument.hash, list)
    assert isinstance(dokument.hash[0], DokumentHash)


def test_keeps_dokument_given_as_api_id() -> None:
    api_id = uuid4()
    assert to_api_model(_vorgang(api_id)).stationen[0].dokumente == [api_id]


def test_reports_all_missing_fields_with_location() -> None:
    working = _vorgang(_dokument(volltext=None), titel=None)
    with pytest.raises(ValidationError) as exc_info:
        to_api_model(working)

    errors = exc_info.value.errors()
    assert {"titel", "volltext"} <= {e["loc"][-1] for e in errors}
    (volltext,) = [e for e in errors if e["loc"][-1] == "volltext"]
    assert volltext["type"] == "missing"
    assert volltext["loc"][:4] == ("stationen", 0, "dokumente", 0)


def test_applies_rules_the_working_model_skips() -> None:
    """Working models accept a negative Wahlperiode, the strict ones do not."""
    with pytest.raises(ValidationError) as exc_info:
        to_api_model(_vorgang(wahlperiode=-1))
    assert exc_info.value.errors()[0]["loc"] == ("wahlperiode",)


def test_leaves_upload_rules_to_the_upload_check() -> None:
    working = _vorgang()
    assert working.stationen is not None
    working.stationen[0].zp_start = None
    assert to_api_model(working).stationen[0].zp_start is None


def test_result_is_independent_of_the_working_model() -> None:
    working = _vorgang()
    vorgang = to_api_model(working)
    vorgang.stationen.clear()
    assert working.stationen is not None
    assert len(working.stationen) == 1


def test_converts_subclasses_and_drops_their_extra_fields() -> None:
    class ScraperVorgang(WorkingVorgang):
        source_url: str | None = None

    working = ScraperVorgang(**dict(_vorgang()), source_url="https://example.com")
    vorgang = to_api_model(working)

    assert type(vorgang) is Vorgang
    assert "source_url" not in vorgang.model_dump()


@pytest.mark.parametrize("value", [_dokument(), {"titel": "x"}, None])
def test_rejects_other_types(value: Any) -> None:
    with pytest.raises(TypeError, match=type(value).__name__):
        to_api_model(value)


def _wire(model: Vorgang | Sitzung) -> dict[str, Any]:
    """Return the JSON the backend would send for a model."""
    data: dict[str, Any] = json.loads(model.model_dump_json())
    return data


def _full_vorgang() -> Vorgang:
    """Return a Vorgang that also has the optional nested objects."""
    typed = WorkingDokumentHash(
        mime=Mime.application_pdf, strategy=HashStrategy.sha256_bytes, value=DIGEST
    )
    vorgang = to_api_model(_vorgang(_dokument(hash=[typed]), _dokument(), uuid4()))
    data: dict[str, Any] = _wire(vorgang) | {
        "ids": [{"id": "18/1", "typ": "initdrucks"}],
        "links": ["https://example.com/vorgang"],
        "lobbyregister": [
            {
                "betroffene_drucksachen": ["18/1"],
                "intention": "Mehr Tests",
                "interne_id": "L1",
                "link": "https://example.com/lobby",
                "organisation": {"organisation": "Verein", "person": "A. Muster"},
            }
        ],
        "touched_by": [{"key": "tag", "scraper_id": str(uuid4())}],
        "zusammenfassung": [{"inhalt": "Kurz", "typ": "kurz"}],
    }
    data["stationen"][0]["stellungnahmen"] = [
        json.loads(_dokument(typ=Doktyp.stellungnahme, meinung=3).model_dump_json())
    ]
    return Vorgang.model_validate(data)


@pytest.mark.parametrize(
    "client_class",
    [client_models.Vorgang, client_models.VorgangGetResponse200Item],
)
def test_client_vorgang_is_converted_without_losing_data(client_class: Any) -> None:
    expected = _full_vorgang()
    vorgang = from_client_model(client_class.from_dict(_wire(expected)))

    assert type(vorgang) is Vorgang
    assert vorgang.model_dump() == expected.model_dump()
    assert vorgang.lobbyregister is not None
    assert vorgang.touched_by is not None


@pytest.mark.parametrize(
    "client_class",
    [
        client_models.Sitzung,
        client_models.SGetResponse200Item,
        client_models.KalGetResponse200Item,
        client_models.KalDateGetResponse200Item,
    ],
)
def test_client_sitzung_is_converted_without_losing_data(client_class: Any) -> None:
    working = _sitzung(
        dokumente=[_dokument(), uuid4()], experten=[WorkingAutor(organisation="Uni")]
    )
    expected = to_api_model(working)
    sitzung = from_client_model(client_class.from_dict(_wire(expected)))

    assert type(sitzung) is Sitzung
    assert sitzung.model_dump() == expected.model_dump()


def test_client_station_schlagworte_move_to_the_vorgang() -> None:
    data = _wire(to_api_model(_vorgang(schlagworte=["klima", "energie"])))
    data["stationen"] = [
        data["stationen"][0] | {"schlagworte": ["energie", "wind"]},
        data["stationen"][0] | {"schlagworte": ["wind", "solar"]},
        data["stationen"][0],
    ]
    obj = client_models.Vorgang.from_dict(data)
    vorgang = from_client_model(obj)

    assert vorgang.schlagworte == ["klima", "energie", "wind", "solar"]
    assert obj.schlagworte == ["klima", "energie"]
    assert obj.stationen[0].schlagworte == ["energie", "wind"]


def test_client_station_schlagworte_without_any_on_the_vorgang() -> None:
    data = _wire(to_api_model(_vorgang()))
    data["stationen"][0]["schlagworte"] = ["wind"]
    vorgang = from_client_model(client_models.Vorgang.from_dict(data))
    assert vorgang.schlagworte == ["wind"]


def test_client_values_are_validated() -> None:
    """The client still knows ``bw-einsatz``, which the backend has removed."""
    data = _wire(to_api_model(_vorgang())) | {"typ": "bw-einsatz"}
    with pytest.raises(ValidationError) as exc_info:
        from_client_model(client_models.Vorgang.from_dict(data))
    assert [e["loc"] for e in exc_info.value.errors()] == [("typ",)]


@pytest.mark.parametrize("value", [_vorgang(), {"titel": "x"}, None])
@pytest.mark.parametrize("convert", [from_client_model, working_from_client_model])
def test_client_conversion_rejects_other_types(convert: Any, value: Any) -> None:
    with pytest.raises(TypeError, match=type(value).__name__):
        convert(value)


@pytest.mark.parametrize(
    "client_class",
    [client_models.Vorgang, client_models.VorgangGetResponse200Item],
)
def test_client_vorgang_becomes_a_working_model(client_class: Any) -> None:
    expected = _full_vorgang()
    working = working_from_client_model(client_class.from_dict(_wire(expected)))

    assert type(working) is WorkingVorgang
    assert working.stationen is not None
    assert type(working.stationen[0]) is WorkingStation
    assert working.stationen[0].dokumente is not None
    assert type(working.stationen[0].dokumente[0]) is WorkingDokument
    assert to_api_model(working).model_dump() == expected.model_dump()


@pytest.mark.parametrize(
    "client_class",
    [
        client_models.Sitzung,
        client_models.SGetResponse200Item,
        client_models.KalGetResponse200Item,
        client_models.KalDateGetResponse200Item,
    ],
)
def test_client_sitzung_becomes_a_working_model(client_class: Any) -> None:
    expected = to_api_model(_sitzung())
    working = working_from_client_model(client_class.from_dict(_wire(expected)))

    assert type(working) is WorkingSitzung
    assert to_api_model(working).model_dump() == expected.model_dump()


def test_client_station_schlagworte_move_to_the_working_vorgang() -> None:
    data = _wire(to_api_model(_vorgang(schlagworte=["klima"])))
    data["stationen"][0]["schlagworte"] = ["klima", "wind"]
    working = working_from_client_model(client_models.Vorgang.from_dict(data))
    assert working.schlagworte == ["klima", "wind"]


def test_working_model_from_client_can_be_changed_and_converted() -> None:
    data = _wire(to_api_model(_vorgang()))
    working = working_from_client_model(client_models.Vorgang.from_dict(data))
    assert working.stationen is not None
    working.titel = None
    working.stationen.append(
        WorkingStation(typ=Stationstyp.parl_initiativ, gremium=_gremium(), dokumente=[])
    )
    working.titel = "Neuer Titel"

    vorgang = to_api_model(working)
    assert vorgang.titel == "Neuer Titel"
    assert len(vorgang.stationen) == 2


def test_client_enum_values_are_checked_for_working_models_too() -> None:
    data = _wire(to_api_model(_vorgang())) | {"typ": "bw-einsatz"}
    with pytest.raises(ValidationError):
        working_from_client_model(client_models.Vorgang.from_dict(data))
