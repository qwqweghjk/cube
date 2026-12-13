"""Edge TTS 在线热门中文语音：音色表与音频缓存。"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from pathlib import Path

from core.paths import app_root

#: 网络热门中文音色：(显示名称, Edge TTS voice id)
EDGE_VOICES: tuple[tuple[str, str], ...] = (
    ("晓晓（温暖女声）", "zh-CN-XiaoxiaoNeural"),
    ("晓伊（活泼女声）", "zh-CN-XiaoyiNeural"),
    ("云希（阳光男声）", "zh-CN-YunxiNeural"),
    ("云健（激情男声）", "zh-CN-YunjianNeural"),
    ("云扬（新闻男声）", "zh-CN-YunyangNeural"),
    ("云夏（可爱男声）", "zh-CN-YunxiaNeural"),
    ("晓北（东北话）", "zh-CN-liaoning-XiaobeiNeural"),
    ("晓妮（陕西话）", "zh-CN-shaanxi-XiaoniNeural"),
    ("晓辰（台湾女声）", "zh-TW-HsiaoChenNeural"),
    ("云哲（台湾男声）", "zh-TW-YunJheNeural"),
)

#: 生成的语音缓存目录
VOICE_CACHE = app_root() / "cache" / "voice"


def edge_available() -> bool:
    """在线语音是否可用：源码运行且安装了 edge-tts。"""
    if getattr(sys, "frozen", False):
        return False
    return importlib.util.find_spec("edge_tts") is not None


def edge_cache_path(voice_id: str, text: str) -> Path:
    """同音色同文本共用一份缓存。"""
    digest = hashlib.sha1(
        f"{voice_id}\n{text}".encode("utf-8")
    ).hexdigest()
    return VOICE_CACHE / f"{digest}.mp3"
