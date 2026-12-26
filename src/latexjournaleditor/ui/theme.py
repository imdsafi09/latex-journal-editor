"""Colours, icons and the style sheet. Cyan and magenta come from printers' proof marks."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette
from PySide6.QtWidgets import QApplication

LIGHT = {
    "bg": "#E9EDF1", "panel": "#F6F8FA", "surface": "#FFFFFF", "raised": "#FFFFFF", "line": "#D3DAE1", "text": "#17212B", "dim": "#5B6B7A", "accent": "#00708F", "accent2": "#B4155B",
    "on_accent": "#FFFFFF", "hover": "#DDE6EC", "press": "#C9D7E0", "select": "#BFE0EC", "current": "#F1F6F9", "error": "#C62828", "warning": "#A65F00", "info": "#2C6BA0", "ok": "#1E7B46",
    "cmd": "#00607C", "env": "#8A3B00", "math": "#5B3A9B", "comment": "#6E7F8D", "key": "#1E7B46", "brace": "#7A8894", "string": "#A3365F", "gutter": "#8895A1", "paper": "#C7CFD7", "add": "#D5F0DF", "del": "#FBDADA",
}
DARK = {
    "bg": "#101418", "panel": "#181E24", "surface": "#1D242B", "raised": "#242C35", "line": "#323C47", "text": "#DDE5EC", "dim": "#94A3B1", "accent": "#4FC0DE", "accent2": "#F078A8",
    "on_accent": "#062029", "hover": "#2A343E", "press": "#35424E", "select": "#1F5265", "current": "#232C34", "error": "#FF8A80", "warning": "#F2B45C", "info": "#83BDF0", "ok": "#74D19B",
    "cmd": "#6CCBE5", "env": "#F0A66B", "math": "#BFA5F5", "comment": "#7E8D9A", "key": "#8FD6A6", "brace": "#8795A2", "string": "#F29BBB", "gutter": "#667684", "paper": "#0B0E11", "add": "#1D4A31", "del": "#5A2A2D",
}
C = dict(LIGHT)
name = "light"


def color(k: str, alpha: int = 255) -> QColor:
    c = QColor(C[k])
    c.setAlpha(alpha)
    return c


def icon(n: str, role: str = "text", off: str = "") -> QIcon:
    import qtawesome as qta

    return qta.icon(n, color=C[role], color_disabled=C["line"], **({"color_on": C[off]} if off else {}))


def mono(size: float = 11, family: str = "") -> QFont:
    have = set(QFontDatabase.families())
    f = next((x for x in (family, "Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Menlo") if x in have), "")
    q = QFont(f) if f else QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    q.setStyleHint(QFont.StyleHint.Monospace)
    q.setPointSizeF(size)
    return q


def apply(app: QApplication, which: str) -> None:
    global name
    name = which if which in ("light", "dark") else "light"
    C.clear()
    C.update(DARK if name == "dark" else LIGHT)
    app.setStyle("Fusion")
    p = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    for r, k in ((R.Window, "panel"), (R.WindowText, "text"), (R.Base, "surface"), (R.AlternateBase, "panel"), (R.Text, "text"), (R.Button, "raised"), (R.ButtonText, "text"),
                 (R.ToolTipBase, "raised"), (R.ToolTipText, "text"), (R.Highlight, "select"), (R.HighlightedText, "text"), (R.Link, "accent"), (R.PlaceholderText, "dim"), (R.Mid, "line"), (R.Accent, "accent")):
        p.setColor(r, color(k))
    for r in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(G.Disabled, r, color("dim", 130))
    app.setPalette(p)
    f = QFont("Segoe UI")
    f.setPointSizeF(9.5)
    app.setFont(f)
    app.setStyleSheet(_qss())


def _arrows() -> dict[str, str]:
    """Qt style sheets can only draw arrows from image files."""
    from ..core import paths

    out = {}
    d = paths.sub("theme")
    for k, n in (("DOWN", "mdi6.chevron-down"), ("UP", "mdi6.chevron-up"), ("CHECK", "mdi6.check-bold"), ("CLOSE", "mdi6.close")):
        f = d / f"{name}-{k.lower()}.png"
        icon(n, "on_accent" if k == "CHECK" else "dim").pixmap(32, 32).save(str(f))
        out[k] = f.as_posix()
    return out


def _qss() -> str:
    s = """
QComboBox::drop-down { border: 0; width: 20px; }
QComboBox::down-arrow { image: url(@@DOWN); width: 14px; height: 14px; }
QTabBar { qproperty-drawBase: 0; }
QTabBar::close-button { image: url(@@CLOSE); width: 14px; height: 14px; subcontrol-position: right; border-radius: 3px; margin: 2px; }
QTabBar::close-button:hover { background: @press; }
QSpinBox::up-button, QDoubleSpinBox::up-button { border: 0; width: 18px; subcontrol-position: top right; }
QSpinBox::down-button, QDoubleSpinBox::down-button { border: 0; width: 18px; subcontrol-position: bottom right; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(@@UP); width: 12px; height: 12px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(@@DOWN); width: 12px; height: 12px; }
QCheckBox::indicator, QTreeView::indicator, QListView::indicator { width: 14px; height: 14px; border: 1px solid @dim; border-radius: 3px; background: @surface; }
QCheckBox::indicator:checked, QTreeView::indicator:checked, QListView::indicator:checked { background: @accent; border: 1px solid @accent; image: url(@@CHECK); }
QCheckBox::indicator:disabled { border: 1px solid @line; }
QLabel#warn { color: @warning; } QLabel#dim { color: @dim; } QLabel#h1 { font-size: 17pt; } QLabel#h2 { font-size: 12pt; font-weight: 600; } QLabel#ok { color: @ok; } QLabel#error { color: @error; }
QMainWindow, QDialog { background: @panel; }
QMainWindow::separator { background: @line; width: 5px; height: 5px; }
QMainWindow::separator:hover { background: @accent; }
QToolTip { background: @raised; color: @text; border: 1px solid @line; padding: 5px 7px; }
QDockWidget { titlebar-close-icon: none; titlebar-normal-icon: none; }
QTabWidget::pane { border: 0; background: @surface; }
QTabBar { background: transparent; }
QTabBar::tab { background: transparent; color: @dim; padding: 7px 14px; border: 0; border-top: 2px solid transparent; }
QTabBar::tab:hover { color: @text; background: @hover; }
QTabBar::tab:selected { color: @text; background: @surface; border-top: 2px solid @accent; }
QTabBar#side::tab { border-top: 0; border-bottom: 2px solid transparent; padding: 6px 10px; }
QTabBar#side::tab:selected { background: transparent; border-bottom: 2px solid @accent; }
QTreeView, QListView, QTableView, QTreeWidget, QListWidget, QTableWidget { background: @surface; border: 1px solid @line; alternate-background-color: @panel; outline: 0; }
QTreeView#flat, QTreeWidget#flat, QListWidget#flat, QPlainTextEdit#flat, QTextBrowser#flat { border: 0; background: @panel; }
QTreeView::item, QListView::item { padding: 3px 2px; }
QTreeView::item:hover, QListView::item:hover { background: @hover; }
QTreeView::item:selected, QListView::item:selected, QTableView::item:selected { background: @select; color: @text; }
QHeaderView::section { background: @panel; color: @dim; border: 0; border-bottom: 1px solid @line; border-right: 1px solid @line; padding: 5px 7px; }
QTableCornerButton::section { background: @panel; border: 0; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit, QTextBrowser { background: @surface; color: @text; border: 1px solid @line; border-radius: 4px; padding: 3px 6px; selection-background-color: @select; selection-color: @text; }
QPlainTextEdit#code, QTextEdit#visual { border: 0; border-radius: 0; padding: 0; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid @accent; }
QComboBox QAbstractItemView { background: @raised; color: @text; border: 1px solid @line; selection-background-color: @select; selection-color: @text; }
QPushButton { background: @raised; color: @text; border: 1px solid @line; border-radius: 4px; padding: 6px 14px; }
QPushButton:hover { background: @hover; }
QPushButton:pressed { background: @press; }
QPushButton:focus { border: 1px solid @accent; }
QPushButton:default, QPushButton#primary { background: @accent; color: @on_accent; border: 1px solid @accent; }
QPushButton:disabled { color: @dim; background: @panel; border: 1px solid @line; }
QToolButton { background: transparent; color: @text; border: 1px solid transparent; border-radius: 4px; padding: 3px; }
QToolButton:hover { background: @hover; }
QToolButton:pressed { background: @press; }
QToolButton:checked { background: @select; }
QToolButton:focus { border: 1px solid @accent; }
QToolButton::menu-indicator { image: none; }
QMenu { background: @raised; color: @text; border: 1px solid @line; padding: 5px; }
QMenu::item { padding: 6px 26px 6px 10px; border-radius: 3px; }
QMenu::item:selected { background: @select; }
QMenu::item:disabled { color: @dim; }
QMenu::separator { height: 1px; background: @line; margin: 5px 6px; }
QStatusBar { background: @bg; color: @dim; }
QStatusBar::item { border: 0; }
QSplitter::handle { background: @line; }
QSplitter::handle:hover { background: @accent; }
QGroupBox { border: 1px solid @line; border-radius: 5px; margin-top: 11px; padding-top: 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 9px; padding: 0 4px; color: @dim; }
QProgressBar { background: @panel; border: 1px solid @line; border-radius: 4px; text-align: center; color: @text; min-height: 16px; }
QProgressBar::chunk { background: @select; border-radius: 3px; }
QScrollBar:vertical { background: transparent; width: 12px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 0; }
QScrollBar::handle { background: @press; border-radius: 4px; margin: 2px; min-height: 28px; min-width: 28px; }
QScrollBar::handle:hover { background: @dim; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
#ribbon { background: @panel; border-bottom: 1px solid @line; }
#ribbonTop { background: @bg; }
#ribbonTop QTabBar::tab { padding: 7px 13px; font-size: 9.5pt; border-top: 0; }
#ribbonTop QTabBar::tab:selected { background: @panel; color: @accent; border-top: 0; }
#ribbonGroupTitle { color: @dim; font-size: 8pt; }
#ribbonSep { background: @line; }
#dockTitle { background: @panel; border-bottom: 1px solid @line; }
#dockTitle QLabel { color: @dim; font-weight: 600; }
#notice { background: @raised; border: 0; border-bottom: 1px solid @line; border-left: 4px solid @accent; }
#notice[kind="warning"] { border-left: 4px solid @warning; }
#notice[kind="error"] { border-left: 4px solid @error; }
#h1 { font-size: 15pt; font-weight: 600; }
#h2 { font-size: 11pt; font-weight: 600; }
#dim { color: @dim; }
"""
    for k, v in _arrows().items():
        s = s.replace("@@" + k, v)
    for k in sorted(C, key=len, reverse=True):
        s = s.replace("@" + k + ";", C[k] + ";").replace("@" + k + " ", C[k] + " ")
    return s
