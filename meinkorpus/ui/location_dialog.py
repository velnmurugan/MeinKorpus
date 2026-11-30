"""Library location: keep the library in a synced or external folder, or switch to one."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QLabel, QMessageBox, QProgressDialog, QPushButton, QVBoxLayout,
)

from meinkorpus.core.i18n import tr
from meinkorpus.core import paths


class LocationDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Library location")
        self.setMinimumWidth(560)
        self.changed = False
        lay = QVBoxLayout(self)
        cur = paths.data_dir()
        how = "environment variable MEINKORPUS_HOME" if paths.is_custom_location() and not paths.custom_location() else \
              ("location.txt pointer" if paths.custom_location() else "default")
        self.info = QLabel(f"<b>{tr('Current library')}:</b> {cur}<br><span style='color:#607d8b'>({tr(how)}; {tr('database + PDFs + notes images live here')})</span>")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        txt = QLabel("To use the same library on two PCs, put it in a folder that is synced (OneDrive, Nextcloud, Dropbox) or on a "
                     "USB drive and point each PC to it. Close MeinKorpus on one PC before opening it on the other; the "
                     "database is a single file and must not be edited on both sides at once.")
        txt.setWordWrap(True)
        lay.addWidget(txt)
        b1 = QPushButton("Move this library to another folder…")
        b1.setToolTip("Copies database and PDFs; the old copy stays as a backup")
        b1.clicked.connect(self._move)
        b2 = QPushButton("Use an existing library in another folder…")
        b2.setToolTip("Choose a folder that already contains meinkorpus.sqlite3 (e.g. synced from your other PC)")
        b2.clicked.connect(self._use)
        b3 = QPushButton("Back to the default location")
        b3.clicked.connect(self._reset)
        b3.setEnabled(paths.custom_location() is not None)
        for b in (b1, b2, b3):
            lay.addWidget(b)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        lay.addWidget(bb)

    def _move(self):
        d = QFileDialog.getExistingDirectory(self, "Folder for the library (e.g. inside OneDrive)")
        if not d:
            return
        dest = Path(d)
        if any(dest.iterdir()) and not (dest / "meinkorpus.sqlite3").exists():
            if QMessageBox.question(self, "Not empty", f"{dest} is not empty. Copy the library into it anyway?") != QMessageBox.Yes:
                return
        dlg = QProgressDialog("Copying…", None, 0, 1, self)
        dlg.setWindowModality(Qt.WindowModal)

        def prog(i, n, name):
            dlg.setMaximum(n)
            dlg.setValue(i)
            dlg.setLabelText(name)
            QApplication.processEvents()
        paths.move_library(dest, prog)
        dlg.close()
        self.changed = True
        QMessageBox.information(self, "Moved", f"The library now lives in\n{dest}\n\nMeinKorpus will use it after a restart. "
                                               f"The old copy in the default folder is kept as a backup.")
        self.accept()

    def _use(self):
        d = QFileDialog.getExistingDirectory(self, "Folder that contains meinkorpus.sqlite3")
        if not d:
            return
        if not (Path(d) / "meinkorpus.sqlite3").exists():
            QMessageBox.warning(self, "No library", "That folder has no meinkorpus.sqlite3.")
            return
        paths.set_custom_location(Path(d))
        self.changed = True
        QMessageBox.information(self, "Switched", f"MeinKorpus will open the library in\n{d}\nafter a restart.")
        self.accept()

    def _reset(self):
        paths.set_custom_location(None)
        self.changed = True
        QMessageBox.information(self, "Default", "The default location will be used after a restart.")
        self.accept()
