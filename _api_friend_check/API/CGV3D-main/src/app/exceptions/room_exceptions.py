"""Domain exceptions for Room Registry, 3D model versioning, publication, and resolution."""


class RoomRegistryError(Exception):
    """Base exception for all Room Registry domain and persistence errors."""


class RoomNotFoundError(RoomRegistryError):
    """Raised when a requested physical cinema room does not exist."""


class RoomAlreadyExistsError(RoomRegistryError):
    """Raised when creating a cinema room violates unique room_code or cgv_room_label constraints."""


class RoomModelNotFoundError(RoomRegistryError):
    """Raised when a requested logical room model does not exist."""


class RoomModelAlreadyExistsError(RoomRegistryError):
    """Raised when a room already has a logical 3D model (1:1 invariant)."""


class ModelVersionNotFoundError(RoomRegistryError):
    """Raised when a requested room model version does not exist."""


class InvalidLifecycleTransitionError(RoomRegistryError):
    """Raised when a model version lifecycle transition is not permitted."""


class VersionImmutableError(RoomRegistryError):
    """Raised when attempting to mutate a VALIDATED, REJECTED, or DEPRECATED model version or its anchors/mappings."""


class AnchorNotFoundError(RoomRegistryError):
    """Raised when a requested seat anchor does not exist."""


class AnchorValidationError(RoomRegistryError):
    """Raised when seat anchor coordinates, quaternions, or identifiers fail validation."""


class MappingNotFoundError(RoomRegistryError):
    """Raised when a requested seat mapping does not exist."""


class MappingValidationError(RoomRegistryError):
    """Raised when seat mapping constraints or cross-version invariants are violated."""


class InvalidRoomModelRelationshipError(RoomRegistryError):
    """Raised when a model version does not belong to the specified room or model."""


class PublicationNotFoundError(RoomRegistryError):
    """Raised when a requested publication record does not exist."""


class PublicationNotEligibleError(RoomRegistryError):
    """Raised when attempting to publish a model version that is not VALIDATED or fails eligibility."""


class PublicationConflictError(RoomRegistryError):
    """Raised when a publication operation encounters a concurrency or uniqueness conflict."""


class SnapshotRoomContextConflictError(RoomRegistryError):
    """Raised when creating a duplicate snapshot room context or violating resolution consistency."""


class RoomPersistenceError(RoomRegistryError):
    """Raised when an unexpected database error occurs during room registry operations."""


class RoomMappingNotFoundError(RoomRegistryError):
    """Raised when a requested CGV room label mapping does not exist."""


class RoomMappingConflictError(RoomRegistryError):
    """Raised when a CGV room label mapping violates active uniqueness or concurrency invariants."""


class RoomMappingValidationError(RoomRegistryError):
    """Raised when CGV room mapping input, cinema ownership, or room eligibility is invalid."""


class InvalidRoomMappingTransitionError(RoomRegistryError):
    """Raised when an administrative room mapping state transition is not permitted."""
