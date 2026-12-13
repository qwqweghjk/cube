"""Kociemba 两阶段求解器的块级模型（移植自 参考资料/kociemba）。

CubieCube 用 cp/co/ep/eo 四个数组描述 8 个角块、12 个棱块的位置与朝向；
18 种基本旋转是同样类型的 CubieCube，通过 multiply 作用到状态上。
"""

from __future__ import annotations

from ..enums import Color

#: 角块位置 -> 该位置 3 张贴纸的全局下标（U/D 面在前，其余按顺时针）
CORNER_FACELET = [
    [8, 9, 20],  # URF
    [6, 18, 38],  # UFL
    [0, 36, 47],  # ULB
    [2, 45, 11],  # UBR
    [29, 26, 15],  # DFR
    [27, 44, 24],  # DLF
    [33, 53, 42],  # DBL
    [35, 17, 51],  # DRB
]

#: 棱块位置 -> 2 张贴纸的全局下标（与位置代号字母顺序一致）
EDGE_FACELET = [
    [5, 10],  # UR
    [7, 19],  # UF
    [3, 37],  # UL
    [1, 46],  # UB
    [32, 16],  # DR
    [28, 25],  # DF
    [30, 43],  # DL
    [34, 52],  # DB
    [23, 12],  # FR
    [21, 41],  # FL
    [50, 39],  # BL
    [48, 14],  # BR
]

#: 8 个角块的标准颜色（第一项一定是 U 或 D 色）
CORNER_COLOR = [
    (Color.U, Color.R, Color.F),
    (Color.U, Color.F, Color.L),
    (Color.U, Color.L, Color.B),
    (Color.U, Color.B, Color.R),
    (Color.D, Color.F, Color.R),
    (Color.D, Color.L, Color.F),
    (Color.D, Color.B, Color.L),
    (Color.D, Color.R, Color.B),
]

#: 12 个棱块的标准颜色
EDGE_COLOR = [
    (Color.U, Color.R),
    (Color.U, Color.F),
    (Color.U, Color.L),
    (Color.U, Color.B),
    (Color.D, Color.R),
    (Color.D, Color.F),
    (Color.D, Color.L),
    (Color.D, Color.B),
    (Color.F, Color.R),
    (Color.F, Color.L),
    (Color.B, Color.L),
    (Color.B, Color.R),
]


class CubieCube:
    """块级魔方状态：cp[i] = 位置 i 上的角块，co[i] = 该角块朝向。"""

    def __init__(self, cp=None, co=None, ep=None, eo=None) -> None:
        self.cp = list(range(8)) if cp is None else list(cp)
        self.co = [0] * 8 if co is None else list(co)
        self.ep = list(range(12)) if ep is None else list(ep)
        self.eo = [0] * 12 if eo is None else list(eo)

    def copy(self) -> "CubieCube":
        return CubieCube(self.cp, self.co, self.ep, self.eo)

    def is_solved(self) -> bool:
        return (
            self.cp == list(range(8))
            and self.co == [0] * 8
            and self.ep == list(range(12))
            and self.eo == [0] * 12
        )

    @staticmethod
    def from_facelets(facelets) -> "CubieCube":
        """54 个 Color -> CubieCube。"""
        cp = [-1] * 8
        co = [0] * 8
        ep = [-1] * 12
        eo = [0] * 12

        for i in range(8):
            fac = CORNER_FACELET[i]
            ori = 0
            for k in range(3):
                if facelets[fac[k]] in (Color.U, Color.D):
                    ori = k
                    break
            co[i] = ori
            col1 = facelets[fac[(ori + 1) % 3]]
            col2 = facelets[fac[(ori + 2) % 3]]
            for j in range(8):
                if col1 == CORNER_COLOR[j][1] and col2 == CORNER_COLOR[j][2]:
                    cp[i] = j
                    break

        for i in range(12):
            c0 = facelets[EDGE_FACELET[i][0]]
            c1 = facelets[EDGE_FACELET[i][1]]
            for j in range(12):
                if c0 == EDGE_COLOR[j][0] and c1 == EDGE_COLOR[j][1]:
                    ep[i] = j
                    eo[i] = 0
                    break
                if c0 == EDGE_COLOR[j][1] and c1 == EDGE_COLOR[j][0]:
                    ep[i] = j
                    eo[i] = 1
                    break
        return CubieCube(cp, co, ep, eo)

    def to_facelets(self) -> list[Color]:
        """CubieCube -> 54 个 Color（中心块使用标准配色）。"""
        facelets = [None] * 54
        facelets[4] = Color.U
        facelets[13] = Color.R
        facelets[22] = Color.F
        facelets[31] = Color.D
        facelets[40] = Color.L
        facelets[49] = Color.B

        for i in range(8):
            j = self.cp[i]
            ori = self.co[i]
            for k in range(3):
                facelets[CORNER_FACELET[i][(k + ori) % 3]] = CORNER_COLOR[j][k]
        for i in range(12):
            j = self.ep[i]
            ori = self.eo[i]
            for k in range(2):
                facelets[EDGE_FACELET[i][(k + ori) % 2]] = EDGE_COLOR[j][k]
        return facelets

    def corner_multiply(self, other: "CubieCube") -> None:
        c_perm = [0] * 8
        c_ori = [0] * 8
        for i in range(8):
            j = other.cp[i]
            c_perm[i] = self.cp[j]
            c_ori[i] = (self.co[j] + other.co[i]) % 3
        self.cp = c_perm
        self.co = c_ori

    def edge_multiply(self, other: "CubieCube") -> None:
        e_perm = [0] * 12
        e_ori = [0] * 12
        for i in range(12):
            j = other.ep[i]
            e_perm[i] = self.ep[j]
            e_ori[i] = (self.eo[j] + other.eo[i]) % 2
        self.ep = e_perm
        self.eo = e_ori

    def multiply(self, other: "CubieCube") -> None:
        self.corner_multiply(other)
        self.edge_multiply(other)


def make_basic_moves() -> list[CubieCube]:
    """6 个基本移动（U R F D L B 各顺时针 90°）。"""
    u = CubieCube(
        [3, 0, 1, 2, 4, 5, 6, 7],
        [0] * 8,
        [3, 0, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11],
        [0] * 12,
    )
    r = CubieCube(
        [4, 1, 2, 0, 7, 5, 6, 3],
        [2, 0, 0, 1, 1, 0, 0, 2],
        [8, 1, 2, 3, 11, 5, 6, 7, 4, 9, 10, 0],
        [0] * 12,
    )
    f = CubieCube(
        [1, 5, 2, 3, 0, 4, 6, 7],
        [1, 2, 0, 0, 2, 1, 0, 0],
        [0, 9, 2, 3, 4, 8, 6, 7, 1, 5, 10, 11],
        [0, 1, 0, 0, 0, 1, 0, 0, 1, 1, 0, 0],
    )
    d = CubieCube(
        [0, 1, 2, 3, 5, 6, 7, 4],
        [0] * 8,
        [0, 1, 2, 3, 5, 6, 7, 4, 8, 9, 10, 11],
        [0] * 12,
    )
    l = CubieCube(
        [0, 2, 6, 3, 4, 1, 5, 7],
        [0, 1, 2, 0, 0, 2, 1, 0],
        [0, 1, 10, 3, 4, 5, 9, 7, 8, 2, 6, 11],
        [0] * 12,
    )
    b = CubieCube(
        [0, 1, 3, 7, 4, 5, 2, 6],
        [0, 0, 1, 2, 0, 0, 2, 1],
        [0, 1, 2, 11, 4, 5, 6, 10, 8, 9, 3, 7],
        [0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 1],
    )
    return [u, r, f, d, l, b]


def make_move_cube() -> list[CubieCube]:
    """18 种移动，索引 = 3 * 面下标 + k（k=0 顺时针、1 转 180°、2 逆时针）。"""
    basic = make_basic_moves()
    moves = [CubieCube() for _ in range(18)]
    for face in range(6):
        cube = CubieCube()
        for k in range(3):
            cube.multiply(basic[face])
            moves[3 * face + k] = cube.copy()
    return moves


def inverse_cube(cube: CubieCube) -> CubieCube:
    """群论逆元：cube · inverse == 还原态。"""
    inverse = CubieCube()
    for i in range(8):
        j = cube.cp[i]
        inverse.cp[j] = i
        inverse.co[j] = (-cube.co[i]) % 3
    for i in range(12):
        j = cube.ep[i]
        inverse.ep[j] = i
        inverse.eo[j] = cube.eo[i]
    return inverse


def verify_cubie_cube(cube: CubieCube) -> bool:
    """检查状态是否物理合法（排列、朝向、奇偶性）。"""
    if sorted(cube.cp) != list(range(8)):
        return False
    if any(x >= 3 for x in cube.co):
        return False
    if sum(cube.co) % 3 != 0:
        return False
    if sorted(cube.ep) != list(range(12)):
        return False
    if any(x >= 2 for x in cube.eo):
        return False
    if sum(cube.eo) % 2 != 0:
        return False

    corner_parity = 0
    for i in range(7, 0, -1):
        for j in range(i - 1, -1, -1):
            if cube.cp[j] > cube.cp[i]:
                corner_parity += 1
    edge_parity = 0
    for i in range(11, 0, -1):
        for j in range(i - 1, -1, -1):
            if cube.ep[j] > cube.ep[i]:
                edge_parity += 1
    return corner_parity % 2 == edge_parity % 2
