"""Application factory for the optional PySide6 workbench."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from chkrestorer.i18n import gettext as _

try:
    from PySide6.QtWidgets import QApplication
except ImportError as error:  # pragma: no cover - depends on environment
    _qt_error = error
    QApplication = object  # type: ignore[assignment,misc]

    def create_application(argv: Sequence[str] | None = None) -> QApplication:
        raise RuntimeError(
            _("PySide6 is required for the CHKRestorer desktop application")
        ) from _qt_error

else:

    def create_application(argv: Sequence[str] | None = None) -> QApplication:
        """Return the process QApplication, creating it when necessary."""
        application = QApplication.instance()
        if application is None:
            application = QApplication(list(sys.argv if argv is None else argv))
        application.setApplicationName("CHKRestorer")
        application.setApplicationDisplayName("CHKRestorer")
        application.setStyle("Fusion")
        return application


def main(argv: Sequence[str] | None = None) -> int:
    """Launch the desktop application for the ``chkrestorer-gui`` script."""
    from chkrestorer.gui.main_window import MainWindow

    application = create_application(argv)
    window = MainWindow()
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
