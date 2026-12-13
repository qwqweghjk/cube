"""运行时路径：源码运行和 PyInstaller 打包后使用同一套规则。

- 可写数据（设置、截图、录屏、缓存、状态列表）放在 ``app_root()``。
- 打包后的只读资源在 ``bundle_root()``，首次需要时复制到可写目录。
"""

from __future__ import annotations

import sys
from pathlib import Path


def app_root() -> Path:
    """可写数据根目录：源码模式是项目根目录，打包后是 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundle_root() -> Path:
    """只读资源根目录：打包后是 PyInstaller 的 _MEIPASS。"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", app_root())).resolve()
    return app_root()


def resource_path(*parts: str) -> Path:
    """优先从可写目录找资源，找不到再回退到打包资源目录。"""
    candidate = app_root().joinpath(*parts)
    if candidate.exists():
        return candidate
    return bundle_root().joinpath(*parts)
