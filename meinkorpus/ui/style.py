"""Light, calm stylesheet. One place to tweak the look."""

QSS = """
QMainWindow, QWidget { font-size: 13px; }
QToolBar { spacing: 6px; padding: 4px; border: none; }
QTreeWidget { border: none; background: palette(base); }
QTreeWidget::item { padding: 4px 2px; }
QTreeWidget::item:selected { background: #dbe7f7; color: black; border-radius: 4px; }
QTableView { border: none; gridline-color: transparent; selection-background-color: #dbe7f7; selection-color: black; }
QTableView::item { padding: 3px 6px; }
QHeaderView::section { background: palette(window); border: none; border-bottom: 1px solid #ddd; padding: 4px 6px; font-weight: 600; }
QLineEdit#search { padding: 6px 10px; border: 1px solid #ccc; border-radius: 14px; }
QTextEdit { border: 1px solid #ddd; border-radius: 4px; }
QLabel#title { font-size: 16px; font-weight: 600; }
QLabel#muted { color: #777; }
QFrame#tagchip { background: #eee; border-radius: 9px; padding: 1px 8px; }
QPushButton#primary { background: #2f6fdb; color: white; border: none; padding: 6px 14px; border-radius: 4px; }
QPushButton#primary:hover { background: #255bb8; }
QStatusBar { color: #666; }
"""
