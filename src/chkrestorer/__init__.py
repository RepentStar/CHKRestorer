"""Core domain package for CHKRestorer."""

from .domain import (
    ConflictStrategy,
    DetectionResult,
    FileCandidate,
    FileStatus,
    RecoveryItem,
    RecoveryReport,
    ScanRequest,
)

__all__ = [
    "ConflictStrategy",
    "DetectionResult",
    "FileCandidate",
    "FileStatus",
    "RecoveryItem",
    "RecoveryReport",
    "ScanRequest",
]
