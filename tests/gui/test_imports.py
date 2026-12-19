"""Smoke tests for the optional PySide6 desktop application."""

from importlib.util import find_spec
from types import SimpleNamespace

import pytest

from chkrestorer.domain import FileStatus, RecoveryReport


@pytest.fixture(autouse=True)
def _isolate_gui_language_settings(tmp_path, monkeypatch: pytest.MonkeyPatch):
    if find_spec("PySide6") is None:
        yield
        return

    from PySide6.QtCore import QSettings

    previous_format = QSettings.defaultFormat()
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(
        QSettings.Format.IniFormat,
        QSettings.Scope.UserScope,
        str(tmp_path),
    )
    monkeypatch.setenv("CHKRESTORER_LANG", "en")
    yield
    QSettings.setDefaultFormat(previous_format)


def test_gui_modules_import_without_filesystem_work() -> None:
    """Optional Qt imports must not scan or create files during import."""
    from chkrestorer.gui import app, main_window, workers

    assert app is not None
    assert main_window is not None
    assert workers is not None


@pytest.mark.parametrize(
    ("status", "extension", "expected"),
    [
        (FileStatus.PENDING, "jpg", True),
        (FileStatus.PENDING, None, False),
        (FileStatus.SUCCESS, "jpg", False),
        (FileStatus.SKIPPED, "jpg", False),
        (FileStatus.UNRECOGNIZED, None, False),
    ],
)
def test_restore_eligibility_only_accepts_pending_named_files(
    status: FileStatus, extension: str | None, expected: bool
) -> None:
    from chkrestorer.gui.main_window import _can_restore_row

    assert _can_restore_row(status, extension) is expected


def test_manual_extension_only_requeues_review_rows() -> None:
    from chkrestorer.gui.main_window import _manual_extension_update

    assert _manual_extension_update(FileStatus.UNRECOGNIZED, "jpg") == (
        FileStatus.PENDING,
        None,
    )
    assert _manual_extension_update(FileStatus.PENDING, "jpg") == (
        FileStatus.PENDING,
        None,
    )

    for status in (FileStatus.SUCCESS, FileStatus.FAILED, FileStatus.CANCELLED):
        next_status, error = _manual_extension_update(status, "jpg")
        assert next_status is status
        assert error is not None
        assert "pending or unrecognized" in error.lower()


def test_size_statistics_use_candidate_metadata_and_pending_status() -> None:
    from chkrestorer.gui.main_window import _size_statistics

    rows = [
        SimpleNamespace(
            result=SimpleNamespace(candidate=SimpleNamespace(size_bytes=1024)),
            status=FileStatus.PENDING,
        ),
        SimpleNamespace(
            result=SimpleNamespace(candidate=SimpleNamespace(size_bytes=2048)),
            status=FileStatus.SUCCESS,
        ),
        SimpleNamespace(
            result=SimpleNamespace(candidate=SimpleNamespace(size_bytes=512)),
            status=FileStatus.UNRECOGNIZED,
        ),
    ]

    assert _size_statistics(rows) == (3584, 1024)


def test_type_distribution_uses_detection_extensions_with_text_labels() -> None:
    from chkrestorer.gui.main_window import _type_distribution

    rows = [
        SimpleNamespace(result=SimpleNamespace(extension="jpg")),
        SimpleNamespace(result=SimpleNamespace(extension="jpg")),
        SimpleNamespace(result=SimpleNamespace(extension=None)),
    ]

    assert _type_distribution(rows) == {"jpg": 2, "Unknown": 1}


def test_gui_imports_and_constructs_offscreen(monkeypatch: pytest.MonkeyPatch) -> None:
    if find_spec("PySide6") is None:
        pytest.skip("PySide6 is not installed")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from chkrestorer.gui.app import create_application
    from chkrestorer.gui.main_window import MainWindow
    from chkrestorer.gui.workers import RestoreWorker, ScanWorker

    application = create_application(["chkrestorer-test"])
    window = MainWindow()

    assert application is not None
    assert window.windowTitle() == "CHKRestorer"
    assert window.scan_button.isEnabled() is False
    assert hasattr(ScanWorker, "progress")
    assert hasattr(ScanWorker, "item")
    assert hasattr(ScanWorker, "error")
    assert hasattr(ScanWorker, "finished")
    assert hasattr(ScanWorker, "cancelled")
    assert hasattr(RestoreWorker, "progress")
    assert window.type_filter.count() >= 1
    assert window.type_distribution_label.text().startswith("Types:")
    assert hasattr(window, "open_output_button")
    assert hasattr(window, "open_report_button")
    assert hasattr(window, "export_report_button")
    assert hasattr(window, "language_combo")

    window.close()


def test_gui_overwrite_requires_confirmation_before_starting_worker(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    if find_spec("PySide6") is None:
        pytest.skip("PySide6 is not installed")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from datetime import datetime

    from PySide6.QtWidgets import QMessageBox

    from chkrestorer.domain import DetectionResult, FileCandidate
    from chkrestorer.gui.app import create_application
    from chkrestorer.gui.main_window import MainWindow, _RowState

    source = tmp_path / "source"
    source.mkdir()
    candidate = FileCandidate(source / "known.chk", "known.chk", 4, datetime.now(), 1)
    result = DetectionResult(candidate, extension="jpg", explanation="test")
    application = create_application(["chkrestorer-test"])
    window = MainWindow()
    window.source_edit.setText(str(source))
    window.output_edit.setText(str(tmp_path / "output"))
    window.rows = [_RowState(result, "jpg", FileStatus.PENDING)]
    window._refresh_table()
    window.conflict_combo.setCurrentIndex(2)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.StandardButton.No,
    )

    window._start_restore()

    assert window._restore_thread is None
    assert "cancel" in window.error_label.text().lower()
    window.close()
    del application


def test_gui_language_switch_retranslates_controls_without_changing_filter_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if find_spec("PySide6") is None:
        pytest.skip("PySide6 is not installed")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from chkrestorer.gui.app import create_application
    from chkrestorer.gui.main_window import MainWindow

    application = create_application(["chkrestorer-test"])
    window = MainWindow()
    chinese_index = window.language_combo.findData("zh_CN")
    assert chinese_index >= 0
    window.language_combo.setCurrentIndex(chinese_index)

    assert window.scan_button.text() == "扫描"
    assert window.status_filter.itemData(1) == "recognized"
    assert window.status_filter.itemText(1) != "Recognized"

    english_index = window.language_combo.findData("en")
    window.language_combo.setCurrentIndex(english_index)
    assert window.scan_button.text() == "Scan"
    window.close()
    del application


def test_gui_unknown_type_filter_shows_unrecognized_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    if find_spec("PySide6") is None:
        pytest.skip("PySide6 is not installed")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from datetime import datetime

    from chkrestorer.domain import DetectionResult, FileCandidate
    from chkrestorer.gui.app import create_application
    from chkrestorer.gui.main_window import MainWindow, _RowState

    source = tmp_path / "source"
    source.mkdir()
    unknown_candidate = FileCandidate(
        source / "unknown.chk", "unknown.chk", 4, datetime.now(), 1
    )
    known_candidate = FileCandidate(
        source / "known.chk", "known.chk", 4, datetime.now(), 2
    )
    unknown = DetectionResult(
        unknown_candidate, extension=None, explanation="unrecognized"
    )
    known = DetectionResult(known_candidate, extension="jpg", explanation="recognized")

    application = create_application(["chkrestorer-test"])
    window = MainWindow()
    window.rows = [
        _RowState(unknown, None, FileStatus.UNRECOGNIZED),
        _RowState(known, "jpg", FileStatus.PENDING),
    ]
    window._refresh_table()

    unknown_index = window.type_filter.findText("Unknown")
    assert unknown_index >= 0
    window.type_filter.setCurrentIndex(unknown_index)
    window._apply_filter()

    assert window.table.isRowHidden(0) is False
    assert window.table.isRowHidden(1) is True
    window.close()
    del application


def test_gui_saves_reports_when_restore_finishes(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    if find_spec("PySide6") is None:
        pytest.skip("PySide6 is not installed")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")

    from chkrestorer.gui.app import create_application
    from chkrestorer.gui.main_window import MainWindow

    class SpyReportService:
        def __init__(self) -> None:
            self.calls: list[tuple[RecoveryReport, object]] = []

        def write_run_reports(self, report: RecoveryReport, directory):
            self.calls.append((report, directory))
            return tmp_path / "run.json", tmp_path / "run.txt"

    service = SpyReportService()
    application = create_application(["chkrestorer-test"])
    window = MainWindow(report_service=service)  # type: ignore[arg-type]
    report = RecoveryReport(tmp_path / "source", tmp_path / "output")

    assert service.calls == []
    window._restore_finished(report)

    assert service.calls == [(report, service.calls[0][1])]
    assert window._report_json_path == tmp_path / "run.json"
    assert window._report_text_path == tmp_path / "run.txt"
    assert "run.txt" in window.status_label.text()
    window.close()
    del application
