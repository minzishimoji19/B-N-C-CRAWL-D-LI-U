"""Unit, streaming, and security tests for Sprint 1B.2.3 GLBValidator."""

from collections.abc import AsyncIterator
import hashlib
import json
from pathlib import Path
import struct
import tracemalloc

import pytest

from app.storage import LocalStorageProvider, build_staging_key
from app.validation import GLBStreamError, GLBValidator, ValidationLevel
from app.validation.glb_validator import (
    CHUNK_TYPE_BIN,
    CHUNK_TYPE_JSON,
    GLB_MAGIC,
    GLB_VERSION_2,
)


def _pad_chunk(data: bytes, pad_byte: bytes) -> bytes:
    """Pad chunk data to a 4-byte boundary."""
    rem = len(data) % 4
    if rem == 0:
        return data
    return data + (pad_byte * (4 - rem))


def _build_glb(
    json_obj: dict | bytes,
    bin_data: bytes | None = None,
    *,
    magic: int = GLB_MAGIC,
    version: int = GLB_VERSION_2,
    override_total_length: int | None = None,
    extra_chunks: list[tuple[int, bytes]] | None = None,
    pad_json: bool = True,
) -> bytes:
    """Construct a synthetic GLB container for testing valid and malformed inputs."""
    if isinstance(json_obj, dict):
        raw_json = json.dumps(json_obj).encode("utf-8")
    else:
        raw_json = json_obj

    json_payload = _pad_chunk(raw_json, b" ") if pad_json else raw_json
    chunks = struct.pack("<II", len(json_payload), CHUNK_TYPE_JSON) + json_payload

    if bin_data is not None:
        bin_payload = _pad_chunk(bin_data, b"\x00")
        chunks += struct.pack("<II", len(bin_payload), CHUNK_TYPE_BIN) + bin_payload

    if extra_chunks:
        for c_type, c_data in extra_chunks:
            chunks += struct.pack("<II", len(c_data), c_type) + c_data

    total_len = override_total_length if override_total_length is not None else (12 + len(chunks))
    header = struct.pack("<III", magic, version, total_len)
    return header + chunks


async def _stream_bytes(data: bytes, chunk_size: int = 4096) -> AsyncIterator[bytes]:
    """Yield byte chunks of size `chunk_size`."""
    for i in range(0, len(data), chunk_size):
        yield data[i : i + chunk_size]


@pytest.fixture
def validator() -> GLBValidator:
    return GLBValidator(
        max_file_size_bytes=50 * 1024 * 1024,
        max_json_chunk_bytes=5 * 1024 * 1024,
    )


# ---------------------------------------------------------------------------
# Tier 1 — Binary Container Tests
# ---------------------------------------------------------------------------


async def test_valid_json_only_glb(validator: GLBValidator) -> None:
    """Valid minimal GLB with JSON chunk only passes Tier 1 and Tier 2."""
    glb = _build_glb({"asset": {"version": "2.0", "generator": "Blender 4.2"}})
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is True
    assert res.validation_level == ValidationLevel.TIER_2_STRUCTURAL
    assert res.detected_glb_version == 2
    assert res.file_size_bytes == len(glb)
    assert res.bin_chunk_size_bytes is None
    assert res.asset_version == "2.0"
    assert res.generator == "Blender 4.2"
    assert res.errors == ()


async def test_valid_json_and_bin_glb(validator: GLBValidator) -> None:
    """Valid GLB with JSON + BIN chunks passes with exact chunk sizes."""
    bin_bytes = b"\x01\x02\x03\x04\x05"  # 5 bytes -> padded to 8
    glb = _build_glb(
        {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": 5}],
            "scenes": [{"nodes": [0]}],
            "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": []}],
        },
        bin_data=bin_bytes,
    )
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is True
    assert res.bin_chunk_size_bytes == 8
    assert res.errors == ()
    assert res.warnings == ()


async def test_invalid_magic_rejected(validator: GLBValidator) -> None:
    """Non-glTF magic bytes fail Tier 1 with GLB_INVALID_MAGIC."""
    glb = _build_glb({"asset": {"version": "2.0"}}, magic=0x12345678)
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert res.validation_level == ValidationLevel.TIER_1_CONTAINER
    assert any(e.code == "GLB_INVALID_MAGIC" for e in res.errors)


async def test_unsupported_glb_version_rejected(validator: GLBValidator) -> None:
    """GLB container version != 2 fails with GLB_UNSUPPORTED_VERSION."""
    glb = _build_glb({"asset": {"version": "2.0"}}, version=1)
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert any(e.code == "GLB_UNSUPPORTED_VERSION" for e in res.errors)


async def test_truncated_header_rejected(validator: GLBValidator) -> None:
    """File shorter than 12 bytes fails with GLB_TRUNCATED_HEADER."""
    res = await validator.validate_stream(_stream_bytes(b"glTF\x02\x00"))
    assert res.valid is False
    assert any(e.code == "GLB_TRUNCATED_HEADER" for e in res.errors)


async def test_incorrect_declared_total_length_rejected(validator: GLBValidator) -> None:
    """Declared total length mismatching actual byte count is rejected."""
    glb_too_long = _build_glb({"asset": {"version": "2.0"}}, override_total_length=9999)
    res1 = await validator.validate_stream(_stream_bytes(glb_too_long))
    assert res1.valid is False
    assert any(e.code == "GLB_LENGTH_MISMATCH" for e in res1.errors)

    glb_too_short = _build_glb({"asset": {"version": "2.0"}}, override_total_length=20)
    res2 = await validator.validate_stream(_stream_bytes(glb_too_short))
    assert res2.valid is False
    assert any(e.code in ("GLB_CHUNK_EXCEEDS_FILE_BOUNDARY", "GLB_TRAILING_BYTES") for e in res2.errors)


async def test_chunk_length_exceeding_file_boundaries_rejected(validator: GLBValidator) -> None:
    """Chunk length exceeding declared file length is rejected."""
    raw_json = b'{"asset":{"version":"2.0"}} '
    header = struct.pack("<III", GLB_MAGIC, GLB_VERSION_2, 12 + 8 + len(raw_json))
    bad_chunk_hdr = struct.pack("<II", 4000, CHUNK_TYPE_JSON)
    res = await validator.validate_stream(_stream_bytes(header + bad_chunk_hdr + raw_json))

    assert res.valid is False
    assert any(e.code == "GLB_CHUNK_EXCEEDS_FILE_BOUNDARY" for e in res.errors)


async def test_invalid_chunk_alignment_rejected(validator: GLBValidator) -> None:
    """Unaligned JSON or BIN chunk length fails with GLB_INVALID_CHUNK_ALIGNMENT."""
    unaligned_json = b'{"asset":{"version":"2.0"}}'  # 27 bytes (not % 4)
    assert len(unaligned_json) % 4 != 0
    glb = _build_glb(unaligned_json, pad_json=False)
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert any(e.code == "GLB_INVALID_CHUNK_ALIGNMENT" for e in res.errors)


async def test_missing_json_chunk_rejected(validator: GLBValidator) -> None:
    """GLB header without Chunk 0 fails with GLB_MISSING_JSON_CHUNK."""
    header = struct.pack("<III", GLB_MAGIC, GLB_VERSION_2, 20)
    res = await validator.validate_stream(_stream_bytes(header))

    assert res.valid is False
    assert any(e.code == "GLB_MISSING_JSON_CHUNK" for e in res.errors)


async def test_wrong_chunk_order_rejected(validator: GLBValidator) -> None:
    """BIN chunk appearing before JSON chunk fails with GLB_WRONG_CHUNK_ORDER."""
    bin_payload = b"\x00\x00\x00\x00"
    header = struct.pack("<III", GLB_MAGIC, GLB_VERSION_2, 12 + 8 + 4)
    bin_hdr = struct.pack("<II", 4, CHUNK_TYPE_BIN)
    res = await validator.validate_stream(_stream_bytes(header + bin_hdr + bin_payload))

    assert res.valid is False
    assert any(e.code == "GLB_WRONG_CHUNK_ORDER" for e in res.errors)


async def test_duplicate_json_chunk_rejected(validator: GLBValidator) -> None:
    """Second JSON chunk fails with GLB_DUPLICATE_JSON_CHUNK."""
    glb = _build_glb(
        {"asset": {"version": "2.0"}},
        extra_chunks=[(CHUNK_TYPE_JSON, b"{}  ")],
    )
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert any(e.code == "GLB_DUPLICATE_JSON_CHUNK" for e in res.errors)


async def test_duplicate_bin_chunk_rejected(validator: GLBValidator) -> None:
    """Second BIN chunk fails with GLB_DUPLICATE_BIN_CHUNK."""
    glb = _build_glb(
        {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 4}]},
        bin_data=b"\x01\x02\x03\x04",
        extra_chunks=[(CHUNK_TYPE_BIN, b"\x05\x06\x07\x08")],
    )
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert any(e.code == "GLB_DUPLICATE_BIN_CHUNK" for e in res.errors)


async def test_unsupported_chunk_type_rejected(validator: GLBValidator) -> None:
    """Unknown chunk types at chunk 1 or chunk 2 are rejected."""
    glb1 = _build_glb(
        {"asset": {"version": "2.0"}},
        extra_chunks=[(0x58585858, b"1234")],
    )
    res1 = await validator.validate_stream(_stream_bytes(glb1))
    assert res1.valid is False
    assert any(e.code == "GLB_UNSUPPORTED_CHUNK_TYPE" for e in res1.errors)

    glb2 = _build_glb(
        {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 4}]},
        bin_data=b"\x01\x02\x03\x04",
        extra_chunks=[(0x59595959, b"1234")],
    )
    res2 = await validator.validate_stream(_stream_bytes(glb2))
    assert res2.valid is False
    assert any(e.code == "GLB_UNSUPPORTED_CHUNK_TYPE" for e in res2.errors)


async def test_trailing_bytes_rejected(validator: GLBValidator) -> None:
    """Unexpected trailing bytes after final chunk fail with GLB_TRAILING_BYTES."""
    glb = _build_glb({"asset": {"version": "2.0"}}) + b"\x00\x00"
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert any(e.code == "GLB_TRAILING_BYTES" for e in res.errors)


# ---------------------------------------------------------------------------
# Tier 2 — glTF JSON Structural Tests
# ---------------------------------------------------------------------------


async def test_invalid_utf8_rejected(validator: GLBValidator) -> None:
    """Invalid UTF-8 sequence in JSON chunk fails with GLTF_INVALID_UTF8."""
    glb = _build_glb(b"\xff\xfe\xfd\xfc")
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert res.validation_level == ValidationLevel.TIER_2_STRUCTURAL
    assert any(e.code == "GLTF_INVALID_UTF8" for e in res.errors)


async def test_invalid_json_rejected(validator: GLBValidator) -> None:
    """Malformed JSON syntax fails with GLTF_INVALID_JSON."""
    glb = _build_glb(b"{bad json   ")
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert any(e.code == "GLTF_INVALID_JSON" for e in res.errors)


async def test_non_object_json_root_rejected(validator: GLBValidator) -> None:
    """JSON array/scalar root fails with GLTF_ROOT_NOT_OBJECT."""
    glb = _build_glb(b"[1, 2, 3]   ")
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert any(e.code == "GLTF_ROOT_NOT_OBJECT" for e in res.errors)


async def test_missing_asset_and_missing_version_rejected(validator: GLBValidator) -> None:
    """Missing asset or asset.version fails Tier 2."""
    res1 = await validator.validate_stream(_stream_bytes(_build_glb({})))
    assert res1.valid is False
    assert any(e.code == "GLTF_MISSING_ASSET" for e in res1.errors)

    res2 = await validator.validate_stream(_stream_bytes(_build_glb({"asset": {}})))
    assert res2.valid is False
    assert any(e.code == "GLTF_MISSING_ASSET_VERSION" for e in res2.errors)


async def test_unsupported_asset_version_rejected(validator: GLBValidator) -> None:
    """asset.version != '2.0' is rejected."""
    glb = _build_glb({"asset": {"version": "1.0"}})
    res = await validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert any(e.code == "GLTF_UNSUPPORTED_ASSET_VERSION" for e in res.errors)


async def test_min_version_semantic_comparison(validator: GLBValidator) -> None:
    """Semantic version parsing rejects invalid formats and '2.10' > '2.0'."""
    bad_fmt = _build_glb({"asset": {"version": "2.0", "minVersion": "2.x"}})
    res1 = await validator.validate_stream(_stream_bytes(bad_fmt))
    assert res1.valid is False
    assert any(e.code == "GLTF_INVALID_MIN_VERSION" for e in res1.errors)

    # Semantically 2.10 > 2.0 (would be wrong under lexicographic string comparison if comparing '2.10' vs '2.9')
    too_high = _build_glb({"asset": {"version": "2.0", "minVersion": "2.10"}})
    res2 = await validator.validate_stream(_stream_bytes(too_high))
    assert res2.valid is False
    assert any(e.code == "GLTF_UNSUPPORTED_MIN_VERSION" for e in res2.errors)

    valid_min = _build_glb({"asset": {"version": "2.0", "minVersion": "2.0"}})
    res3 = await validator.validate_stream(_stream_bytes(valid_min))
    assert res3.valid is True


async def test_invalid_buffers_declaration_and_bin_mismatch(validator: GLBValidator) -> None:
    """Invalid buffers declarations and BIN length mismatches are rejected."""
    bad_buf = _build_glb({"asset": {"version": "2.0"}, "buffers": [{"byteLength": -5}]})
    res1 = await validator.validate_stream(_stream_bytes(bad_buf))
    assert res1.valid is False
    assert any(e.code == "GLTF_INVALID_BUFFER_DECLARATION" for e in res1.errors)

    missing_bin = _build_glb({"asset": {"version": "2.0"}, "buffers": [{"byteLength": 16}]})
    res2 = await validator.validate_stream(_stream_bytes(missing_bin))
    assert res2.valid is False
    assert any(e.code == "GLTF_BIN_CHUNK_MISSING" for e in res2.errors)

    bin_too_small = _build_glb(
        {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 100}]},
        bin_data=b"\x01\x02\x03\x04",
    )
    res3 = await validator.validate_stream(_stream_bytes(bin_too_small))
    assert res3.valid is False
    assert any(e.code == "GLTF_BIN_LENGTH_MISMATCH" for e in res3.errors)


# ---------------------------------------------------------------------------
# Security, Streaming & Storage Integration Tests
# ---------------------------------------------------------------------------


async def test_max_file_size_exceeded() -> None:
    """Validator enforces configurable max_file_size_bytes."""
    small_validator = GLBValidator(max_file_size_bytes=128)
    glb = _build_glb(
        {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 200}]},
        bin_data=b"\x00" * 200,
    )
    res = await small_validator.validate_stream(_stream_bytes(glb))
    assert res.valid is False
    assert any(e.code == "GLB_MAX_FILE_SIZE_EXCEEDED" for e in res.errors)


async def test_max_json_chunk_size_exceeded() -> None:
    """Validator enforces configurable max_json_chunk_bytes to prevent JSON memory DoS."""
    small_json_validator = GLBValidator(max_json_chunk_bytes=64)
    glb = _build_glb({"asset": {"version": "2.0"}, "extras": {"pad": "x" * 200}})
    res = await small_json_validator.validate_stream(_stream_bytes(glb))

    assert res.valid is False
    assert any(e.code == "GLB_MAX_JSON_SIZE_EXCEEDED" for e in res.errors)


async def test_large_glb_streamed_without_loading_bin_into_memory() -> None:
    """A 10 MB BIN chunk is drained incrementally without buffering the 10 MB payload."""
    bin_size = 10 * 1024 * 1024  # 10 MB
    json_bytes = _pad_chunk(
        json.dumps({"asset": {"version": "2.0"}, "buffers": [{"byteLength": bin_size}]}).encode("utf-8"),
        b" ",
    )
    total_len = 12 + 8 + len(json_bytes) + 8 + bin_size

    async def _large_glb_stream() -> AsyncIterator[bytes]:
        yield struct.pack("<III", GLB_MAGIC, GLB_VERSION_2, total_len)
        yield struct.pack("<II", len(json_bytes), CHUNK_TYPE_JSON) + json_bytes
        yield struct.pack("<II", bin_size, CHUNK_TYPE_BIN)
        block = b"\x00" * (64 * 1024)
        for _ in range(bin_size // len(block)):
            yield block

    validator = GLBValidator(max_file_size_bytes=20 * 1024 * 1024)
    tracemalloc.start()
    try:
        res = await validator.validate_stream(_large_glb_stream())
        _, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert res.valid is True
    assert res.file_size_bytes == total_len
    assert res.bin_chunk_size_bytes == bin_size
    assert peak_bytes < 1024 * 1024  # Peak memory << 1 MB for a 10 MB GLB


async def test_chunk_boundaries_split_across_tiny_reads(validator: GLBValidator) -> None:
    """Validator handles 1-byte / 3-byte stream fragments across all headers and chunks."""
    glb = _build_glb(
        {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 8}]},
        bin_data=b"12345678",
    )
    res = await validator.validate_stream(_stream_bytes(glb, chunk_size=3))
    assert res.valid is True
    assert res.file_size_bytes == len(glb)


async def test_unexpected_stream_interruption_raises_glb_stream_error(
    validator: GLBValidator,
) -> None:
    """Unexpected I/O exceptions in stream raise GLBStreamError without raw tracebacks."""

    async def _broken_stream() -> AsyncIterator[bytes]:
        yield b"glTF\x02\x00\x00\x00"
        raise OSError("Simulated disk read failure")

    with pytest.raises(GLBStreamError):
        await validator.validate_stream(_broken_stream())


async def test_storage_integration_and_source_asset_unchanged(tmp_path: Path) -> None:
    """Validating a staged asset via LocalStorageProvider leaves source bytes unmodified."""
    provider = LocalStorageProvider(root_dir=tmp_path)
    validator = GLBValidator()

    glb = _build_glb(
        {"asset": {"version": "2.0"}, "buffers": [{"byteLength": 4}]},
        bin_data=b"ABCD",
    )
    expected_sha = hashlib.sha256(glb).hexdigest()
    staging_key = build_staging_key("stg_validate_001")

    await provider.stage_stream(staging_key, _stream_bytes(glb))
    res = await validator.validate_stored_asset(provider, staging_key)

    assert res.valid is True
    assert res.file_size_bytes == len(glb)
    meta_after = await provider.get_metadata(staging_key)
    assert meta_after.sha256_hash == expected_sha
