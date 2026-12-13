"""空间文本的自动换行与尺寸估算。"""

from __future__ import annotations

import re

from PySide6.QtGui import QFont, QFontMetrics


def wrap_lines(text: str, font: QFont, max_width: float) -> list[str]:
    """按像素宽度换行；中文按字断开，英文单词尽量保持完整。"""
    metrics = QFontMetrics(font)
    limit = max(1.0, float(max_width))
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        if not paragraph:
            lines.append("")
            continue
        tokens = re.findall(r"[A-Za-z0-9_]+|\s+|.", paragraph)
        current = ""
        for token in tokens:
            if token.isspace() and not current:
                continue
            if metrics.horizontalAdvance(current + token) <= limit:
                current += token
                continue
            if current.strip():
                lines.append(current.rstrip())
            current = "" if token.isspace() else token
            # 单个单词比整行还宽时，退回按字符拆。
            while (
                metrics.horizontalAdvance(current) > limit
                and len(current) > 1
            ):
                cut = len(current) - 1
                while (
                    cut > 1
                    and metrics.horizontalAdvance(current[:cut]) > limit
                ):
                    cut -= 1
                lines.append(current[:cut])
                current = current[cut:]
        if current or not lines:
            lines.append(current.rstrip())
    return lines or [""]


def block_size(lines: list[str], font: QFont) -> tuple[float, float]:
    """换行后文本块的 (宽, 高)，单位像素。"""
    metrics = QFontMetrics(font)
    width = max(
        (metrics.horizontalAdvance(line) for line in lines),
        default=0,
    )
    return float(width), float(metrics.height() * max(1, len(lines)))
