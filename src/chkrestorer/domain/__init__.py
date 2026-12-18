"""Domain types used by CHKRestorer services and applications."""

from .enums import ConflictStrategy, FileStatus
from .models import (
    DetectionResult,
    FileCandidate,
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
