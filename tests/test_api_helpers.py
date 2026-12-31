"""Tests for API client helpers."""

import json
import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import pytest
from pydantic import ValidationError

from pazufa_corelib.api_helpers import (
    BackendRuleError,
    FutureStationError,
    IncompleteDokumentError,
    MissingDateError,
    PastSitzungstagError,
    UploadValidationError,
    format_if_modified_since,
    validate_for_upload,
    validate_sitzungstag_for_upload,
)
from pazufa_corelib.api_model import (
    Doktyp,
    Dokument,
    Gremium,
    Parlament,
    Sitzung,
    Station,
    Stationstyp,
    Top,
    Vorgang,
    Vorgangstyp,
)


def test_formats_utc_datetime_with_offset() -> None:
    value = datetime(2024, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    assert format_if_modified_since(value) == "2024-01-01T00:00:00+00:00"


def test_formats_non_utc_offset() -> None:
    value = datetime(2024, 6, 15, 12, 30, 0, tzinfo=timezone(timedelta(hours=2)))
    assert format_if_modified_since(value) == "2024-06-15T12:30:00+02:00"


def test_drops_microseconds() -> None:
    value = datetime(2024, 1, 1, 0, 0, 0, 123456, tzinfo=timezone.utc)
    assert format_if_modified_since(value) == "2024-01-01T00:00:00+00:00"


def test_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError):
        format_if_modified_since(datetime(2024, 1, 1, 0, 0, 0))  # noqa: DTZ001  # naive datetime is the rejection case under test


# ---------------------------------------------------------------------------
# validate_for_upload — No-Past-Stations-Rule
# ---------------------------------------------------------------------------

NOW = datetime(2026, 11, 12, 12, 0, 0, tzinfo=timezone.utc)
HELPERS_LOGGER = "pazufa_corelib.api_helpers"


def _station(zp_start: datetime | None) -> Station:
    return Station(
        typ=Stationstyp.preparl_formvs,
        dokumente=[],
        zp_start=zp_start,
        gremium=Gremium(name="Plenum", parlament=Parlament.BW, wahlperiode=17),
    )


def _vorgang(*starts: datetime | None) -> Vorgang:
    return Vorgang(
        api_id=uuid4(),
        initiatoren=[],
        stationen=[_station(s) for s in starts],
        titel="Gesetz zur Testung",
        typ=Vorgangstyp.bu_einspruch_inibreg,
        verfassungsaendernd=False,
        wahlperiode=17,
    )


def test_upload_accepts_past_stationen() -> None:
    validate_for_upload(_vorgang(NOW - timedelta(days=1)), now=NOW)


def test_upload_accepts_zp_start_equal_to_now() -> None:
    """The rule is "not after now", so the boundary itself is allowed."""
    validate_for_upload(_vorgang(NOW), now=NOW)


def test_upload_accepts_vorgang_without_stationen() -> None:
    validate_for_upload(_vorgang(), now=NOW)


def test_upload_rejects_future_station() -> None:
    with pytest.raises(FutureStationError, match="No-Past-Stations-Rule"):
        validate_for_upload(_vorgang(NOW + timedelta(seconds=1)), now=NOW)


def test_upload_error_lists_only_the_future_stationen_in_order() -> None:
    old = NOW + timedelta(days=30)
    older = NOW + timedelta(days=60)
    vorgang = _vorgang(old, NOW - timedelta(days=1), older)

    with pytest.raises(FutureStationError) as exc_info:
        validate_for_upload(vorgang, now=NOW)

    err = exc_info.value
    assert [s.zp_start for s in err.stationen] == [old, older]
    assert err.stationen[0] is vorgang.stationen[0]
    assert err.now == NOW
    assert "2 Station(en)" in str(err)


def test_upload_error_is_a_value_error() -> None:
    """Callers catching ValueError (as for pydantic rules) still catch it."""
    with pytest.raises(ValueError):
        validate_for_upload(_vorgang(NOW + timedelta(days=1)), now=NOW)


def test_upload_compares_across_timezones() -> None:
    """14:30+02:00 is 12:30 UTC, i.e. after NOW (12:00 UTC)."""
    cest = timezone(timedelta(hours=2))
    with pytest.raises(FutureStationError):
        validate_for_upload(
            _vorgang(datetime(2026, 11, 12, 14, 30, tzinfo=cest)), now=NOW
        )


def test_removed_vorgangstyp_is_rejected() -> None:
    """The spec still lists bw-einsatz, but the backend removed and migrated it."""
    payload = _vorgang().model_dump() | {"typ": "bw-einsatz"}

    with pytest.raises(ValidationError):
        Vorgang.model_validate(payload)


def test_upload_rejects_naive_now() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        validate_for_upload(_vorgang(), now=datetime(2026, 1, 1))  # noqa: DTZ001  # naive datetime is the rejection case under test


def test_upload_defaults_now_to_current_time() -> None:
    validate_for_upload(_vorgang(datetime.now(timezone.utc) - timedelta(days=1)))
    with pytest.raises(FutureStationError):
        validate_for_upload(_vorgang(datetime.now(timezone.utc) + timedelta(days=1)))


def test_upload_logs_violation(caplog: pytest.LogCaptureFixture) -> None:
    vorgang = _vorgang(NOW - timedelta(days=1), NOW + timedelta(days=1))
    with caplog.at_level(logging.WARNING, logger=HELPERS_LOGGER):
        with pytest.raises(FutureStationError):
            validate_for_upload(vorgang, now=NOW)
    assert str(vorgang.api_id) in caplog.text
    assert "1 of 2 Stationen" in caplog.text


def test_downloaded_past_station_still_parses() -> None:
    """The rule must not leak into the model: reading old data has to work."""
    station = Station.model_validate(
        {
            "typ": "preparl-formvs",
            "dokumente": [],
            "zp_start": "2020-01-01T00:00:00+00:00",
            "gremium": {"name": "Plenum", "parlament": "BW", "wahlperiode": 17},
        }
    )
    assert station.zp_start is not None
    assert station.zp_start.year == 2020


# ---------------------------------------------------------------------------
# validate_for_upload — missing dates
# ---------------------------------------------------------------------------


def _dokument(
    zp_modifiziert: datetime | None = NOW, zp_referenz: datetime | None = NOW
) -> Dokument:
    return Dokument(
        autoren=[],
        hash="a" * 64,
        link="https://example.com/dokument.pdf",
        titel="Drucksache",
        typ=Doktyp.entwurf,
        volltext="Text",
        zp_modifiziert=zp_modifiziert,
        zp_referenz=zp_referenz,
    )


def test_upload_rejects_station_without_zp_start() -> None:
    vorgang = _vorgang(NOW, None)
    with pytest.raises(MissingDateError) as exc_info:
        validate_for_upload(vorgang, now=NOW)

    (missing,) = exc_info.value.missing
    assert str(missing) == "stationen[1].zp_start"
    assert missing.obj is vorgang.stationen[1]


def test_upload_reports_all_missing_dates_at_once() -> None:
    vorgang = _vorgang(None)
    station = vorgang.stationen[0]
    station.dokumente = [_dokument(), _dokument(zp_referenz=None)]
    station.stellungnahmen = [_dokument(zp_modifiziert=None, zp_referenz=None)]

    with pytest.raises(MissingDateError) as exc_info:
        validate_for_upload(vorgang, now=NOW)

    expected = [
        "stationen[0].zp_start",
        "stationen[0].dokumente[1].zp_referenz",
        "stationen[0].stellungnahmen[0].zp_modifiziert",
        "stationen[0].stellungnahmen[0].zp_referenz",
    ]
    assert [str(m) for m in exc_info.value.missing] == expected
    assert all(path in str(exc_info.value) for path in expected)


def test_upload_accepts_dokument_without_zp_erstellt() -> None:
    """The backend keeps ``zp_erstellt`` empty instead of making up a date."""
    vorgang = _vorgang(NOW)
    vorgang.stationen[0].dokumente = [_dokument()]
    validate_for_upload(vorgang, now=NOW)


def test_upload_reports_all_dokumente_given_by_api_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    vorgang = _vorgang(NOW, NOW)
    vorgang.stationen[0].dokumente = [_dokument(), uuid4()]
    vorgang.stationen[1].stellungnahmen = [uuid4()]

    with caplog.at_level(logging.WARNING, logger=HELPERS_LOGGER):
        with pytest.raises(IncompleteDokumentError) as exc_info:
            validate_for_upload(vorgang, now=NOW)

    assert exc_info.value.locations == [
        "stationen[0].dokumente[1]",
        "stationen[1].stellungnahmen[0]",
    ]
    assert "stationen[0].dokumente[1]" in str(exc_info.value)
    assert str(vorgang.api_id) in caplog.text


def test_upload_reports_missing_dates_before_future_stationen() -> None:
    with pytest.raises(MissingDateError):
        validate_for_upload(_vorgang(None, NOW + timedelta(days=1)), now=NOW)


def test_upload_logs_missing_dates(caplog: pytest.LogCaptureFixture) -> None:
    vorgang = _vorgang(None)
    with caplog.at_level(logging.WARNING, logger=HELPERS_LOGGER):
        with pytest.raises(MissingDateError):
            validate_for_upload(vorgang, now=NOW)
    assert str(vorgang.api_id) in caplog.text
    assert "stationen[0].zp_start" in caplog.text


# ---------------------------------------------------------------------------
# validate_sitzungstag_for_upload
# ---------------------------------------------------------------------------

TODAY = NOW.date()


def _sitzung(
    termin: datetime | None = NOW, parlament: Parlament = Parlament.BW
) -> Sitzung:
    return Sitzung(
        gremium=Gremium(name="Plenum", parlament=parlament, wahlperiode=17),
        nummer=1,
        public=True,
        termin=termin,
        tops=[],
    )


def test_sitzungstag_accepts_all_sitzungen_of_the_day() -> None:
    midnight = datetime(2026, 11, 12, tzinfo=timezone.utc)
    validate_sitzungstag_for_upload(
        Parlament.BW, TODAY, [_sitzung(midnight), _sitzung()], now=NOW
    )


@pytest.mark.parametrize("offset", [-1, 0, 30])
def test_sitzungstag_accepts_yesterday_and_later(offset: int) -> None:
    shift = timedelta(days=offset)
    validate_sitzungstag_for_upload(
        Parlament.BW, TODAY + shift, [_sitzung(NOW + shift)], now=NOW
    )


def test_sitzungstag_rejects_days_before_yesterday() -> None:
    datum = TODAY - timedelta(days=2)
    with pytest.raises(PastSitzungstagError) as exc_info:
        validate_sitzungstag_for_upload(
            Parlament.BW, datum, [_sitzung(NOW - timedelta(days=2))], now=NOW
        )
    assert exc_info.value.datum == datum
    assert exc_info.value.earliest == TODAY - timedelta(days=1)


def test_sitzungstag_counts_yesterday_in_utc() -> None:
    """00:30+02:00 on the 13th is still the 12th in UTC, so the 11th is accepted."""
    now = datetime(2026, 11, 13, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    termin = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
    validate_sitzungstag_for_upload(
        Parlament.BW, date(2026, 11, 11), [_sitzung(termin)], now=now
    )


def test_sitzungstag_rejects_empty_list() -> None:
    with pytest.raises(UploadValidationError, match="does not clear the day"):
        validate_sitzungstag_for_upload(Parlament.BW, TODAY, [], now=NOW)


def test_sitzungstag_reports_all_missing_dates_at_once() -> None:
    sitzung = _sitzung(None)
    sitzung.dokumente = [_dokument(zp_modifiziert=None)]
    sitzung.tops = [
        Top(nummer=1, titel="Ohne Dokumente"),
        Top(nummer=2, titel="Mit", dokumente=[_dokument(zp_referenz=None)]),
    ]
    with pytest.raises(MissingDateError) as exc_info:
        validate_sitzungstag_for_upload(
            Parlament.BW, TODAY, [_sitzung(), sitzung], now=NOW
        )
    assert [str(m) for m in exc_info.value.missing] == [
        "sitzungen[1].termin",
        "sitzungen[1].dokumente[0].zp_modifiziert",
        "sitzungen[1].tops[1].dokumente[0].zp_referenz",
    ]


def test_sitzungstag_reports_all_dokumente_given_by_api_id() -> None:
    sitzung = _sitzung()
    sitzung.dokumente = [uuid4()]
    sitzung.tops = [Top(nummer=1, titel="TOP 1", dokumente=[_dokument(), uuid4()])]
    with pytest.raises(IncompleteDokumentError) as exc_info:
        validate_sitzungstag_for_upload(
            Parlament.BW, TODAY, [_sitzung(), sitzung], now=NOW
        )
    assert exc_info.value.locations == [
        "sitzungen[1].dokumente[0]",
        "sitzungen[1].tops[0].dokumente[1]",
    ]


def test_sitzungstag_rejects_other_parliament() -> None:
    sitzungen = [_sitzung(), _sitzung(parlament=Parlament.BY)]
    with pytest.raises(UploadValidationError, match=r"sitzungen\[1\] \(BY"):
        validate_sitzungstag_for_upload(Parlament.BW, TODAY, sitzungen, now=NOW)


def test_sitzungstag_compares_termin_in_utc() -> None:
    """00:30+02:00 on the 12th is the 11th in UTC, which is how the backend counts."""
    termin = datetime(2026, 11, 12, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    with pytest.raises(UploadValidationError, match=r"sitzungen\[0\]"):
        validate_sitzungstag_for_upload(
            Parlament.BW, TODAY, [_sitzung(termin)], now=NOW
        )


def test_sitzungstag_rejects_naive_now() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        validate_sitzungstag_for_upload(
            Parlament.BW,
            TODAY,
            [_sitzung()],
            now=datetime(2026, 1, 1),  # noqa: DTZ001  # naive datetime is the rejection case under test
        )


# ---------------------------------------------------------------------------
# Rules for Stationen, lists and texts, checked against backend 1.0.0
# ---------------------------------------------------------------------------

VEREIN = {"organisation": "Verein"}
LINK = "https://example.com/x"


def _data() -> dict[str, Any]:
    """Return the JSON of an uploadable Vorgang with two Stationen."""
    data: dict[str, Any] = json.loads(
        _vorgang(NOW - timedelta(days=2), NOW - timedelta(days=1)).model_dump_json()
    )
    first, second = data["stationen"]
    first["dokumente"] = [json.loads(_dokument().model_dump_json())]
    second["typ"] = "parl-initiativ"
    return data


def _lobbyregister(interne_id: str) -> dict[str, Any]:
    return {
        "organisation": VEREIN,
        "interne_id": interne_id,
        "intention": "Mehr Tests",
        "link": LINK,
        "betroffene_drucksachen": ["18/1"],
    }


def _violations(change: Callable[[dict[str, Any]], object]) -> list[str]:
    """Return the locations of all violations after changing a valid Vorgang."""
    data = _data()
    change(data)
    vorgang = Vorgang.model_validate(data)
    try:
        validate_for_upload(vorgang, now=NOW)
    except BackendRuleError as error:
        return [violation.location for violation in error.violations]
    return []


def _set_station(index: int, **fields: Any) -> Callable[[dict[str, Any]], object]:
    return lambda data: data["stationen"][index].update(fields)


def _set_dokument(**fields: Any) -> Callable[[dict[str, Any]], object]:
    return lambda data: data["stationen"][0]["dokumente"][0].update(fields)


def _set(**fields: Any) -> Callable[[dict[str, Any]], object]:
    return lambda data: data.update(fields)


@pytest.mark.parametrize(
    ("change", "location"),
    [
        (
            _set_station(0, zp_modifiziert="2020-01-01T00:00:00Z"),
            "stationen[0].zp_modifiziert",
        ),
        (_set_station(0, gremium_federf=False), "stationen[0].gremium_federf"),
        (_set_station(1, typ="sonstig"), "stationen[1].typ"),
        (
            lambda d: d["stationen"][1]["gremium"].update(parlament="NW"),
            "stationen",
        ),
        (_set(schlagworte=["a", "b", "a"]), "schlagworte[2]"),
        (_set(links=[LINK, LINK]), "links[1]"),
        (_set(sachgebiete=[1000, 1000]), "sachgebiete[1]"),
        (
            _set(initiatoren=[VEREIN, VEREIN | {"fachgebiet": "Recht"}]),
            "initiatoren[1]",
        ),
        (
            _set(lobbyregister=[_lobbyregister("1"), _lobbyregister("2")]),
            "lobbyregister[1]",
        ),
        (
            _set(
                zusammenfassung=[
                    {"typ": "kurz", "inhalt": "a"},
                    {"typ": "kurz", "inhalt": "b"},
                ]
            ),
            "zusammenfassung[1]",
        ),
        (
            _set_dokument(
                hash=[
                    {
                        "mime": "application/pdf",
                        "strategy": "sha256+bytes",
                        "value": digit * 64,
                    }
                    for digit in "ab"
                ]
            ),
            "stationen[0].dokumente[0].hash[1]",
        ),
        (_set_dokument(hash=[]), "stationen[0].dokumente[0].hash"),
        (
            lambda d: d["stationen"][0]["dokumente"].append(
                d["stationen"][0]["dokumente"][0]
            ),
            "stationen[0].dokumente[1]",
        ),
        (_set(titel="Gesetz <b>neu</b>"), "titel"),
        (_set(schlagworte=["ok", "<br/>"]), "schlagworte[1]"),
        (_set_dokument(vorwort="<p>x</p>"), "stationen[0].dokumente[0].vorwort"),
        (_set_dokument(volltext="a\0b"), "stationen[0].dokumente[0].volltext"),
        (
            _set(
                lobbyregister=[
                    _lobbyregister("1") | {"betroffene_drucksachen": ["18/1\0"]}
                ]
            ),
            "lobbyregister[0].betroffene_drucksachen[0]",
        ),
    ],
)
def test_upload_rejects_broken_backend_rules(
    change: Callable[[dict[str, Any]], object], location: str
) -> None:
    assert _violations(change) == [location]


@pytest.mark.parametrize(
    "change",
    [
        lambda _: None,
        _set_station(1, typ="parl-ausschber", gremium_federf=True),
        _set_dokument(volltext="<p>Text</p>"),
        _set(schlagworte=["Klima", "klima"]),
        _set(initiatoren=[VEREIN, VEREIN | {"person": "A. Muster"}]),
        _set(
            lobbyregister=[_lobbyregister("1") | {"betroffene_drucksachen": ["<b>x"]}]
        ),
        _set(touched_by=[{"key": "a", "scraper_id": str(uuid4())}] * 2),
        lambda d: d["stationen"][0].update(
            stellungnahmen=d["stationen"][0]["dokumente"]
        ),
    ],
)
def test_upload_accepts_what_the_backend_accepts(
    change: Callable[[dict[str, Any]], object],
) -> None:
    assert _violations(change) == []


@pytest.mark.parametrize(
    ("other", "allowed"), [("BR", True), ("BV", False), ("NW", False)]
)
def test_upload_mixes_only_bundestag_and_bundesrat(other: str, allowed: bool) -> None:
    def change(data: dict[str, Any]) -> None:
        data["stationen"][0]["gremium"]["parlament"] = "BT"
        data["stationen"][1]["gremium"]["parlament"] = other

    assert _violations(change) == ([] if allowed else ["stationen"])


@pytest.mark.parametrize(
    ("first", "second", "tiebreaker", "allowed"),
    [
        ("09:30:15.100", "09:30:15.400", None, False),
        ("09:30:15.500", "09:30:16.000", None, False),
        ("09:30:15.400", "09:30:16.000", None, True),
        ("09:30:15.000", "09:30:15.000", 1, True),
    ],
)
def test_upload_compares_zp_start_in_whole_seconds(
    first: str, second: str, tiebreaker: int | None, allowed: bool
) -> None:
    def change(data: dict[str, Any]) -> None:
        data["stationen"][0]["zp_start"] = f"2026-03-02T{first}Z"
        data["stationen"][1]["zp_start"] = f"2026-03-02T{second}Z"
        data["stationen"][1]["meta_tiebreaker"] = tiebreaker

    assert _violations(change) == ([] if allowed else ["stationen[1].zp_start"])


def test_upload_reports_all_violations_at_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    data = _data()
    api_id = str(uuid4())
    for station in data["stationen"]:
        station["api_id"] = api_id
    data["titel"] = "<b>x</b>"
    data["schlagworte"] = ["a", "a"]

    with (
        caplog.at_level(logging.WARNING, logger=HELPERS_LOGGER),
        pytest.raises(BackendRuleError) as exc_info,
    ):
        validate_for_upload(Vorgang.model_validate(data), now=NOW)

    assert sorted(str(violation) for violation in exc_info.value.violations) == [
        "schlagworte[1] is a duplicate of schlagworte[0]",
        "stationen[1].api_id is the same as in stationen[0]",
        "titel contains HTML",
    ]
    assert "is not uploadable: 3 value(s)" in caplog.text


# Every example was sent to backend 1.0.0.
@pytest.mark.parametrize(
    ("text", "is_html"),
    [
        ("a<b>c", True),
        ("x </b> y", True),
        ("<br/>", True),
        ("<foo@bar.de>", True),
        ("§ 1 <neu>", True),
        ("<!-- x -->", True),
        ("<!x", True),
        ("<?xml", True),
        ("</ x", True),
        ("a <b", False),
        ("</b", False),
        ("< b>", False),
        ("<1>", False),
        ("<ä>", False),
        ("</>", False),
        ("a < b und c > d", False),
        ("&lt;b&gt;", False),
    ],
)
def test_upload_finds_the_same_html_as_the_backend(text: str, is_html: bool) -> None:
    assert _violations(_set(titel=text)) == (["titel"] if is_html else [])


def test_sitzungstag_reports_all_violations_at_once() -> None:
    first, second = _sitzung(), _sitzung()
    first.api_id = second.api_id = uuid4()
    first.titel = "<b>Sitzung</b>"
    second.tops = [Top(nummer=1, titel="TOP"), Top(nummer=1, titel="TOP")]

    with pytest.raises(BackendRuleError) as exc_info:
        validate_sitzungstag_for_upload(
            Parlament.BW, NOW.date(), [first, second], now=NOW
        )

    assert [violation.location for violation in exc_info.value.violations] == [
        "sitzungen[1].api_id",
        "sitzungen[0].titel",
        "sitzungen[1].tops[1]",
    ]
