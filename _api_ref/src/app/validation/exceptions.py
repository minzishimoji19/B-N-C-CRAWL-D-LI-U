"""Domain exceptions for GLB and glTF asset validation."""


class GLBValidationSystemError(Exception):
    """Base exception for unexpected validation system or I/O failures."""


class GLBStreamError(GLBValidationSystemError):
    """Raised when reading the asset stream fails unexpectedly."""
