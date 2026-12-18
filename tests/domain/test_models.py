from datetime import UTC, datetime
from pathlib import Path

from chkrestorer import (
    ConflictStrategy,
    DetectionResult,
    FileCandidate,
    FileStatus,
    RecoveryItem,
    RecoveryReport,
    ScanRequest,
)


def test_status_and_conflict_enum_values_are_json_safe():
    assert [status.value for status in FileStatus] == [
        "unrecognized",
        "pending",
        "success",
        "skipped",
        "failed",
        "cancelled",
    ]
    assert [strategy.value for strategy in ConflictStrategy] == [
        "skip",
        "overwrite",
        "rename",
    ]


def test_scan_request_defaults_to_recursive_chk_scan():
    request = ScanRequest(source_dir=Path("D:/FOUND.000"))

    assert request.source_dir == Path("D:/FOUND.000")
    assert request.recursive is True
    assert request.extensions == (".chk",)
    assert request.excluded_dir is None
    assert request.to_dict() == {
        "source_dir": "D:/FOUND.000",
        "recursive": True,
        "extensions": [".chk"],
        "excluded_dir": None,
    }


def test_file_candidate_keeps_immutable_scan_metadata():
    modified_at = datetime(2026, 12, 17, 12, 30, tzinfo=UTC)
    candidate = FileCandidate(
        source_path=Path("D:/FOUND.000/FILE0001.CHK"),
        file_name="FILE0001.CHK",
        size_bytes=128,
        modified_at=modified_at,
        scan_order=3,
    )

    assert candidate.to_dict() == {
        "source_path": "D:/FOUND.000/FILE0001.CHK",
        "file_name": "FILE0001.CHK",
        "size_bytes": 128,
        "modified_at": "2026-12-17T12:30:00+00:00",
        "scan_order": 3,
    }

    try:
        candidate.size_bytes = 256
    except AttributeError:
        pass
    else:
        raise AssertionError("FileCandidate metadata must be immutable")


def test_detection_result_serializes_candidate_and_detection_metadata():
    candidate = FileCandidate(
        source_path=Path("D:/FOUND.000/FILE0001.CHK"),
        file_name="FILE0001.CHK",
        size_bytes=128,
        modified_at=datetime(2026, 12, 17, tzinfo=UTC),
        scan_order=0,
    )
    result = DetectionResult(
        candidate=candidate,
        extension="jpg",
        mime_type="image/jpeg",
        recognizer="filetype",
        confidence=1.0,
        explanation="JPEG image signature detected",
    )

    assert result.to_dict() == {
        "candidate": candidate.to_dict(),
        "extension": "jpg",
        "mime_type": "image/jpeg",
        "recognizer": "filetype",
        "confidence": 1.0,
        "explanation": "JPEG image signature detected",
        "status": "pending",
    }


def test_recovery_report_counts_items_by_status():
    items = [
        RecoveryItem(Path("a.CHK"), Path("a.jpg"), status=FileStatus.SUCCESS),
        RecoveryItem(Path("b.CHK"), Path("b.jpg"), status=FileStatus.SKIPPED),
        RecoveryItem(Path("c.CHK"), Path("c.jpg"), status=FileStatus.FAILED),
        RecoveryItem(Path("d.CHK"), Path("d.jpg"), status=FileStatus.CANCELLED),
        RecoveryItem(Path("e.CHK"), Path("e.jpg")),
    ]
    report = RecoveryReport(
        source_dir=Path("D:/FOUND.000"),
        output_dir=Path("D:/FOUND.000/recovered"),
        conflict_strategy=ConflictStrategy.SKIP,
        items=items,
    )

    assert report.total_count == 5
    assert report.success_count == 1
    assert report.skipped_count == 1
    assert report.failed_count == 1
    assert report.cancelled_count == 1
    assert report.pending_count == 1
    assert report.to_dict()["counts"] == {
        "total": 5,
        "success": 1,
        "skipped": 1,
        "failed": 1,
        "cancelled": 1,
        "pending": 1,
    }
