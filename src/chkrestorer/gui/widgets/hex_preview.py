"""A small, bounded hexadecimal preview widget."""

from __future__ import annotations

from pathlib import Path

from chkrestorer.i18n import gettext as _

MAX_PREVIEW_BYTES = 256


def read_preview(path: Path, limit: int = MAX_PREVIEW_BYTES) -> bytes:
    """Read at most ``limit`` bytes from a source file for inspection."""
    if limit < 0:
        raise ValueError(_("Preview limit must not be negative"))
    with path.open("rb") as stream:
        return stream.read(min(limit, MAX_PREVIEW_BYTES))


def format_hex(data: bytes) -> str:
    """Format bytes as offset, hexadecimal bytes, and printable text."""
    lines: list[str] = []
    for offset in range(0, len(data), 16):
        chunk = data[offset : offset + 16]
        hex_part = " ".join(f"{value:02X}" for value in chunk)
        hex_part = f"{hex_part:<47}"
        text_part = "".join(chr(value) if 32 <= value < 127 else "." for value in chunk)
        lines.append(f"{offset:08X}  {hex_part}  {text_part}")
    return "\n".join(lines) if lines else _("No bytes available.")


try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QPlainTextEdit, QVBoxLayout, QWidget
except ImportError as error:  # pragma: no cover - depends on environment
    _qt_error = error
    class HexPreview:
        def __init__(self, *args, **kwargs):
            raise RuntimeError(
                _("PySide6 is required for the HEX preview")
            ) from _qt_error
else:

    class HexPreview(QWidget):
        """Read-only preview that receives already-read bytes from the window."""

        def __init__(self, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            self.path_label = QLabel(_("No file selected"))
            self.path_label.setObjectName("previewPath")
            self.editor = QPlainTextEdit()
            self.editor.setObjectName("hexEditor")
            self.editor.setReadOnly(True)
            self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            self.editor.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            self.editor.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            self.editor.setPlaceholderText(_("Select a file to inspect its first 256 bytes."))
            self.editor.setMinimumHeight(128)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(self.path_label)
            layout.addWidget(self.editor)

        def set_data(self, data: bytes, path: Path | None = None) -> None:
            self.path_label.setText(str(path) if path is not None else _("No file selected"))
            self.editor.setPlainText(format_hex(data))

        def clear_preview(self) -> None:
            self.path_label.setText(_("No file selected"))
            self.editor.clear()

        def retranslate_ui(self) -> None:
            """Refresh user-facing empty-state text after a language change."""
            if not self.editor.toPlainText():
                self.path_label.setText(_("No file selected"))
            self.editor.setPlaceholderText(_("Select a file to inspect its first 256 bytes."))
