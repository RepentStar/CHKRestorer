import json
from datetime import datetime
from pathlib import Path

import pytest

from chkrestorer.domain import (
    ConflictStrategy,
    FileStatus,
    RecoveryItem,
    RecoveryReport,
)
from chkrestorer.services.report import ReportService


def _report(tmp_path: Path) -> RecoveryReport:
    item = RecoveryItem(
        tmp_path / "source.chk",
        tmp_path / "out" / "source.jpg",
        conflict_strategy=ConflictStrategy.OVERWRITE,
        status=FileStatus.FAILED,
        error="PermissionError at source.chk: access denied",
    )
    return RecoveryReport(
        source_dir=tmp_path / "source",
        output_dir=tmp_path / "out",
        conflict_strategy=ConflictStrategy.OVERWRITE,
        items=[item],
        started_at=datetime(2026, 12, 17, 10, 0),
        completed_at=datetime(2026, 12, 17, 10, 1),
        duration_seconds=60.0,
    )


def test_write_json_includes_recovery_metadata_and_item_errors(tmp_path: Path) -> None:
    destination = tmp_path / "reports" / "recovery.json"

    result = ReportService().write_json(_report(tmp_path), destination)

    data = json.loads(destination.read_text(encoding="utf-8"))
    assert result == destination
    assert data["source_dir"] == (tmp_path / "source").as_posix()
    assert data["output_dir"] == (tmp_path / "out").as_posix()
    assert data["conflict_strategy"] == "overwrite"
    assert data["started_at"] == "2026-12-17T10:00:00"
    assert data["completed_at"] == "2026-12-17T10:01:00"
    assert data["duration_seconds"] == 60.0
    assert data["locale"] == "en"
    assert data["counts"]["failed"] == 1
    assert data["items"][0]["error"] == "PermissionError at source.chk: access denied"


def test_write_text_is_readable_utf8_and_includes_item_error(tmp_path: Path) -> None:
    destination = tmp_path / "reports" / "recovery.txt"

    result = ReportService().write_text(_report(tmp_path), destination)

    text = destination.read_text(encoding="utf-8")
    assert result == destination
    assert "Recovery report" in text
    assert "source_dir:" in text
    assert "output_dir:" in text
    assert "conflict_strategy: overwrite" in text
    assert "failed: 1" in text
    assert "PermissionError at source.chk: access denied" in text


def test_write_text_uses_selected_report_language(tmp_path: Path) -> None:
    from chkrestorer.i18n import set_language

    try:
        set_language("zh_CN")
        text = ReportService().render_text(_report(tmp_path))
        assert "恢复报告" in text
        assert "源目录:" in text
        assert "失败: 1" in text
    finally:
        set_language("en")


def test_write_run_reports_creates_a_nonclobbering_json_and_text_bundle(
    tmp_path: Path,
) -> None:
    report_dir = tmp_path / "app-data"

    result = ReportService().write_run_reports(_report(tmp_path), report_dir)

    json_path, text_path = result
    assert json_path.parent == report_dir
    assert text_path.parent == report_dir
    assert json_path.suffix == ".json"
    assert text_path.suffix == ".txt"
    assert json_path.stem == text_path.stem
    assert json_path.exists()
    assert text_path.exists()
    assert "source:" in text_path.read_text(encoding="utf-8")

    second_json, second_text = ReportService().write_run_reports(_report(tmp_path), report_dir)
    assert second_json != json_path
    assert second_text != text_path
    assert json_path.exists()
    assert text_path.exists()


def test_default_write_does_not_replace_existing_report(tmp_path: Path) -> None:
    destination = tmp_path / "report.json"
    destination.write_text("previous report", encoding="utf-8")

    result = ReportService().write_json(_report(tmp_path), destination)

    assert destination.read_text(encoding="utf-8") == "previous report"
    assert result != destination
    assert result.exists()


def test_report_destination_cannot_be_a_source_or_recovered_file(tmp_path: Path) -> None:
    report = _report(tmp_path)
    source = report.items[0].source_path
    target = report.items[0].target_path
    source.write_text("source data", encoding="utf-8")
    target.parent.mkdir(parents=True)
    target.write_text("recovered data", encoding="utf-8")

    service = ReportService()
    with pytest.raises(ValueError, match="source"):
        service.write_json(report, source)
    target_result = service.write_text(report, target)

    assert source.read_text(encoding="utf-8") == "source data"
    assert target.read_text(encoding="utf-8") == "recovered data"
    assert target_result != target


def test_explicit_overwrite_replaces_existing_report(tmp_path: Path) -> None:
    destination = tmp_path / "report.json"
    destination.write_text("previous report", encoding="utf-8")

    result = ReportService().write_json(_report(tmp_path), destination, overwrite=True)

    assert result == destination
    assert json.loads(destination.read_text(encoding="utf-8"))["counts"]["failed"] == 1


def test_overwrite_request_cannot_replace_a_source(tmp_path: Path) -> None:
    report = _report(tmp_path)
    source = report.items[0].source_path
    source.write_text("source data", encoding="utf-8")

    with pytest.raises(ValueError, match="source"):
        ReportService().write_json(report, source, overwrite=True)
    assert source.read_text(encoding="utf-8") == "source data"


def test_failed_overwrite_preserves_existing_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "report.json"
    destination.write_text("previous report", encoding="utf-8")

    def fail_replace(*args, **kwargs):
        raise OSError("simulated publish failure")

    monkeypatch.setattr("chkrestorer.services.report.os.replace", fail_replace)
    with pytest.raises(OSError, match="simulated publish failure"):
        ReportService().write_json(_report(tmp_path), destination, overwrite=True)

    assert destination.read_text(encoding="utf-8") == "previous report"
    assert list(tmp_path.glob(".chkrestorer-report-*.tmp")) == []


def test_failed_default_write_removes_partial_report_and_preserves_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "report.json"
    destination.write_text("previous report", encoding="utf-8")

    def fail_fsync(*args, **kwargs):
        raise OSError("simulated write failure")

    monkeypatch.setattr("chkrestorer.services.report.os.fsync", fail_fsync)
    with pytest.raises(OSError, match="simulated write failure"):
        ReportService().write_json(_report(tmp_path), destination)

    assert destination.read_text(encoding="utf-8") == "previous report"
    assert list(tmp_path.glob("report (*).json")) == []
