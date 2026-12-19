from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from chkrestorer.i18n import gettext as _

from .enums import ConflictStrategy, FileStatus


def _path_to_dict(path: Path | None) -> str | None:
    return path.as_posix() if path is not None else None


@dataclass(frozen=True)
class ScanRequest:
    source_dir: Path
    recursive: bool = True
    extensions: tuple[str, ...] = (".chk",)
    excluded_dir: Path | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "source_dir": _path_to_dict(self.source_dir),
            "recursive": self.recursive,
            "extensions": list(self.extensions),
            "excluded_dir": _path_to_dict(self.excluded_dir),
        }


@dataclass(frozen=True)
class FileCandidate:
    source_path: Path
    file_name: str
    size_bytes: int
    modified_at: datetime
    scan_order: int

    def to_dict(self) -> dict[str, object]:
        return {
            "source_path": _path_to_dict(self.source_path),
            "file_name": self.file_name,
            "size_bytes": self.size_bytes,
            "modified_at": self.modified_at.isoformat(),
            "scan_order": self.scan_order,
        }


@dataclass(frozen=True)
class DetectionResult:
    candidate: FileCandidate
    extension: str | None = None
    mime_type: str | None = None
    recognizer: str | None = None
    confidence: float = 0.0
    explanation: str = field(default_factory=lambda: _("File type was not recognized"))

    @property
    def status(self) -> FileStatus:
        return FileStatus.PENDING if self.extension else FileStatus.UNRECOGNIZED

    def to_dict(self) -> dict[str, object]:
        return {
            "candidate": self.candidate.to_dict(),
            "extension": self.extension,
            "mime_type": self.mime_type,
            "recognizer": self.recognizer,
            "confidence": self.confidence,
            "explanation": self.explanation,
            "status": self.status.value,
        }


@dataclass
class RecoveryItem:
    source_path: Path
    target_path: Path
    conflict_strategy: ConflictStrategy = ConflictStrategy.SKIP
    status: FileStatus = FileStatus.PENDING
    error: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "source_path": _path_to_dict(self.source_path),
            "target_path": _path_to_dict(self.target_path),
            "conflict_strategy": self.conflict_strategy.value,
            "status": self.status.value,
            "error": self.error,
        }


@dataclass
class RecoveryReport:
    source_dir: Path
    output_dir: Path
    conflict_strategy: ConflictStrategy = ConflictStrategy.SKIP
    items: list[RecoveryItem] = field(default_factory=list)
    started_at: datetime = field(default_factory=datetime.now)
    completed_at: datetime | None = None
    duration_seconds: float = 0.0

    @property
    def total_count(self) -> int:
        return len(self.items)

    def count(self, status: FileStatus) -> int:
        return sum(item.status is status for item in self.items)

    @property
    def success_count(self) -> int:
        return self.count(FileStatus.SUCCESS)

    @property
    def skipped_count(self) -> int:
        return self.count(FileStatus.SKIPPED)

    @property
    def failed_count(self) -> int:
        return self.count(FileStatus.FAILED)

    @property
    def cancelled_count(self) -> int:
        return self.count(FileStatus.CANCELLED)

    @property
    def pending_count(self) -> int:
        return self.count(FileStatus.PENDING)

    def to_dict(self) -> dict[str, object]:
        return {
            "source_dir": _path_to_dict(self.source_dir),
            "output_dir": _path_to_dict(self.output_dir),
            "conflict_strategy": self.conflict_strategy.value,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat()
            if self.completed_at is not None
            else None,
            "duration_seconds": self.duration_seconds,
            "counts": {
                "total": self.total_count,
                "success": self.success_count,
                "skipped": self.skipped_count,
                "failed": self.failed_count,
                "cancelled": self.cancelled_count,
                "pending": self.pending_count,
            },
            "items": [item.to_dict() for item in self.items],
        }
