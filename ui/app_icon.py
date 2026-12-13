"""应用窗口图标。"""

from __future__ import annotations

from PySide6.QtGui import QIcon

from core.paths import resource_path


def app_icon() -> QIcon:
    """加载 assets 里的图标；缺失时返回空图标，不影响启动。"""
    path = resource_path("assets", "魔方空间.ico")
    return QIcon(str(path)) if path.exists() else QIcon()
