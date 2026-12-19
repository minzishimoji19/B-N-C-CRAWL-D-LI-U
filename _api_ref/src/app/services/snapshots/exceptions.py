"""Explicit exception hierarchy for SnapshotService orchestration and persistence."""


class SnapshotError(Exception):
    """Base exception for snapshot orchestration and persistence failures."""


class SnapshotNotFoundError(SnapshotError):
    """Raised when a requested CGV source snapshot or pricing snapshot does not exist."""


class PricingConfigNotFoundError(SnapshotError):
    """Raised when no active global pricing configuration exists to price a snapshot."""


class SnapshotNormalizationError(SnapshotError):
    """Raised when normalizing an upstream CGV response fails unexpectedly."""


class SnapshotPricingError(SnapshotError):
    """Raised when calculating prices for a normalized seat map fails unexpectedly."""


class SnapshotPersistenceError(SnapshotError):
    """Raised when persisting or reading snapshot records fails at the database layer."""
