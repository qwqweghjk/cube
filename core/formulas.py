"""默认公式库：分组名 + 一些只含 18 种基本旋转的知名公式。"""

from __future__ import annotations

DEFAULT_FORMULA_GROUP = "默认公式库"

#: (公式名, 旋转序列)
DEFAULT_FORMULAS: tuple[tuple[str, str], ...] = (
    ("右手公式", "R U R' U'"),
    ("左手公式", "L' U' L U"),
    ("小鱼 Sune", "R U R' U R U2 R'"),
    ("反小鱼 Anti-Sune", "R U2 R' U' R U' R'"),
    ("顶层十字", "F R U R' U' F'"),
    ("T 字公式", "R U R' U' R' F R2 U' R' U' R U R' F'"),
    ("角块三循环 A-Perm", "R' F R' B2 R F' R' B2 R2"),
    ("棱块三循环 U-Perm", "R2 U R U R' U' R' U' R' U R'"),
)
