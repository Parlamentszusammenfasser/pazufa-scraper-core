"""Helpers for working with the generated OpenAPI client.

The generated client takes header timestamps such as ``If-Modified-Since`` as
plain strings. To keep collectors from each rolling their own format, this
module exposes a small helper that produces the exact string the API expects
(matching the format documented in ``openapi.yaml``).

It also hosts upload-time checks: rules the backend enforces on ``PUT`` that
must not apply when the same models are used to read data back.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, NamedTuple
from uuid import UUID

from pydantic import BaseModel

from pazufa_corelib.api_model import (
    Autor,
    DokumentHash,
    Lobbyregistereintrag,
    Parlament,
    Stationstyp,
    Zusammenfassungstupel,
)

if TYPE_CHECKING:
    from pazufa_corelib.api_model import (
        Dokument,
        DokumentOrApiId,
        Sitzung,
        Station,
        Vorgang,
    )

LOGGER = logging.getLogger(__name__)

# What the backend's HTML check finds: comments and the like count even if they are
# not closed, tags only with a ``>``. "a < b" is no HTML.
_HTML_COMMENT = re.compile(r"<[!?]|</[^a-zA-Z>]")
_HTML_TAG_START = re.compile(r"</?[a-zA-Z]")
_HTML_ALLOWED = frozenset({"volltext", "betroffene_drucksachen"})


class UploadValidationError(ValueError):
    """A model is valid on its own but would be rejected by the backend on upload."""


class FutureStationError(UploadValidationError):
    """One or more Stationen start after now (backend No-Past-Stations-Rule).

    Attributes:
        stationen: The offending Stationen, in their order within the Vorgang,
            so callers can drop them instead of failing the whole upload.
        now: The reference time the Stationen were compared against.
    """

    def __init__(self, stationen: list[Station], now: datetime) -> None:
        self.stationen = stationen
        self.now = now
        starts = ", ".join(
            s.zp_start.isoformat() for s in stationen if s.zp_start is not None
        )
        super().__init__(
            f"{len(stationen)} Station(en) start after {now.isoformat()} "
            f"(No-Past-Stations-Rule): zp_start {starts}"
        )


class MissingDate(NamedTuple):
    """One date the backend would replace with 1970-01-01.

    Attributes:
        location: Path of the object, e.g. ``stationen[0].dokumente[1]``.
        obj: The object without the date, so callers can fill it in or drop it.
        field: Name of the empty field, e.g. ``zp_referenz``.
    """

    location: str
    obj: Station | Dokument | Sitzung
    field: str

    def __str__(self) -> str:
        """Return the full path of the field."""
        return f"{self.location}.{self.field}"


class MissingDateError(UploadValidationError):
    """One or more dates are missing that the backend would store as 1970-01-01.

    Attributes:
        missing: Every missing date, in document order.
    """

    def __init__(self, missing: list[MissingDate]) -> None:
        self.missing = missing
        super().__init__(
            f"{len(missing)} missing date(s), the backend would store 1970-01-01: "
            + ", ".join(str(m) for m in missing)
        )


class IncompleteDokumentError(UploadValidationError):
    """Dokumente are given only by their api id instead of in full.

    Downloads look like this, but the backend rejects it on upload.

    Attributes:
        locations: Path of every such reference, e.g. ``stationen[0].dokumente[1]``.
    """

    def __init__(self, locations: list[str]) -> None:
        self.locations = locations
        super().__init__(
            f"{len(locations)} Dokument(e) given only by api id, the backend needs "
            f"the full object: {', '.join(locations)}"
        )


class RuleViolation(NamedTuple):
    """One value the backend would reject.

    Attributes:
        location: Path of the value, e.g. ``stationen[0].gremium_federf``.
        problem: What is wrong with it.
    """

    location: str
    problem: str

    def __str__(self) -> str:
        """Return location and problem."""
        return f"{self.location} {self.problem}"


class BackendRuleError(UploadValidationError):
    """Values break rules of the backend that the models don't check.

    Attributes:
        violations: Every violation that was found.
    """

    def __init__(self, violations: list[RuleViolation]) -> None:
        self.violations = violations
        super().__init__(
            f"{len(violations)} value(s) the backend would reject: "
            + "; ".join(str(v) for v in violations)
        )


class PastSitzungstagError(UploadValidationError):
    """The day is too old: the backend ignores it, but still answers 201.

    Attributes:
        datum: The day that was about to be uploaded.
        earliest: The earliest day the backend still accepts.
    """

    def __init__(self, datum: date, earliest: date) -> None:
        self.datum = datum
        self.earliest = earliest
        super().__init__(
            f"Sitzungstag {datum} is too old, the backend only stores {earliest} "
            "and later"
        )


def format_if_modified_since(value: datetime) -> str:
    """Format a datetime for use as an ``If-Modified-Since`` header value.

    The OpenAPI spec documents the format as ISO 8601 with an explicit
    timezone offset and whole-second precision (e.g.
    ``2024-01-01T00:00:00+00:00``). Microseconds are dropped before
    formatting so the output always matches that shape, regardless of how
    the input was constructed.

    Args:
        value: A timezone-aware datetime.

    Returns:
        The ISO 8601 representation, truncated to whole seconds, including
        the timezone offset.

    Raises:
        ValueError: If ``value`` is naive (has no timezone information).
    """
    if not _is_aware(value):
        raise ValueError("If-Modified-Since requires a timezone-aware datetime")
    return value.replace(microsecond=0).isoformat()


def validate_for_upload(vorgang: Vorgang, *, now: datetime | None = None) -> None:
    """Check upload-only backend rules on a `Vorgang` right before sending it.

    These rules are deliberately not model validators: one depends on the clock,
    others cover fields the spec lists as optional, and downloads must still
    parse.
    Call this as late as possible, since the result depends on the clock.

    Currently enforced:

    * **No missing dates** — every Station needs a ``zp_start`` and every
      `Dokument` a ``zp_modifiziert`` and ``zp_referenz``. The spec lists them as
      optional, but the backend stores 1970-01-01 if they are missing. Checked
      first, so ``FutureStationError`` implies that all dates are set.
    * **Full Dokumente** — ``dokumente`` and ``stellungnahmen`` of a Station have
      to contain the Dokumente themselves, not just their api ids.
    * **No-Past-Stations-Rule** — no Station may have a ``zp_start`` after
      now. A ``zp_start`` exactly equal to ``now`` is accepted.
    * **Stationen** — ``zp_modifiziert`` is not before ``zp_start``;
      ``gremium_federf`` is only set for ``parl-ausschber``; no type ``sonstig``;
      no ``api_id`` twice; all of one parliament, except that ``BT`` and ``BR`` can
      be mixed. Stationen of different types need a different ``zp_start``, in
      whole seconds, or a different ``meta_tiebreaker``.
    * **Lists** — no duplicates. Autoren are the same if ``organisation`` and
      ``person`` are. Only one ``zusammenfassung`` per ``typ``, one hash per
      ``strategy`` (and at least one), one ``lobbyregister`` entry per organisation.
    * **Texts** — no HTML except in ``volltext``, and no NUL characters.

    Not checked: whether the order of the Stationen fits the type of the Vorgang,
    and conflicts with stored data. Only the backend knows both.

    Args:
        vorgang: The Vorgang about to be uploaded.
        now: Reference time; defaults to the current UTC time. Pass a fixed
            value in tests or to check a batch against one consistent instant.

    Raises:
        ValueError: If ``now`` is naive (has no timezone information).
        MissingDateError: If one or more dates are missing. The exception lists
            all of them in ``missing``.
        IncompleteDokumentError: If a Station contains the api id of a Dokument
            instead of the Dokument. The exception lists all in ``locations``.
        FutureStationError: If one or more Stationen start after ``now``. The
            exception carries the offending Stationen in ``stationen``.
        BackendRuleError: If one of the rules for Stationen, lists or texts is
            broken. The exception lists all cases in ``violations``.
    """
    now = _resolve_now(now)
    _reject_missing_dates(
        _missing_vorgang_dates(vorgang), what=f"Vorgang {vorgang.api_id}"
    )
    _reject_references(_vorgang_references(vorgang), what=f"Vorgang {vorgang.api_id}")

    future = [
        station
        for station in vorgang.stationen
        if station.zp_start is not None and station.zp_start > now
    ]
    if future:
        LOGGER.warning(
            "Vorgang %s violates the No-Past-Stations-Rule: %d of %d Stationen "
            "start after %s",
            vorgang.api_id,
            len(future),
            len(vorgang.stationen),
            now.isoformat(),
        )
        raise FutureStationError(future, now)

    _reject_violations(
        [*_station_violations(vorgang), *_value_violations(vorgang)],
        what=f"Vorgang {vorgang.api_id}",
    )


def validate_sitzungstag_for_upload(
    parlament: Parlament,
    datum: date,
    sitzungen: Sequence[Sitzung],
    *,
    now: datetime | None = None,
) -> None:
    """Check upload-only backend rules on all Sitzungen of one day.

    The backend replaces the whole day of a parliament with what it receives, and
    answers 201 even if it ignores the request or parts of it. Everything it would
    ignore, or store wrongly, is rejected here instead.

    Currently enforced:

    * **Not empty** — an empty list is ignored, it does not clear the day.
    * **Not too old** — days before yesterday (UTC) are ignored.
    * **No missing dates** — every Sitzung needs a ``termin``; without one the
      backend assumes 1970-01-01, drops the Sitzung and still clears the day.
      Every `Dokument` needs a ``zp_modifiziert`` and ``zp_referenz``.
    * **Full Dokumente** — Sitzungen and TOPs have to contain the Dokumente
      themselves, not just their api ids.
    * **Same day and parliament** — every ``termin`` has to be on ``datum`` in
      UTC, and every Gremium has to belong to ``parlament``.
    * **Lists and texts** — the same rules as in `validate_for_upload`, and no
      ``api_id`` twice.

    Args:
        parlament: The parliament whose day is replaced.
        datum: The day that is replaced, in UTC.
        sitzungen: All Sitzungen of that day. Stored Sitzungen that are not in
            the list are deleted by the backend.
        now: Reference time; defaults to the current UTC time.

    Raises:
        ValueError: If ``now`` is naive (has no timezone information).
        PastSitzungstagError: If ``datum`` is before yesterday.
        MissingDateError: If one or more dates are missing. The exception lists
            all of them in ``missing``.
        IncompleteDokumentError: If a Sitzung or TOP contains the api id of a
            Dokument instead of the Dokument. The exception lists all in
            ``locations``.
        BackendRuleError: If one of the rules for lists or texts is broken. The
            exception lists all cases in ``violations``.
        UploadValidationError: If ``sitzungen`` is empty, or a Sitzung belongs to
            another day or parliament.
    """
    now = _resolve_now(now)
    earliest = now.astimezone(UTC).date() - timedelta(days=1)
    if datum < earliest:
        raise PastSitzungstagError(datum, earliest)

    if not sitzungen:
        raise UploadValidationError(
            f"No Sitzungen for {parlament} on {datum}; the backend ignores an empty "
            "list and does not clear the day"
        )

    _reject_missing_dates(
        _missing_sitzung_dates(sitzungen), what=f"Sitzungstag {parlament} {datum}"
    )
    _reject_references(
        _sitzung_references(sitzungen), what=f"Sitzungstag {parlament} {datum}"
    )

    misplaced = [
        f"sitzungen[{i}] ({sitzung.gremium.parlament}, {sitzung.termin.isoformat()})"
        for i, sitzung in enumerate(sitzungen)
        if sitzung.termin is not None
        and (
            sitzung.gremium.parlament != parlament
            or sitzung.termin.astimezone(UTC).date() != datum
        )
    ]
    if misplaced:
        raise UploadValidationError(
            f"{len(misplaced)} Sitzung(en) do not belong to {parlament} on {datum} "
            f"(UTC): {', '.join(misplaced)}"
        )

    violations = list(_repeated_api_ids(sitzungen, "sitzungen"))
    for i, sitzung in enumerate(sitzungen):
        violations += _value_violations(sitzung, f"sitzungen[{i}]")
    _reject_violations(violations, what=f"Sitzungstag {parlament} {datum}")


def _missing_vorgang_dates(vorgang: Vorgang) -> Iterator[MissingDate]:
    """Yield the missing dates of a Vorgang's Stationen and their Dokumente."""
    for i, station in enumerate(vorgang.stationen):
        location = f"stationen[{i}]"
        if station.zp_start is None:
            yield MissingDate(location, station, "zp_start")
        yield from _missing_dokument_dates(station.dokumente, f"{location}.dokumente")
        yield from _missing_dokument_dates(
            station.stellungnahmen, f"{location}.stellungnahmen"
        )


def _vorgang_references(vorgang: Vorgang) -> Iterator[str]:
    """Yield the location of every Dokument a Vorgang contains only as an api id."""
    for i, station in enumerate(vorgang.stationen):
        location = f"stationen[{i}]"
        yield from _references(station.dokumente, f"{location}.dokumente")
        yield from _references(station.stellungnahmen, f"{location}.stellungnahmen")


def _sitzung_references(sitzungen: Sequence[Sitzung]) -> Iterator[str]:
    """Yield the location of every Dokument Sitzungen contain only as an api id."""
    for i, sitzung in enumerate(sitzungen):
        location = f"sitzungen[{i}]"
        yield from _references(sitzung.dokumente, f"{location}.dokumente")
        for j, top in enumerate(sitzung.tops):
            yield from _references(top.dokumente, f"{location}.tops[{j}].dokumente")


def _references(
    dokumente: Sequence[DokumentOrApiId] | None, location: str
) -> Iterator[str]:
    """Yield the location of every api id in one list of Dokumente."""
    for i, dokument in enumerate(dokumente or ()):
        if isinstance(dokument, UUID):
            yield f"{location}[{i}]"


def _missing_sitzung_dates(sitzungen: Sequence[Sitzung]) -> Iterator[MissingDate]:
    """Yield the missing dates of Sitzungen, their TOPs and Dokumente."""
    for i, sitzung in enumerate(sitzungen):
        location = f"sitzungen[{i}]"
        if sitzung.termin is None:
            yield MissingDate(location, sitzung, "termin")
        yield from _missing_dokument_dates(sitzung.dokumente, f"{location}.dokumente")
        for j, top in enumerate(sitzung.tops):
            yield from _missing_dokument_dates(
                top.dokumente, f"{location}.tops[{j}].dokumente"
            )


def _missing_dokument_dates(
    dokumente: Sequence[DokumentOrApiId] | None, location: str
) -> Iterator[MissingDate]:
    """Yield the missing dates of the Dokumente in one list.

    Dokumente given only by their api id have no dates to check. Neither does
    ``zp_erstellt``: the backend keeps it empty if it is missing.
    """
    for i, dokument in enumerate(dokumente or ()):
        if isinstance(dokument, UUID):
            continue
        for field in ("zp_modifiziert", "zp_referenz"):
            if getattr(dokument, field) is None:
                yield MissingDate(f"{location}[{i}]", dokument, field)


def _station_violations(vorgang: Vorgang) -> Iterator[RuleViolation]:
    """Yield what the backend rejects about the Stationen of a Vorgang."""
    yield from _repeated_api_ids(vorgang.stationen, "stationen")

    first_at: dict[tuple[datetime, int | None], tuple[int, Stationstyp]] = {}
    for i, station in enumerate(vorgang.stationen):
        location = f"stationen[{i}]"
        if station.typ == Stationstyp.sonstig:
            yield RuleViolation(f"{location}.typ", "must not be 'sonstig'")
        if (
            station.gremium_federf is not None
            and station.typ != Stationstyp.parl_ausschber
        ):
            yield RuleViolation(
                f"{location}.gremium_federf",
                f"is only allowed for '{Stationstyp.parl_ausschber}'",
            )
        if station.zp_start is None:
            continue
        if station.zp_modifiziert and station.zp_modifiziert < station.zp_start:
            yield RuleViolation(f"{location}.zp_modifiziert", "is before zp_start")
        # The backend orders the Stationen by these two values.
        position = (_round_to_second(station.zp_start), station.meta_tiebreaker)
        first, first_typ = first_at.setdefault(position, (i, station.typ))
        if station.typ != first_typ:
            yield RuleViolation(
                f"{location}.zp_start",
                f"is the same second as in stationen[{first}] of another type, "
                "set different values for meta_tiebreaker",
            )

    parliaments = {station.gremium.parlament for station in vorgang.stationen}
    if len(parliaments) > 1 and not parliaments <= {Parlament.BT, Parlament.BR}:
        names = ", ".join(sorted(parliaments))
        yield RuleViolation("stationen", f"belong to different parliaments: {names}")


def _repeated_api_ids(
    objects: Sequence[Station] | Sequence[Sitzung], location: str
) -> Iterator[RuleViolation]:
    """Yield every api id that an earlier object of the list already has."""
    first: dict[UUID, int] = {}
    for i, obj in enumerate(objects):
        if obj.api_id is not None and first.setdefault(obj.api_id, i) != i:
            yield RuleViolation(
                f"{location}[{i}].api_id",
                f"is the same as in {location}[{first[obj.api_id]}]",
            )


def _value_violations(
    value: Any, location: str = "", field: str = ""
) -> Iterator[RuleViolation]:
    """Yield forbidden texts and duplicates in a model and everything inside it.

    Args:
        value: A model, or the value of one of its fields.
        location: Path of ``value``, empty for the outermost model.
        field: Name of the field that contains ``value``.
    """
    if isinstance(value, BaseModel):
        for name, child in value:
            path = f"{location}.{name}" if location else name
            yield from _value_violations(child, path, name)
    elif isinstance(value, list):
        if field == "hash" and not value:
            yield RuleViolation(location, "must not be empty")
        if field != "touched_by":  # the backend ignores it
            yield from _duplicates(value, location)
        for i, child in enumerate(value):
            yield from _value_violations(child, f"{location}[{i}]", field)
    elif isinstance(value, str):
        if "\0" in value:
            yield RuleViolation(location, "contains a NUL character")
        if field not in _HTML_ALLOWED and _contains_html(value):
            yield RuleViolation(location, "contains HTML")


def _duplicates(entries: list[Any], location: str) -> Iterator[RuleViolation]:
    """Yield every entry that the backend takes for the same as an earlier one."""
    seen: list[Any] = []  # not a set, because models are not hashable
    for i, entry in enumerate(entries):
        identity = _identity(entry)
        if identity in seen:
            yield RuleViolation(
                f"{location}[{i}]",
                f"is a duplicate of {location}[{seen.index(identity)}]",
            )
        seen.append(identity)


def _identity(entry: Any) -> Any:
    """Return the part of a list entry that has to be unique."""
    match entry:
        case Autor():
            return entry.organisation, entry.person
        case Lobbyregistereintrag():
            return _identity(entry.organisation)
        case Zusammenfassungstupel():
            return entry.typ
        case DokumentHash():
            return entry.strategy
        case _:
            return entry


def _contains_html(text: str) -> bool:
    """Return whether the backend would find HTML in a text."""
    if _HTML_COMMENT.search(text):
        return True
    tag = _HTML_TAG_START.search(text)
    return tag is not None and text.find(">", tag.end()) != -1


def _round_to_second(value: datetime) -> datetime:
    """Round half up, as the backend does before comparing."""
    return (value + timedelta(milliseconds=500)).replace(microsecond=0)


def _reject_violations(violations: list[RuleViolation], *, what: str) -> None:
    """Log and raise if there are any violations."""
    if violations:
        error = BackendRuleError(violations)
        LOGGER.warning("%s is not uploadable: %s", what, error)
        raise error


def _reject_missing_dates(dates: Iterable[MissingDate], *, what: str) -> None:
    """Log and raise if there are any missing dates."""
    if missing := list(dates):
        error = MissingDateError(missing)
        LOGGER.warning("%s is not uploadable: %s", what, error)
        raise error


def _reject_references(references: Iterable[str], *, what: str) -> None:
    """Log and raise if there are any Dokumente given only by their api id."""
    if locations := list(references):
        error = IncompleteDokumentError(locations)
        LOGGER.warning("%s is not uploadable: %s", what, error)
        raise error


def _resolve_now(now: datetime | None) -> datetime:
    """Return ``now``, or the current time, and reject a naive value."""
    if now is None:
        return datetime.now(UTC)
    if not _is_aware(now):
        raise ValueError("The upload checks require a timezone-aware 'now'")
    return now


def _is_aware(value: datetime) -> bool:
    """Return whether ``value`` carries a usable timezone offset."""
    return value.tzinfo is not None and value.tzinfo.utcoffset(value) is not None
