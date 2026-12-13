"""把几何体展开成"线段顶点数组"（position + color 交错），供 GL_LINES 直接绘制。

所有槽位都是用线框画的：坐标系不需要光照，线框能最清楚地表达"槽位是固定的
空间格子"这件事。
"""

from __future__ import annotations

import numpy as np

from core.enums import BlockKind, COLOR_HEX, Color
from core.layout import (
    AXES,
    BLOCK_SLOT_SIZE,
    BLOCK_SLOTS,
    FACE_NORMAL_AXIS,
    FACE_ORDER,
    FACE_PLANE,
    FACE_SLOTS,
    STICKER_SLOTS,
    STICKER_SLOT_SIZE,
)

from .glconst import FLOATS_PER_VERTEX

RGBA = tuple[float, float, float, float]


def hex_rgba(hex_color: str, alpha: float = 1.0) -> RGBA:
    h = hex_color.lstrip("#")
    return (
        int(h[0:2], 16) / 255.0,
        int(h[2:4], 16) / 255.0,
        int(h[4:6], 16) / 255.0,
        alpha,
    )


class LineBuilder:
    """累积线段，最后转成一个 (N, 7) 的 float32 数组。"""

    def __init__(self) -> None:
        self._data: list[float] = []

    def add(self, a, b, color: RGBA) -> None:
        self._data.extend((*a, *color, *b, *color))

    def extend_box_edges(self, pts, color: RGBA) -> None:
        for i, j in _BOX_EDGES:
            self.add(pts[i], pts[j], color)

    @property
    def vertex_count(self) -> int:
        return len(self._data) // FLOATS_PER_VERTEX

    def array(self) -> np.ndarray:
        return np.asarray(self._data, dtype=np.float32)


# 立方体 8 个角：索引 = (x>0)<<2 | (y>0)<<1 | (z>0)
_BOX_EDGES = (
    (0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3),
    (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7),
)


def box_corners(center, size: float) -> list[tuple[float, float, float]]:
    h = size / 2.0
    cx, cy, cz = center
    return [
        (cx + sx * h, cy + sy * h, cz + sz * h)
        for sx in (-1, 1)
        for sy in (-1, 1)
        for sz in (-1, 1)
    ]


def add_box(builder: LineBuilder, center, size: float, color: RGBA) -> None:
    builder.extend_box_edges(box_corners(center, size), color)


def plane_basis(normal) -> tuple[np.ndarray, np.ndarray]:
    """给定法向量，取平面内两个正交单位向量。"""
    n = np.asarray(normal, dtype=float)
    ref = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(ref, n)
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    return u, v


def add_square(builder: LineBuilder, center, normal, size: float, color: RGBA) -> None:
    """在给定平面上画一个正方形线框。"""
    u, v = plane_basis(normal)
    c = np.asarray(center, dtype=float)
    h = size / 2.0
    p00 = c - u * h - v * h
    p10 = c + u * h - v * h
    p11 = c + u * h + v * h
    p01 = c - u * h + v * h
    for a, b in ((p00, p10), (p10, p11), (p11, p01), (p01, p00)):
        builder.add(tuple(a), tuple(b), color)


# =============================================================================
# 四个可独立开关的图层
# =============================================================================

#: 坐标轴长度（略大于面槽位的 1.5，让轴尖露在面外面）
AXIS_LENGTH = 2.9
#: 正方向箭头的长度和张开半径
ARROW_LENGTH = 0.26
ARROW_RADIUS = 0.09

_SLOT_COLORS = {
    BlockKind.CENTER: hex_rgba("#8FB4E8", 0.95),
    BlockKind.EDGE: hex_rgba("#6E93C8", 0.85),
    BlockKind.CORNER: hex_rgba("#5A7DB0", 0.80),
}


def build_axes() -> LineBuilder:
    """三条坐标轴：正半轴亮、负半轴暗，并在 ±1 处画刻度。"""
    b = LineBuilder()
    for axis in AXES:
        d = np.asarray(axis.direction, dtype=float)
        color = hex_rgba(COLOR_HEX[Color(FACE_ORDER.index(axis.face))], 1.0)
        dim = (color[0], color[1], color[2], 0.22)

        b.add((0.0, 0.0, 0.0), tuple(d * AXIS_LENGTH), color)
        b.add((0.0, 0.0, 0.0), tuple(-d * AXIS_LENGTH * 0.45), dim)

        # 正方向箭头：以轴尖为顶点，向后画 4 条短斜线（两个互相垂直的方向各一对）
        tip = d * AXIS_LENGTH
        arrow_base = tip - d * ARROW_LENGTH
        u, v = plane_basis(d)
        for side in (u, -u, v, -v):
            b.add(tuple(arrow_base + side * ARROW_RADIUS), tuple(tip), color)

        # 刻度：在每个整数位置画一小段垂直于该轴的短线
        for t in (-1.0, 1.0):
            p = d * t
            if np.linalg.norm(p) > AXIS_LENGTH:
                continue
            b.add(tuple(p - u * 0.05), tuple(p + u * 0.05), dim)
    return b


def build_block_slots(indices=None) -> LineBuilder:
    """块槽位线框；``indices`` 给定时只画这些槽位（置换 3D 预览用）。"""
    b = LineBuilder()
    wanted = None if indices is None else set(indices)
    for index, slot in enumerate(BLOCK_SLOTS):
        if wanted is not None and index not in wanted:
            continue
        add_box(b, slot.coord, BLOCK_SLOT_SIZE, _SLOT_COLORS[slot.kind])
    return b


def build_sticker_slots() -> LineBuilder:
    """54 个贴纸槽位（所在平面上的正方形线框）。"""
    b = LineBuilder()
    color = hex_rgba("#A8B4C8", 0.55)
    for s in STICKER_SLOTS:
        add_square(b, s.coord, s.normal, STICKER_SLOT_SIZE, color)
    return b


def build_face_slots() -> LineBuilder:
    """6 个面槽位：每个面一个几乎铺满的大方框。"""
    b = LineBuilder()
    for slot in FACE_SLOTS:
        color = hex_rgba(COLOR_HEX[Color(FACE_ORDER.index(slot.code))], 0.35)
        add_square(b, slot.coord, slot.normal, FACE_PLANE * 2.0, color)
    return b


#: 图层名 -> 构建函数
LAYER_BUILDERS = {
    "axes": build_axes,
    "block_slots": build_block_slots,
    "sticker_slots": build_sticker_slots,
    "face_slots": build_face_slots,
}

#: 标签锚点（画文字用）：轴尖 + 面心
def axis_label_anchor(axis_index: int) -> tuple[float, float, float]:
    d = np.asarray(AXES[axis_index].direction, dtype=float)
    return tuple(d * (AXIS_LENGTH * 1.06))


def face_label_anchor(face: str) -> tuple[float, float, float]:
    """面标签放在面中心：六个字母正好落在六个面的正中。"""
    axis, sign = FACE_NORMAL_AXIS[face]
    v = [0.0, 0.0, 0.0]
    v[axis] = sign * FACE_PLANE
    return tuple(v)
