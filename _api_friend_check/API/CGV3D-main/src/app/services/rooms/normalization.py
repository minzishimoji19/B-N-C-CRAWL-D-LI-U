"""Deterministic, Unicode-aware CGV room label normalization engine.

CRITICAL INVARIANTS:
- Pure, stateless, deterministic, and idempotent.
- Never performs SQL queries or external network calls.
- Never overwrites raw upstream labels.
- Preserves identity-bearing technical/premium room suffixes (IMAX, Gold Class, Atmos, 4DX, etc.)
  as well as any unknown suffixes so distinct physical rooms never collapse into one key.
- Normalized keys are strictly for candidate lookup and NEVER establish physical room identity alone.
"""

from __future__ import annotations

import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field

# Control / invisible formatting characters that may corrupt upstream labels.
_ZERO_WIDTH_CHARS = frozenset({
    "\u200b",  # ZERO WIDTH SPACE
    "\u200c",  # ZERO WIDTH NON-JOINER
    "\u200d",  # ZERO WIDTH JOINER
    "\ufeff",  # ZERO WIDTH NO-BREAK SPACE / BOM
    "\u2060",  # WORD JOINER
})

_WHITESPACE_RE = re.compile(r"\s+")

# Match apostrophe variants in branded names like "L'amour" / "L’amour" before tokenization.
_LAMOUR_RE = re.compile(r"\bl['’`´]amour\b")

# Token separator: any non-alphanumeric Unicode character (after preserving known contractions).
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

# Split attached ordinary prefixes from digits, e.g. "cinema01" -> "cinema 01", "phong1" -> "phong 1".
# Intentionally does NOT split technical tokens like "4dx", "2d", "3d", "screenx".
_ATTACHED_PREFIX_DIGIT_RE = re.compile(
    r"^(phong|rap|room|cinema|screen|hall|auditorium)0*([1-9][0-9]*)$"
)

# Ordinary room prefix sequences (longest match first) that, when immediately followed by
# a positive integer room number, canonicalize to the candidate prefix "room-num-<n>".
_ORDINARY_ROOM_PREFIXES: tuple[tuple[str, ...], ...] = (
    ("phong", "chieu", "so"),
    ("rap", "chieu", "so"),
    ("phong", "chieu"),
    ("phong", "so"),
    ("rap", "chieu"),
    ("rap", "so"),
    ("room", "num"),
    ("room", "no"),
    ("cinema", "no"),
    ("screen", "no"),
    ("hall", "no"),
    ("auditorium", "no"),
    ("phong",),
    ("rap",),
    ("room",),
    ("cinema",),
    ("screen",),
    ("hall",),
    ("auditorium",),
)

# Multi-word recognized technical/premium room identifiers (longest match first).
_MULTI_WORD_TECH_IDENTIFIERS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("cine", "living", "room"), "cine-living-room"),
    (("gold", "class"), "gold-class"),
    (("sweet", "box"), "sweetbox"),
    (("cine", "foret"), "cine-foret"),
    (("cine", "suite"), "cine-suite"),
    (("ultra", "4dx"), "ultra-4dx"),
    (("l", "amour"), "lamour"),
)

# Single-word recognized technical/premium room identifiers mapped to canonical form.
_SINGLE_WORD_TECH_IDENTIFIERS: dict[str, str] = {
    "imax": "imax",
    "starium": "starium",
    "goldclass": "gold-class",
    "laser": "laser",
    "atmos": "atmos",
    "4dx": "4dx",
    "screenx": "screenx",
    "dolby": "dolby",
    "lamour": "lamour",
    "sweetbox": "sweetbox",
    "spherex": "spherex",
    "tempur": "tempur",
    "premium": "premium",
    "onyx": "onyx",
    "velvet": "velvet",
}


class RoomLabelNormalizationResult(BaseModel):
    """Typed, immutable output of the CGV room label normalization engine."""

    model_config = ConfigDict(frozen=True)

    raw_label: str
    unicode_normalized_label: str
    normalized_key: str
    tokens: tuple[str, ...] = Field(default_factory=tuple)
    room_number: int | None = None
    technical_identifiers: tuple[str, ...] = Field(default_factory=tuple)
    normalization_warnings: tuple[str, ...] = Field(default_factory=tuple)
    is_valid: bool = True


def _sanitize_unicode(raw: str) -> tuple[str, list[str]]:
    """Sanitize control characters, zero-width chars, and lone surrogates safely."""
    warnings: list[str] = []
    cleaned_chars: list[str] = []
    had_surrogate = False
    had_control = False
    had_zero_width = False

    for ch in raw:
        code = ord(ch)
        if 0xD800 <= code <= 0xDFFF:
            had_surrogate = True
            continue
        if ch in _ZERO_WIDTH_CHARS:
            had_zero_width = True
            continue
        cat = unicodedata.category(ch)
        if cat == "Cc" and ch not in ("\t", "\n", "\r"):
            had_control = True
            continue
        cleaned_chars.append(ch)

    if had_surrogate:
        warnings.append("MALFORMED_UNICODE_SURROGATE_REMOVED")
    if had_control:
        warnings.append("CONTROL_CHARACTER_REMOVED")
    if had_zero_width:
        warnings.append("ZERO_WIDTH_CHARACTER_REMOVED")

    return "".join(cleaned_chars), warnings


def _strip_vietnamese_diacritics(text: str) -> str:
    """Convert Vietnamese text (already NFKC + casefolded) to ASCII-folded base letters.

    Explicitly maps Vietnamese 'đ' (U+0111) to 'd' before NFD combining-mark removal,
    since Unicode NFD does not decompose 'đ'.
    """
    mapped = text.replace("đ", "d")
    decomposed = unicodedata.normalize("NFD", mapped)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _extract_tokens(ascii_folded: str) -> list[str]:
    """Tokenize folded string conservatively while preserving contractions and splitting attached prefixes."""
    preserved = _LAMOUR_RE.sub("lamour", ascii_folded)
    raw_tokens = [tok for tok in _NON_ALNUM_RE.split(preserved) if tok]

    expanded: list[str] = []
    for tok in raw_tokens:
        match = _ATTACHED_PREFIX_DIGIT_RE.match(tok)
        if match:
            expanded.append(match.group(1))
            expanded.append(match.group(2))
        else:
            expanded.append(tok)
    return expanded


def _collapse_technical_phrases(tokens: list[str]) -> tuple[list[str], tuple[str, ...]]:
    """Collapse multi-word technical identifiers and collect all recognized technical identifiers."""
    merged: list[str] = []
    tech_ids: list[str] = []
    idx = 0
    total = len(tokens)

    while idx < total:
        matched_phrase = False
        for phrase, canonical in _MULTI_WORD_TECH_IDENTIFIERS:
            plen = len(phrase)
            if idx + plen <= total and tuple(tokens[idx : idx + plen]) == phrase:
                merged.append(canonical)
                if canonical not in tech_ids:
                    tech_ids.append(canonical)
                idx += plen
                matched_phrase = True
                break
        if matched_phrase:
            continue

        tok = tokens[idx]
        if tok in _SINGLE_WORD_TECH_IDENTIFIERS:
            canonical = _SINGLE_WORD_TECH_IDENTIFIERS[tok]
            merged.append(canonical)
            if canonical not in tech_ids:
                tech_ids.append(canonical)
        else:
            merged.append(tok)
        idx += 1

    return merged, tuple(tech_ids)


def _canonicalize_number_token(tok: str) -> int | None:
    """Return positive integer if token is strictly digits representing a room number >= 1."""
    if not tok.isdigit():
        return None
    val = int(tok)
    return val if val > 0 else None


def normalize_cgv_room_label(raw_label: str | None) -> RoomLabelNormalizationResult:
    """Deterministically normalize a raw CGV room label for candidate lookup.

    Steps:
    1. Handle None / empty / whitespace-only inputs safely without raising.
    2. Sanitize malformed surrogates, control characters, and zero-width characters.
    3. Apply Unicode NFKC normalization, strip/collapse whitespace, and casefold.
    4. Fold Vietnamese diacritics (including 'đ'/'Đ' -> 'd').
    5. Tokenize conservatively and detect recognized technical/premium identifiers.
    6. Canonicalize leading ordinary room prefixes + positive room number to 'room-num-<n>',
       while strictly preserving all technical identifiers and unknown suffixes.
    """
    if raw_label is None:
        return RoomLabelNormalizationResult(
            raw_label="",
            unicode_normalized_label="",
            normalized_key="",
            tokens=(),
            room_number=None,
            technical_identifiers=(),
            normalization_warnings=("NULL_LABEL",),
            is_valid=False,
        )

    if not isinstance(raw_label, str):
        return RoomLabelNormalizationResult(
            raw_label=str(raw_label),
            unicode_normalized_label="",
            normalized_key="",
            tokens=(),
            room_number=None,
            technical_identifiers=(),
            normalization_warnings=("NON_STRING_LABEL",),
            is_valid=False,
        )

    sanitized, warnings = _sanitize_unicode(raw_label)
    nfkc = unicodedata.normalize("NFKC", sanitized)
    collapsed = _WHITESPACE_RE.sub(" ", nfkc.strip())
    unicode_normalized = collapsed.casefold()

    if not unicode_normalized:
        warnings.append("EMPTY_LABEL")
        return RoomLabelNormalizationResult(
            raw_label=raw_label,
            unicode_normalized_label="",
            normalized_key="",
            tokens=(),
            room_number=None,
            technical_identifiers=(),
            normalization_warnings=tuple(warnings),
            is_valid=False,
        )

    ascii_folded = _strip_vietnamese_diacritics(unicode_normalized)
    raw_tokens = _extract_tokens(ascii_folded)

    if not raw_tokens:
        warnings.append("NO_ALPHANUMERIC_TOKENS")
        return RoomLabelNormalizationResult(
            raw_label=raw_label,
            unicode_normalized_label=unicode_normalized,
            normalized_key="",
            tokens=(),
            room_number=None,
            technical_identifiers=(),
            normalization_warnings=tuple(warnings),
            is_valid=False,
        )

    merged_tokens, tech_ids = _collapse_technical_phrases(raw_tokens)

    # Check if tokens begin with an ordinary room prefix followed by a positive integer room number.
    room_number: int | None = None
    key_parts: list[str] = []
    matched_prefix_len = 0

    for prefix in _ORDINARY_ROOM_PREFIXES:
        plen = len(prefix)
        if len(merged_tokens) > plen and tuple(merged_tokens[:plen]) == prefix:
            candidate_num = _canonicalize_number_token(merged_tokens[plen])
            if candidate_num is not None:
                room_number = candidate_num
                matched_prefix_len = plen + 1
                key_parts.append(f"room-num-{room_number}")
                break

    if matched_prefix_len > 0:
        # Preserve ALL remaining tokens (technical identifiers AND unknown suffixes).
        for tok in merged_tokens[matched_prefix_len:]:
            num_val = _canonicalize_number_token(tok)
            key_parts.append(str(num_val) if num_val is not None else tok)
    else:
        # No ordinary room prefix + number at start; preserve all tokens, canonicalizing leading zeros
        # on standalone positive numeric tokens and detecting room_number if unambiguous.
        numeric_candidates: list[int] = []
        for tok in merged_tokens:
            num_val = _canonicalize_number_token(tok)
            if num_val is not None:
                numeric_candidates.append(num_val)
                key_parts.append(str(num_val))
            else:
                if tok.isdigit() and int(tok) == 0:
                    warnings.append("NON_POSITIVE_NUMBER_TOKEN")
                key_parts.append(tok)
        if len(numeric_candidates) == 1:
            room_number = numeric_candidates[0]

    normalized_key = "-".join(key_parts)

    return RoomLabelNormalizationResult(
        raw_label=raw_label,
        unicode_normalized_label=unicode_normalized,
        normalized_key=normalized_key,
        tokens=tuple(merged_tokens),
        room_number=room_number,
        technical_identifiers=tech_ids,
        normalization_warnings=tuple(warnings),
        is_valid=True,
    )
