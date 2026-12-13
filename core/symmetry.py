"""24 个纯空间旋转 + 24 个镜像操作。

数学上就是立方体的 48 个对称操作，全部写成 3×3 带符号置换矩阵：

- 行列式 +1 的 24 个 —— 纯空间旋转
- 行列式 −1 的 24 个 —— 镜像操作

名称由矩阵反推，不照抄文档表格：

- 旋转：恒等 / 绕坐标轴 90°·180°·270° / 绕体对角线 120°·240° /
  绕面对角线 180°
- 镜像：关于某平面镜像 / 绕某轴转一定角度再关于垂直于该轴的平面镜像 / 关于原点反演

文档里 ``对称操作不改变魔方本身，只改变观察视角``：槽位固定不动，
所有块和贴纸按同一个矩阵整体搬运，这和 18 个基本旋转共用一套置换逻辑。
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from .layout import BLOCK_SLOTS, FACE_NORMAL_AXIS, STICKER_SLOTS, face_normal
from .moves import Move

Matrix = tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]

_I3: Matrix = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
_MINUS_I3: Matrix = ((-1, 0, 0), (0, -1, 0), (0, 0, -1))

#: 块槽位坐标 -> 下标
_BLOCK_BY_COORD = {slot.coord: i for i, slot in enumerate(BLOCK_SLOTS)}
#: 贴纸槽位坐标 -> 下标
_STICKER_BY_COORD = {slot.coord: slot.index for slot in STICKER_SLOTS}

#: 坐标轴名字
_AXIS_NAMES = "XYZ"

#: 体对角线（符号按"最多一个负号"规范化后）的固定顺序
_BODY_AXES = ((1, 1, 1), (1, 1, -1), (1, -1, 1), (-1, 1, 1))
#: 面对角线的固定顺序
_FACE_AXES = ((1, 1, 0), (1, -1, 0), (1, 0, 1), (1, 0, -1), (0, 1, 1), (0, 1, -1))
#: 平面镜像的固定顺序
_PLANES = ("X=0", "Y=0", "Z=0", "X=Y", "X=-Y", "Y=Z", "Y=-Z", "Z=X", "Z=-X")


@dataclass(frozen=True)
class Symmetry:
    """一个对称操作。

    kind  : 'rotation' / 'mirror'
    axis  : 旋转轴（镜像时是镜面法向）；恒等旋转为 None
    angle : 旋转角度（度，绕 axis 的正向）。纯平面镜像为 0
    group : 菜单分组标题
    """

    matrix: Matrix
    kind: str
    name: str
    axis: tuple[int, int, int] | None
    angle: int
    group: str


# =============================================================================
# 基础矩阵运算
# =============================================================================


def _mat_mul(a, b):
    return tuple(
        tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
        for i in range(3)
    )


def _mat_vec(m, v):
    return tuple(sum(m[i][j] * v[j] for j in range(3)) for i in range(3))


def _transpose(m):
    return tuple(tuple(m[j][i] for j in range(3)) for i in range(3))


def _det(m):
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _normalize_round(v):
    """归一化后取整（对称操作里的轴分量只有 0、±1/√2、±1/√3、±1）。"""
    length = math.sqrt(sum(x * x for x in v))
    if length < 1e-9:
        return None
    return tuple(int(round(x / length)) for x in v)


def _first_nonzero(v):
    for x in v:
        if x:
            return x
    return 0


def _canonical_axis(axis):
    """把轴方向规范化：负号最少的那一个；打平后第一个非零分量为正。

    这样体对角线得到 (1,1,1) / (1,1,-1) / (1,-1,1) / (-1,1,1)，
    与需求文档的列法一致。
    """
    if axis is None:
        return None
    negatives = sum(1 for x in axis if x < 0)
    flipped = tuple(-x for x in axis)
    flipped_negatives = sum(1 for x in flipped if x < 0)
    if flipped_negatives < negatives:
        return flipped
    if flipped_negatives == negatives and _first_nonzero(axis) < 0:
        return flipped
    return axis


def _axis_text(axis) -> str:
    """轴方向 -> 文字。坐标轴用 X/Y/Z，对角线用直线方程。

    (1,1,1) -> 'X=Y=Z'；(1,-1,0) -> 'X=-Y 且 Z=0'。
    """
    if axis is None:
        return "?"
    values = list(axis)
    nonzero = [i for i in range(3) if values[i]]
    if len(nonzero) == 1:
        return _AXIS_NAMES[nonzero[0]]
    if len(nonzero) == 3:
        return "=".join(
            ("-" if values[i] < 0 else "") + _AXIS_NAMES[i] for i in nonzero
        )
    i, j = nonzero
    zero_axis = 3 - i - j
    relation = "=" if values[i] * values[j] > 0 else "=-"
    return f"{_AXIS_NAMES[i]}{relation}{_AXIS_NAMES[j]} 且 {_AXIS_NAMES[zero_axis]}=0"


def _rotation_phrase(axis, angle: int) -> str:
    """旋转的措辞：坐标轴用'绕 X 轴'，对角线用'绕直线 …'。"""
    if sum(1 for x in axis if x == 0) == 2:
        return f"绕 {_axis_text(axis)} 轴 {angle}°"
    return f"绕直线 {_axis_text(axis)} 旋转 {angle}°"


def _plane_name(normal) -> str:
    """镜面法向 -> 平面名字，例如 (1,0,0) -> 'X=0'、(1,1,0) -> 'X=-Y'。"""
    nonzero = [(i, x) for i, x in enumerate(normal) if x]
    if len(nonzero) == 1:
        return f"{_AXIS_NAMES[nonzero[0][0]]}=0"
    if len(nonzero) == 3:
        terms = []
        for index, value in nonzero:
            name = _AXIS_NAMES[index]
            if not terms:
                terms.append(f"-{name}" if value < 0 else name)
            else:
                terms.append(f"{'+' if value > 0 else '-'}{name}")
        return "".join(terms) + "=0"
    (i, a), (j, b) = nonzero
    if (i, j) == (0, 2):
        # 文档写法是 Z=X / Z=-X，而不是 X=Z
        i, j = j, i
        a, b = b, a
    relation = "=" if a * b < 0 else "=-"
    return f"{_AXIS_NAMES[i]}{relation}{_AXIS_NAMES[j]}"


def _rotation_axis_angle(m: Matrix):
    """行列式 +1 的矩阵 -> (规范化轴, 角度)。恒等返回 (None, 0)。"""
    trace = m[0][0] + m[1][1] + m[2][2]
    cos_angle = max(-1.0, min(1.0, (trace - 1.0) / 2.0))
    angle = int(round(math.degrees(math.acos(cos_angle))))
    if angle == 0:
        return None, 0

    if angle == 180:
        # R = 2aa^T - I，(R+I) 的非零列就是轴
        plus = [[m[i][j] + (1 if i == j else 0) for j in range(3)] for i in range(3)]
        for j in range(3):
            column = tuple(plus[i][j] for i in range(3))
            if any(column):
                return _canonical_axis(_normalize_round(column)), 180
        return None, 180

    # 一般角度：轴向 = (R - R^T) 的轴向量方向
    raw = _normalize_round(
        (m[2][1] - m[1][2], m[0][2] - m[2][0], m[1][0] - m[0][1])
    )
    axis = _canonical_axis(raw)
    if axis != raw:
        angle = 360 - angle
    return axis, angle


def _mirror_axis_angle(m: Matrix):
    """行列式 -1 的矩阵 -> (种类, 镜面法向, 旋转轴, 旋转角)。"""
    if m == _MINUS_I3:
        return "inversion", (0, 0, 1), None, 180

    # M + I 的零空间就是镜面法向；用行向量两两叉乘求
    plus = [[m[i][j] + (1 if i == j else 0) for j in range(3)] for i in range(3)]
    rows = [tuple(plus[i]) for i in range(3)]
    normal = None
    for i, j in ((0, 1), (1, 2), (0, 2)):
        cross = _cross(rows[i], rows[j])
        rounded = _normalize_round(cross)
        if rounded is not None and any(rounded):
            normal = _canonical_axis(rounded)
            break
    if normal is None:
        raise ValueError(f"无法分解镜像矩阵：{m}")

    # M = R · P，P 是关于垂直于旋转轴的平面的镜像；R 必须是旋转
    length2 = sum(x * x for x in normal)
    reflect = [
        [
            (1.0 if i == j else 0.0) - 2.0 * normal[i] * normal[j] / length2
            for j in range(3)
        ]
        for i in range(3)
    ]
    rotation = _mat_mul(m, reflect)
    # 注意：旋转部分不一定是带符号置换矩阵（体对角线的 60°/300° 旋转里
    # 有 ±2/3、±1/3），所以直接用浮点矩阵求轴和角，不能再取整。
    axis, angle = _rotation_axis_angle(rotation)  # type: ignore[arg-type]
    if angle == 0:
        return "plane", normal, None, 0
    return "rotoreflection", normal, axis, angle


def _classify(m: Matrix) -> Symmetry:
    """矩阵 -> Symmetry（含名称与排序用的分组）。"""
    if _det(m) == 1:
        axis, angle = _rotation_axis_angle(m)
        if angle == 0:
            return Symmetry(m, "rotation", "恒等", None, 0, "恒等")
        zeros = sum(1 for x in axis if x == 0)
        if zeros == 2:
            group = "绕坐标轴"
        elif zeros == 0:
            group = "绕体对角线"
        else:
            group = "绕面对角线"
        name = _rotation_phrase(axis, angle)
        return Symmetry(m, "rotation", name, axis, angle, group)

    kind, normal, axis, angle = _mirror_axis_angle(m)
    if kind == "inversion":
        return Symmetry(m, "mirror", "关于原点反演", normal, 180, "原点反演")
    if kind == "plane":
        return Symmetry(
            m, "mirror", f"关于 {_plane_name(normal)} 平面镜像", normal, 0, "平面镜像"
        )
    if sum(1 for x in axis if x == 0) == 2:
        group = "轴转 + 镜像"
    else:
        group = "对角线转 + 镜像"
    # 镜面垂直于旋转轴，写成具体平面方程，避免“垂直平面”指代不明。
    name = (
        f"{_rotation_phrase(axis, angle)}，"
        f"再关于 {_plane_name(normal)} 平面镜像"
    )
    return Symmetry(m, "mirror", name, axis, angle, group)


# =============================================================================
# 枚举与排序
# =============================================================================


def _all_matrices():
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((-1, 1), repeat=3):
            yield tuple(
                tuple(signs[i] if perm[i] == j else 0 for j in range(3))
                for i in range(3)
            )


def _rotation_sort_key(sym: Symmetry):
    if sym.angle == 0:
        return (0, 0, 0, 0)
    axis = sym.axis
    zeros = sum(1 for x in axis if x == 0)
    if zeros == 2:
        return (1, next(i for i, x in enumerate(axis) if x), 0, sym.angle)
    if zeros == 0:
        return (2, _BODY_AXES.index(axis), 0, sym.angle)
    return (3, _FACE_AXES.index(axis), 0, sym.angle)


def _mirror_sort_key(sym: Symmetry):
    if sym.group == "平面镜像":
        return (1, _PLANES.index(_plane_name(sym.axis)), 0, 0)
    if sym.group == "轴转 + 镜像":
        return (2, next(i for i, x in enumerate(sym.axis) if x), 0, sym.angle)
    if sym.group == "对角线转 + 镜像":
        return (3, _BODY_AXES.index(sym.axis), 0, sym.angle)
    return (4, 0, 0, 0)  # 原点反演


def _build() -> tuple[list[Symmetry], list[Symmetry]]:
    rotations: list[Symmetry] = []
    mirrors: list[Symmetry] = []
    for m in _all_matrices():
        sym = _classify(m)
        (rotations if sym.kind == "rotation" else mirrors).append(sym)
    rotations.sort(key=_rotation_sort_key)
    mirrors.sort(key=_mirror_sort_key)
    return rotations, mirrors


_ROTATIONS, _MIRRORS = _build()


def rotations() -> list[Symmetry]:
    return list(_ROTATIONS)


def mirrors() -> list[Symmetry]:
    return list(_MIRRORS)


def rotation_groups() -> list[tuple[str, list[Symmetry]]]:
    """按菜单分组返回，保持文档里的顺序。"""
    groups: list[tuple[str, list[Symmetry]]] = []
    for sym in _ROTATIONS:
        if not groups or groups[-1][0] != sym.group:
            groups.append((sym.group, []))
        groups[-1][1].append(sym)
    return groups


def mirror_groups() -> list[tuple[str, list[Symmetry]]]:
    groups: list[tuple[str, list[Symmetry]]] = []
    for sym in _MIRRORS:
        if not groups or groups[-1][0] != sym.group:
            groups.append((sym.group, []))
        groups[-1][1].append(sym)
    return groups


# =============================================================================
# 作用于槽位
# =============================================================================


def rotate_coord(coord, matrix: Matrix):
    """坐标经过矩阵变换。整数坐标保持整数，±1.5 的贴纸坐标保持精确。"""
    return _mat_vec(matrix, coord)


def block_destinations(sym: Symmetry) -> list[int]:
    """length-26：``dest[i]`` = 块槽位 i 上的块变换后到达的块槽位。"""
    dest = list(range(len(BLOCK_SLOTS)))
    for i, slot in enumerate(BLOCK_SLOTS):
        dest[i] = _BLOCK_BY_COORD[rotate_coord(slot.coord, sym.matrix)]
    return dest


def sticker_destinations(sym: Symmetry) -> list[int]:
    """length-54：``dest[i]`` = 贴纸槽位 i 上的贴纸变换后到达的贴纸槽位。"""
    dest = list(range(len(STICKER_SLOTS)))
    for slot in STICKER_SLOTS:
        dest[slot.index] = _STICKER_BY_COORD[rotate_coord(slot.coord, sym.matrix)]
    return dest


def conjugate_move(move: Move, sym: Symmetry) -> Move:
    """把基本旋转共轭回另一个整体朝向：``sym⁻¹ · move · sym``。

    只支持纯空间旋转。共轭后的动作仍然是 18 种基本旋转之一，
    面可能换一个，转角不变。
    """
    if sym.kind != "rotation":
        raise ValueError("只能对纯空间旋转共轭基本旋转")
    mapped = _mat_vec(_transpose(sym.matrix), face_normal(move.face))
    for face, (axis, sign) in FACE_NORMAL_AXIS.items():
        normal = [0, 0, 0]
        normal[axis] = sign
        if tuple(normal) == mapped:
            return Move(face, move.turns)
    raise ValueError(f"共轭后的法向不是标准面：{mapped!r}")


def conjugate_algorithm(moves, sym: Symmetry) -> tuple[Move, ...]:
    """把一整段基本旋转序列共轭到另一个整体朝向。"""
    return tuple(conjugate_move(move, sym) for move in moves)


# =============================================================================
# 动画用的连续变换矩阵
# =============================================================================


def _rotation_matrix_f(axis, angle_deg: float):
    """绕任意轴的旋转矩阵（Rodrigues），返回 3×3 浮点矩阵。"""
    if axis is None:
        return tuple(tuple(float(x) for x in row) for row in _I3)
    length = math.sqrt(sum(x * x for x in axis))
    k = [x / length for x in axis]
    angle = math.radians(angle_deg)
    c, s = math.cos(angle), math.sin(angle)
    kx, ky, kz = k
    return (
        (c + kx * kx * (1 - c), kx * ky * (1 - c) - kz * s, kx * kz * (1 - c) + ky * s),
        (ky * kx * (1 - c) + kz * s, c + ky * ky * (1 - c), ky * kz * (1 - c) - kx * s),
        (kz * kx * (1 - c) - ky * s, kz * ky * (1 - c) + kx * s, c + kz * kz * (1 - c)),
    )


def transform_matrix_at(sym: Symmetry, progress: float):
    """动画中间态的变换矩阵（float 3×3）。

    - 纯空间旋转：绕轴转 ``angle * progress``
    - 纯平面镜像 / 原点反演：沿法向压扁到 ``1 - 2 * progress`` 倍
    - 旋转反射（先旋转后镜像）：前半段绕轴旋转，后半段再镜像；
      progress=1 时正好等于 ``sym.matrix``
    """
    if sym.kind == "rotation":
        return _rotation_matrix_f(sym.axis, sym.angle * progress)

    axis = sym.axis or (0, 0, 1)
    length = math.sqrt(sum(x * x for x in axis))
    n = [x / length for x in axis]

    def flatten_at(value: float):
        return [
            [
                (1.0 if i == j else 0.0) - 2.0 * value * n[i] * n[j]
                for j in range(3)
            ]
            for i in range(3)
        ]

    if sym.angle == 0:
        return tuple(flatten_at(progress))
    if sym.group == "原点反演":
        # 反演没有“先转后镜像”的直观两步，保持原来的连续翻转。
        rotation = _rotation_matrix_f(axis, sym.angle * progress)
        return _mat_mul(rotation, flatten_at(progress))

    # 旋转反射：旋转轴就是镜面法向，两者可交换；
    # 动画先转完，再压扁到镜面，视觉上分两步。
    if progress <= 0.5:
        return _rotation_matrix_f(axis, sym.angle * progress * 2.0)
    rotation = _rotation_matrix_f(axis, sym.angle)
    return _mat_mul(
        rotation, flatten_at((progress - 0.5) * 2.0)
    )


# =============================================================================
# 自检
# =============================================================================


def sanity_check() -> None:
    rot_set = {s.matrix for s in _ROTATIONS}
    mir_set = {s.matrix for s in _MIRRORS}
    assert len(rot_set) == 24 and len(mir_set) == 24
    assert not (rot_set & mir_set)

    # 旋转 × 旋转 = 旋转；旋转 × 镜像 = 镜像；镜像 × 镜像 = 旋转
    for a in _ROTATIONS:
        for b in _ROTATIONS:
            assert _mat_mul(a.matrix, b.matrix) in rot_set
        for b in _MIRRORS:
            assert _mat_mul(a.matrix, b.matrix) in mir_set
    for a in _MIRRORS:
        for b in _MIRRORS:
            assert _mat_mul(a.matrix, b.matrix) in rot_set

    # 名称唯一
    assert len({s.name for s in _ROTATIONS}) == 24
    assert len({s.name for s in _MIRRORS}) == 24

    for sym in _ROTATIONS + _MIRRORS:
        # 槽位置换是一一映射
        assert sorted(block_destinations(sym)) == list(range(26))
        assert sorted(sticker_destinations(sym)) == list(range(54))
        # 贴纸法向跟着转，且与目标槽位的法向一致
        dest = sticker_destinations(sym)
        for slot in STICKER_SLOTS:
            new_normal = rotate_coord(slot.normal, sym.matrix)
            assert new_normal == STICKER_SLOTS[dest[slot.index]].normal, sym.name
        # 动画终点的矩阵等于目标矩阵
        end = transform_matrix_at(sym, 1.0)
        end_int = tuple(tuple(int(round(x)) for x in row) for row in end)
        assert end_int == sym.matrix, sym.name

    # 文档里的四个事实
    assert _classify(_MINUS_I3).name == "关于原点反演"
    # 恒等变换不改变任何槽位
    identity = next(s for s in _ROTATIONS if s.angle == 0)
    assert block_destinations(identity) == list(range(26))
    assert sticker_destinations(identity) == list(range(54))


if __name__ == "__main__":
    sanity_check()
    print("对称操作自检通过")
    print(f"\n24 个纯空间旋转：")
    for sym in _ROTATIONS:
        print(f"  {sym.name}")
    print(f"\n24 个镜像操作：")
    for sym in _MIRRORS:
        print(f"  {sym.name}")
