"""Tests for pazufa_corelib._api_model_hardening.

The module is the hand-written half of the API models: everything in
`_api_model_generated.py` is thrown away on every regeneration, so the rules that
must survive live here. That makes this file the place where the guarantees
`api_model.py` relies on are pinned down.
"""

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta, timezone
from typing import Annotated, Any, Optional, Union

import pytest
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from pazufa_corelib._api_model_hardening import (
    HASH_RULES,
    MEINUNG_ALLOWED_IF,
    SHA1_HEX_LENGTH,
    SHA256_HEX_LENGTH,
    PaZuFaBaseModel,
    Sha1Hex,
    Sha256Hex,
    TzDatetime,
    _allows_none,
    check_hash_combination,
    check_meinung_scope,
)
from pazufa_corelib.api_model import (
    Autor,
    Doktyp,
    Dokument,
    DokumentHash,
    DokumentHashes,
    HashStrategy,
    Mime,
    Station,
)
from pazufa_corelib.api_model_working import WorkingDokument

HARDENING_LOGGER = "pazufa_corelib._api_model_hardening"

# =====================================================================
# Fixtures / helpers
# =====================================================================


@pytest.fixture()
def sha256_digest() -> str:
    """A real, lowercase sha256 digest."""
    return hashlib.sha256(b"pazufa").hexdigest()


class _Model(PaZuFaBaseModel):
    """Stand-in for a generated model, exercising every hardened field kind."""

    req: str
    opt: str | None = None
    opt_typing: Optional[str] = None  # noqa: UP045 — the `Optional` spelling is
    # deliberately kept: `_allows_none` must handle both.
    tags: list[str] | None = None
    number: int | None = None
    ts: TzDatetime | None = None


class _Nested(PaZuFaBaseModel):
    inner: _Model
    label: str | None = None


def _tz_adapter() -> TypeAdapter[datetime]:
    """A ``TzDatetime`` outside any model — no config, no field name."""
    return TypeAdapter(TzDatetime)


# =====================================================================
# TzDatetime / _ensure_tz
# =====================================================================


class TestTzDatetime:
    def test_naive_datetime_gets_utc(self) -> None:
        m = _Model(req="x", ts=datetime(2024, 3, 7, 12, 0))  # noqa: DTZ001
        assert m.ts is not None
        assert m.ts.tzinfo is not None
        assert m.ts.utcoffset() == timedelta(0)

    def test_naive_datetime_keeps_wall_clock_time(self) -> None:
        """UTC is *attached*, not converted to — the clock reading must not move."""
        m = _Model(req="x", ts=datetime(2024, 3, 7, 12, 0))  # noqa: DTZ001
        assert m.ts is not None
        assert (m.ts.hour, m.ts.minute) == (12, 0)

    def test_aware_datetime_untouched(self) -> None:
        original = datetime(2024, 3, 7, 12, 0, tzinfo=timezone(timedelta(hours=2)))
        m = _Model(req="x", ts=original)
        assert m.ts == original
        assert m.ts is not None
        assert m.ts.utcoffset() == timedelta(hours=2)

    def test_aware_datetime_offset_not_normalised_to_utc(self) -> None:
        """The offset reaches the payload; only *missing* offsets are repaired."""
        cest = timezone(timedelta(hours=2))
        m = _Model(req="x", ts=datetime(2024, 3, 7, 12, 0, tzinfo=cest))
        assert m.model_dump()["ts"] == "2024-03-07T12:00:00+02:00"

    def test_naive_string_input_gets_utc(self) -> None:
        m = _Model(req="x", ts="2024-03-07T12:00:00")
        assert m.ts is not None
        assert m.ts.utcoffset() == timedelta(0)

    def test_offset_string_input_preserved(self) -> None:
        m = _Model(req="x", ts="2024-03-07T12:00:00+02:00")
        assert m.ts is not None
        assert m.ts.utcoffset() == timedelta(hours=2)

    def test_repair_is_logged_with_model_and_field(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The repair is silent otherwise; the warning names model and field."""
        with caplog.at_level(logging.WARNING, logger=HARDENING_LOGGER):
            _Model(req="x", ts=datetime(2024, 3, 7, 12, 0))  # noqa: DTZ001
        assert len(caplog.records) == 1
        message = caplog.records[0].getMessage()
        assert "_Model" in message
        assert "ts" in message
        assert "2024-03-07T12:00:00" in message

    def test_aware_datetime_logs_nothing(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING, logger=HARDENING_LOGGER):
            _Model(req="x", ts=datetime(2024, 3, 7, 12, 0, tzinfo=UTC))
        assert caplog.records == []

    def test_without_model_config_falls_back_to_unknown(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Bare ``TypeAdapter`` use has no config — the log must still work."""
        with caplog.at_level(logging.WARNING, logger=HARDENING_LOGGER):
            result = _tz_adapter().validate_python(datetime(2024, 3, 7))  # noqa: DTZ001
        assert result.utcoffset() == timedelta(0)
        assert "<unknown>" in caplog.records[0].getMessage()

    def test_serialised_value_carries_offset(self) -> None:
        """The point of the repair: the backend rejects offset-less timestamps."""
        m = _Model(req="x", ts=datetime(2024, 3, 7, 12, 0))  # noqa: DTZ001
        assert m.model_dump()["ts"] == "2024-03-07T12:00:00Z"

    def test_non_datetime_input_still_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _Model(req="x", ts="not a timestamp")


# =====================================================================
# check_meinung_scope
# =====================================================================


class TestCheckMeinungScope:
    @pytest.mark.parametrize("typ", sorted(MEINUNG_ALLOWED_IF))
    def test_allowed_types_accept_meinung(self, typ: str) -> None:
        check_meinung_scope(3, typ)

    @pytest.mark.parametrize("typ", ["entwurf", "antrag", "gesetz", "sonstig"])
    def test_other_types_reject_meinung(self, typ: str) -> None:
        with pytest.raises(ValueError, match="only meaningful"):
            check_meinung_scope(3, typ)

    @pytest.mark.parametrize("typ", ["entwurf", "stellungnahme", "sonstig"])
    def test_none_meinung_always_passes(self, typ: str) -> None:
        check_meinung_scope(None, typ)

    def test_error_names_the_offending_type(self) -> None:
        with pytest.raises(ValueError, match="entwurf"):
            check_meinung_scope(1, "entwurf")

    def test_str_enum_member_accepted(self) -> None:
        """``typ`` is typed ``str`` so this file needs no model import."""
        check_meinung_scope(5, Doktyp.stellungnahme)
        with pytest.raises(ValueError, match="only meaningful"):
            check_meinung_scope(5, Doktyp.entwurf)

    def test_falsy_meinung_is_not_treated_as_unset(self) -> None:
        """``0`` is out of range for the field but must not bypass the check."""
        with pytest.raises(ValueError, match="only meaningful"):
            check_meinung_scope(0, "entwurf")


class TestMeinungScopeOnDokument:
    """The rule as `api_model.Dokument` wires it up."""

    @staticmethod
    def _kwargs(digest: str, **overrides: Any) -> dict[str, Any]:
        base: dict[str, Any] = {
            "autoren": [Autor(organisation="SPD")],
            "hash": digest,
            "link": "https://example.org/doc.pdf",
            "titel": "Ein Titel",
            "volltext": "Ein Volltext",
            "typ": Doktyp.stellungnahme,
            "zp_modifiziert": datetime(2024, 3, 9, tzinfo=UTC),
            "zp_referenz": datetime(2024, 3, 7, tzinfo=UTC),
        }
        base.update(overrides)
        return base

    def test_meinung_on_stellungnahme_accepted(self, sha256_digest: str) -> None:
        doc = Dokument(**self._kwargs(sha256_digest, meinung=4))
        assert doc.meinung == 4

    def test_meinung_on_beschlussempf_accepted(self, sha256_digest: str) -> None:
        doc = Dokument(
            **self._kwargs(sha256_digest, typ=Doktyp.beschlussempf, meinung=1)
        )
        assert doc.meinung == 1

    def test_meinung_on_entwurf_rejected(self, sha256_digest: str) -> None:
        with pytest.raises(ValidationError, match="only meaningful"):
            Dokument(**self._kwargs(sha256_digest, typ=Doktyp.entwurf, meinung=4))

    def test_no_meinung_on_entwurf_accepted(self, sha256_digest: str) -> None:
        doc = Dokument(**self._kwargs(sha256_digest, typ=Doktyp.entwurf))
        assert doc.meinung is None

    def test_rejected_assignment_leaves_the_object_unchanged(
        self, sha256_digest: str
    ) -> None:
        """An ``after`` model validator would raise, but keep the bad value."""
        entwurf = Dokument(**self._kwargs(sha256_digest, typ=Doktyp.entwurf))
        with pytest.raises(ValidationError, match="only meaningful"):
            entwurf.meinung = 4
        assert entwurf.meinung is None

        stellungnahme = Dokument(**self._kwargs(sha256_digest, meinung=4))
        with pytest.raises(ValidationError, match="only meaningful"):
            stellungnahme.typ = Doktyp.entwurf
        assert stellungnahme.typ is Doktyp.stellungnahme

    def test_typ_and_meinung_can_be_assigned_in_order(self, sha256_digest: str) -> None:
        doc = Dokument(**self._kwargs(sha256_digest, typ=Doktyp.entwurf))
        doc.typ = Doktyp.stellungnahme
        doc.meinung = 4
        doc.meinung = None
        doc.typ = Doktyp.entwurf
        assert (doc.typ, doc.meinung) == (Doktyp.entwurf, None)


# =====================================================================
# Sha256Hex
# =====================================================================


class TestSha256Hex:
    @staticmethod
    def _validate(value: str) -> str:
        return TypeAdapter(Sha256Hex).validate_python(value)

    def test_real_digest_accepted(self, sha256_digest: str) -> None:
        assert self._validate(sha256_digest) == sha256_digest

    def test_sha1_digest_rejected(self) -> None:
        """Regression guard: a 40-char sha1 digest is not a sha256 digest."""
        with pytest.raises(ValidationError, match="sha256"):
            self._validate(hashlib.sha1(b"pazufa").hexdigest())  # noqa: S324

    def test_uppercase_normalised_to_lowercase(self, sha256_digest: str) -> None:
        assert self._validate(sha256_digest.upper()) == sha256_digest

    def test_uppercase_normalisation_is_logged(
        self, sha256_digest: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING, logger=HARDENING_LOGGER):
            self._validate(sha256_digest.upper())
        assert "normalised to lowercase" in caplog.records[0].getMessage()

    def test_lowercase_digest_logs_nothing(
        self, sha256_digest: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        with caplog.at_level(logging.WARNING, logger=HARDENING_LOGGER):
            self._validate(sha256_digest)
        assert caplog.records == []

    @pytest.mark.parametrize(
        ("value", "reason"),
        [
            ("", "empty"),
            ("0" * (SHA256_HEX_LENGTH - 1), "one character short"),
            ("0" * (SHA256_HEX_LENGTH + 1), "one character too long"),
            ("g" * SHA256_HEX_LENGTH, "not hex"),
            ("0" * (SHA256_HEX_LENGTH - 1) + "z", "trailing non-hex character"),
            ("0" * (SHA256_HEX_LENGTH - 1) + " ", "trailing space"),
            (" " + "0" * SHA256_HEX_LENGTH, "leading space"),
        ],
    )
    def test_malformed_digests_rejected(self, value: str, reason: str) -> None:
        with pytest.raises(ValidationError, match="sha256"):
            self._validate(value)

    def test_error_reports_length_and_prefix(self) -> None:
        with pytest.raises(ValidationError) as excinfo:
            self._validate("abc")
        message = str(excinfo.value)
        assert "got 3 characters" in message
        assert "'abc'" in message

    def test_digest_on_dokument_is_normalised(self, sha256_digest: str) -> None:
        """Lowercased, and stripped by the config of the enclosing model."""
        doc = Dokument(
            autoren=[Autor(organisation="SPD")],
            hash=f" {sha256_digest.upper()} ",
            link="https://example.org/doc.pdf",
            titel="Ein Titel",
            volltext="Ein Volltext",
            typ=Doktyp.entwurf,
            zp_modifiziert=datetime(2024, 3, 9, tzinfo=UTC),
            zp_referenz=datetime(2024, 3, 7, tzinfo=UTC),
        )
        assert doc.hash == sha256_digest


class TestSha1Hex:
    @staticmethod
    def _validate(value: str) -> str:
        return TypeAdapter(Sha1Hex).validate_python(value)

    def test_real_digest_accepted(self) -> None:
        digest = hashlib.sha1(b"pazufa").hexdigest()  # noqa: S324
        assert self._validate(digest) == digest

    def test_sha256_digest_rejected(self, sha256_digest: str) -> None:
        """The mirror of the sha256 guard: 64 characters are not a sha1 digest."""
        with pytest.raises(ValidationError, match="sha1"):
            self._validate(sha256_digest)

    def test_uppercase_normalised_to_lowercase(self) -> None:
        digest = hashlib.sha1(b"pazufa").hexdigest()  # noqa: S324
        assert self._validate(digest.upper()) == digest


# =====================================================================
# check_hash_combination
# =====================================================================


class TestCheckHashCombination:
    """The rule as a pure function, independent of the model wiring."""

    @staticmethod
    def _digest(strategy: str) -> str:
        if strategy == "sha1+bytes":
            return hashlib.sha1(b"pazufa").hexdigest()  # noqa: S324
        return hashlib.sha256(b"pazufa").hexdigest()

    @pytest.mark.parametrize(
        ("strategy", "mime"),
        [
            ("sha256+bytes", "application/pdf"),
            ("sha1+bytes", "application/pdf"),
            ("sha256+text", "text/plain"),
            ("sha256+text", "text/html"),
        ],
    )
    def test_legal_combinations_accepted(self, strategy: str, mime: str) -> None:
        digest = self._digest(strategy)
        assert check_hash_combination(strategy, mime, digest) == digest

    @pytest.mark.parametrize(
        ("strategy", "mime"),
        [
            ("sha256+bytes", "text/plain"),
            ("sha256+bytes", "text/html"),
            ("sha1+bytes", "text/plain"),
            ("sha256+text", "application/pdf"),
            ("sha256+text", "application/json"),
            ("sha256+bytes", "application/json"),
        ],
    )
    def test_mismatched_mime_rejected(self, strategy: str, mime: str) -> None:
        with pytest.raises(ValueError, match="requires a mime"):
            check_hash_combination(strategy, mime, self._digest(strategy))

    def test_application_json_never_legal(self) -> None:
        """No strategy hashes a JSON body — the mime exists for other fields."""
        assert all(
            "application/json" not in rule.allowed_mimes for rule in HASH_RULES.values()
        )

    def test_sha1_length_digest_rejected_for_sha256_strategy(self) -> None:
        with pytest.raises(ValueError, match="sha256"):
            check_hash_combination(
                "sha256+bytes",
                "application/pdf",
                hashlib.sha1(b"pazufa").hexdigest(),  # noqa: S324
            )

    def test_sha256_length_digest_rejected_for_sha1_strategy(
        self, sha256_digest: str
    ) -> None:
        with pytest.raises(ValueError, match="sha1"):
            check_hash_combination("sha1+bytes", "application/pdf", sha256_digest)

    def test_digest_is_lowercased(self, sha256_digest: str) -> None:
        result = check_hash_combination(
            "sha256+bytes", "application/pdf", sha256_digest.upper()
        )
        assert result == sha256_digest

    def test_unknown_strategy_rejected(self, sha256_digest: str) -> None:
        with pytest.raises(ValueError, match="Unknown hash strategy"):
            check_hash_combination("md5+bytes", "application/pdf", sha256_digest)

    def test_str_enum_members_accepted(self, sha256_digest: str) -> None:
        """``strategy``/``mime`` are typed ``str`` so this rule needs no imports."""
        assert (
            check_hash_combination(
                HashStrategy.sha256_bytes, Mime.application_pdf, sha256_digest
            )
            == sha256_digest
        )

    def test_error_names_both_offending_values(self, sha256_digest: str) -> None:
        with pytest.raises(ValueError) as excinfo:
            check_hash_combination("sha256+text", "application/pdf", sha256_digest)
        message = str(excinfo.value)
        assert "sha256+text" in message
        assert "application/pdf" in message


class TestHashCombinationOnDokumentHash:
    """The rule as `api_model.DokumentHash` wires it up."""

    def test_legal_combination_accepted(self, sha256_digest: str) -> None:
        entry = DokumentHash(
            mime=Mime.application_pdf,
            strategy=HashStrategy.sha256_bytes,
            value=sha256_digest,
        )
        assert entry.value == sha256_digest

    def test_mismatched_mime_rejected(self, sha256_digest: str) -> None:
        with pytest.raises(ValidationError, match="requires a mime"):
            DokumentHash(
                mime=Mime.text_plain,
                strategy=HashStrategy.sha256_bytes,
                value=sha256_digest,
            )

    def test_wrong_digest_length_rejected(self, sha256_digest: str) -> None:
        with pytest.raises(ValidationError, match="sha1"):
            DokumentHash(
                mime=Mime.application_pdf,
                strategy=HashStrategy.sha1_bytes,
                value=sha256_digest,
            )

    def test_digest_is_normalised(self, sha256_digest: str) -> None:
        entry = DokumentHash(
            mime=Mime.application_pdf,
            strategy=HashStrategy.sha256_bytes,
            value=sha256_digest.upper(),
        )
        assert entry.value == sha256_digest

    def test_assignments_are_checked(self, sha256_digest: str) -> None:
        entry = DokumentHash(
            mime=Mime.application_pdf,
            strategy=HashStrategy.sha256_bytes,
            value=sha256_digest,
        )
        before = entry.model_copy()
        for field, value in (
            ("mime", Mime.text_plain),
            ("strategy", HashStrategy.sha1_bytes),
            ("value", "abc"),
        ):
            with pytest.raises(ValidationError):
                setattr(entry, field, value)
        assert entry == before

        entry.value = sha256_digest.upper()
        assert entry.value == sha256_digest


class TestDokumentHashes:
    """The legacy bare-string form is a sha256 digest, not a free string."""

    @staticmethod
    def _validate(value: Any) -> Any:
        return TypeAdapter(DokumentHashes).validate_python(value)

    def test_bare_digest_accepted(self, sha256_digest: str) -> None:
        assert self._validate(sha256_digest) == sha256_digest

    def test_bare_digest_normalised(self, sha256_digest: str) -> None:
        assert self._validate(sha256_digest.upper()) == sha256_digest

    def test_bare_non_digest_rejected(self) -> None:
        with pytest.raises(ValidationError):
            self._validate("not-a-digest")

    def test_bare_sha1_digest_rejected(self) -> None:
        """The bare form means sha256+bytes, so a sha1 digest cannot pass."""
        with pytest.raises(ValidationError):
            self._validate(hashlib.sha1(b"pazufa").hexdigest())  # noqa: S324

    def test_list_form_accepted(self, sha256_digest: str) -> None:
        hashes = self._validate(
            [
                {
                    "mime": "application/pdf",
                    "strategy": "sha256+bytes",
                    "value": sha256_digest,
                }
            ]
        )
        assert isinstance(hashes, list)
        assert hashes[0].value == sha256_digest

    def test_illegal_combination_in_list_rejected(self, sha256_digest: str) -> None:
        with pytest.raises(ValidationError):
            self._validate(
                [
                    {
                        "mime": "application/json",
                        "strategy": "sha256+bytes",
                        "value": sha256_digest,
                    }
                ]
            )


class TestTypeAliasFields:
    """Fields typed with a ``type`` alias: model config and JSON output."""

    @staticmethod
    def _dokument(**overrides: Any) -> Dokument:
        base: dict[str, Any] = {
            "autoren": [{"organisation": "SPD"}],
            "hash": "a" * SHA256_HEX_LENGTH,
            "link": "https://example.org/doc.pdf",
            "titel": "Titel",
            "typ": "entwurf",
            "volltext": "Text",
            "zp_modifiziert": "2024-03-09T00:00:00Z",
            "zp_referenz": "2024-03-07T00:00:00Z",
        }
        return Dokument.model_validate(base | overrides)

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_blank_zusammenfassung_becomes_none(self, blank: str) -> None:
        dokument = self._dokument(zusammenfassung=blank)
        assert dokument.zusammenfassung is None
        assert "zusammenfassung" not in dokument.model_dump()

    def test_model_config_reaches_into_the_alias(self) -> None:
        """An alias has no config of its own, it uses that of `Dokument`."""
        assert self._dokument(zusammenfassung="  Kurz ").zusammenfassung == "Kurz"
        with pytest.raises(ValidationError, match="string_too_short"):
            self._dokument(hash=" ")

    @pytest.mark.parametrize(
        ("field", "value", "expected"),
        [
            pytest.param("hash", "b" * 64, f'"{"b" * 64}"', id="hash-bare"),
            pytest.param(
                "hash",
                [
                    {
                        "mime": "application/pdf",
                        "strategy": "sha256+bytes",
                        "value": "b" * 64,
                    }
                ],
                '[{"mime":"application/pdf","strategy":"sha256+bytes",'
                f'"value":"{"b" * 64}"}}]',
                id="hash-list",
            ),
            pytest.param("zusammenfassung", "Kurz", '"Kurz"', id="text"),
            pytest.param(
                "zusammenfassung",
                [{"inhalt": "Kurz", "typ": "full"}],
                '[{"inhalt":"Kurz","typ":"full"}]',
                id="parts",
            ),
        ],
    )
    def test_dokument_json_has_the_bare_value(
        self, field: str, value: Any, expected: str
    ) -> None:
        """The payload holds the value itself, with no wrapper around it."""
        dokument = self._dokument(**{field: value})
        payload = dokument.model_dump_json(include={field})
        assert payload == f'{{"{field}":{expected}}}'
        assert Dokument.model_validate_json(dokument.model_dump_json()) == dokument

    def test_station_json_has_bare_dokumente(self) -> None:
        """`DokumentOrApiId`: a full Dokument and an api id, side by side."""
        api_id = "89c11bc3-eee3-4be3-90a7-bc12828de8fb"
        dokument = self._dokument()
        station = Station.model_validate(
            {
                "typ": "parl-initiativ",
                "gremium": {"name": "plenum", "parlament": "BT", "wahlperiode": 21},
                "dokumente": [dokument.model_dump(), api_id],
            }
        )
        assert station.model_dump_json(include={"dokumente"}) == (
            f'{{"dokumente":[{dokument.model_dump_json()},"{api_id}"]}}'
        )

    def test_complete_dokument_json(self) -> None:
        dokument = self._dokument(zusammenfassung="Kurz")
        assert json.loads(dokument.model_dump_json()) == {
            "autoren": [{"organisation": "SPD"}],
            "hash": "a" * 64,
            "link": "https://example.org/doc.pdf",
            "titel": "Titel",
            "typ": "entwurf",
            "volltext": "Text",
            "zp_modifiziert": "2024-03-09T00:00:00Z",
            "zp_referenz": "2024-03-07T00:00:00Z",
            "zusammenfassung": "Kurz",
        }


class TestHashConstants:
    def test_lengths_match_the_algorithms(self) -> None:
        assert SHA256_HEX_LENGTH == len(hashlib.sha256(b"").hexdigest())
        assert SHA1_HEX_LENGTH == len(hashlib.sha1(b"").hexdigest())  # noqa: S324

    def test_hash_rules_cover_every_strategy(self) -> None:
        """`HASH_RULES` keys the enum by value; a new strategy must be added here.

        Without this guard a regenerated `HashStrategy` would gain a member that
        :func:`check_hash_combination` rejects as unknown.
        """
        assert set(HASH_RULES) == {member.value for member in HashStrategy}

    def test_hash_rules_only_name_known_mimes(self) -> None:
        """A typo in a mime would reject every hash using that strategy."""
        known = {member.value for member in Mime}
        for rule in HASH_RULES.values():
            assert rule.allowed_mimes <= known

    def test_meinung_allowed_if_matches_doktyp_members(self) -> None:
        """A typo here would silently disable the rule for a whole type."""
        assert MEINUNG_ALLOWED_IF <= {member.value for member in Doktyp}


# =====================================================================
# _allows_none
# =====================================================================


class TestAllowsNone:
    @pytest.mark.parametrize(
        "annotation",
        [
            str | None,
            Optional[str],  # noqa: UP045
            Union[str, None],  # noqa: UP007
            list[str] | None,
            int | str | None,
            None | str,
            type(None),
        ],
    )
    def test_optional_annotations(self, annotation: Any) -> None:
        if annotation is type(None):
            # A bare ``NoneType`` is not a union, so it is not recognised —
            # pinned because nothing in the generated models produces it.
            assert _allows_none(annotation) is False
        else:
            assert _allows_none(annotation) is True

    @pytest.mark.parametrize(
        "annotation",
        [str, int, list[str], dict[str, int], int | str, datetime],
    )
    def test_non_optional_annotations(self, annotation: Any) -> None:
        assert _allows_none(annotation) is False

    def test_annotated_field_annotation_from_pydantic(self) -> None:
        """Pydantic strips ``Annotated`` before this ever sees the annotation."""

        class M(BaseModel):
            a: Annotated[str | None, Field(description="d")] = None
            b: Annotated[str, Field(description="d")] = "x"

        assert _allows_none(M.model_fields["a"].annotation) is True
        assert _allows_none(M.model_fields["b"].annotation) is False


# =====================================================================
# PaZuFaBaseModel — string handling
# =====================================================================


class TestBlankStringHandling:
    def test_whitespace_stripped(self) -> None:
        assert _Model(req="  value  ").req == "value"

    def test_blank_optional_becomes_none(self) -> None:
        assert _Model(req="x", opt="   ").opt is None

    def test_empty_optional_becomes_none(self) -> None:
        assert _Model(req="x", opt="").opt is None

    def test_blank_optional_typing_spelling_becomes_none(self) -> None:
        assert _Model(req="x", opt_typing="  ").opt_typing is None

    def test_blank_required_rejected_as_too_short(self) -> None:
        """The error type is the point: ``string_type`` would misname the cause."""
        with pytest.raises(ValidationError) as excinfo:
            _Model(req="   ")
        errors = excinfo.value.errors()
        assert [e["type"] for e in errors] == ["string_too_short"]

    def test_blank_inside_list_left_to_min_length(self) -> None:
        """The validator sees the container, not its items."""
        with pytest.raises(ValidationError) as excinfo:
            _Model(req="x", tags=["ok", "  "])
        error = excinfo.value.errors()[0]
        assert error["type"] == "string_too_short"
        assert error["loc"] == ("tags", 1)

    def test_non_blank_string_untouched(self) -> None:
        assert _Model(req="x", opt="value").opt == "value"

    def test_non_string_values_untouched(self) -> None:
        m = _Model(req="x", number=0, tags=[])
        assert m.number == 0
        assert m.tags == []

    def test_explicit_none_stays_none(self) -> None:
        assert _Model(req="x", opt=None).opt is None

    def test_blank_on_optional_non_string_field_becomes_none(self) -> None:
        """The rule keys on "field accepts ``None``", not on the field's type.

        A blank string arriving on an optional ``int`` therefore becomes ``None``
        rather than an ``int_parsing`` error — an empty CSV cell reads as "not
        present" there too.
        """
        assert _Model(req="x", number="   ").number is None

    def test_non_blank_garbage_on_int_field_still_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _Model(req="x", number="zwölf")

    def test_unknown_extra_field_ignored(self) -> None:
        """Blank extras hit the validator with a field name of their own."""
        m = _Model(req="x", unknown="   ")  # ty: ignore[pydantic-discarded-extra-argument]
        assert not hasattr(m, "unknown")


# =====================================================================
# PaZuFaBaseModel — assignment
# =====================================================================


class TestValidateAssignment:
    def test_field_rules_apply(self) -> None:
        autor = Autor(organisation="SPD", person="A")
        with pytest.raises(ValidationError):
            autor.organisation = ""
        assert autor.organisation == "SPD"

        autor.person = "  "
        assert autor.person is None

    def test_working_models_validate_assignments(self) -> None:
        draft = WorkingDokument()
        draft.zp_erstellt = datetime(2024, 3, 9)  # noqa: DTZ001  # naive on purpose
        assert draft.zp_erstellt == datetime(2024, 3, 9, tzinfo=UTC)
        with pytest.raises(ValidationError):
            draft.typ = "kein-doktyp"  # ty: ignore[invalid-assignment]
        assert draft.typ is None


# =====================================================================
# PaZuFaBaseModel — dumping
# =====================================================================


class TestModelDumpJson:
    def test_none_fields_dropped_by_default(self) -> None:
        assert _Model(req="x").model_dump_json() == '{"req":"x"}'

    def test_exclude_none_can_be_switched_off(self) -> None:
        payload = _Model(req="x").model_dump_json(exclude_none=False)
        assert '"opt":null' in payload

    def test_nested_models_covered(self) -> None:
        payload = _Nested(inner=_Model(req="x")).model_dump_json()
        assert payload == '{"inner":{"req":"x"}}'

    def test_other_kwargs_pass_through(self) -> None:
        payload = _Model(req="x", opt="y").model_dump_json(exclude={"opt"})
        assert payload == '{"req":"x"}'

    def test_set_optional_field_survives(self) -> None:
        assert '"opt":"y"' in _Model(req="x", opt="y").model_dump_json()


class TestModelDump:
    def test_json_mode_by_default(self) -> None:
        dumped = _Model(req="x", ts=datetime(2024, 3, 7, tzinfo=UTC)).model_dump()
        assert dumped["ts"] == "2024-03-07T00:00:00Z"

    def test_json_mode_drops_none(self) -> None:
        assert _Model(req="x").model_dump() == {"req": "x"}

    def test_json_mode_matches_model_dump_json(self) -> None:
        """The documented guarantee: both produce the same payload."""
        m = _Model(req="x", opt="y", ts=datetime(2024, 3, 7, tzinfo=UTC))
        assert json.dumps(m.model_dump()) == json.dumps(json.loads(m.model_dump_json()))

    def test_json_mode_exclude_none_can_be_switched_off(self) -> None:
        assert _Model(req="x").model_dump(exclude_none=False)["opt"] is None

    def test_python_mode_keeps_none(self) -> None:
        dumped = _Model(req="x").model_dump(mode="python")
        assert dumped["opt"] is None

    def test_python_mode_keeps_python_objects(self) -> None:
        ts = datetime(2024, 3, 7, tzinfo=UTC)
        dumped = _Model(req="x", ts=ts).model_dump(mode="python")
        assert dumped["ts"] == ts

    def test_python_mode_honours_explicit_exclude_none(self) -> None:
        dumped = _Model(req="x").model_dump(mode="python", exclude_none=True)
        assert dumped == {"req": "x"}

    def test_nested_models_dropped_none_in_json_mode(self) -> None:
        assert _Nested(inner=_Model(req="x")).model_dump() == {"inner": {"req": "x"}}

    def test_other_kwargs_pass_through(self) -> None:
        dumped = _Model(req="x", opt="y").model_dump(exclude={"opt"})
        assert dumped == {"req": "x"}


# =====================================================================
# Module surface
# =====================================================================


class TestModuleSurface:
    def test_all_names_are_importable(self) -> None:
        import pazufa_corelib._api_model_hardening as module

        for name in module.__all__:
            assert hasattr(module, name), name

    def test_base_model_config(self) -> None:
        assert PaZuFaBaseModel.model_config["str_strip_whitespace"] is True
        assert PaZuFaBaseModel.model_config["str_min_length"] == 1


def test_spec_0_2_8_additions() -> None:
    """New 0.2.8 enum members and fields are accepted; tiebreaker is >= 0."""
    from pazufa_corelib.api_model import (
        Doktyp,
        Station,
        Stationstyp,
        Vorgang,
        Vorgangstyp,
    )

    assert Doktyp("beschlussprotokoll") and Doktyp("inhaltsprotokoll")
    assert Stationstyp("parl-anhoerung")
    assert Vorgangstyp("gg-land-parl-haushalt")
    assert "zusammenfassung" in Vorgang.model_fields

    station = {
        "typ": "parl-anhoerung",
        "gremium": {"name": "Plenum", "parlament": "BW", "wahlperiode": 17},
        "dokumente": [],
        "zp_start": "2026-01-01T00:00:00+00:00",
    }
    assert Station.model_validate(station | {"meta_tiebreaker": 0}).meta_tiebreaker == 0
    with pytest.raises(ValidationError) as excinfo:
        Station.model_validate(station | {"meta_tiebreaker": -1})
    assert [e["loc"] for e in excinfo.value.errors()] == [("meta_tiebreaker",)]


def test_spec_0_2_9_optional_put_fields() -> None:
    """0.2.9 made ``Station.zp_start`` and ``Sitzung.termin`` optional.

    Both sit in PUT bodies (``/vorgang`` and ``/kalender``), so collectors that
    have no date for a Station or Sitzung can now upload it without inventing
    one. The new enum members are pinned alongside.
    """
    from pazufa_corelib.api_model import (
        Doktyp,
        Sitzung,
        Station,
        Vorgangstyp,
    )

    gremium = {"name": "Plenum", "parlament": "BW", "wahlperiode": 17}
    station = Station.model_validate(
        {"typ": "parl-anhoerung", "gremium": gremium, "dokumente": []}
    )
    assert station.zp_start is None
    assert "zp_start" not in station.model_dump(exclude_none=True)

    sitzung = Sitzung.model_validate(
        {"gremium": gremium, "nummer": 1, "public": True, "tops": []}
    )
    assert sitzung.termin is None

    assert Doktyp("berichtigung")
    assert Vorgangstyp("gg-land-parl-staatsvertrag")
    assert Vorgangstyp("gg-land-parl-nachtragshaushalt")


def test_spec_0_2_10_list_order() -> None:
    """0.2.10 adds ``ListOrder`` for the ``order`` query parameter.

    Its values must stay in step with the generated client's enum, since
    callers may pass ``ListOrder.desc.value`` straight to the client.
    """
    from pazufa_corelib.api_client.models.list_order import (
        ListOrder as ClientListOrder,
    )
    from pazufa_corelib.api_model import ListOrder

    assert {m.value for m in ListOrder} == {"asc", "desc"}
    assert {m.value for m in ListOrder} == {m.value for m in ClientListOrder}


def _ftm_page() -> dict[str, Any]:
    """The smallest valid ``FTMDokumentPages`` payload."""
    from pazufa_corelib.api_model import FTMDokumentPages

    page: dict[str, Any] = {}
    for name, field in FTMDokumentPages.model_fields.items():
        if not field.is_required():
            continue
        if field.annotation is str:
            page[name] = "x"
        elif field.annotation is datetime:
            page[name] = "2026-01-01T00:00:00+00:00"
        else:
            page[name] = []
    return page | {"fileSize": 0, "mimeType": "application/pdf"}


def test_spec_0_2_11_ftm_dokument_pages() -> None:
    """0.2.11 adds ``FTMDokumentPages``, whose ``pages`` nest the same model."""
    from pazufa_corelib.api_model import FTMDokumentPages

    page = _ftm_page()

    dokument = FTMDokumentPages.model_validate(page | {"pages": [page]})
    assert isinstance(dokument.pages[0], FTMDokumentPages)
    assert (
        dokument.model_dump() == FTMDokumentPages(**dokument.model_dump()).model_dump()
    )

    with pytest.raises(ValidationError) as excinfo:
        FTMDokumentPages.model_validate(page | {"pages": [page | {"fileSize": -1}]})
    assert [e["loc"] for e in excinfo.value.errors()] == [("pages", 0, "fileSize")]


@pytest.mark.parametrize("value", ["", "  ", " text\n"])
def test_ftm_strings_are_kept_as_sent(value: str) -> None:
    """The spec sets no minimum length, and a download must not alter the text."""
    from pazufa_corelib.api_model import FTMDokumentPages

    page = _ftm_page()
    strings = {
        n for n, f in FTMDokumentPages.model_fields.items() if f.annotation is str
    }
    lists = {
        n for n, f in FTMDokumentPages.model_fields.items() if f.annotation == list[str]
    }
    page |= dict.fromkeys(strings, value) | {name: [value] for name in lists}

    dokument = FTMDokumentPages.model_validate(page | {"pages": [page]})

    for parsed in (dokument, dokument.pages[0]):
        assert {name: getattr(parsed, name) for name in strings} == dict.fromkeys(
            strings, value
        )
        assert all(getattr(parsed, name) == [value] for name in lists)


@pytest.mark.parametrize("value", ["", "  "])
def test_ftm_blank_optional_strings_become_none(value: str) -> None:
    from pazufa_corelib.api_model import FTMDokumentPages

    optional = ("extension", "fileName", "generator", "parent", "title")
    dokument = FTMDokumentPages.model_validate(
        _ftm_page() | dict.fromkeys(optional, value)
    )

    assert [getattr(dokument, name) for name in optional] == [None] * len(optional)
