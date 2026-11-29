# PyInstaller spec. Build: pyinstaller meinkorpus.spec
# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

a = Analysis(
    ["meinkorpus/app.py"],
    pathex=["."],
    datas=[("meinkorpus/core/schema.sql", "meinkorpus/core"), ("meinkorpus/resources/csl", "meinkorpus/resources/csl")] + collect_data_files("pypdf") + collect_data_files("citeproc"),
    hiddenimports=["PySide6.QtPdf", "PySide6.QtPdfWidgets"],
    excludes=["PySide6.QtNetwork", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "PySide6.QtWebSockets", "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtRemoteObjects",
              "PySide6.QtQml", "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtMultimedia",
              "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtLocation", "PySide6.QtPositioning"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="MeinKorpus",
    console=False,
    icon=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="MeinKorpus")
