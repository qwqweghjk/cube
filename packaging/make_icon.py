"""生成应用图标：深色圆角底 + 等轴测三阶魔方。"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "assets"
SCALE = 4
SIZE = 256
COLORS = {
    "U": "#F4F5F7",
    "F": "#2ECC71",
    "R": "#E74C3C",
    "bg": "#0C0E12",
    "line": "#0B0E13",
}


def project(x: float, y: float, z: float) -> tuple[float, float]:
    """等轴测投影，坐标系与启动器预览一致。"""
    canvas = SIZE * SCALE
    sx = (x - y) * math.sqrt(3.0) / 2.0
    sy = (x + y) * 0.5 - z
    scale = canvas * 0.46
    return (canvas / 2.0 + sx * scale, canvas * 0.58 + sy * scale)


def cell(corners, fill: str) -> None:
    points = [project(*corner) for corner in corners]
    draw.polygon(points, fill=fill, outline=COLORS["line"], width=2 * SCALE)


image = Image.new("RGBA", (SIZE * SCALE, SIZE * SCALE), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)

# 背景圆角方块
draw.rounded_rectangle(
    (8 * SCALE, 8 * SCALE, (SIZE - 8) * SCALE, (SIZE - 8) * SCALE),
    radius=52 * SCALE,
    fill=COLORS["bg"],
)

# 顶面 U：z = 1
for i in range(3):
    for j in range(3):
        x0, x1 = i / 3.0, (i + 1) / 3.0
        y0, y1 = j / 3.0, (j + 1) / 3.0
        cell(
            [(x0, y0, 1.0), (x1, y0, 1.0), (x1, y1, 1.0), (x0, y1, 1.0)],
            COLORS["U"],
        )

# 左面 F：y = 1
for i in range(3):
    for k in range(3):
        x0, x1 = i / 3.0, (i + 1) / 3.0
        z0, z1 = k / 3.0, (k + 1) / 3.0
        cell(
            [(x0, 1.0, z0), (x1, 1.0, z0), (x1, 1.0, z1), (x0, 1.0, z1)],
            COLORS["F"],
        )

# 右面 R：x = 1
for j in range(3):
    for k in range(3):
        y0, y1 = j / 3.0, (j + 1) / 3.0
        z0, z1 = k / 3.0, (k + 1) / 3.0
        cell(
            [(1.0, y0, z0), (1.0, y1, z0), (1.0, y1, z1), (1.0, y0, z1)],
            COLORS["R"],
        )

image = image.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
OUT_DIR.mkdir(parents=True, exist_ok=True)
png_path = OUT_DIR / "魔方空间.png"
ico_path = OUT_DIR / "魔方空间.ico"
image.save(png_path)
image.save(
    ico_path,
    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
print(f"已生成：{png_path}")
print(f"已生成：{ico_path}")
