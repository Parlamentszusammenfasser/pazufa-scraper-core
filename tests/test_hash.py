"""Tests for hashing utilities."""

import hashlib

import pytest

from pazufa_corelib.api_model import HashStrategy
from pazufa_corelib.normalization.hash import (
    hash_bytes,
    hash_bytes_sha_1,
    hash_bytes_sha_256,
    hash_text,
    hash_text_sha_256,
)

# The hashing functions used to assemble their variant string from module-level
# constants; they now return `HashStrategy` members, so the expectations are
# taken from the enum. Naming a value the backend does not know is thereby a
# collection error here rather than a rejected payload in production.
SHA1_BYTES_VARIANT = HashStrategy.sha1_bytes
SHA256_BYTES_VARIANT = HashStrategy.sha256_bytes
SHA256_TEXT_VARIANT = HashStrategy.sha256_text


class TestHashBytesSha256:
    def test_returns_tuple(self) -> None:
        result = hash_bytes_sha_256(b"hello")
        assert isinstance(result, tuple)
        assert len(result) == 2

    def test_hash_is_sha256_hex(self) -> None:
        digest, _ = hash_bytes_sha_256(b"hello")
        assert digest == hashlib.sha256(b"hello").hexdigest()

    def test_variant_is_correct(self) -> None:
        _, variant = hash_bytes_sha_256(b"hello")
        assert variant == SHA256_BYTES_VARIANT

    def test_empty_bytes(self) -> None:
        digest, variant = hash_bytes_sha_256(b"")
        assert digest == hashlib.sha256(b"").hexdigest()
        assert variant == SHA256_BYTES_VARIANT

    def test_different_inputs_produce_different_hashes(self) -> None:
        digest_a, _ = hash_bytes_sha_256(b"foo")
        digest_b, _ = hash_bytes_sha_256(b"bar")
        assert digest_a != digest_b

    def test_raises_type_error_for_str(self) -> None:
        with pytest.raises(TypeError):
            hash_bytes_sha_256("not bytes")  # ty: ignore[invalid-argument-type]

    def test_raises_type_error_for_none(self) -> None:
        with pytest.raises(TypeError):
            hash_bytes_sha_256(None)  # ty: ignore[invalid-argument-type]


class TestHashBytesSha1:
    def test_returns_tuple(self) -> None:
        result = hash_bytes_sha_1(b"hello")
        assert isinstance(result, tuple)
        assert len(result) == 2

    def test_hash_is_sha1_hex(self) -> None:
        digest, _ = hash_bytes_sha_1(b"hello")
        assert digest == hashlib.sha1(b"hello").hexdigest()  # noqa: S324  # asserting sha1 implementation

    def test_variant_is_correct(self) -> None:
        _, variant = hash_bytes_sha_1(b"hello")
        assert variant == SHA1_BYTES_VARIANT

    def test_empty_bytes(self) -> None:
        digest, variant = hash_bytes_sha_1(b"")
        assert digest == hashlib.sha1(b"").hexdigest()  # noqa: S324  # asserting sha1 implementation
        assert variant == SHA1_BYTES_VARIANT

    def test_different_inputs_produce_different_hashes(self) -> None:
        digest_a, _ = hash_bytes_sha_1(b"foo")
        digest_b, _ = hash_bytes_sha_1(b"bar")
        assert digest_a != digest_b

    def test_raises_type_error_for_str(self) -> None:
        with pytest.raises(TypeError):
            hash_bytes_sha_1("not bytes")  # ty: ignore[invalid-argument-type]

    def test_raises_type_error_for_none(self) -> None:
        with pytest.raises(TypeError):
            hash_bytes_sha_1(None)  # ty: ignore[invalid-argument-type]


class TestHashTextSha256:
    def test_returns_tuple(self) -> None:
        result = hash_text_sha_256("Hallo Welt")
        assert isinstance(result, tuple)
        assert len(result) == 2

    def test_hash_is_sha256_of_raw_text(self) -> None:
        text = "Hallo Welt"
        digest, _ = hash_text_sha_256(text)
        expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
        assert digest == expected

    def test_variant_is_correct(self) -> None:
        _, variant = hash_text_sha_256("Hallo Welt")
        assert variant == SHA256_TEXT_VARIANT

    def test_empty_string_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="empty string"):
            hash_text_sha_256("")

    def test_whitespace_only_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="empty string"):
            hash_text_sha_256("   \n\t  ")

    def test_garbled_text_is_hashed_as_given(self) -> None:
        # The function no longer normalizes, so it has no quality filter left:
        # anything that is not blank is hashed byte for byte.
        garbled = "\x80\x81\x82\x83\x84 \u0180\u0181\u0182\u0183\u0184"
        digest, variant = hash_text_sha_256(garbled)
        assert digest == hashlib.sha256(garbled.encode("utf-8")).hexdigest()
        assert variant == SHA256_TEXT_VARIANT

    def test_markup_is_not_stripped(self) -> None:
        # Callers who want markup removed must run normalize_volltext themselves.
        with_markup = "<p>Hallo Welt</p>"
        digest, _ = hash_text_sha_256(with_markup)
        assert digest == hashlib.sha256(with_markup.encode("utf-8")).hexdigest()
        assert digest != hash_text_sha_256("Hallo Welt")[0]

    def test_different_inputs_produce_different_hashes(self) -> None:
        digest_a, _ = hash_text_sha_256("foo")
        digest_b, _ = hash_text_sha_256("bar")
        assert digest_a != digest_b

    def test_formatting_differences_produce_different_hashes(self) -> None:
        # Without normalization even the line ending is part of the digest.
        digest_a, _ = hash_text_sha_256("Hallo\r\nWelt")
        digest_b, _ = hash_text_sha_256("Hallo\nWelt")
        assert digest_a != digest_b

    def test_raises_type_error_for_bytes(self) -> None:
        with pytest.raises(TypeError):
            hash_text_sha_256(b"not a string")  # ty: ignore[invalid-argument-type]

    def test_raises_type_error_for_none(self) -> None:
        with pytest.raises(TypeError):
            hash_text_sha_256(None)  # ty: ignore[invalid-argument-type]


class TestHashBytes:
    """Tests for the hash_bytes comfort function."""

    def test_returns_list(self) -> None:
        result = hash_bytes(b"hello")
        assert isinstance(result, list)

    def test_each_entry_is_tuple_of_two_strings(self) -> None:
        for entry in hash_bytes(b"hello"):
            assert isinstance(entry, tuple)
            assert len(entry) == 2
            digest, variant = entry
            assert isinstance(digest, str)
            assert isinstance(variant, str)

    def test_contains_sha256_entry(self) -> None:
        result = hash_bytes(b"hello")
        hashes = {variant: digest for digest, variant in result}
        assert SHA256_BYTES_VARIANT in hashes
        assert hashes[SHA256_BYTES_VARIANT] == hashlib.sha256(b"hello").hexdigest()

    def test_empty_bytes(self) -> None:
        hashes = {variant: digest for digest, variant in hash_bytes(b"")}
        assert hashes[SHA256_BYTES_VARIANT] == hashlib.sha256(b"").hexdigest()

    def test_different_inputs_produce_different_hashes(self) -> None:
        digests_a = {d for d, _ in hash_bytes(b"foo")}
        digests_b = {d for d, _ in hash_bytes(b"bar")}
        assert digests_a.isdisjoint(digests_b)

    def test_raises_type_error_for_str(self) -> None:
        with pytest.raises(TypeError):
            hash_bytes("not bytes")  # ty: ignore[invalid-argument-type]

    def test_raises_type_error_for_none(self) -> None:
        with pytest.raises(TypeError):
            hash_bytes(None)  # ty: ignore[invalid-argument-type]


class TestHashText:
    """Tests for the hash_text comfort function."""

    def test_delegates_to_hash_text_sha256(self) -> None:
        text = "Hallo Welt"
        assert hash_text(text) == hash_text_sha_256(text)

    def test_returns_tuple(self) -> None:
        result = hash_text("Hallo Welt")
        assert isinstance(result, tuple)
        assert len(result) == 2

    def test_hash_is_sha256_of_raw_text(self) -> None:
        text = "Hallo Welt"
        digest, _ = hash_text(text)
        expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
        assert digest == expected

    def test_variant_is_correct(self) -> None:
        _, variant = hash_text("Hallo Welt")
        assert variant == SHA256_TEXT_VARIANT

    def test_formatting_differences_produce_different_hashes(self) -> None:
        digest_a, _ = hash_text("Hallo\r\nWelt")
        digest_b, _ = hash_text("Hallo\nWelt")
        assert digest_a != digest_b

    def test_blank_input_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="empty string"):
            hash_text("   \n\t  ")

    def test_raises_type_error_for_bytes(self) -> None:
        with pytest.raises(TypeError):
            hash_text(b"not a string")  # ty: ignore[invalid-argument-type]

    def test_raises_type_error_for_none(self) -> None:
        with pytest.raises(TypeError):
            hash_text(None)  # ty: ignore[invalid-argument-type]
