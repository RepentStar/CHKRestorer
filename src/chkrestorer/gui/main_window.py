"""Single-window PySide6 workbench for scanning and restoring CHK files."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from chkrestorer.domain import (
    ConflictStrategy,
    DetectionResult,
    FileStatus,
    RecoveryItem,
    RecoveryReport,
    ScanRequest,
)
from chkrestorer.i18n import (
    SUPPORTED_LANGUAGES,
    get_language,
    set_language,
)
from chkrestorer.i18n import gettext as _
from chkrestorer.services import Detector, ReportService, Restorer, Scanner

from .widgets.hex_preview import HexPreview
from .workers import PreviewWorker, RestoreWorker, ScanWorker

UNKNOWN_TYPE = "Unknown"


def _can_restore_row(status: FileStatus, extension: str | None) -> bool:
    """Return whether a reviewed row still needs to be copied."""
    return status is FileStatus.PENDING and bool(extension)


def _manual_extension_update(
    status: FileStatus, extension: str
) -> tuple[FileStatus, str | None]:
    """Return the status change allowed by a manual target extension."""
    del extension
    if status in {FileStatus.PENDING, FileStatus.UNRECOGNIZED}:
        return FileStatus.PENDING, None
    return status, "Only pending or unrecognized review rows can receive an extension."


def _size_statistics(rows: Iterable[object]) -> tuple[int, int]:
    """Return total and pending bytes from row candidate metadata."""
    total = 0
    pending = 0
    for row in rows:
        size_bytes = int(row.result.candidate.size_bytes)  # type: ignore[attr-defined]
        total += size_bytes
        if row.status is FileStatus.PENDING:  # type: ignore[attr-defined]
            pending += size_bytes
    return total, pending


def _type_distribution(rows: Iterable[object]) -> dict[str, int]:
    """Count detected extensions and label files without a detected type."""
    counts = Counter(
        row.result.extension or UNKNOWN_TYPE  # type: ignore[attr-defined]
        for row in rows
    )
    return dict(sorted(counts.items(), key=lambda item: item[0].casefold()))


try:
    from PySide6.QtCore import QSettings, QStandardPaths, Qt, QThread, QUrl
    from PySide6.QtGui import QCloseEvent, QColor, QDesktopServices, QPalette
    from PySide6.QtWidgets import (
        QComboBox,
        QFileDialog,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QSplitter,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )
except ImportError as error:  # pragma: no cover - depends on environment
    _qt_error = error
    class MainWindow:
        def __init__(self, *args, **kwargs):
            raise RuntimeError(
                _("PySide6 is required for the CHKRestorer desktop application")
            ) from _qt_error
else:

    @dataclass
    class _RowState:
        result: DetectionResult
        extension: str | None
        status: FileStatus
        error: str | None = None

        @property
        def source_path(self) -> Path:
            return self.result.candidate.source_path

        @property
        def target_name(self) -> str:
            if not self.extension:
                return self.source_path.name
            return f"{self.source_path.stem}.{self.extension.lstrip('.')}"


    class MainWindow(QMainWindow):
        """Compact, keyboard-accessible workbench for the shared services."""

        def __init__(
            self,
            *,
            scanner: Scanner | None = None,
            detector: Detector | None = None,
            restorer: Restorer | None = None,
            report_service: ReportService | None = None,
        ) -> None:
            super().__init__()
            self.scanner = scanner or Scanner()
            self.detector = detector or Detector()
            self.restorer = restorer or Restorer()
            self.report_service = report_service or ReportService()
            self.rows: list[_RowState] = []
            self._scan_thread: QThread | None = None
            self._restore_thread: QThread | None = None
            self._scan_worker: ScanWorker | None = None
            self._restore_worker: RestoreWorker | None = None
            self._preview_thread: QThread | None = None
            self._preview_worker: PreviewWorker | None = None
            self._preview_path: Path | None = None
            self._cancel_requested = False
            self._task_error = False
            self._dark_theme = False
            saved_language = QSettings("CHKRestorer", "CHKRestorer").value("language")
            set_language(saved_language if isinstance(saved_language, str) else None)
            self._output_user_set = False
            self._last_report: RecoveryReport | None = None
            self._report_json_path: Path | None = None
            self._report_text_path: Path | None = None

            self.setWindowTitle(_("CHKRestorer"))
            self.setMinimumSize(720, 520)
            self.resize(980, 680)
            self._build_ui()
            self._apply_theme()
            self._update_controls()

        def closeEvent(self, event: QCloseEvent) -> None:
            """Cancel active workers and wait before allowing Qt to destroy them."""
            active = (
                (self._scan_worker, self._scan_thread, "scan"),
                (self._restore_worker, self._restore_thread, "restore"),
                (self._preview_worker, self._preview_thread, "preview"),
            )
            for worker, thread, label in active:
                if thread is None or not thread.isRunning():
                    continue
                if worker is not None:
                    worker.cancel()
                thread.requestInterruption()
                thread.quit()
                self._set_status(
                    _("Waiting for {label} to finish before closing...").format(
                        label=_(label)
                    )
                )
                if not thread.wait(5000):
                    self._set_error(
                        _("The {label} operation is still running. Try closing again.").format(
                            label=_(label)
                        )
                    )
                    self._update_controls()
                    event.ignore()
                    return
            event.accept()

        def _build_ui(self) -> None:
            central = QWidget()
            central.setObjectName("centralWidget")
            central.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            root = QVBoxLayout(central)
            root.setContentsMargins(24, 20, 24, 18)
            root.setSpacing(12)

            heading = QHBoxLayout()
            title = QLabel("CHKRestorer")
            title.setObjectName("title")
            self.subtitle = QLabel(_("Review CHK files before copying restored names"))
            self.subtitle.setObjectName("subtitle")
            self.theme_button = QPushButton(_("Dark theme"))
            self.theme_button.setToolTip(_("Switch between light and dark themes"))
            self.theme_button.clicked.connect(self._toggle_theme)
            self.language_combo = QComboBox()
            self.language_combo.setAccessibleName(_("Language"))
            language_labels = {"en": "English", "zh_CN": "简体中文"}
            for language in SUPPORTED_LANGUAGES:
                self.language_combo.addItem(language_labels[language], language)
            self.language_combo.setCurrentIndex(
                max(0, self.language_combo.findData(get_language()))
            )
            self.language_combo.currentIndexChanged.connect(self._change_language)
            heading.addWidget(title)
            heading.addWidget(self.subtitle, 1)
            heading.addWidget(self.theme_button)
            heading.addWidget(self.language_combo)
            root.addLayout(heading)

            locations = QGroupBox()
            self.locations_group = locations
            locations.setObjectName("locationsGroup")
            location_grid = QGridLayout(locations)
            location_grid.setContentsMargins(14, 18, 14, 14)
            location_grid.setHorizontalSpacing(10)
            location_grid.setVerticalSpacing(10)
            self.source_edit = QLineEdit()
            self.source_edit.setMinimumHeight(36)
            self.source_edit.setPlaceholderText(_("Choose a directory containing .CHK files"))
            self.source_edit.setAccessibleName(_("Source directory"))
            self.source_edit.textChanged.connect(self._source_changed)
            self.source_button = QPushButton("Choose source")
            self.source_button.setMinimumHeight(36)
            self.source_button.clicked.connect(self._choose_source)
            self.output_edit = QLineEdit()
            self.output_edit.setMinimumHeight(36)
            self.output_edit.setPlaceholderText(_("Choose a separate output directory"))
            self.output_edit.setAccessibleName(_("Output directory"))
            self.output_edit.textChanged.connect(self._output_changed)
            self.output_button = QPushButton("Choose output")
            self.output_button.setMinimumHeight(36)
            self.output_button.clicked.connect(self._choose_output)
            self.source_label = QLabel()
            location_grid.addWidget(self.source_label, 0, 0)
            location_grid.addWidget(self.source_edit, 0, 1)
            location_grid.addWidget(self.source_button, 0, 2)
            self.output_label = QLabel()
            location_grid.addWidget(self.output_label, 1, 0)
            location_grid.addWidget(self.output_edit, 1, 1)
            location_grid.addWidget(self.output_button, 1, 2)
            self.scan_button = QPushButton("Scan")
            self.scan_button.setObjectName("primaryButton")
            self.scan_button.setMinimumWidth(104)
            self.scan_button.setMinimumHeight(82)
            self.scan_button.setDefault(True)
            self.scan_button.clicked.connect(self._start_scan)
            location_grid.addWidget(self.scan_button, 0, 3, 2, 1)
            root.addWidget(locations)

            stats = QHBoxLayout()
            self.total_stat = self._stat_widget("Total")
            self.total_size_stat = self._stat_widget("Total size")
            self.pending_size_stat = self._stat_widget("Pending size")
            self.recognized_stat = self._stat_widget("Recognized")
            self.unrecognized_stat = self._stat_widget("Unrecognized")
            self.processed_stat = self._stat_widget("Processed")
            for widget in (
                self.total_stat,
                self.total_size_stat,
                self.pending_size_stat,
                self.recognized_stat,
                self.unrecognized_stat,
                self.processed_stat,
            ):
                stats.addWidget(widget, 1)
            root.addLayout(stats)
            self.type_distribution_label = QLabel()
            self.type_distribution_label.setObjectName("typeDistribution")
            self.type_distribution_label.setAccessibleName(_("Detected type distribution"))
            root.addWidget(self.type_distribution_label)

            filters = QHBoxLayout()
            filters.setSpacing(10)
            self.filter_label = QLabel()
            filters.addWidget(self.filter_label)
            self.filter_edit = QLineEdit()
            self.filter_edit.setMinimumHeight(36)
            self.filter_edit.setPlaceholderText(_("Filter by file name or path"))
            self.filter_edit.setAccessibleName(_("File filter"))
            self.filter_edit.textChanged.connect(self._apply_filter)
            self.status_filter = QComboBox()
            self.status_filter.setMinimumHeight(36)
            self.status_filter.setAccessibleName(_("Status filter"))
            for label, key in (
                ("All statuses", "all"),
                ("Recognized", "recognized"),
                ("Unrecognized", "unrecognized"),
                ("Skipped", "skipped"),
                ("Processed", "processed"),
            ):
                self.status_filter.addItem(label, key)
            self.status_filter.currentTextChanged.connect(self._apply_filter)
            self.type_filter = QComboBox()
            self.type_filter.setMinimumHeight(36)
            self.type_filter.setAccessibleName(_("Type filter"))
            self.type_filter.addItem("All types", None)
            self.type_filter.currentTextChanged.connect(self._apply_filter)
            filters.addWidget(self.filter_edit, 1)
            filters.addWidget(self.status_filter)
            filters.addWidget(self.type_filter)
            root.addLayout(filters)

            self.table = QTableWidget(0, 6)
            self.table.setHorizontalHeaderLabels(
                ["File", "Type", "Size", "Status", "Target name", "Error"]
            )
            self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
            self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            self.table.setAlternatingRowColors(True)
            self.table.itemSelectionChanged.connect(self._selection_changed)
            self.table.setAccessibleName(_("Scanned files"))
            self.table.setMinimumHeight(250)
            self.table.verticalHeader().setDefaultSectionSize(34)
            self.table.verticalHeader().setVisible(False)
            header = self.table.horizontalHeader()
            header.setMinimumHeight(36)
            header.setStretchLastSection(True)
            header.setSectionResizeMode(0, header.ResizeMode.Stretch)
            header.setSectionResizeMode(4, header.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(5, header.ResizeMode.Stretch)

            detail = QGroupBox()
            self.detail_group = detail
            detail.setObjectName("detailGroup")
            detail.setMinimumHeight(390)
            detail.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            detail_layout = QVBoxLayout(detail)
            detail_layout.setContentsMargins(14, 18, 14, 14)
            detail_layout.setSpacing(8)
            self.selected_label = QLabel()
            self.selected_label.setObjectName("selectedFile")
            self.selected_label.setWordWrap(True)
            self.explanation_label = QLabel()
            self.explanation_label.setObjectName("detailText")
            self.explanation_label.setWordWrap(True)
            self.restore_error_label = QLabel("")
            self.restore_error_label.setObjectName("errorDetail")
            self.restore_error_label.setWordWrap(True)
            self.extension_edit = QLineEdit()
            self.extension_edit.setMinimumHeight(36)
            self.extension_edit.setPlaceholderText(_("jpg, pdf, or another target extension"))
            self.extension_edit.setAccessibleName(_("Manual extension"))
            self.apply_extension_button = QPushButton("Apply extension")
            self.apply_extension_button.setMinimumHeight(36)
            self.apply_extension_button.clicked.connect(self._apply_extension)
            self.skip_button = QPushButton("Skip file")
            self.skip_button.setMinimumHeight(36)
            self.skip_button.clicked.connect(self._toggle_skip)
            extension_row = QHBoxLayout()
            self.extension_label = QLabel()
            extension_row.addWidget(self.extension_label)
            extension_row.addWidget(self.extension_edit, 1)
            extension_row.addWidget(self.apply_extension_button)
            extension_row.addWidget(self.skip_button)
            self.hex_preview = HexPreview()
            self.hex_preview.setObjectName("hexPreview")
            self.hex_preview.setMinimumHeight(180)
            detail_layout.addWidget(self.selected_label)
            detail_layout.addWidget(self.explanation_label)
            detail_layout.addWidget(self.restore_error_label)
            detail_layout.addLayout(extension_row)
            detail_layout.addWidget(self.hex_preview)

            splitter = QSplitter()
            splitter.setOrientation(Qt.Orientation.Vertical)
            splitter.addWidget(self.table)
            detail_scroll = QScrollArea()
            detail_scroll.setObjectName("selectedFileScroll")
            detail_scroll.setWidgetResizable(True)
            detail_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            detail_scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            detail_scroll.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            detail_scroll.setWidget(detail)
            detail_scroll.setMinimumHeight(245)
            self.selected_file_scroll = detail_scroll
            splitter.addWidget(detail_scroll)
            splitter.setStretchFactor(0, 3)
            splitter.setStretchFactor(1, 1)
            splitter.setSizes([430, 280])
            root.addWidget(splitter, 1)

            actions = QHBoxLayout()
            self.conflict_label = QLabel()
            actions.addWidget(self.conflict_label)
            self.conflict_combo = QComboBox()
            self.conflict_combo.setMinimumHeight(36)
            self.conflict_combo.setAccessibleName(_("Conflict strategy"))
            self.conflict_combo.addItem("Skip existing files", ConflictStrategy.SKIP)
            self.conflict_combo.addItem("Rename existing files", ConflictStrategy.RENAME)
            self.conflict_combo.addItem("Overwrite existing files", ConflictStrategy.OVERWRITE)
            actions.addWidget(self.conflict_combo)
            self.progress = QProgressBar()
            self.progress.setMinimumHeight(18)
            self.progress.setTextVisible(True)
            self.progress.setFormat("Idle")
            actions.addWidget(self.progress, 1)
            self.restore_button = QPushButton("Start restore")
            self.restore_button.setObjectName("primaryButton")
            self.restore_button.setMinimumHeight(38)
            self.restore_button.clicked.connect(self._start_restore)
            self.cancel_button = QPushButton("Cancel")
            self.cancel_button.setMinimumHeight(38)
            self.cancel_button.clicked.connect(self._cancel_task)
            actions.addWidget(self.restore_button)
            actions.addWidget(self.cancel_button)
            root.addLayout(actions)

            report_actions = QHBoxLayout()
            report_actions.setSpacing(8)
            self.open_output_button = QPushButton("Open output directory")
            self.open_output_button.setMinimumHeight(34)
            self.open_output_button.clicked.connect(self._open_output_directory)
            self.open_report_button = QPushButton("Open report")
            self.open_report_button.setMinimumHeight(34)
            self.open_report_button.clicked.connect(self._open_report)
            self.open_log_button = QPushButton("Open log")
            self.open_log_button.setMinimumHeight(34)
            self.open_log_button.clicked.connect(self._open_log)
            self.export_report_button = QPushButton("Export report")
            self.export_report_button.setMinimumHeight(34)
            self.export_report_button.clicked.connect(self._export_report)
            self.completed_label = QLabel()
            report_actions.addWidget(self.completed_label)
            report_actions.addWidget(self.open_output_button)
            report_actions.addWidget(self.open_report_button)
            report_actions.addWidget(self.open_log_button)
            report_actions.addWidget(self.export_report_button)
            report_actions.addStretch(1)
            root.addLayout(report_actions)

            self.status_label = QLabel()
            self.status_label.setObjectName("status")
            self.status_label.setMinimumHeight(24)
            self.error_label = QLabel("")
            self.error_label.setObjectName("error")
            self.error_label.setWordWrap(True)
            root.addWidget(self.status_label)
            root.addWidget(self.error_label)

            scroll_area = QScrollArea()
            scroll_area.setObjectName("workspaceScroll")
            scroll_area.setWidgetResizable(True)
            scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll_area.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            scroll_area.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            scroll_area.setWidget(central)
            self.scroll_area = scroll_area
            self.setCentralWidget(scroll_area)
            self._retranslate_ui()

        def _change_language(self, _index: int) -> None:
            language = self.language_combo.currentData()
            if not isinstance(language, str):
                return
            set_language(language)
            QSettings("CHKRestorer", "CHKRestorer").setValue("language", language)
            self._retranslate_ui()
            self._refresh_table()
            self._update_controls()

        def _retranslate_ui(self) -> None:
            self.setWindowTitle(_("CHKRestorer"))
            self.language_combo.setAccessibleName(_("Language"))
            self.theme_button.setText(_("Light theme") if self._dark_theme else _("Dark theme"))
            self.theme_button.setToolTip(_("Switch between light and dark themes"))
            self.source_label.setText(_("Source"))
            self.output_label.setText(_("Output"))
            self.subtitle.setText(_("Review CHK files before copying restored names"))
            self.source_edit.setPlaceholderText(_("Choose a directory containing .CHK files"))
            self.source_edit.setAccessibleName(_("Source directory"))
            self.source_button.setText(_("Choose source"))
            self.output_edit.setPlaceholderText(_("Choose a separate output directory"))
            self.output_edit.setAccessibleName(_("Output directory"))
            self.output_button.setText(_("Choose output"))
            self.scan_button.setText(_("Scan"))
            self.restore_button.setText(_("Start restore"))
            self.cancel_button.setText(_("Cancel"))
            self.locations_group.setTitle(_("Locations"))
            for widget, label in (
                (self.total_stat, "Total"),
                (self.total_size_stat, "Total size"),
                (self.pending_size_stat, "Pending size"),
                (self.recognized_stat, "Recognized"),
                (self.unrecognized_stat, "Unrecognized"),
                (self.processed_stat, "Processed"),
            ):
                widget.name_label.setText(_(label))  # type: ignore[attr-defined]
            self.filter_label.setText(_("Filter"))
            self.filter_edit.setPlaceholderText(_("Filter by file name or path"))
            self.filter_edit.setAccessibleName(_("File filter"))
            self.status_filter.setAccessibleName(_("Status filter"))
            self.type_filter.setAccessibleName(_("Type filter"))
            self.type_distribution_label.setAccessibleName(_("Detected type distribution"))
            self.status_filter.setItemText(0, _("All statuses"))
            self.status_filter.setItemText(1, _("Recognized"))
            self.status_filter.setItemText(2, _("Unrecognized"))
            self.status_filter.setItemText(3, _("Skipped"))
            self.status_filter.setItemText(4, _("Processed"))
            current_type = self.type_filter.currentData()
            self.type_filter.setItemText(0, _("All types"))
            for index in range(1, self.type_filter.count()):
                extension = self.type_filter.itemData(index)
                self.type_filter.setItemText(
                    index,
                    _("Unknown") if extension == UNKNOWN_TYPE else f".{extension}",
                )
            if current_type is not None:
                self.type_filter.setCurrentIndex(self.type_filter.findData(current_type))
            self.table.setHorizontalHeaderLabels(
                [_(label) for label in ("File", "Type", "Size", "Status", "Target name", "Error")]
            )
            self.table.setAccessibleName(_("Scanned files"))
            self.detail_group.setTitle(_("Selected file"))
            self.hex_preview.retranslate_ui()
            self.extension_label.setText(_("Target extension"))
            self.extension_edit.setPlaceholderText(_("jpg, pdf, or another target extension"))
            self.extension_edit.setAccessibleName(_("Manual extension"))
            self.apply_extension_button.setText(_("Apply extension"))
            self.skip_button.setText(_("Unskip file") if self._selected_row() and self._selected_row().status is FileStatus.SKIPPED else _("Skip file"))
            self.conflict_label.setText(_("Conflict"))
            self.conflict_combo.setAccessibleName(_("Conflict strategy"))
            self.conflict_combo.setItemText(0, _("Skip existing files"))
            self.conflict_combo.setItemText(1, _("Rename existing files"))
            self.conflict_combo.setItemText(2, _("Overwrite existing files"))
            self.completed_label.setText(_("Completed run"))
            self.open_output_button.setText(_("Open output directory"))
            self.open_report_button.setText(_("Open report"))
            self.open_log_button.setText(_("Open log"))
            self.export_report_button.setText(_("Export report"))
            if not self.rows:
                self.status_label.setText(_("Choose a source directory, then scan."))
                self.type_distribution_label.setText(f"{_('Types')}: {_('none')}")
            if not self.error_label.text():
                self.progress.setFormat(_("Ready"))

        @staticmethod
        def _status_label(status: FileStatus) -> str:
            return _({
                FileStatus.PENDING: "Pending",
                FileStatus.UNRECOGNIZED: "Unrecognized",
                FileStatus.SUCCESS: "Success",
                FileStatus.SKIPPED: "Skipped",
                FileStatus.FAILED: "Failed",
                FileStatus.CANCELLED: "Cancelled",
            }[status])

        @staticmethod
        def _stat_widget(label: str) -> QWidget:
            widget = QWidget()
            widget.setObjectName("statCard")
            layout = QVBoxLayout(widget)
            layout.setContentsMargins(12, 9, 12, 9)
            layout.setSpacing(2)
            value = QLabel("0")
            value.setObjectName("statValue")
            name = QLabel(label)
            name.setObjectName("statLabel")
            layout.addWidget(value)
            layout.addWidget(name)
            widget.value_label = value  # type: ignore[attr-defined]
            widget.name_label = name  # type: ignore[attr-defined]
            return widget

        def _source_changed(self, value: str) -> None:
            if value.strip() and not self._output_user_set and not self.output_edit.text().strip():
                self.output_edit.setText(str(Path(value).expanduser() / "recovered"))
            self._update_controls()

        def _output_changed(self, _value: str) -> None:
            self._update_controls()

        def _choose_source(self) -> None:
            selected = QFileDialog.getExistingDirectory(self, _("Choose source directory"))
            if selected:
                self.source_edit.setText(selected)

        def _choose_output(self) -> None:
            selected = QFileDialog.getExistingDirectory(self, _("Choose output directory"))
            if selected:
                self._output_user_set = True
                self.output_edit.setText(selected)

        def _start_scan(self) -> None:
            source_text = self.source_edit.text().strip()
            if not source_text:
                self._set_error(_("Choose a source directory before scanning."))
                return
            request = ScanRequest(
                source_dir=Path(source_text),
                excluded_dir=Path(self.output_edit.text().strip())
                if self.output_edit.text().strip()
                else None,
            )
            self.rows.clear()
            self._task_error = False
            self._cancel_requested = False
            self._clear_detail()
            self.table.setRowCount(0)
            self._set_busy(True, _("Scanning source directory..."))
            worker = ScanWorker(request, scanner=self.scanner, detector=self.detector)
            thread = QThread(self)
            worker.moveToThread(thread)
            thread.started.connect(worker.run)
            worker.progress.connect(self._scan_progress)
            worker.item.connect(self._scan_item)
            worker.error.connect(self._worker_error)
            worker.cancelled.connect(self._task_cancelled)
            worker.finished.connect(self._scan_finished)
            worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
            worker.finished.connect(worker.deleteLater)
            thread.finished.connect(thread.deleteLater)
            thread.finished.connect(self._scan_thread_finished)
            self._scan_worker = worker
            self._scan_thread = thread
            thread.start()

        def _scan_progress(self, current: int, total: int, path: str) -> None:
            self._update_progress(current, total, _("Scanning {name}").format(name=Path(path).name))

        def _scan_item(self, result: DetectionResult) -> None:
            self.rows.append(
                _RowState(result, result.extension, result.status)
            )
            self._refresh_table()

        def _scan_finished(self, results: object) -> None:
            if not self.rows and isinstance(results, list):
                self.rows = [_RowState(result, result.extension, result.status) for result in results]
            self._refresh_table()
            if not self._task_error:
                if self._cancel_requested:
                    self._set_status(_("Scan cancelled. {count} file(s) are ready for review.").format(count=len(self.rows)))
                else:
                    self._set_status(_("Scan complete. {count} CHK file(s) found.").format(count=len(self.rows)))
            self._set_busy(False)
            self._update_controls()

        def _start_restore(self) -> None:
            output_text = self.output_edit.text().strip()
            if not output_text:
                self._set_error(_("Choose an output directory before restoring."))
                return
            items: list[RecoveryItem] = []
            output_dir = Path(output_text)
            for row in self.rows:
                if not _can_restore_row(row.status, row.extension):
                    continue
                target_name = row.target_name
                items.append(
                    RecoveryItem(
                        source_path=row.source_path,
                        target_path=output_dir / target_name,
                        status=row.status,
                    )
                )
            if not any(item.status is FileStatus.PENDING for item in items):
                self._set_error(_("No pending files have a target extension to restore."))
                return
            conflict = ConflictStrategy(self.conflict_combo.currentData())
            if conflict is ConflictStrategy.OVERWRITE:
                answer = QMessageBox.question(
                    self,
                    _("Confirm overwrite"),
                    _("Overwrite existing output files? Existing files may be replaced."),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    self._set_error(_("Overwrite restore cancelled."))
                    return
            self._task_error = False
            self._cancel_requested = False
            self._set_busy(True, _("Restoring files..."))
            worker = RestoreWorker(
                items,
                output_dir,
                conflict,
                source_dir=Path(self.source_edit.text().strip()),
                restorer=self.restorer,
            )
            thread = QThread(self)
            worker.moveToThread(thread)
            thread.started.connect(worker.run)
            worker.progress.connect(self._restore_progress)
            worker.item.connect(self._restore_item)
            worker.error.connect(self._worker_error)
            worker.cancelled.connect(self._task_cancelled)
            worker.finished.connect(self._restore_finished)
            worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
            worker.finished.connect(worker.deleteLater)
            thread.finished.connect(thread.deleteLater)
            thread.finished.connect(self._restore_thread_finished)
            self._restore_worker = worker
            self._restore_thread = thread
            thread.start()

        def _restore_progress(self, current: int, total: int, path: str) -> None:
            self._update_progress(current, total, _("Restoring {name}").format(name=Path(path).name))

        def _restore_item(self, item: RecoveryItem) -> None:
            for row in self.rows:
                if row.source_path == item.source_path:
                    row.status = item.status
                    row.error = item.error
                    break
            self._refresh_table()

        def _restore_finished(self, report: object) -> None:
            if isinstance(report, RecoveryReport):
                self._last_report = report
                for item in report.items:
                    self._restore_item(item)
                if not self._task_error:
                    if self._cancel_requested:
                        self._set_status(_("Restore cancelled. Source files were kept."))
                    else:
                        self._set_status(
                            _("Restore complete. {copied} copied, {skipped} skipped, {failed} failed.").format(
                                copied=report.success_count,
                                skipped=report.skipped_count,
                                failed=report.failed_count,
                            )
                        )
                self._save_restore_reports(report)
            self._set_busy(False)
            self._update_controls()

        def _application_data_directory(self) -> Path:
            location = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.AppDataLocation
            )
            return Path(location) if location else Path.home() / ".chkrestorer"

        def _save_restore_reports(self, report: RecoveryReport) -> None:
            try:
                self._report_json_path, self._report_text_path = (
                    self.report_service.write_run_reports(
                        report, self._application_data_directory()
                    )
                )
                self._set_status(
                    _("Restore report saved to {path}").format(path=self._report_text_path)
                )
            except (OSError, ValueError) as error:
                self._report_json_path = None
                self._report_text_path = None
                self._set_error(
                    _("Restore completed, but the report could not be saved: {error}").format(
                        error=f"{type(error).__name__}: {error}"
                    )
                )

        def _open_location(self, path: Path | None, description: str) -> None:
            if path is None:
                self._set_error(_("No {description} is available yet.").format(description=description))
                return
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                self._set_error(_("Could not open {description}: {path}").format(description=description, path=path))

        def _open_output_directory(self) -> None:
            output = self.output_edit.text().strip()
            self._open_location(Path(output) if output else None, _("output directory"))

        def _open_report(self) -> None:
            self._open_location(self._report_json_path, _("report"))

        def _open_log(self) -> None:
            self._open_location(self._report_text_path, _("log"))

        def _export_report(self) -> None:
            if self._last_report is None:
                self._set_error(_("No completed restore report is available yet."))
                return
            selected, _selected_filter = QFileDialog.getSaveFileName(
                self, _("Export restore report"), "restore-report.txt", _("Text files (*.txt)")
            )
            if not selected:
                return
            try:
                destination = self.report_service.write_text(
                    self._last_report, Path(selected)
                )
                self._set_status(_("Report exported to {path}").format(path=destination))
            except (OSError, ValueError) as error:
                self._set_error(_("Could not export report: {error}").format(error=f"{type(error).__name__}: {error}"))

        def _worker_error(self, message: str) -> None:
            self._task_error = True
            self._set_error(message)

        def _task_cancelled(self) -> None:
            self._cancel_requested = True

        def _cancel_task(self) -> None:
            self._cancel_requested = True
            if self._scan_worker is not None:
                self._scan_worker.cancel()
            if self._restore_worker is not None:
                self._restore_worker.cancel()
            if self._preview_worker is not None:
                self._preview_worker.cancel()
            self._set_status(_("Cancellation requested. Finishing the current operation..."))

        def _scan_thread_finished(self) -> None:
            self._scan_worker = None
            self._scan_thread = None
            self._update_controls()

        def _restore_thread_finished(self) -> None:
            self._restore_worker = None
            self._restore_thread = None
            self._update_controls()

        def _selection_changed(self) -> None:
            selected = self.table.selectionModel().selectedRows()
            if not selected:
                self._clear_detail()
                return
            row = self.rows[selected[0].row()]
            self.selected_label.setText(
                    f"{row.source_path}\n{row.result.candidate.size_bytes:,} {_('bytes')}"
            )
            self.explanation_label.setText(
                f"{row.result.explanation}\n"
                + _("Recognizer: {recognizer} | Confidence: {confidence}").format(
                    recognizer=row.result.recognizer or _("none"),
                    confidence=f"{row.result.confidence:.0%}",
                )
            )
            self.restore_error_label.setText(
                _("Restore error: {error}").format(error=row.error) if row.error else ""
            )
            self.extension_edit.setText(row.extension or "")
            self.skip_button.setText(_("Unskip file") if row.status is FileStatus.SKIPPED else _("Skip file"))
            self._start_preview(row.source_path)
            self._update_controls()

        def _start_preview(self, path: Path) -> None:
            if self._preview_thread is not None:
                return
            self._preview_path = path
            self.hex_preview.set_data(b"", path)
            worker = PreviewWorker(path)
            thread = QThread(self)
            worker.moveToThread(thread)
            thread.started.connect(worker.run)
            worker.finished.connect(self._preview_loaded)
            worker.error.connect(self._preview_error)
            worker.finished.connect(thread.quit, Qt.ConnectionType.DirectConnection)
            worker.error.connect(thread.quit, Qt.ConnectionType.DirectConnection)
            worker.finished.connect(worker.deleteLater)
            worker.error.connect(worker.deleteLater)
            thread.finished.connect(thread.deleteLater)
            thread.finished.connect(self._preview_thread_finished)
            self._preview_worker = worker
            self._preview_thread = thread
            thread.start()

        def _preview_loaded(self, path: object, data: bytes) -> None:
            if isinstance(path, Path) and self._selected_path() == path:
                self.hex_preview.set_data(data, path)

        def _preview_error(self, path: object, message: str) -> None:
            if isinstance(path, Path) and self._selected_path() == path:
                self.hex_preview.set_data(b"", path)
                self.explanation_label.setText(
                    f"{self.explanation_label.text()}\n"
                    + _("HEX preview unavailable: {message}").format(message=message)
                )

        def _preview_thread_finished(self) -> None:
            completed_path = self._preview_path
            self._preview_worker = None
            self._preview_thread = None
            self._preview_path = None
            selected_path = self._selected_path()
            if selected_path is not None and selected_path != completed_path:
                self._start_preview(selected_path)

        def _clear_detail(self) -> None:
            self.selected_label.setText(_("No file selected"))
            self.explanation_label.setText(_("Select a row to see detection details."))
            self.restore_error_label.clear()
            self.extension_edit.clear()
            self.skip_button.setText(_("Skip file"))
            self.hex_preview.clear_preview()

        def _apply_extension(self) -> None:
            row = self._selected_row()
            if row is None:
                self._set_error(_("Select a file before assigning an extension."))
                return
            extension = self.extension_edit.text().strip().lstrip(".").lower()
            if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]*", extension) is None:
                self._set_error(_("Use a file extension such as jpg or pdf."))
                return
            next_status, error = _manual_extension_update(row.status, extension)
            if error is not None:
                self._set_error(_(error))
                return
            row.extension = extension
            row.status = next_status
            row.error = None
            self._set_status(_("Pending target name set to {name}.").format(name=row.target_name))
            self._refresh_table()
            self._update_controls()

        def _toggle_skip(self) -> None:
            row = self._selected_row()
            if row is None:
                self._set_error(_("Select a file before changing its skip status."))
                return
            if row.status is FileStatus.SKIPPED:
                row.status = FileStatus.PENDING if row.extension else FileStatus.UNRECOGNIZED
                self._set_status(_("File returned to the review list."))
            else:
                row.status = FileStatus.SKIPPED
                self._set_status(_("File marked to skip during restore."))
            self._refresh_table()
            self._update_controls()

        def _selected_row(self) -> _RowState | None:
            selected = self.table.selectionModel().selectedRows()
            return self.rows[selected[0].row()] if selected else None

        def _selected_path(self) -> Path | None:
            row = self._selected_row()
            return row.source_path if row is not None else None

        def _refresh_table(self) -> None:
            self.table.setRowCount(len(self.rows))
            for index, row in enumerate(self.rows):
                values = [
                    row.source_path.name,
                    f".{row.extension}" if row.extension else _("Unknown"),
                    f"{row.result.candidate.size_bytes:,} {_('bytes')}",
                    self._status_label(row.status),
                    row.target_name if row.extension else _("Manual extension required"),
                    row.error or "",
                ]
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    if column == 0:
                        item.setToolTip(str(row.source_path))
                    if column == 5 and row.error:
                        item.setToolTip(f"{row.source_path}: {row.error}")
                    self.table.setItem(index, column, item)
            self._apply_filter()
            self._update_stats()
            selected = self._selected_row()
            self.restore_error_label.setText(
                    _("Restore error: {error}").format(error=selected.error)
                    if selected and selected.error
                    else ""
            )

        def _apply_filter(self, _value: str = "") -> None:
            text = self.filter_edit.text().casefold().strip()
            status = self.status_filter.currentData()
            selected_type = self.type_filter.currentData()
            for index, row in enumerate(self.rows):
                matches_text = not text or text in str(row.source_path).casefold()
                matches_type = selected_type is None or (
                    row.result.extension or UNKNOWN_TYPE
                ) == selected_type
                matches_status = {
                    "all": True,
                    "recognized": row.extension is not None and row.status is not FileStatus.UNRECOGNIZED,
                    "unrecognized": row.status is FileStatus.UNRECOGNIZED,
                    "skipped": row.status is FileStatus.SKIPPED,
                    "processed": row.status in {FileStatus.SUCCESS, FileStatus.FAILED, FileStatus.CANCELLED},
                }[status]
                self.table.setRowHidden(index, not (matches_text and matches_status and matches_type))

        def _update_stats(self) -> None:
            recognized = sum(row.extension is not None for row in self.rows)
            unrecognized = sum(row.status is FileStatus.UNRECOGNIZED for row in self.rows)
            processed = sum(
                row.status in {FileStatus.SUCCESS, FileStatus.FAILED, FileStatus.CANCELLED}
                for row in self.rows
            )
            total_bytes, pending_bytes = _size_statistics(self.rows)
            distribution = _type_distribution(self.rows)
            self.type_distribution_label.setText(
                f"{_('Types')}: "
                + (", ".join(f"{name}: {count}" for name, count in distribution.items())
                   if distribution else _("none"))
            )
            current_type = self.type_filter.currentData()
            self.type_filter.blockSignals(True)
            self.type_filter.clear()
            self.type_filter.addItem(_("All types"), None)
            for extension in distribution:
                if extension != UNKNOWN_TYPE:
                    self.type_filter.addItem(f".{extension}", extension)
                else:
                    self.type_filter.addItem(_(extension), UNKNOWN_TYPE)
            selected_index = self.type_filter.findData(current_type)
            self.type_filter.setCurrentIndex(max(0, selected_index))
            self.type_filter.blockSignals(False)
            self.total_stat.value_label.setText(str(len(self.rows)))  # type: ignore[attr-defined]
            self.total_size_stat.value_label.setText(  # type: ignore[attr-defined]
                f"{total_bytes:,} B"
            )
            self.pending_size_stat.value_label.setText(  # type: ignore[attr-defined]
                f"{pending_bytes:,} B"
            )
            self.recognized_stat.value_label.setText(str(recognized))  # type: ignore[attr-defined]
            self.unrecognized_stat.value_label.setText(str(unrecognized))  # type: ignore[attr-defined]
            self.processed_stat.value_label.setText(str(processed))  # type: ignore[attr-defined]

        def _update_progress(self, current: int, total: int, message: str) -> None:
            if total <= 0:
                self.progress.setRange(0, 0)
            else:
                self.progress.setRange(0, total)
                self.progress.setValue(min(current, total))
            self.progress.setFormat(message)
            self._set_status(message)

        def _set_busy(self, busy: bool, message: str | None = None) -> None:
            if message:
                self._set_status(message)
            self.scan_button.setEnabled(not busy and bool(self.source_edit.text().strip()))
            self.restore_button.setEnabled(not busy and self._has_pending_restore())
            self.cancel_button.setEnabled(busy)
            self.source_button.setEnabled(not busy)
            self.output_button.setEnabled(not busy)
            self.source_edit.setEnabled(not busy)
            self.output_edit.setEnabled(not busy)
            if not busy:
                self.progress.setRange(0, 1)
                self.progress.setValue(0)
                self.progress.setFormat(_("Ready"))

        def _has_pending_restore(self) -> bool:
            return bool(self.rows) and bool(self.output_edit.text().strip()) and any(
                _can_restore_row(row.status, row.extension) for row in self.rows
            )

        def _update_controls(self) -> None:
            busy = self._scan_thread is not None or self._restore_thread is not None
            self.scan_button.setEnabled(not busy and bool(self.source_edit.text().strip()))
            self.restore_button.setEnabled(not busy and self._has_pending_restore())
            self.cancel_button.setEnabled(busy)
            self.source_button.setEnabled(not busy)
            self.output_button.setEnabled(not busy)
            self.source_edit.setEnabled(not busy)
            self.output_edit.setEnabled(not busy)
            has_selection = self._selected_row() is not None
            self.apply_extension_button.setEnabled(not busy and has_selection)
            self.skip_button.setEnabled(not busy and has_selection)
            self.open_output_button.setEnabled(not busy and bool(self.output_edit.text().strip()))
            self.open_report_button.setEnabled(not busy and self._report_json_path is not None)
            self.open_log_button.setEnabled(not busy and self._report_text_path is not None)
            self.export_report_button.setEnabled(not busy and self._last_report is not None)

        def _set_status(self, message: str) -> None:
            self.status_label.setText(message)
            self.error_label.clear()

        def _set_error(self, message: str) -> None:
            self.status_label.setText(_("Action required"))
            self.error_label.setText(message)

        def _toggle_theme(self) -> None:
            self._dark_theme = not self._dark_theme
            self.theme_button.setText(_("Light theme") if self._dark_theme else _("Dark theme"))
            self._apply_theme()

        def _apply_theme(self) -> None:
            palette = QPalette()
            colors = {
                "window": "#101827" if self._dark_theme else "#F4F7FB",
                "surface": "#172235" if self._dark_theme else "#FFFFFF",
                "surface_alt": "#1D2B3D" if self._dark_theme else "#F8FAFC",
                "input": "#111C2C" if self._dark_theme else "#FFFFFF",
                "text": "#F1F5F9" if self._dark_theme else "#142033",
                "muted": "#AFC0D4" if self._dark_theme else "#5B6B82",
                "label": "#D8E2EE" if self._dark_theme else "#334155",
                "border": "#34465C" if self._dark_theme else "#D7E0EB",
                "primary": "#5B8DEF" if self._dark_theme else "#2563EB",
                "primary_hover": "#78A3FF" if self._dark_theme else "#1D4ED8",
                "selection": "#2E4F83" if self._dark_theme else "#DBEAFE",
                "selection_text": "#FFFFFF" if self._dark_theme else "#163B75",
                "error": "#FCA5A5" if self._dark_theme else "#B42318",
            }
            if self._dark_theme:
                palette.setColor(QPalette.ColorRole.Window, QColor(colors["window"]))
                palette.setColor(QPalette.ColorRole.Base, QColor(colors["input"]))
                palette.setColor(QPalette.ColorRole.AlternateBase, QColor(colors["surface_alt"]))
            else:
                palette.setColor(QPalette.ColorRole.Window, QColor(colors["window"]))
                palette.setColor(QPalette.ColorRole.Base, QColor(colors["input"]))
                palette.setColor(QPalette.ColorRole.AlternateBase, QColor(colors["surface_alt"]))
            palette.setColor(QPalette.ColorRole.Text, QColor(colors["text"]))
            palette.setColor(QPalette.ColorRole.WindowText, QColor(colors["text"]))
            palette.setColor(QPalette.ColorRole.Button, QColor(colors["surface"]))
            palette.setColor(QPalette.ColorRole.ButtonText, QColor(colors["text"]))
            palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors["muted"]))
            palette.setColor(QPalette.ColorRole.Highlight, QColor(colors["selection"]))
            palette.setColor(QPalette.ColorRole.HighlightedText, QColor(colors["selection_text"]))
            self.setPalette(palette)
            stylesheet = f"""
                QWidget {{
                    color: {colors['text']};
                    font-size: 13px;
                }}
                QWidget#centralWidget {{
                    background: {colors['window']};
                }}
                QScrollArea#workspaceScroll {{
                    background: {colors['window']};
                    border: 0;
                }}
                QScrollArea#workspaceScroll > QWidget > QWidget {{
                    background: {colors['window']};
                }}
                QScrollArea#selectedFileScroll {{
                    background: {colors['surface_alt']};
                    border: 0;
                }}
                QScrollArea#selectedFileScroll > QWidget > QWidget {{
                    background: {colors['surface_alt']};
                }}
                QLabel#title {{
                    color: {colors['text']};
                    font-size: 25px;
                    font-weight: 700;
                }}
                QLabel#subtitle {{
                    color: {colors['muted']};
                    font-size: 14px;
                }}
                QLabel#statValue {{
                    color: {colors['primary']};
                    font-size: 20px;
                    font-weight: 700;
                }}
                QLabel#statLabel {{
                    color: {colors['muted']};
                    font-size: 12px;
                }}
                QWidget#statCard {{
                    background: {colors['surface']};
                    border: 1px solid {colors['border']};
                    border-radius: 8px;
                }}
                QLabel#typeDistribution {{
                    color: {colors['muted']};
                    padding: 2px 4px;
                }}
                QLabel#status {{
                    color: {colors['label']};
                    font-weight: 600;
                }}
                QLabel#error, QLabel#errorDetail {{
                    color: {colors['error']};
                }}
                QLabel#selectedFile {{
                    color: {colors['text']};
                    font-weight: 600;
                }}
                QLabel#detailText, QLabel#previewPath {{
                    color: {colors['muted']};
                }}
                QGroupBox#detailGroup {{
                    background: {colors['surface_alt']};
                }}
                QGroupBox#detailGroup::title {{
                    background: {colors['surface_alt']};
                }}
                QWidget#hexPreview {{
                    background: {colors['surface_alt']};
                }}
                QGroupBox {{
                    color: {colors['label']};
                    background: {colors['surface']};
                    border: 1px solid {colors['border']};
                    border-radius: 8px;
                    margin-top: 10px;
                    padding-top: 12px;
                }}
                QGroupBox::title {{
                    color: {colors['label']};
                    subcontrol-origin: margin;
                    left: 12px;
                    padding: 0 6px;
                    background: {colors['surface']};
                }}
                QLineEdit, QComboBox, QPlainTextEdit, QTableWidget {{
                    color: {colors['text']};
                    background: {colors['input']};
                    border: 1px solid {colors['border']};
                    border-radius: 6px;
                }}
                QLineEdit, QComboBox {{
                    padding: 5px 32px 5px 9px;
                }}
                QLineEdit::placeholder {{
                    color: {colors['muted']};
                }}
                QComboBox QAbstractItemView {{
                    color: {colors['text']};
                    background: {colors['surface']};
                    selection-background-color: {colors['selection']};
                    selection-color: {colors['selection_text']};
                    border: 1px solid {colors['border']};
                }}
                QComboBox::drop-down {{
                    subcontrol-origin: padding;
                    subcontrol-position: top right;
                    width: 28px;
                    background: {colors['surface_alt']};
                    border-left: 1px solid {colors['border']};
                    border-top-right-radius: 6px;
                    border-bottom-right-radius: 6px;
                }}
                QComboBox::down-arrow {{
                    image: none;
                    width: 0;
                    height: 0;
                    border-left: 5px solid transparent;
                    border-right: 5px solid transparent;
                    border-top: 6px solid {colors['muted']};
                }}
                QPushButton {{
                    color: {colors['text']};
                    background: {colors['surface']};
                    border: 1px solid {colors['border']};
                    border-radius: 6px;
                    padding: 7px 12px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background: {colors['surface_alt']};
                    border-color: {colors['primary']};
                }}
                QPushButton:pressed {{
                    background: {colors['selection']};
                }}
                QPushButton#primaryButton {{
                    color: #FFFFFF;
                    background: {colors['primary']};
                    border-color: {colors['primary']};
                }}
                QPushButton#primaryButton:hover {{
                    background: {colors['primary_hover']};
                    border-color: {colors['primary_hover']};
                }}
                QPushButton:disabled {{
                    color: {colors['muted']};
                    background: {colors['surface_alt']};
                    border-color: {colors['border']};
                }}
                QTableWidget {{
                    alternate-background-color: {colors['surface_alt']};
                    gridline-color: {colors['border']};
                    selection-background-color: {colors['selection']};
                    selection-color: {colors['selection_text']};
                }}
                QTableWidget::item {{
                    padding: 5px;
                }}
                QHeaderView::section {{
                    color: {colors['label']};
                    background: {colors['surface_alt']};
                    border: 0;
                    border-bottom: 1px solid {colors['border']};
                    padding: 8px 6px;
                    font-weight: 600;
                }}
                QProgressBar {{
                    color: {colors['text']};
                    background: {colors['surface_alt']};
                    border: 1px solid {colors['border']};
                    border-radius: 5px;
                    text-align: center;
                }}
                QProgressBar::chunk {{
                    background: {colors['primary']};
                    border-radius: 4px;
                }}
                QSplitter::handle {{
                    background: {colors['border']};
                    height: 6px;
                }}
                QScrollBar:vertical {{
                    background: {colors['surface_alt']};
                    width: 12px;
                    margin: 2px 0 2px 2px;
                }}
                QScrollBar::handle:vertical {{
                    background: {colors['border']};
                    border-radius: 5px;
                    min-height: 36px;
                }}
                QScrollBar::handle:vertical:hover {{
                    background: {colors['muted']};
                }}
                QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                    height: 0;
                }}
                QPushButton:focus, QLineEdit:focus, QComboBox:focus,
                QTableWidget:focus, QPlainTextEdit:focus {{
                    border: 2px solid {colors['primary']};
                }}
            """
            self.setStyleSheet(stylesheet)
