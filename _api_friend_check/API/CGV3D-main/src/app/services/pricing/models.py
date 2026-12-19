"""Typed pricing configuration and output models."""

from datetime import datetime, timezone
from enum import Enum
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, GetCoreSchemaHandler, field_validator, model_validator
from pydantic_core import core_schema

from app.integrations.cgv.normalized_models import (
    NormalizedSeatStatus,
    NormalizedSeatType,
    SeatIdentitySource,
)


class PricingModel(str, Enum):
    """Supported pricing calculation model."""

    DELTA = "DELTA"
    CGV_BASELINE = "CGV_BASELINE"


REQUIRED_SEAT_TYPES: tuple[NormalizedSeatType, ...] = (
    NormalizedSeatType.STANDARD,
    NormalizedSeatType.VIP,
    NormalizedSeatType.SWEET_BOX,
)


def _require_strict_int(value: Any, field_name: str) -> int:
    """Validate that a monetary value is a true Python int and not a bool or float."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            f"{field_name} must be a strict integer VND value (got {type(value).__name__})."
        )
    return value


class FrozenDict(dict[str, int]):
    """Immutable dictionary ensuring applied deltas cannot be mutated after creation."""

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        dict_schema = handler.generate_schema(dict[str, int])
        return core_schema.chain_schema([
            dict_schema,
            core_schema.no_info_plain_validator_function(cls),
        ])

    def __setitem__(self, key: str, value: int) -> None:
        raise TypeError("FrozenDict is immutable; item assignment is forbidden.")

    def __delitem__(self, key: str) -> None:
        raise TypeError("FrozenDict is immutable; item deletion is forbidden.")

    def pop(self, *args: Any, **kwargs: Any) -> Any:
        raise TypeError("FrozenDict is immutable; pop() is forbidden.")

    def update(self, *args: Any, **kwargs: Any) -> None:
        raise TypeError("FrozenDict is immutable; update() is forbidden.")

    def clear(self) -> None:
        raise TypeError("FrozenDict is immutable; clear() is forbidden.")

    def setdefault(self, *args: Any, **kwargs: Any) -> Any:
        raise TypeError("FrozenDict is immutable; setdefault() is forbidden.")


class PricingConfig(BaseModel):
    """Immutable configuration snapshot for a single global pricing version."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pricing_version: int
    pricing_model: PricingModel = PricingModel.DELTA
    currency: str = "VND"
    standard_delta_vnd: int
    vip_delta_vnd: int
    sweet_box_delta_vnd: int
    effective_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    is_active: bool = True
    description: str | None = None

    @model_validator(mode="before")
    @classmethod
    def unpack_deltas_mapping(cls, data: Any) -> Any:
        """Allow initialization via a `deltas` mapping or explicit `*_delta_vnd` fields."""
        if not isinstance(data, dict):
            return data

        raw = dict(data)
        if "deltas" in raw:
            deltas_map = raw.pop("deltas")
            if not isinstance(deltas_map, dict):
                raise ValueError("deltas must be a mapping of seat types to integer VND values.")

            normalized_map: dict[NormalizedSeatType, Any] = {}
            for key, val in deltas_map.items():
                if isinstance(key, NormalizedSeatType):
                    stype = key
                elif isinstance(key, str):
                    try:
                        stype = NormalizedSeatType(key.strip().upper())
                    except ValueError as exc:
                        raise ValueError(f"Unsupported seat type in deltas: {key!r}.") from exc
                else:
                    raise ValueError(f"Invalid seat type key in deltas: {key!r}.")

                if stype == NormalizedSeatType.UNKNOWN:
                    raise ValueError("Cannot configure a delta for UNKNOWN seat type.")
                normalized_map[stype] = val

            for req_type in REQUIRED_SEAT_TYPES:
                if req_type not in normalized_map:
                    raise ValueError(f"Missing required delta for seat type {req_type.value}.")

            field_by_type = {
                NormalizedSeatType.STANDARD: "standard_delta_vnd",
                NormalizedSeatType.VIP: "vip_delta_vnd",
                NormalizedSeatType.SWEET_BOX: "sweet_box_delta_vnd",
            }
            for stype, fname in field_by_type.items():
                if fname in raw and raw[fname] != normalized_map[stype]:
                    raise ValueError(f"Contradictory values provided for {fname} and deltas[{stype.value}].")
                raw[fname] = normalized_map[stype]

        return raw

    @field_validator("pricing_version", mode="before")
    @classmethod
    def validate_pricing_version(cls, value: Any) -> int:
        """Require a strict positive integer version (int >= 1)."""
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(
                f"pricing_version must be a strict positive integer (got {type(value).__name__})."
            )
        if value < 1:
            raise ValueError("pricing_version must be >= 1.")
        return value

    @field_validator("pricing_model", mode="before")
    @classmethod
    def validate_pricing_model(cls, value: Any) -> PricingModel:
        """Ensure only the approved DELTA pricing model is used."""
        if isinstance(value, PricingModel):
            return value
        if isinstance(value, str) and value == PricingModel.DELTA.value:
            return PricingModel.DELTA
        raise ValueError("Unsupported pricing_model; only 'DELTA' is supported.")

    @field_validator("currency", mode="before")
    @classmethod
    def validate_currency(cls, value: Any) -> str:
        """Ensure currency is strictly 'VND'."""
        if not isinstance(value, str) or value != "VND":
            raise ValueError("Unsupported currency; only 'VND' is supported.")
        return value

    @field_validator(
        "standard_delta_vnd",
        "vip_delta_vnd",
        "sweet_box_delta_vnd",
        mode="before",
    )
    @classmethod
    def validate_delta_integers(cls, value: Any, info: Any) -> int:
        """Enforce strict integer VND values and reject booleans/floats/strings."""
        return _require_strict_int(value, str(info.field_name))

    @field_validator("effective_at")
    @classmethod
    def ensure_timezone_aware(cls, value: datetime) -> datetime:
        """Ensure effective_at is timezone-aware UTC."""
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    @property
    def deltas(self) -> MappingProxyType[NormalizedSeatType, int]:
        """Return immutable mapping proxy of configured seat-type deltas."""
        return MappingProxyType({
            NormalizedSeatType.STANDARD: self.standard_delta_vnd,
            NormalizedSeatType.VIP: self.vip_delta_vnd,
            NormalizedSeatType.SWEET_BOX: self.sweet_box_delta_vnd,
        })

    @property
    def applied_deltas_dict(self) -> dict[str, int]:
        """Return string-keyed delta snapshot for serialization and reproducibility."""
        return {
            NormalizedSeatType.STANDARD.value: self.standard_delta_vnd,
            NormalizedSeatType.VIP.value: self.vip_delta_vnd,
            NormalizedSeatType.SWEET_BOX.value: self.sweet_box_delta_vnd,
        }

    def get_delta_for_seat_type(
        self, seat_type: NormalizedSeatType | None
    ) -> int | None:
        """Return configured delta for known seat types, or None for UNKNOWN/None."""
        if seat_type is None or seat_type == NormalizedSeatType.UNKNOWN:
            return None
        return self.deltas.get(seat_type)


class PricingWarning(BaseModel):
    """Machine-readable warning emitted during seat-map pricing calculation."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    seat_id: str | None = None
    row_label: str | None = None
    column: int | None = None
    couple_code: str | None = None


class PricedSeat(BaseModel):
    """Individual seat pricing result preserving source layout and original price."""

    model_config = ConfigDict(frozen=True)

    seat_id: str | None
    identity_source: SeatIdentitySource | None = None
    is_valid_seat: bool = True
    source_seat_id: str | None = None
    area_code: str | None = None
    area_number: str | None = None
    row: str
    column: int
    source_order: int
    seat_type: NormalizedSeatType | None
    source_seat_type: str | None = None
    seat_status: NormalizedSeatStatus
    source_status: str | None = None
    is_priced: bool
    is_selectable: bool
    original_price: int | None
    real_price: int | None = None
    source_price: int | None = None
    source_real_price: int | None = None
    applicable_delta: int | None
    selling_price: int | None
    currency: str
    pricing_version: int | None = None
    pricing_model: PricingModel = PricingModel.CGV_BASELINE
    pricing_calculated_at: datetime
    couple_code: str | None = None
    combo: int | None = None
    color_hex: str | None = None


class PricedSweetBoxPair(BaseModel):
    """Aggregate pricing representation for a verified two-seat Sweet Box pair."""

    model_config = ConfigDict(frozen=True)

    couple_code: str
    seat_ids: tuple[str, str]
    original_pair_price: int
    pair_delta: int | None = None
    selling_pair_price: int | None = None
    currency: str
    pricing_version: int | None = None
    pricing_model: PricingModel = PricingModel.CGV_BASELINE
    pricing_calculated_at: datetime


class PricingDiagnostics(BaseModel):
    """Structured diagnostics derived from a seat-map pricing calculation."""

    model_config = ConfigDict(frozen=True)

    total_seats: int = 0
    priced_seats: int = 0
    unpriced_seats: int = 0
    available_seats: int = 0
    sold_seats: int = 0
    unknown_status_seats: int = 0
    unknown_type_seats: int = 0
    missing_original_price_seats: int = 0
    invalid_negative_price_seats: int = 0
    sweet_box_seats: int = 0
    valid_sweet_box_pairs: int = 0
    incomplete_sweet_box_pairs: int = 0


class PricingResult(BaseModel):
    """Complete, self-contained, historically reproducible pricing output for a seat map."""

    model_config = ConfigDict(frozen=True)

    cinema_id: str
    session_id: str
    show_date: str
    pricing_version: int | None = None
    pricing_model: PricingModel = PricingModel.CGV_BASELINE
    currency: str
    pricing_calculated_at: datetime
    applied_deltas: FrozenDict = Field(default_factory=FrozenDict)
    seats: tuple[PricedSeat, ...] = Field(default_factory=tuple)
    sweet_box_pairs: tuple[PricedSweetBoxPair, ...] = Field(default_factory=tuple)
    diagnostics: PricingDiagnostics = Field(default_factory=PricingDiagnostics)
    warnings: tuple[PricingWarning, ...] = Field(default_factory=tuple)
