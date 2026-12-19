"""QObject workers used by the desktop application.

The workers contain the service calls and cancellation callbacks.  Widgets
only create and connect them, so scanning and copying never block the Qt GUI
thread.
"""

from __future__ import annotations

from pathlib import Path
from threading import Event

from chkrestorer.domain import ConflictStrategy, RecoveryItem, ScanRequest
from chkrestorer.i18n import gettext as _
from chkrestorer.services import Detector, Restorer, Scanner

from .widgets.hex_preview import read_preview

try:
    from PySide6.QtCore import QObject, Signal, Slot
except ImportError as error:  # pragma: no cover - depends on environment
    _qt_error = error
    class _UnavailableWorker:
        def __init__(self, *args, **kwargs):
            raise RuntimeError(
                _("PySide6 is required for CHKRestorer workers")
            ) from _qt_error

    ScanWorker = _UnavailableWorker
    RestoreWorker = _UnavailableWorker
    PreviewWorker = _UnavailableWorker
else:

    class PreviewWorker(QObject):
        """Read the bounded HEX preview without blocking the GUI thread."""

        finished = Signal(object, bytes)
        error = Signal(object, str)

        def __init__(self, path: Path) -> None:
            super().__init__()
            self.path = path

        def cancel(self) -> None:
            """Allow the window shutdown path to use one worker cancellation API."""
            return

        @Slot()
        def run(self) -> None:
            try:
                self.finished.emit(self.path, read_preview(self.path))
            except OSError as error:
                self.error.emit(self.path, str(error))

    class ScanWorker(QObject):
        """Run Scanner and Detector in a QThread-owned object."""

        progress = Signal(int, int, str)
        item = Signal(object)
        error = Signal(str)
        finished = Signal(object)
        cancelled = Signal()

        def __init__(
            self,
            request: ScanRequest,
            scanner: Scanner | None = None,
            detector: Detector | None = None,
        ) -> None:
            super().__init__()
            self.request = request
            self.scanner = scanner or Scanner()
            self.detector = detector or Detector()
            self._cancel_event = Event()

        def cancel(self) -> None:
            """Request cancellation without requiring a queued Qt call."""
            self._cancel_event.set()

        @Slot()
        def run(self) -> None:
            try:
                candidates = self.scanner.scan(
                    self.request,
                    progress=lambda count, path: self.progress.emit(count, 0, path),
                    cancel=self._cancel_event.is_set,
                )
                results = self.detector.detect_many(
                    candidates,
                    progress=lambda count, path: self.progress.emit(
                        count, len(candidates), path
                    ),
                    cancel=self._cancel_event.is_set,
                )
                for result in results:
                    self.item.emit(result)
                if self._cancel_event.is_set():
                    self.cancelled.emit()
                self.finished.emit(results)
            except Exception as error:  # noqa: BLE001 - worker must signal all failures
                self.error.emit(f"{type(error).__name__}: {error}")
                if self._cancel_event.is_set():
                    self.cancelled.emit()
                self.finished.emit([])


    class RestoreWorker(QObject):
        """Run Restorer in a QThread-owned object."""

        progress = Signal(int, int, str)
        item = Signal(object)
        error = Signal(str)
        finished = Signal(object)
        cancelled = Signal()

        def __init__(
            self,
            items: list[RecoveryItem],
            output_dir: Path,
            conflict: ConflictStrategy,
            *,
            source_dir: Path | None = None,
            restorer: Restorer | None = None,
        ) -> None:
            super().__init__()
            self.items = items
            self.output_dir = output_dir
            self.conflict = conflict
            self.source_dir = source_dir
            self.restorer = restorer or Restorer()
            self._cancel_event = Event()

        def cancel(self) -> None:
            """Request cancellation without requiring a queued Qt call."""
            self._cancel_event.set()

        @Slot()
        def run(self) -> None:
            try:
                report = self.restorer.restore(
                    self.items,
                    self.output_dir,
                    self.conflict,
                    progress=self._progress,
                    cancel=self._cancel_event.is_set,
                    source_dir=self.source_dir,
                )
                for item in report.items:
                    self.item.emit(item)
                if self._cancel_event.is_set():
                    self.cancelled.emit()
                self.finished.emit(report)
            except Exception as error:  # noqa: BLE001 - worker must signal all failures
                self.error.emit(f"{type(error).__name__}: {error}")
                if self._cancel_event.is_set():
                    self.cancelled.emit()
                self.finished.emit(None)

        def _progress(self, count: int, path: str) -> None:
            self.progress.emit(count, len(self.items), path)
            if 0 < count <= len(self.items):
                self.item.emit(self.items[count - 1])
