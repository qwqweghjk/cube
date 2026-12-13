"""实体几何：26 个可见块 + 54 张贴纸（薄片）。

顶点布局： position(3) + normal(3) + color(4) + 贴纸局部坐标(2) = 12 个 float

贴纸局部坐标只在外侧正面有效，范围是贴纸半宽；渲染时用它在贴纸自己的
坐标系里画圆角，不依赖世界坐标，所以旋转过程中圆角不会和贴纸错位。
块和贴纸都是"每面 4 个顶点、2 个三角形"的盒子，按块/按贴纸顺序排列，
这样渲染时可以对块做逐个排序（透明物体需要由远到近画）。
"""

from __future__ import annotations

import numpy as np

from core.enums import COLOR_HEX, Color
from core.layout import (
    BLOCK_SIZE,
    BLOCK_SLOTS,
    STICKER_SIZE,
    STICKER_SLOTS,
)


#: 块主体颜色（深色塑料）
BLOCK_RGB = (0.075, 0.082, 0.095)
#: 贴纸的厚度
STICKER_THICKNESS = 0.035
#: 未填色贴纸在 3D 里的颜色（展开图里是白底加号，3D 里用浅灰区分）
UNFILLED_HEX = "#C9CED6"

# 六个面：(法向, u, v)，满足 u × v = 法向（从外面看是逆时针缠绕）
_FACES = (
    ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
    ((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
    ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    ((0.0, 0.0, -1.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
)

#: 每个盒子 6 个面 × 6 个顶点（两个三角形）
VERTICES_PER_BOX = 36


def hex_rgba(hex_color: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
    h = hex_color.lstrip("#")
    return (
        int(h[0:2], 16) / 255.0,
        int(h[2:4], 16) / 255.0,
        int(h[4:6], 16) / 255.0,
        alpha,
    )


def _push_vertex(out: list[float], p, n, c, uv) -> None:
    out.extend(
        (
            p[0],
            p[1],
            p[2],
            n[0],
            n[1],
            n[2],
            c[0],
            c[1],
            c[2],
            c[3],
            uv[0],
            uv[1],
        )
    )


def add_box(
    out: list[float],
    center,
    half,
    face_color,
    outer_normal=None,
    uv_half: float = 0.0,
) -> None:
    """往 out 里追加一个盒子的三角形顶点。

    center      : 盒子中心
    half        : 三个方向的半边长
    face_color  : 回调 (法向) -> rgba，用来给不同面不同颜色
    outer_normal: 贴纸外侧正面的法向；只有这一面写有效局部坐标
    uv_half     : 外侧正面局部坐标的半宽（世界单位）
    """
    cx, cy, cz = center
    hx, hy, hz = half
    half_vec = np.asarray((hx, hy, hz), dtype=float)

    for normal, u, v in _FACES:
        color = face_color(normal)
        # 面沿法向要偏移对应的半边长，否则 6 个面都会挤在中心平面上
        hn = np.abs(np.asarray(normal, dtype=float)) @ half_vec
        base = np.asarray((cx, cy, cz), dtype=float) + np.asarray(normal, dtype=float) * hn
        nu = np.asarray(u, dtype=float) * half_vec
        nv = np.asarray(v, dtype=float) * half_vec
        outer = (
            outer_normal is not None
            and float(np.dot(normal, outer_normal)) > 0.5
        )

        corners = []
        uvs = []
        for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            p = base + su * nu + sv * nv
            corners.append((float(p[0]), float(p[1]), float(p[2])))
            uvs.append(
                (su * uv_half, sv * uv_half)
                if outer
                else (9.0, 9.0)
            )
        p0, p1, p2, p3 = corners
        uv0, uv1, uv2, uv3 = uvs
        for p, uv in (
            (p0, uv0),
            (p1, uv1),
            (p2, uv2),
            (p0, uv0),
            (p2, uv2),
            (p3, uv3),
        ):
            _push_vertex(out, p, normal, color, uv)


def build_blocks(alpha: float = 1.0) -> np.ndarray:
    """26 个可见块。顶点按块顺序排列，每块 36 个顶点。"""
    out: list[float] = []
    color = (BLOCK_RGB[0], BLOCK_RGB[1], BLOCK_RGB[2], alpha)
    half = (BLOCK_SIZE / 2,) * 3
    for slot in BLOCK_SLOTS:
        add_box(out, slot.coord, half, lambda _n, c=color: c)
    return np.asarray(out, dtype=np.float32)


def build_stickers(colors: list[Color | None]) -> np.ndarray:
    """54 张贴纸（薄片）。colors[i] 是贴纸槽位 i 的颜色，None 表示未填色。"""
    out: list[float] = []
    half_thickness = STICKER_THICKNESS / 2.0
    unfilled = hex_rgba(UNFILLED_HEX, 1.0)

    for slot in STICKER_SLOTS:
        color = colors[slot.index]
        base = unfilled if color is None else hex_rgba(COLOR_HEX[color], 1.0)
        normal = np.asarray(slot.normal, dtype=float)
        axis = int(np.argmax(np.abs(normal)))

        half = [STICKER_SIZE / 2.0] * 3
        half[axis] = half_thickness
        # 外表面正好落在贴纸槽位的平面上
        center = np.asarray(slot.coord, dtype=float) - normal * half_thickness

        def face_color(n, base=base, normal=normal) -> tuple[float, float, float, float]:
            dot = float(np.dot(n, normal))
            if dot > 0.5:  # 正面
                return base
            if dot < -0.5:  # 背面
                return (base[0] * 0.25, base[1] * 0.25, base[2] * 0.25, 1.0)
            # 侧面：压暗
            return (base[0] * 0.55, base[1] * 0.55, base[2] * 0.55, 1.0)

        add_box(
            out,
            center,
            half,
            face_color,
            outer_normal=slot.normal,
            uv_half=STICKER_SIZE / 2.0,
        )

    return np.asarray(out, dtype=np.float32)


def block_centers() -> list[tuple[float, float, float]]:
    """26 个块的中心，用于透明排序。"""
    return [slot.coord for slot in BLOCK_SLOTS]
