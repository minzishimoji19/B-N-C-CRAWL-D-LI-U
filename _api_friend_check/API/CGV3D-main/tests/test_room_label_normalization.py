"""Comprehensive unit tests for the CGV room label normalization engine (Sprint 1B.3.2)."""

import pytest
from pydantic import ValidationError

from app.services.rooms.normalization import (
    RoomLabelNormalizationResult,
    normalize_cgv_room_label,
)


class TestUnicodeAndVietnameseNormalization:
    """Verify NFKC, casefolding, whitespace collapsing, Vietnamese diacritics, and đ/Đ."""

    def test_vietnamese_diacritics_and_d_stroke(self) -> None:
        res_lower = normalize_cgv_room_label("phòng đặc biệt 01")
        res_upper = normalize_cgv_room_label("PHÒNG ĐẶC BIỆT 01")
        assert res_lower.is_valid is True
        assert res_upper.is_valid is True
        assert res_lower.normalized_key == res_upper.normalized_key
        assert "dac" in res_lower.tokens
        assert "biet" in res_lower.tokens
        # Preserves raw labels verbatim
        assert res_lower.raw_label == "phòng đặc biệt 01"
        assert res_upper.raw_label == "PHÒNG ĐẶC BIỆT 01"

    def test_d_stroke_explicitly_folded(self) -> None:
        res = normalize_cgv_room_label("Độc Quyền đ1")
        assert res.is_valid is True
        assert res.normalized_key == "doc-quyen-d1"
        assert "đ" not in res.normalized_key
        assert "Đ" not in res.normalized_key

    def test_nfkc_full_width_characters(self) -> None:
        res_fw = normalize_cgv_room_label("Ｃｉｎｅｍａ　０１")
        res_ascii = normalize_cgv_room_label("Cinema 01")
        assert res_fw.is_valid is True
        assert res_fw.normalized_key == res_ascii.normalized_key == "room-num-1"
        assert res_fw.room_number == 1
        assert res_fw.unicode_normalized_label == "cinema 01"

    def test_nfkc_full_width_with_imax(self) -> None:
        res = normalize_cgv_room_label("Ｒｏｏｍ　０２　ＩＭＡＸ")
        assert res.is_valid is True
        assert res.normalized_key == "room-num-2-imax"
        assert res.room_number == 2
        assert res.technical_identifiers == ("imax",)

    def test_mixed_case_and_whitespace_collapsing(self) -> None:
        res1 = normalize_cgv_room_label("   cInEmA    01   ")
        res2 = normalize_cgv_room_label("\tPhòng\u00a0\u00a001\n")
        assert res1.normalized_key == "room-num-1"
        assert res2.normalized_key == "room-num-1"
        assert res1.raw_label == "   cInEmA    01   "


class TestOrdinaryPrefixAndRoomNumberNormalization:
    """Verify ordinary room prefixes produce common candidate keys."""

    @pytest.mark.parametrize(
        "label",
        [
            "Phòng 01",
            "Phòng số 01",
            "PHÒNG 01",
            "Phòng chiếu 01",
            "Phòng chiếu số 1",
            "Rạp 01",
            "Room 01",
            "Room 1",
            "Cinema 01",
            "Cinema 1",
            "Screen 01",
            "Screen 1",
            "Cinema01",
            "Room1",
        ],
    )
    def test_equivalent_ordinary_room_prefixes_map_to_room_num_1(self, label: str) -> None:
        res = normalize_cgv_room_label(label)
        assert res.is_valid is True
        assert res.room_number == 1
        assert res.normalized_key == "room-num-1"
        assert res.technical_identifiers == ()

    def test_multi_digit_room_number(self) -> None:
        res = normalize_cgv_room_label("Phòng số 012")
        assert res.room_number == 12
        assert res.normalized_key == "room-num-12"


class TestTechnicalSuffixPreservation:
    """Verify identity-bearing technical/premium and unknown suffixes are NEVER stripped."""

    def test_imax_distinguishable_from_standard(self) -> None:
        std = normalize_cgv_room_label("Cinema 1")
        imax = normalize_cgv_room_label("Cinema 1 IMAX")
        assert std.normalized_key == "room-num-1"
        assert imax.normalized_key == "room-num-1-imax"
        assert std.normalized_key != imax.normalized_key
        assert imax.technical_identifiers == ("imax",)
        assert imax.room_number == 1

    def test_gold_class_distinguishable_from_standard(self) -> None:
        std = normalize_cgv_room_label("Room 2")
        gc = normalize_cgv_room_label("Room 2 Gold Class")
        assert std.normalized_key == "room-num-2"
        assert gc.normalized_key == "room-num-2-gold-class"
        assert std.normalized_key != gc.normalized_key
        assert gc.technical_identifiers == ("gold-class",)
        assert gc.room_number == 2

    def test_atmos_distinguishable_from_standard(self) -> None:
        std = normalize_cgv_room_label("Phòng 01")
        atmos = normalize_cgv_room_label("Phòng 01 Atmos")
        assert std.normalized_key == "room-num-1"
        assert atmos.normalized_key == "room-num-1-atmos"
        assert std.normalized_key != atmos.normalized_key
        assert atmos.technical_identifiers == ("atmos",)

    def test_starium_4dx_screenx_dolby_laser_preserved(self) -> None:
        starium = normalize_cgv_room_label("Cinema 1 Starium Laser")
        assert starium.normalized_key == "room-num-1-starium-laser"
        assert starium.technical_identifiers == ("starium", "laser")

        four_dx = normalize_cgv_room_label("Cinema 3 4DX")
        assert four_dx.normalized_key == "room-num-3-4dx"
        assert four_dx.technical_identifiers == ("4dx",)

        screenx = normalize_cgv_room_label("Screen 4 ScreenX")
        assert screenx.normalized_key == "room-num-4-screenx"
        assert screenx.technical_identifiers == ("screenx",)

        dolby = normalize_cgv_room_label("Room 5 Dolby Atmos")
        assert dolby.normalized_key == "room-num-5-dolby-atmos"
        assert dolby.technical_identifiers == ("dolby", "atmos")

    def test_lamour_apostrophe_variants(self) -> None:
        a = normalize_cgv_room_label("L'amour")
        b = normalize_cgv_room_label("L’Amour")
        assert a.normalized_key == b.normalized_key == "lamour"
        assert a.technical_identifiers == ("lamour",)

    def test_unknown_suffixes_are_preserved(self) -> None:
        base = normalize_cgv_room_label("Cinema 1")
        plat = normalize_cgv_room_label("Cinema 1 Platinum")
        sky = normalize_cgv_room_label("Room 1 SkyDeck")
        paren = normalize_cgv_room_label("Phòng 01 (Đặc Biệt)")

        assert plat.normalized_key == "room-num-1-platinum"
        assert sky.normalized_key == "room-num-1-skydeck"
        assert paren.normalized_key == "room-num-1-dac-biet"
        assert len({base.normalized_key, plat.normalized_key, sky.normalized_key, paren.normalized_key}) == 4


class TestEmptyMalformedIdempotencyAndImmutability:
    """Verify edge cases, safety, determinism, idempotency, and immutability."""

    @pytest.mark.parametrize("bad_input", [None, "", "   ", "\t\n\u00a0"])
    def test_empty_and_null_labels_return_invalid_result(self, bad_input: str | None) -> None:
        res = normalize_cgv_room_label(bad_input)
        assert res.is_valid is False
        assert res.normalized_key == ""
        assert res.tokens == ()
        assert res.room_number is None
        assert len(res.normalization_warnings) >= 1

    def test_punctuation_only_label_returns_invalid_result(self) -> None:
        res = normalize_cgv_room_label(" --- () / ")
        assert res.is_valid is False
        assert res.normalized_key == ""
        assert "NO_ALPHANUMERIC_TOKENS" in res.normalization_warnings

    def test_malformed_unicode_surrogate_and_control_chars_do_not_crash(self) -> None:
        res = normalize_cgv_room_label("Cinema\u200b 01\x00\ud800")
        assert res.is_valid is True
        assert res.normalized_key == "room-num-1"
        assert "ZERO_WIDTH_CHARACTER_REMOVED" in res.normalization_warnings
        assert "CONTROL_CHARACTER_REMOVED" in res.normalization_warnings
        assert "MALFORMED_UNICODE_SURROGATE_REMOVED" in res.normalization_warnings

    @pytest.mark.parametrize(
        "label",
        [
            "Phòng 01",
            "Cinema 1 IMAX",
            "Room 2 Gold Class",
            "Phòng 01 Atmos",
            "Cinema 3 4DX",
            "Cinema 4 ScreenX",
            "Cinema 1 Platinum",
            "Gold Class",
            "L'amour",
            "IMAX Laser",
            "ĐẶC BIỆT 01",
        ],
    )
    def test_determinism_and_idempotency(self, label: str) -> None:
        first = normalize_cgv_room_label(label)
        second = normalize_cgv_room_label(label)
        assert first == second

        # Normalizing the already-normalized key must preserve its normalized_key and room_number
        renormalized = normalize_cgv_room_label(first.normalized_key)
        assert renormalized.is_valid is True
        assert renormalized.normalized_key == first.normalized_key
        assert renormalized.room_number == first.room_number
        assert renormalized.technical_identifiers == first.technical_identifiers

    def test_result_is_immutable(self) -> None:
        res = normalize_cgv_room_label("Cinema 1")
        assert isinstance(res, RoomLabelNormalizationResult)
        with pytest.raises(ValidationError):
            res.normalized_key = "mutated"  # type: ignore[misc]
