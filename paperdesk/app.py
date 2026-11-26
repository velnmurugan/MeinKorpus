"""Entry point. `python -m paperdesk` or the `paperdesk` script."""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from paperdesk import APP_NAME, __version__
from paperdesk.core.db import Database
from paperdesk.ui.main_window import MainWindow
from paperdesk.ui.style import QSS


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(APP_NAME)
    app.setStyleSheet(QSS)
    db = Database()
    win = MainWindow(db)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
