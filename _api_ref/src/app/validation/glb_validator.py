"""Two-tier streaming GLB 2.0 binary container and glTF JSON structural validator."""

from collections.abc import AsyncIterator
import json
import re
import struct

from app.storage.base import AssetStorageProvider, PermanentKey, StagingKey
from app.storage.exceptions import AssetNotFoundError, AssetStorageError
from app.validation.exceptions import GLBStreamError
from app.validation.schemas import GLBValidationResult, ValidationIssue, ValidationLevel

GLB_MAGIC = 0x46546C67  # 'glTF' in little-endian uint32
GLB_VERSION_2 = 2
CHUNK_TYPE_JSON = 0x4E4F534A  # 'JSON' in little-endian uint32
CHUNK_TYPE_BIN = 0x004E4942  # 'BIN\0' in little-endian uint32

GLB_HEADER_SIZE = 12
CHUNK_HEADER_SIZE = 8
MIN_GLB_SIZE = GLB_HEADER_SIZE + CHUNK_HEADER_SIZE  # 20 bytes

_SEMVER_MAJOR_MINOR_RE = re.compile(r"^([0-9]+)\.([0-9]+)$")


class _MaxFileSizeExceeded(Exception):
    """Internal sentinel raised when streamed bytes exceed max_file_size_bytes."""


class _BufferedAsyncReader:
    """Bounded-memory async stream reader handling arbitrary chunk splits."""

    def __init__(self, stream: AsyncIterator[bytes], max_file_size_bytes: int) -> None:
        self._iter = aiter(stream)
        self._max_file_size_bytes = max_file_size_bytes
        self._buf = bytearray()
        self._eof = False
        self.total_bytes_read = 0

    async def _fill_until(self, target_len: int) -> None:
        while len(self._buf) < target_len and not self._eof:
            try:
                chunk = await anext(self._iter)
            except StopAsyncIteration:
                self._eof = True
                break
            except (AssetNotFoundError, GLBStreamError):
                raise
            except AssetStorageError as exc:
                raise GLBStreamError(f"Storage stream failed during validation: {exc}") from exc
            except Exception as exc:
                raise GLBStreamError(f"Unexpected stream error during validation: {type(exc).__name__}") from exc

            if not chunk:
                continue
            self.total_bytes_read += len(chunk)
            if self.total_bytes_read > self._max_file_size_bytes:
                raise _MaxFileSizeExceeded()
            self._buf.extend(chunk)

    async def read_exact(self, n: int) -> bytes:
        """Read up to n bytes from the stream, returning fewer only on EOF."""
        if n <= 0:
            return b""
        await self._fill_until(n)
        take = min(n, len(self._buf))
        data = bytes(self._buf[:take])
        del self._buf[:take]
        return data

    async def drain_exact(self, n: int) -> int:
        """Consume up to n bytes without retaining them in memory."""
        remaining = n
        if self._buf:
            take = min(remaining, len(self._buf))
            del self._buf[:take]
            remaining -= take

        while remaining > 0 and not self._eof:
            try:
                chunk = await anext(self._iter)
            except StopAsyncIteration:
                self._eof = True
                break
            except (AssetNotFoundError, GLBStreamError):
                raise
            except AssetStorageError as exc:
                raise GLBStreamError(f"Storage stream failed during validation: {exc}") from exc
            except Exception as exc:
                raise GLBStreamError(f"Unexpected stream error during validation: {type(exc).__name__}") from exc

            if not chunk:
                continue
            self.total_bytes_read += len(chunk)
            if self.total_bytes_read > self._max_file_size_bytes:
                raise _MaxFileSizeExceeded()

            if len(chunk) <= remaining:
                remaining -= len(chunk)
            else:
                self._buf.extend(chunk[remaining:])
                remaining = 0

        return n - remaining

    async def peek_remaining(self, limit: int = 16) -> bytes:
        """Read up to `limit` remaining bytes to inspect trailing bytes or extra chunks."""
        await self._fill_until(limit)
        take = min(limit, len(self._buf))
        return bytes(self._buf[:take])


def _parse_major_minor(version_str: str) -> tuple[int, int] | None:
    """Parse a 'major.minor' version string semantically into integer components."""
    match = _SEMVER_MAJOR_MINOR_RE.match(version_str)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2))


class GLBValidator:
    """Two-tier streaming validator for GLB 2.0 containers and glTF 2.0 JSON structure."""

    def __init__(
        self,
        *,
        max_file_size_bytes: int = 50 * 1024 * 1024,
        max_json_chunk_bytes: int = 5 * 1024 * 1024,
    ) -> None:
        if max_file_size_bytes <= 0:
            raise ValueError("max_file_size_bytes must be > 0.")
        if max_json_chunk_bytes <= 0:
            raise ValueError("max_json_chunk_bytes must be > 0.")
        self._max_file_size_bytes = max_file_size_bytes
        self._max_json_chunk_bytes = max_json_chunk_bytes

    async def validate_stored_asset(
        self,
        storage_provider: AssetStorageProvider,
        key: StagingKey | PermanentKey,
    ) -> GLBValidationResult:
        """Validate a staged or permanent asset streamed from an AssetStorageProvider."""
        stream = storage_provider.open_stream(key)
        return await self.validate_stream(stream)

    async def validate_stream(
        self,
        stream: AsyncIterator[bytes],
    ) -> GLBValidationResult:
        """Validate a GLB byte stream across Tier 1 (container) and Tier 2 (JSON structure)."""
        reader = _BufferedAsyncReader(stream, self._max_file_size_bytes)
        errors: list[ValidationIssue] = []
        warnings: list[ValidationIssue] = []

        detected_glb_version: int | None = None
        json_chunk_size: int | None = None
        bin_chunk_size: int | None = None
        json_bytes: bytes | None = None

        try:
            # --- Tier 1: GLB Binary Container Validation ---
            header = await reader.read_exact(GLB_HEADER_SIZE)
            if len(header) < GLB_HEADER_SIZE:
                errors.append(
                    ValidationIssue(
                        code="GLB_TRUNCATED_HEADER",
                        message=f"Expected 12-byte GLB header, got {len(header)} bytes.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=0,
                    )
                )
                return self._build_result(
                    ValidationLevel.TIER_1_CONTAINER,
                    reader.total_bytes_read,
                    errors,
                    warnings,
                )

            magic, glb_version, declared_length = struct.unpack("<III", header)
            detected_glb_version = glb_version

            if magic != GLB_MAGIC:
                errors.append(
                    ValidationIssue(
                        code="GLB_INVALID_MAGIC",
                        message=f"Invalid GLB magic bytes: expected 0x46546C67 ('glTF'), got {hex(magic)}.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=0,
                    )
                )
            if glb_version != GLB_VERSION_2:
                errors.append(
                    ValidationIssue(
                        code="GLB_UNSUPPORTED_VERSION",
                        message=f"Unsupported GLB container version {glb_version}; expected 2.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=4,
                    )
                )
            if declared_length < MIN_GLB_SIZE:
                errors.append(
                    ValidationIssue(
                        code="GLB_INVALID_LENGTH",
                        message=f"Declared GLB length {declared_length} is smaller than minimum {MIN_GLB_SIZE} bytes.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=8,
                    )
                )
            if declared_length > self._max_file_size_bytes:
                errors.append(
                    ValidationIssue(
                        code="GLB_MAX_FILE_SIZE_EXCEEDED",
                        message=f"Declared GLB length {declared_length} exceeds limit {self._max_file_size_bytes}.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=8,
                    )
                )

            if errors:
                return self._build_result(
                    ValidationLevel.TIER_1_CONTAINER,
                    reader.total_bytes_read,
                    errors,
                    warnings,
                    detected_glb_version=detected_glb_version,
                )

            # Chunk 0 Header (must be JSON)
            c0_hdr = await reader.read_exact(CHUNK_HEADER_SIZE)
            if len(c0_hdr) < CHUNK_HEADER_SIZE:
                errors.append(
                    ValidationIssue(
                        code="GLB_MISSING_JSON_CHUNK",
                        message="Missing or truncated first chunk header (expected JSON chunk).",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=GLB_HEADER_SIZE,
                    )
                )
                return self._build_result(
                    ValidationLevel.TIER_1_CONTAINER,
                    reader.total_bytes_read,
                    errors,
                    warnings,
                    detected_glb_version=detected_glb_version,
                )

            c0_len, c0_type = struct.unpack("<II", c0_hdr)
            if c0_type == CHUNK_TYPE_BIN:
                errors.append(
                    ValidationIssue(
                        code="GLB_WRONG_CHUNK_ORDER",
                        message="First chunk must be JSON (0x4E4F534A); BIN chunk appeared first.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=16,
                    )
                )
            elif c0_type != CHUNK_TYPE_JSON:
                errors.append(
                    ValidationIssue(
                        code="GLB_MISSING_JSON_CHUNK",
                        message=f"First chunk must be JSON (0x4E4F534A), got {hex(c0_type)}.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=16,
                    )
                )

            if c0_len % 4 != 0:
                errors.append(
                    ValidationIssue(
                        code="GLB_INVALID_CHUNK_ALIGNMENT",
                        message=f"JSON chunk length {c0_len} is not 4-byte aligned.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=12,
                    )
                )
            if GLB_HEADER_SIZE + CHUNK_HEADER_SIZE + c0_len > declared_length:
                errors.append(
                    ValidationIssue(
                        code="GLB_CHUNK_EXCEEDS_FILE_BOUNDARY",
                        message="JSON chunk extends beyond declared GLB total length.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=12,
                    )
                )
            if c0_len > self._max_json_chunk_bytes:
                errors.append(
                    ValidationIssue(
                        code="GLB_MAX_JSON_SIZE_EXCEEDED",
                        message=f"JSON chunk length {c0_len} exceeds limit {self._max_json_chunk_bytes} bytes.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=12,
                    )
                )

            if errors:
                return self._build_result(
                    ValidationLevel.TIER_1_CONTAINER,
                    reader.total_bytes_read,
                    errors,
                    warnings,
                    detected_glb_version=detected_glb_version,
                )

            json_chunk_size = c0_len
            json_bytes = await reader.read_exact(c0_len)
            if len(json_bytes) < c0_len:
                errors.append(
                    ValidationIssue(
                        code="GLB_TRUNCATED_CHUNK",
                        message=f"JSON chunk truncated: expected {c0_len} bytes, got {len(json_bytes)}.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=GLB_HEADER_SIZE + CHUNK_HEADER_SIZE,
                    )
                )
                return self._build_result(
                    ValidationLevel.TIER_1_CONTAINER,
                    reader.total_bytes_read,
                    errors,
                    warnings,
                    detected_glb_version=detected_glb_version,
                    json_chunk_size_bytes=json_chunk_size,
                )

            bytes_accounted = GLB_HEADER_SIZE + CHUNK_HEADER_SIZE + c0_len

            # Optional Chunk 1 (must be BIN if declared_length > bytes_accounted)
            if bytes_accounted < declared_length:
                c1_hdr = await reader.read_exact(CHUNK_HEADER_SIZE)
                if len(c1_hdr) == 0:
                    errors.append(
                        ValidationIssue(
                            code="GLB_LENGTH_MISMATCH",
                            message=f"Actual file ended at {bytes_accounted} bytes, expected {declared_length}.",
                            tier=ValidationLevel.TIER_1_CONTAINER,
                            offset=bytes_accounted,
                        )
                    )
                    return self._build_result(
                        ValidationLevel.TIER_1_CONTAINER,
                        reader.total_bytes_read,
                        errors,
                        warnings,
                        detected_glb_version=detected_glb_version,
                        json_chunk_size_bytes=json_chunk_size,
                    )
                if len(c1_hdr) < CHUNK_HEADER_SIZE:
                    errors.append(
                        ValidationIssue(
                            code="GLB_TRUNCATED_CHUNK_HEADER",
                            message="Truncated second chunk header.",
                            tier=ValidationLevel.TIER_1_CONTAINER,
                            offset=bytes_accounted,
                        )
                    )
                    return self._build_result(
                        ValidationLevel.TIER_1_CONTAINER,
                        reader.total_bytes_read,
                        errors,
                        warnings,
                        detected_glb_version=detected_glb_version,
                        json_chunk_size_bytes=json_chunk_size,
                    )

                c1_len, c1_type = struct.unpack("<II", c1_hdr)
                if c1_type == CHUNK_TYPE_JSON:
                    errors.append(
                        ValidationIssue(
                            code="GLB_DUPLICATE_JSON_CHUNK",
                            message="Duplicate JSON chunk is not permitted in GLB.",
                            tier=ValidationLevel.TIER_1_CONTAINER,
                            offset=bytes_accounted + 4,
                        )
                    )
                elif c1_type != CHUNK_TYPE_BIN:
                    errors.append(
                        ValidationIssue(
                            code="GLB_UNSUPPORTED_CHUNK_TYPE",
                            message=f"Unsupported chunk type {hex(c1_type)}; only JSON and BIN are supported.",
                            tier=ValidationLevel.TIER_1_CONTAINER,
                            offset=bytes_accounted + 4,
                        )
                    )

                if c1_len % 4 != 0:
                    errors.append(
                        ValidationIssue(
                            code="GLB_INVALID_CHUNK_ALIGNMENT",
                            message=f"BIN chunk length {c1_len} is not 4-byte aligned.",
                            tier=ValidationLevel.TIER_1_CONTAINER,
                            offset=bytes_accounted,
                        )
                    )
                if bytes_accounted + CHUNK_HEADER_SIZE + c1_len > declared_length:
                    errors.append(
                        ValidationIssue(
                            code="GLB_CHUNK_EXCEEDS_FILE_BOUNDARY",
                            message="BIN chunk extends beyond declared GLB total length.",
                            tier=ValidationLevel.TIER_1_CONTAINER,
                            offset=bytes_accounted,
                        )
                    )

                if errors:
                    return self._build_result(
                        ValidationLevel.TIER_1_CONTAINER,
                        reader.total_bytes_read,
                        errors,
                        warnings,
                        detected_glb_version=detected_glb_version,
                        json_chunk_size_bytes=json_chunk_size,
                    )

                bin_chunk_size = c1_len
                drained = await reader.drain_exact(c1_len)
                if drained < c1_len:
                    errors.append(
                        ValidationIssue(
                            code="GLB_TRUNCATED_CHUNK",
                            message=f"BIN chunk truncated: expected {c1_len} bytes, got {drained}.",
                            tier=ValidationLevel.TIER_1_CONTAINER,
                            offset=bytes_accounted + CHUNK_HEADER_SIZE,
                        )
                    )
                    return self._build_result(
                        ValidationLevel.TIER_1_CONTAINER,
                        reader.total_bytes_read,
                        errors,
                        warnings,
                        detected_glb_version=detected_glb_version,
                        json_chunk_size_bytes=json_chunk_size,
                        bin_chunk_size_bytes=bin_chunk_size,
                    )
                bytes_accounted += CHUNK_HEADER_SIZE + c1_len

            # Check for trailing bytes or extra chunks beyond Chunk 0 / Chunk 1
            remaining_probe = await reader.peek_remaining(CHUNK_HEADER_SIZE)
            if remaining_probe:
                if len(remaining_probe) == CHUNK_HEADER_SIZE and bytes_accounted < declared_length:
                    _, extra_type = struct.unpack("<II", remaining_probe)
                    if extra_type == CHUNK_TYPE_JSON:
                        code = "GLB_DUPLICATE_JSON_CHUNK"
                        msg = "Duplicate JSON chunk is not permitted."
                    elif extra_type == CHUNK_TYPE_BIN:
                        code = "GLB_DUPLICATE_BIN_CHUNK"
                        msg = "Duplicate BIN chunk is not permitted."
                    else:
                        code = "GLB_UNSUPPORTED_CHUNK_TYPE"
                        msg = f"Unsupported additional chunk type {hex(extra_type)}."
                    errors.append(
                        ValidationIssue(
                            code=code,
                            message=msg,
                            tier=ValidationLevel.TIER_1_CONTAINER,
                            offset=bytes_accounted,
                        )
                    )
                else:
                    errors.append(
                        ValidationIssue(
                            code="GLB_TRAILING_BYTES",
                            message="Unexpected trailing bytes after final GLB chunk.",
                            tier=ValidationLevel.TIER_1_CONTAINER,
                            offset=bytes_accounted,
                        )
                    )
                return self._build_result(
                    ValidationLevel.TIER_1_CONTAINER,
                    reader.total_bytes_read,
                    errors,
                    warnings,
                    detected_glb_version=detected_glb_version,
                    json_chunk_size_bytes=json_chunk_size,
                    bin_chunk_size_bytes=bin_chunk_size,
                )

            if reader.total_bytes_read != declared_length:
                errors.append(
                    ValidationIssue(
                        code="GLB_LENGTH_MISMATCH",
                        message=f"Declared length {declared_length} does not match actual size {reader.total_bytes_read}.",
                        tier=ValidationLevel.TIER_1_CONTAINER,
                        offset=8,
                    )
                )
                return self._build_result(
                    ValidationLevel.TIER_1_CONTAINER,
                    reader.total_bytes_read,
                    errors,
                    warnings,
                    detected_glb_version=detected_glb_version,
                    json_chunk_size_bytes=json_chunk_size,
                    bin_chunk_size_bytes=bin_chunk_size,
                )

        except _MaxFileSizeExceeded:
            errors.append(
                ValidationIssue(
                    code="GLB_MAX_FILE_SIZE_EXCEEDED",
                    message=f"Asset stream exceeded maximum allowed size of {self._max_file_size_bytes} bytes.",
                    tier=ValidationLevel.TIER_1_CONTAINER,
                )
            )
            return self._build_result(
                ValidationLevel.TIER_1_CONTAINER,
                reader.total_bytes_read,
                errors,
                warnings,
                detected_glb_version=detected_glb_version,
                json_chunk_size_bytes=json_chunk_size,
                bin_chunk_size_bytes=bin_chunk_size,
            )

        # --- Tier 2: glTF JSON Structural Validation ---
        assert json_bytes is not None
        return self._validate_tier2_json(
            json_bytes=json_bytes,
            file_size_bytes=reader.total_bytes_read,
            detected_glb_version=detected_glb_version,
            json_chunk_size_bytes=json_chunk_size,
            bin_chunk_size_bytes=bin_chunk_size,
            warnings=warnings,
        )

    def _validate_tier2_json(
        self,
        *,
        json_bytes: bytes,
        file_size_bytes: int,
        detected_glb_version: int | None,
        json_chunk_size_bytes: int | None,
        bin_chunk_size_bytes: int | None,
        warnings: list[ValidationIssue],
    ) -> GLBValidationResult:
        """Validate UTF-8 encoding, JSON syntax, asset metadata, and buffer consistency."""
        errors: list[ValidationIssue] = []

        try:
            json_text = json_bytes.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            errors.append(
                ValidationIssue(
                    code="GLTF_INVALID_UTF8",
                    message="JSON chunk is not valid UTF-8.",
                    tier=ValidationLevel.TIER_2_STRUCTURAL,
                )
            )
            return self._build_result(
                ValidationLevel.TIER_2_STRUCTURAL,
                file_size_bytes,
                errors,
                warnings,
                detected_glb_version=detected_glb_version,
                json_chunk_size_bytes=json_chunk_size_bytes,
                bin_chunk_size_bytes=bin_chunk_size_bytes,
            )

        try:
            manifest = json.loads(json_text)
        except json.JSONDecodeError as exc:
            errors.append(
                ValidationIssue(
                    code="GLTF_INVALID_JSON",
                    message=f"Malformed JSON in glTF chunk: {exc.msg}.",
                    tier=ValidationLevel.TIER_2_STRUCTURAL,
                )
            )
            return self._build_result(
                ValidationLevel.TIER_2_STRUCTURAL,
                file_size_bytes,
                errors,
                warnings,
                detected_glb_version=detected_glb_version,
                json_chunk_size_bytes=json_chunk_size_bytes,
                bin_chunk_size_bytes=bin_chunk_size_bytes,
            )

        if not isinstance(manifest, dict):
            errors.append(
                ValidationIssue(
                    code="GLTF_ROOT_NOT_OBJECT",
                    message="glTF JSON root must be a JSON object.",
                    tier=ValidationLevel.TIER_2_STRUCTURAL,
                )
            )
            return self._build_result(
                ValidationLevel.TIER_2_STRUCTURAL,
                file_size_bytes,
                errors,
                warnings,
                detected_glb_version=detected_glb_version,
                json_chunk_size_bytes=json_chunk_size_bytes,
                bin_chunk_size_bytes=bin_chunk_size_bytes,
            )

        asset_version: str | None = None
        asset_min_version: str | None = None
        generator: str | None = None

        asset = manifest.get("asset")
        if asset is None:
            errors.append(
                ValidationIssue(
                    code="GLTF_MISSING_ASSET",
                    message="glTF manifest is missing required 'asset' object.",
                    tier=ValidationLevel.TIER_2_STRUCTURAL,
                    field="asset",
                )
            )
        elif not isinstance(asset, dict):
            errors.append(
                ValidationIssue(
                    code="GLTF_INVALID_ASSET_TYPE",
                    message="'asset' field must be a JSON object.",
                    tier=ValidationLevel.TIER_2_STRUCTURAL,
                    field="asset",
                )
            )
        else:
            raw_version = asset.get("version")
            if raw_version is None:
                errors.append(
                    ValidationIssue(
                        code="GLTF_MISSING_ASSET_VERSION",
                        message="'asset.version' is required.",
                        tier=ValidationLevel.TIER_2_STRUCTURAL,
                        field="asset.version",
                    )
                )
            elif not isinstance(raw_version, str):
                errors.append(
                    ValidationIssue(
                        code="GLTF_INVALID_ASSET_VERSION",
                        message="'asset.version' must be a string.",
                        tier=ValidationLevel.TIER_2_STRUCTURAL,
                        field="asset.version",
                    )
                )
            else:
                asset_version = raw_version
                parsed_ver = _parse_major_minor(raw_version)
                if parsed_ver != (2, 0):
                    errors.append(
                        ValidationIssue(
                            code="GLTF_UNSUPPORTED_ASSET_VERSION",
                            message=f"Unsupported glTF asset.version '{raw_version}'; expected '2.0'.",
                            tier=ValidationLevel.TIER_2_STRUCTURAL,
                            field="asset.version",
                        )
                    )

            raw_min_ver = asset.get("minVersion")
            if raw_min_ver is not None:
                if not isinstance(raw_min_ver, str):
                    errors.append(
                        ValidationIssue(
                            code="GLTF_INVALID_MIN_VERSION",
                            message="'asset.minVersion' must be a version string.",
                            tier=ValidationLevel.TIER_2_STRUCTURAL,
                            field="asset.minVersion",
                        )
                    )
                else:
                    asset_min_version = raw_min_ver
                    parsed_min = _parse_major_minor(raw_min_ver)
                    if parsed_min is None:
                        errors.append(
                            ValidationIssue(
                                code="GLTF_INVALID_MIN_VERSION",
                                message=f"Invalid 'asset.minVersion' format: '{raw_min_ver}'.",
                                tier=ValidationLevel.TIER_2_STRUCTURAL,
                                field="asset.minVersion",
                            )
                        )
                    elif parsed_min > (2, 0):
                        errors.append(
                            ValidationIssue(
                                code="GLTF_UNSUPPORTED_MIN_VERSION",
                                message=f"asset.minVersion '{raw_min_ver}' exceeds supported glTF 2.0.",
                                tier=ValidationLevel.TIER_2_STRUCTURAL,
                                field="asset.minVersion",
                            )
                        )

            raw_generator = asset.get("generator")
            if isinstance(raw_generator, str):
                generator = raw_generator

        # Structural array/scalar type checks for documented glTF subset
        for array_field in ("scenes", "nodes", "meshes"):
            val = manifest.get(array_field)
            if val is not None:
                if not isinstance(val, list) or not all(isinstance(x, dict) for x in val):
                    errors.append(
                        ValidationIssue(
                            code="GLTF_INVALID_FIELD_TYPE",
                            message=f"'{array_field}' must be an array of JSON objects.",
                            tier=ValidationLevel.TIER_2_STRUCTURAL,
                            field=array_field,
                        )
                    )

        scene_idx = manifest.get("scene")
        if scene_idx is not None:
            if isinstance(scene_idx, bool) or not isinstance(scene_idx, int) or scene_idx < 0:
                errors.append(
                    ValidationIssue(
                        code="GLTF_INVALID_FIELD_TYPE",
                        message="'scene' must be a non-negative integer.",
                        tier=ValidationLevel.TIER_2_STRUCTURAL,
                        field="scene",
                    )
                )

        # Buffers validation against GLB BIN chunk
        buffers = manifest.get("buffers")
        if buffers is not None:
            if not isinstance(buffers, list) or not all(isinstance(b, dict) for b in buffers):
                errors.append(
                    ValidationIssue(
                        code="GLTF_INVALID_BUFFER_DECLARATION",
                        message="'buffers' must be an array of buffer objects.",
                        tier=ValidationLevel.TIER_2_STRUCTURAL,
                        field="buffers",
                    )
                )
            else:
                for idx, buf in enumerate(buffers):
                    byte_len = buf.get("byteLength")
                    if isinstance(byte_len, bool) or not isinstance(byte_len, int) or byte_len < 0:
                        errors.append(
                            ValidationIssue(
                                code="GLTF_INVALID_BUFFER_DECLARATION",
                                message=f"buffers[{idx}].byteLength must be a non-negative integer.",
                                tier=ValidationLevel.TIER_2_STRUCTURAL,
                                field=f"buffers[{idx}].byteLength",
                            )
                        )
                        continue
                    if idx == 0 and "uri" not in buf:
                        if bin_chunk_size_bytes is None:
                            errors.append(
                                ValidationIssue(
                                    code="GLTF_BIN_CHUNK_MISSING",
                                    message="buffers[0] references GLB BIN chunk, but no BIN chunk exists.",
                                    tier=ValidationLevel.TIER_2_STRUCTURAL,
                                    field="buffers[0]",
                                )
                            )
                        elif byte_len > bin_chunk_size_bytes:
                            errors.append(
                                ValidationIssue(
                                    code="GLTF_BIN_LENGTH_MISMATCH",
                                    message=f"buffers[0].byteLength ({byte_len}) exceeds GLB BIN chunk size ({bin_chunk_size_bytes}).",
                                    tier=ValidationLevel.TIER_2_STRUCTURAL,
                                    field="buffers[0].byteLength",
                                )
                            )
                        elif (bin_chunk_size_bytes - byte_len) > 3:
                            warnings.append(
                                ValidationIssue(
                                    code="GLTF_BIN_PADDING_EXCESS",
                                    message=f"GLB BIN chunk ({bin_chunk_size_bytes}B) has more than 3 padding bytes over buffers[0].byteLength ({byte_len}B).",
                                    tier=ValidationLevel.TIER_2_STRUCTURAL,
                                    field="buffers[0].byteLength",
                                )
                            )
        elif bin_chunk_size_bytes is not None and bin_chunk_size_bytes > 0:
            warnings.append(
                ValidationIssue(
                    code="GLTF_UNUSED_BIN_CHUNK",
                    message="GLB contains a BIN chunk, but glTF JSON declares no 'buffers'.",
                    tier=ValidationLevel.TIER_2_STRUCTURAL,
                    field="buffers",
                )
            )

        return self._build_result(
            ValidationLevel.TIER_2_STRUCTURAL,
            file_size_bytes,
            errors,
            warnings,
            detected_glb_version=detected_glb_version,
            json_chunk_size_bytes=json_chunk_size_bytes,
            bin_chunk_size_bytes=bin_chunk_size_bytes,
            asset_version=asset_version,
            asset_min_version=asset_min_version,
            generator=generator,
        )

    @staticmethod
    def _build_result(
        level: ValidationLevel,
        file_size_bytes: int,
        errors: list[ValidationIssue],
        warnings: list[ValidationIssue],
        *,
        detected_glb_version: int | None = None,
        json_chunk_size_bytes: int | None = None,
        bin_chunk_size_bytes: int | None = None,
        asset_version: str | None = None,
        asset_min_version: str | None = None,
        generator: str | None = None,
    ) -> GLBValidationResult:
        return GLBValidationResult(
            valid=len(errors) == 0,
            validation_level=level,
            detected_glb_version=detected_glb_version,
            file_size_bytes=file_size_bytes,
            json_chunk_size_bytes=json_chunk_size_bytes,
            bin_chunk_size_bytes=bin_chunk_size_bytes,
            asset_version=asset_version,
            asset_min_version=asset_min_version,
            generator=generator,
            errors=tuple(errors),
            warnings=tuple(warnings),
        )
