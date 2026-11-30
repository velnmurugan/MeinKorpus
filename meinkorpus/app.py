"""Entry point. `python -m meinkorpus` or the `meinkorpus` script."""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from meinkorpus import APP_NAME, __version__
from meinkorpus.core.db import Database
from meinkorpus.ui.main_window import MainWindow
from meinkorpus.ui.style import QSS


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(APP_NAME)
    app.setStyleSheet(QSS)
    db = Database()
    from meinkorpus.core import i18n
    i18n.load(db)
    i18n.install(app)
    win = MainWindow(db)
    i18n.translate_widget(win)
    win.showMaximized()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
