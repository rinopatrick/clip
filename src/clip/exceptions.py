"""Application-specific exceptions."""

from __future__ import annotations


class ClipError(Exception):
    """Base exception for Clip application errors."""


class NotFoundError(ClipError):
    """Requested resource does not exist."""


class StorageError(ClipError):
    """Database or storage operation failed."""


class ConflictError(ClipError):
    """Resource already exists."""


class GoneError(ClipError):
    """Resource has expired or been removed."""
