"""外观主题模块：配色集中管理，切换时重新生成全局样式。

当前提供 4 套深色配色；新增主题只要在 THEMES 里加一组 Theme 即可。
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Theme:
    key: str
    name: str
    window_bg: str
    panel_bg: str
    top_bg: str
    input_bg: str
    card_bg: str
    card_active_bg: str
    button_bg: str
    button_hover: str
    selected_bg: str
    border: str
    border_soft: str
    text: str
    label: str
    dim: str
    title: str
    accent: str
    accent_strong: str
    error: str
    disabled: str
    canvas_bg: tuple[float, float, float]


THEMES: dict[str, Theme] = {
    "deep_blue": Theme(
        key="deep_blue",
        name="深夜蓝",
        window_bg="#0C0E12",
        panel_bg="#14171D",
        top_bg="#10131A",
        input_bg="#0C0E12",
        card_bg="#12151B",
        card_active_bg="#171B22",
        button_bg="#202633",
        button_hover="#28303F",
        selected_bg="#2E3644",
        border="#232833",
        border_soft="#2E3644",
        text="#DDE4EE",
        label="#C7CEDA",
        dim="#8C97A8",
        title="#E8EDF5",
        accent="#F5D78E",
        accent_strong="#E0A526",
        error="#E07A6A",
        disabled="#5C6675",
        canvas_bg=(0.055, 0.062, 0.075),
    ),
    "graphite": Theme(
        key="graphite",
        name="石墨灰",
        window_bg="#0E0E10",
        panel_bg="#161719",
        top_bg="#121315",
        input_bg="#0B0C0D",
        card_bg="#151618",
        card_active_bg="#1C1D20",
        button_bg="#24252A",
        button_hover="#2D2F34",
        selected_bg="#34363C",
        border="#26282D",
        border_soft="#383A40",
        text="#E4E5E8",
        label="#C9CBD0",
        dim="#979AA1",
        title="#F1F2F4",
        accent="#D9C98F",
        accent_strong="#C7A94F",
        error="#E08375",
        disabled="#606269",
        canvas_bg=(0.058, 0.059, 0.062),
    ),
    "midnight_purple": Theme(
        key="midnight_purple",
        name="暗夜紫",
        window_bg="#0C0A12",
        panel_bg="#15111F",
        top_bg="#110E1A",
        input_bg="#0A0810",
        card_bg="#120F1B",
        card_active_bg="#1A1428",
        button_bg="#241E33",
        button_hover="#2E2740",
        selected_bg="#372D4C",
        border="#241F31",
        border_soft="#3A314D",
        text="#E4DEEE",
        label="#C9BEDD",
        dim="#998FAB",
        title="#F1ECFA",
        accent="#D9C6FF",
        accent_strong="#B796F5",
        error="#E48A8A",
        disabled="#645C75",
        canvas_bg=(0.055, 0.045, 0.082),
    ),
    "forest": Theme(
        key="forest",
        name="森林绿",
        window_bg="#0A0F0D",
        panel_bg="#111917",
        top_bg="#0D1412",
        input_bg="#090E0C",
        card_bg="#0F1613",
        card_active_bg="#15201B",
        button_bg="#1E2B27",
        button_hover="#283A34",
        selected_bg="#30483F",
        border="#1F2D28",
        border_soft="#334940",
        text="#DDEAE5",
        label="#C3D6CE",
        dim="#8FA69D",
        title="#EAF5F0",
        accent="#CDE8B5",
        accent_strong="#9FD47B",
        error="#E08075",
        disabled="#5B6C65",
        canvas_bg=(0.045, 0.065, 0.055),
    ),
}

DEFAULT_THEME_KEY = "deep_blue"
_current = THEMES[DEFAULT_THEME_KEY]


def current() -> Theme:
    return _current


def get(key: str) -> Theme:
    return THEMES.get(key, THEMES[DEFAULT_THEME_KEY])


def build_qss(theme: Theme) -> str:
    t = theme
    return f"""
    QMainWindow, QDialog {{
        background: {t.panel_bg}; color: {t.text};
    }}
    QWidget {{ color: {t.text}; }}
    QLabel {{ color: {t.label}; }}
    QLabel#title {{ color: {t.title}; font-size: 16px; font-weight: 600; }}
    QLabel#stateTitle {{ color: {t.title}; font-size: 13px; font-weight: 600; }}
    QLabel#sub {{ color: {t.dim}; font-size: 11px; }}
    QLabel#spaceName {{ color: {t.accent}; font-size: 12px; font-weight: 600; }}
    QLabel#opsTitle {{ color: {t.dim}; font-size: 11px; font-weight: 600; }}
    QLabel#netTitle {{ color: {t.title}; font-size: 14px; font-weight: 600; }}
    QLabel#netSub {{ color: {t.dim}; font-size: 11px; }}
    QLabel#order {{ color: {t.accent}; font-size: 13px; font-weight: 600; }}
    QLabel#progress {{ color: {t.dim}; font-size: 11px; }}
    QLabel#message {{ color: {t.dim}; font-size: 11px; }}
    QLabel#message[error="true"], QLabel#error {{ color: {t.error}; }}
    QLabel#hint {{ color: {t.dim}; font-size: 11px; }}
    QLabel#status {{ color: {t.accent}; font-size: 12px; }}

    QPushButton {{
        color: {t.text}; background: {t.button_bg};
        border: 1px solid {t.border_soft}; border-radius: 6px; padding: 6px 10px;
    }}
    QPushButton:hover {{ background: {t.button_hover}; }}
    QPushButton:disabled {{ color: {t.disabled}; background: {t.top_bg}; }}
    QPushButton#primaryButton {{
        color: #1B1408;
        background: qlineargradient(
            x1:0, y1:0, x2:0, y2:1,
            stop:0 {t.accent}, stop:1 {t.accent_strong}
        );
        border: 1px solid {t.accent_strong}; border-radius: 8px;
        padding: 10px 14px; font-weight: 700; font-size: 13px;
    }}
    QPushButton#primaryButton:hover {{ background: {t.accent_strong}; }}
    QPushButton#primaryButton:pressed {{ background: {t.accent}; }}
    QToolButton#cardAction {{
        padding: 2px 6px; font-size: 10px; border-radius: 4px;
    }}
    QToolButton#cardPrimary {{
        padding: 2px 8px; font-size: 10px; font-weight: 700;
        color: #1B1408;
        background: qlineargradient(
            x1:0, y1:0, x2:0, y2:1,
            stop:0 {t.accent}, stop:1 {t.accent_strong}
        );
        border: 1px solid {t.accent_strong}; border-radius: 4px;
    }}
    QToolButton#cardPrimary:hover {{ background: {t.accent_strong}; }}
    QToolButton#cardRecording {{
        padding: 2px 6px; font-size: 10px; border-radius: 4px;
        color: #1B1408; background: {t.error}; border: 1px solid {t.error};
    }}
    QToolButton#cardAction[compact="true"],
    QToolButton#cardPrimary[compact="true"],
    QToolButton#cardRecording[compact="true"] {{
        padding: 1px 3px; font-size: 8px; border-radius: 3px;
    }}
    QToolButton {{
        color: {t.text}; background: {t.button_bg};
        border: 1px solid {t.border_soft}; border-radius: 6px; padding: 7px 14px;
    }}
    QToolButton:hover {{ background: {t.button_hover}; }}
    QToolButton:disabled {{ color: {t.disabled}; background: {t.top_bg}; }}
    QToolButton#panelToggle {{
        color: {t.label}; background: {t.panel_bg};
        border: 1px solid {t.border}; border-radius: 0;
        padding: 0; font-size: 10px;
    }}
    QToolButton#panelToggle:hover {{
        background: {t.button_hover}; color: {t.text};
    }}

    QLineEdit, QPlainTextEdit, QTextEdit {{
        color: {t.text}; background: {t.input_bg};
        border: 1px solid {t.border_soft}; border-radius: 5px; padding: 5px;
    }}
    QComboBox {{
        color: {t.text}; background: {t.button_bg};
        border: 1px solid {t.border_soft}; border-radius: 6px; padding: 4px 8px;
    }}
    QComboBox QAbstractItemView {{
        color: {t.text}; background: {t.panel_bg};
        border: 1px solid {t.border_soft};
        selection-background-color: {t.selected_bg};
    }}

    QTreeWidget, QListWidget {{
        color: {t.text}; background: {t.input_bg};
        border: 1px solid {t.border_soft}; border-radius: 5px;
    }}
    QTreeWidget::item, QListWidget::item {{ padding: 3px 4px; }}
    QTreeWidget::item:selected, QListWidget::item:selected {{
        background: {t.selected_bg};
    }}
    QHeaderView::section {{
        color: {t.dim}; background: {t.top_bg};
        border: none; border-bottom: 1px solid {t.border_soft}; padding: 4px;
    }}

    QTabWidget::pane {{
        border: 1px solid {t.border}; border-radius: 4px;
    }}
    QTabBar::tab {{
        color: {t.dim}; background: {t.input_bg}; padding: 3px 10px;
    }}
    QTabBar::tab:selected {{ color: {t.title}; background: {t.selected_bg}; }}

    QCheckBox {{ color: {t.label}; padding: 3px 0; }}
    QGroupBox {{
        color: {t.dim}; border: 1px solid {t.border};
        border-radius: 6px; margin-top: 10px; font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin; left: 10px; padding: 0 4px;
    }}

    QSlider::groove:horizontal {{
        height: 4px; background: {t.border_soft}; border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        width: 12px; margin: -5px 0; border-radius: 6px;
        background: {t.accent_strong};
    }}

    QMenu {{
        color: {t.text}; background: {t.panel_bg};
        border: 1px solid {t.border_soft};
    }}
    QMenu::item {{ padding: 4px 20px; }}
    QMenu::item:selected {{ background: {t.selected_bg}; }}
    QMenu::item:disabled {{ color: {t.disabled}; }}
    QMenu::separator {{ height: 1px; background: {t.border}; margin: 4px 8px; }}

    QFrame#opsBar {{
        background: {t.top_bg}; border-bottom: 1px solid {t.border};
    }}
    QFrame#sidePanel {{ background: {t.panel_bg}; border: none; }}
    QScrollArea#sideScroll {{
        background: {t.panel_bg}; border-right: 1px solid {t.border};
    }}
    QFrame#netPanel {{
        background: {t.panel_bg}; border-left: 1px solid {t.border};
    }}
    QFrame#hline {{
        color: {t.border}; background: {t.border};
        border: none; max-height: 1px;
    }}
    QWidget#spaceCanvasArea {{ background: {t.window_bg}; }}
    QScrollArea {{ background: {t.window_bg}; border: none; }}

    QStatusBar {{ color: {t.dim}; background: {t.top_bg}; }}
    QStatusBar::item {{ border: none; }}
    QToolTip {{
        color: {t.text}; background: {t.panel_bg};
        border: 1px solid {t.border_soft}; padding: 3px;
    }}

    QScrollBar:vertical {{
        background: {t.input_bg}; width: 10px; margin: 0;
    }}
    QScrollBar::handle:vertical {{
        background: {t.border_soft}; border-radius: 5px; min-height: 20px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{
        background: {t.input_bg}; height: 10px; margin: 0;
    }}
    QScrollBar::handle:horizontal {{
        background: {t.border_soft}; border-radius: 5px; min-width: 20px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    """


def apply_to_app(app: QApplication, key: str) -> Theme:
    """设置当前主题：调色板 + 全局样式。"""
    global _current
    _current = get(key)
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(_current.panel_bg))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(_current.text))
    palette.setColor(QPalette.ColorRole.Base, QColor(_current.input_bg))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(_current.panel_bg))
    palette.setColor(QPalette.ColorRole.Text, QColor(_current.text))
    palette.setColor(QPalette.ColorRole.Button, QColor(_current.button_bg))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(_current.text))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(_current.selected_bg))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(_current.title))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(_current.panel_bg))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(_current.text))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(_current.dim))
    app.setPalette(palette)
    app.setStyleSheet(build_qss(_current))
    return _current
