"""Optional PySide6 desktop application for CHKRestorer.

Importing the core package does not require PySide6.  GUI objects are loaded
only when requested so the CLI remains usable in a headless environment.
"""

__all__ = ["MainWindow", "create_application"]


def __getattr__(name: str):
    if name == "MainWindow":
        from .main_window import MainWindow

        return MainWindow
    if name == "create_application":
        from .app import create_application

        return create_application
    raise AttributeError(name)
