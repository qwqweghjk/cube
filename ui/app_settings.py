"""应用设置的读取与保存（settings.json）。

只保存少量与界面相关的选项：色盲友好、音效、截图/录屏目录。
文件损坏或不存在时回退到默认值，不影响启动。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from core.bindings import default_bindings, normalize_bindings
from core.paths import app_root

#: 可写数据根目录（源码模式是项目根目录，打包后是 exe 所在目录）
APP_ROOT = app_root()
#: 默认设置文件
SETTINGS_FILE = APP_ROOT / "settings.json"

DEFAULT_SETTINGS: dict = {
    "colorblind_friendly": False,
    "sound_enabled": True,
    "script_print_output": True,
    "recording_audio": True,
    "screenshot_dir": str(APP_ROOT / "screenshots"),
    "recording_dir": str(APP_ROOT / "recordings"),
    "script_dir": str(APP_ROOT / "scripts"),
    "theme": "deep_blue",
    "material": "classic",
    "bindings": default_bindings(),
}


def load_settings(path=None) -> dict:
    """读取设置；缺项、类型错误或文件损坏时使用默认值。"""
    data = copy.deepcopy(DEFAULT_SETTINGS)
    file_path = Path(path) if path is not None else SETTINGS_FILE
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return data
    if not isinstance(raw, dict):
        return data

    for key in (
        "colorblind_friendly",
        "sound_enabled",
        "script_print_output",
        "recording_audio",
    ):
        value = raw.get(key)
        if isinstance(value, bool):
            data[key] = value
    for key in ("screenshot_dir", "recording_dir", "script_dir"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            data[key] = value.strip()
    for key in ("theme", "material"):
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            data[key] = value.strip()
    if "bindings" in raw:
        data["bindings"] = normalize_bindings(raw["bindings"])
    return data


def save_settings(settings: dict, path=None) -> Path:
    """把设置写入 JSON；未知字段会被丢弃。"""
    data = copy.deepcopy(DEFAULT_SETTINGS)
    for key in DEFAULT_SETTINGS:
        if key in settings:
            data[key] = settings[key]
    data["bindings"] = normalize_bindings(settings.get("bindings"))
    file_path = Path(path) if path is not None else SETTINGS_FILE
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return file_path


def resolve_dir(value: str, key: str) -> Path:
    """把设置里的目录转成 Path；空值回退默认，相对路径按项目根目录解析。"""
    text = (value or "").strip()
    path = Path(text).expanduser() if text else Path(DEFAULT_SETTINGS[key])
    if not path.is_absolute():
        path = APP_ROOT / path
    return path
