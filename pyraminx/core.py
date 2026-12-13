"""金字塔魔方核心模型（纯 Python）。

结构
====
- 4 个尖端（tip）：每个 3 张贴纸，只能原地旋转。
- 4 个中心/轴心块（center）：每个 3 张贴纸，原地旋转。
- 6 个棱块（edge）：每个 2 张贴纸，会换位置、会翻转。

记号
====
- 大写 ``U / L / R / B``：转对应顶点的大角（面转），影响 3 个棱块 +
  该顶点中心 + 该顶点尖端。
- 小写 ``u / l / r / b``：只转对应顶点的小尖端。
- 后缀 ``'`` 表示逆向，``2`` 表示转两次（240°）。

状态
====
``ep`` 棱块位置、``eo`` 棱块朝向、``co`` 中心朝向、``to`` 尖端朝向。
贴纸颜色由这些朝向派生，和 2x2/3x3 的“身份模型”一致。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from core.enums import Color
from puzzle.spec import PuzzleMove, PuzzleSpec

# =============================================================================
# 一、几何
# =============================================================================

VERTEX_NAMES = "ULRB"
VERTEX_INDEX = {name: index for index, name in enumerate(VERTEX_NAMES)}

#: 正四面体四个顶点（半径 1）
VERTEX_COORDS = {
    "U": (0.0, 0.0, 1.0),
    "L": (2 * math.sqrt(2) / 3, 0.0, -1 / 3),
    "R": (-math.sqrt(2) / 3, math.sqrt(2 / 3), -1 / 3),
    "B": (-math.sqrt(2) / 3, -math.sqrt(2 / 3), -1 / 3),
}

#: 面 0~3 = U/L/R/B 面，分别与同名顶点相对
FACE_NAMES = "ULRB"
FACE_VERTEX_NAMES = tuple(
    tuple(name for name in VERTEX_NAMES if name != FACE_NAMES[face])
    for face in range(4)
)
#: 面法向 = 指向面外侧 = -对面顶点
FACE_NORMALS = tuple(
    tuple(-value for value in VERTEX_COORDS[name]) for name in FACE_NAMES
)
#: 四个面的颜色：U 白、L 绿、R 红、B 黄
FACE_COLORS = (Color.U, Color.F, Color.R, Color.D)

#: 6 条棱，按顶点对命名
EDGES = (
    ("U", "L"),
    ("U", "R"),
    ("U", "B"),
    ("L", "R"),
    ("L", "B"),
    ("R", "B"),
)
EDGE_INDEX = {frozenset(edge): index for index, edge in enumerate(EDGES)}

#: 每条棱位置的两个贴纸面（按面下标排序）
EDGE_FACES = {}
for _edge in EDGES:
    _others = [name for name in VERTEX_NAMES if name not in _edge]
    EDGE_FACES[_edge] = sorted(VERTEX_INDEX[name] for name in _others)

#: 每个顶点在哪些面里
FACE_CONTAINING_VERTEX = tuple(
    tuple(face for face in range(4) if face != vertex)
    for vertex in range(4)
)


def _normalize(vector):
    length = math.sqrt(sum(value * value for value in vector))
    return tuple(value / length for value in vector)


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _rotate(vector, axis, angle):
    c, s = math.cos(angle), math.sin(angle)
    x, y, z = vector
    ax, ay, az = axis
    d = ax * x + ay * y + az * z
    cr = _cross(axis, vector)
    return (
        x * c + cr[0] * s + ax * d * (1 - c),
        y * c + cr[1] * s + ay * d * (1 - c),
        z * c + cr[2] * s + az * d * (1 - c),
    )


def _nearest_face(normal) -> int:
    return max(range(4), key=lambda face: _dot(normal, FACE_NORMALS[face]))


def _face_mapping(vertex: str, sign: int) -> dict[int, int]:
    axis = _normalize(VERTEX_COORDS[vertex])
    mapping = {}
    for face in range(4):
        rotated = _rotate(
            FACE_NORMALS[face], axis, sign * 2 * math.pi / 3
        )
        mapping[face] = _nearest_face(rotated)
    return mapping


#: 面转 +120/-120 时棱块的移动表：[(源位置, 目标位置, 是否翻转), ...]
EDGE_MOVES: dict[tuple[str, int], tuple[tuple[int, int, int], ...]] = {}
#: 中心/尖端朝向在 +120/-120 时的变化量（0/1/2）
CENTER_SIGN: dict[tuple[str, int], int] = {}
for _vertex in VERTEX_NAMES:
    for _sign in (1, -1):
        _mapping = _face_mapping(_vertex, _sign)
        _transitions = []
        for _source, _edge in enumerate(EDGES):
            if _vertex not in _edge:
                continue
            _source_faces = EDGE_FACES[_edge]
            _mapped_faces = sorted(_mapping[face] for face in _source_faces)
            _destination = next(
                index
                for index, other in enumerate(EDGES)
                if sorted(EDGE_FACES[other]) == _mapped_faces
            )
            _flip = (
                0
                if _mapping[_source_faces[0]]
                == EDGE_FACES[EDGES[_destination]][0]
                else 1
            )
            _transitions.append((_source, _destination, _flip))
        EDGE_MOVES[(_vertex, _sign)] = tuple(_transitions)

        _containing = FACE_CONTAINING_VERTEX[VERTEX_INDEX[_vertex]]
        _target = _mapping[_containing[0]]
        CENTER_SIGN[(_vertex, _sign)] = _containing.index(_target)

#: 朝向变化量：+120 时，参考面变到哪个面是“像”，
#: 但朝向记录的是“当前参考面上放的是哪张归位贴纸”，
#: 所以实际变化量是像的负值。
ORIENTATION_DELTA = {
    key: (-value) % 3 for key, value in CENTER_SIGN.items()
}

# =============================================================================
# 二、动作
# =============================================================================


@dataclass(frozen=True)
class PyraminxMove:
    """一次金字塔基本动作。"""

    kind: str  # "face" / "tip"
    vertex: str
    turns: int = 1  # 1 / -1 / 2（2 = 转两次 240°）

    def __post_init__(self) -> None:
        if self.kind not in ("face", "tip"):
            raise ValueError(f"未知的动作类型：{self.kind!r}")
        if self.vertex not in VERTEX_INDEX:
            raise ValueError(f"未知的顶点：{self.vertex!r}")
        if self.turns not in (1, -1, 2):
            raise ValueError(f"turns 只能是 1、-1 或 2：{self.turns!r}")

    @property
    def group(self) -> tuple[str, str]:
        return (self.kind, self.vertex)

    @property
    def notation(self) -> str:
        base = self.vertex if self.kind == "face" else self.vertex.lower()
        suffix = "" if self.turns == 1 else ("'" if self.turns == -1 else "2")
        return base + suffix


FACE_MOVES = tuple(
    PyraminxMove("face", vertex, turns)
    for vertex in VERTEX_NAMES
    for turns in (1, -1, 2)
)
TIP_MOVES = tuple(
    PyraminxMove("tip", vertex, turns)
    for vertex in VERTEX_NAMES
    for turns in (1, -1, 2)
)
ALL_MOVES = FACE_MOVES + TIP_MOVES

#: 求解器使用的 8 个面转（正向/逆向）
SOLVER_FACE_MOVES = tuple(
    PyraminxMove("face", vertex, turns)
    for vertex in VERTEX_NAMES
    for turns in (1, -1)
)
#: 尖端归位使用的 8 个尖端转
SOLVER_TIP_MOVES = tuple(
    PyraminxMove("tip", vertex, turns)
    for vertex in VERTEX_NAMES
    for turns in (1, -1)
)

FACE_MOVE_INDEX = {
    (move.vertex, move.turns): index
    for index, move in enumerate(SOLVER_FACE_MOVES)
}


def inverse_move(move: PyraminxMove) -> PyraminxMove:
    # 尖端/面都是三重旋转：120° 的逆是 240°，240° 的逆是 120°。
    # 记法里 2 表示 240°，所以 2 的逆是 1，不是 2。
    if move.turns == 2:
        return PyraminxMove(move.kind, move.vertex, 1)
    return PyraminxMove(move.kind, move.vertex, -move.turns)


def inverse_face_index(index: int) -> int:
    move = SOLVER_FACE_MOVES[index]
    return FACE_MOVE_INDEX[(move.vertex, -move.turns)]


def parse_move(text: str) -> PyraminxMove:
    token = text.strip()
    if not token:
        raise ValueError("空的金字塔动作")
    base = token[0]
    if base.upper() not in VERTEX_INDEX:
        raise ValueError(f"未知的顶点：{token!r}")
    kind = "face" if base.isupper() else "tip"
    suffix = token[1:]
    if suffix in ("", "1"):
        turns = 1
    elif suffix == "'":
        turns = -1
    elif suffix == "2":
        turns = 2
    else:
        raise ValueError(f"无法解析的金字塔动作：{text!r}")
    return PyraminxMove(kind, base.upper(), turns)


# =============================================================================
# 三、状态
# =============================================================================


@dataclass(frozen=True)
class PyraminxState:
    """金字塔完整状态。"""

    ep: tuple[int, ...]  # 6 个棱块位置
    eo: tuple[int, ...]  # 6 个棱块朝向（0/1）
    co: tuple[int, ...]  # 4 个中心朝向（0/1/2）
    to: tuple[int, ...]  # 4 个尖端朝向（0/1/2）

    def __post_init__(self) -> None:
        if len(self.ep) != 6 or sorted(self.ep) != list(range(6)):
            raise ValueError(f"棱块位置必须是 0..5 的排列：{self.ep}")
        if len(self.eo) != 6 or any(bit not in (0, 1) for bit in self.eo):
            raise ValueError(f"棱块朝向必须是 6 个 0/1：{self.eo}")
        if len(self.co) != 4 or any(value not in (0, 1, 2) for value in self.co):
            raise ValueError(f"中心朝向必须是 4 个 0/1/2：{self.co}")
        if len(self.to) != 4 or any(value not in (0, 1, 2) for value in self.to):
            raise ValueError(f"尖端朝向必须是 4 个 0/1/2：{self.to}")


def solved_state() -> PyraminxState:
    return PyraminxState(
        ep=tuple(range(6)),
        eo=(0,) * 6,
        co=(0,) * 4,
        to=(0,) * 4,
    )


def _apply_quarter(
    state: PyraminxState, kind: str, vertex: str, sign: int
) -> PyraminxState:
    vi = VERTEX_INDEX[vertex]
    ep = list(state.ep)
    eo = list(state.eo)
    co = list(state.co)
    to = list(state.to)
    if kind == "face":
        new_ep = list(ep)
        new_eo = list(eo)
        for source, destination, flip in EDGE_MOVES[(vertex, sign)]:
            new_ep[destination] = ep[source]
            new_eo[destination] = eo[source] ^ flip
        ep, eo = new_ep, new_eo
        co[vi] = (co[vi] + ORIENTATION_DELTA[(vertex, sign)]) % 3
        to[vi] = (to[vi] + ORIENTATION_DELTA[(vertex, sign)]) % 3
    else:
        to[vi] = (to[vi] + ORIENTATION_DELTA[(vertex, sign)]) % 3
    return PyraminxState(tuple(ep), tuple(eo), tuple(co), tuple(to))


def apply_move(state: PyraminxState, move: PyraminxMove) -> PyraminxState:
    steps = 2 if move.turns == 2 else 1
    sign = -1 if move.turns == -1 else 1
    for _ in range(steps):
        state = _apply_quarter(state, move.kind, move.vertex, sign)
    return state


def apply_algorithm(state: PyraminxState, moves) -> PyraminxState:
    for move in moves:
        state = apply_move(state, move)
    return state


def apply_ec_move(state_ec, move: PyraminxMove):
    """只跟踪棱块+中心，供通用搜索使用。"""
    if move.kind == "tip":
        return state_ec
    ep, eo, co = state_ec
    state = PyraminxState(ep, eo, co, (0, 0, 0, 0))
    state = apply_move(state, move)
    return (state.ep, state.eo, state.co)


def edge_center_state(state: PyraminxState):
    return (state.ep, state.eo, state.co)


def is_solved(state: PyraminxState) -> bool:
    return (
        state.ep == tuple(range(6))
        and state.eo == (0,) * 6
        and state.co == (0,) * 4
        and state.to == (0,) * 4
    )


def random_scramble(
    count: int = 20, rng: random.Random | None = None
) -> list[PyraminxMove]:
    rng = rng or random.Random()
    moves: list[PyraminxMove] = []
    previous_group = None
    for _ in range(count):
        while True:
            move = rng.choice(ALL_MOVES)
            if move.group != previous_group:
                break
        moves.append(move)
        previous_group = move.group
    return moves


# =============================================================================
# 四、贴纸与展开图
# =============================================================================


@dataclass(frozen=True)
class StickerTriangle:
    """一个面里的一个小三角贴纸。"""

    face: int
    slot: int
    kind: str  # "tip" / "center" / "edge"
    owner: str | int  # 顶端点名称，或棱位置下标
    points: tuple[tuple[float, float, float], ...]
    bary: tuple[tuple[int, int, int], ...]  # 三个格点（整数重心坐标）


def _bary_point(face: int, triple) -> tuple[float, float, float]:
    names = FACE_VERTEX_NAMES[face]
    a, b, c = (VERTEX_COORDS[name] for name in names)
    i, j, k = triple
    return tuple(
        (i * a[axis] + j * b[axis] + k * c[axis]) / 3.0
        for axis in range(3)
    )


def _build_face_triangles():
    faces = []
    for face in range(4):
        names = FACE_VERTEX_NAMES[face]
        triangles = []
        # 向上的小三角：i+j+k = 2
        for i in range(3):
            for j in range(3):
                k = 2 - i - j
                if k < 0 or k > 2:
                    continue
                bary = ((i + 1, j, k), (i, j + 1, k), (i, j, k + 1))
                if i == 2:
                    kind, owner = "tip", names[0]
                elif j == 2:
                    kind, owner = "tip", names[1]
                elif k == 2:
                    kind, owner = "tip", names[2]
                else:
                    if i == 1 and j == 1:
                        edge = (names[0], names[1])
                    elif i == 1 and k == 1:
                        edge = (names[0], names[2])
                    else:
                        edge = (names[1], names[2])
                    kind, owner = "edge", EDGE_INDEX[frozenset(edge)]
                triangles.append(
                    StickerTriangle(
                        face=face,
                        slot=len(triangles),
                        kind=kind,
                        owner=owner,
                        points=tuple(_bary_point(face, t) for t in bary),
                        bary=bary,
                    )
                )
        # 向下的小三角：i+j+k = 1，对应三个中心贴纸
        for i in range(2):
            for j in range(2):
                k = 1 - i - j
                if k < 0 or k > 1:
                    continue
                bary = (
                    (i + 1, j + 1, k),
                    (i + 1, j, k + 1),
                    (i, j + 1, k + 1),
                )
                if i == 1:
                    owner = names[0]
                elif j == 1:
                    owner = names[1]
                else:
                    owner = names[2]
                triangles.append(
                    StickerTriangle(
                        face=face,
                        slot=len(triangles),
                        kind="center",
                        owner=owner,
                        points=tuple(_bary_point(face, t) for t in bary),
                        bary=bary,
                    )
                )
        if len(triangles) != 9:
            raise AssertionError(f"面 {face} 的贴纸数不是 9：{len(triangles)}")
        faces.append(tuple(triangles))
    return tuple(faces)


FACE_TRIANGLES = _build_face_triangles()

#: (kind, owner, face) -> 面内 slot
SLOT_LOOKUP: dict[tuple[str, str | int, int], int] = {}
for _face_triangles in FACE_TRIANGLES:
    for _triangle in _face_triangles:
        SLOT_LOOKUP[(_triangle.kind, _triangle.owner, _triangle.face)] = (
            _triangle.slot
        )


def sticker_color(state: PyraminxState, triangle: StickerTriangle) -> Color:
    face = triangle.face
    if triangle.kind in ("tip", "center"):
        vertex = VERTEX_INDEX[triangle.owner]  # type: ignore[arg-type]
        orientation = (
            state.to[vertex]
            if triangle.kind == "tip"
            else state.co[vertex]
        )
        containing = FACE_CONTAINING_VERTEX[vertex]
        index = containing.index(face)
        home_face = containing[(orientation + index) % 3]
        return FACE_COLORS[home_face]

    edge_position = int(triangle.owner)  # type: ignore[arg-type]
    piece = state.ep[edge_position]
    orientation = state.eo[edge_position]
    home_faces = EDGE_FACES[EDGES[piece]]
    current_faces = EDGE_FACES[EDGES[edge_position]]
    index = 0 if face == current_faces[0] else 1
    home_face = home_faces[(orientation + index) % 2]
    return FACE_COLORS[home_face]


def sticker_color_at(
    state: PyraminxState, face: int, slot: int
) -> Color:
    return sticker_color(state, FACE_TRIANGLES[face][slot])


def face_colors(state: PyraminxState) -> list[list[Color]]:
    return [
        [sticker_color(state, triangle) for triangle in FACE_TRIANGLES[face]]
        for face in range(4)
    ]


def sticker_permutation(move: PyraminxMove) -> tuple[int, ...]:
    """一次动作在 36 张固定贴纸槽上的置换。"""
    new_state = apply_move(solved_state(), move)
    result = [0] * 36
    for face in range(4):
        for triangle in FACE_TRIANGLES[face]:
            home_slot = face * 9 + triangle.slot
            if triangle.kind in ("tip", "center"):
                owner = triangle.owner
                vertex = VERTEX_INDEX[owner]  # type: ignore[arg-type]
                orientation = (
                    new_state.to[vertex]
                    if triangle.kind == "tip"
                    else new_state.co[vertex]
                )
                containing = FACE_CONTAINING_VERTEX[vertex]
                index = (containing.index(face) - orientation) % 3
                current_face = containing[index]
                current_slot = current_face * 9 + SLOT_LOOKUP[
                    (triangle.kind, owner, current_face)
                ]
            else:
                home_position = int(triangle.owner)  # type: ignore[arg-type]
                current_position = new_state.ep.index(home_position)
                orientation = new_state.eo[current_position]
                home_faces = EDGE_FACES[EDGES[home_position]]
                current_faces = EDGE_FACES[EDGES[current_position]]
                home_index = home_faces.index(face)
                current_index = (home_index - orientation) % 2
                current_face = current_faces[current_index]
                current_slot = current_face * 9 + SLOT_LOOKUP[
                    ("edge", current_position, current_face)
                ]
            result[home_slot] = current_slot
    if sorted(result) != list(range(36)):
        raise AssertionError(f"{move.notation} 的贴纸置换不合法")
    return tuple(result)


def puzzle_spec() -> PuzzleSpec:
    """金字塔的 PuzzleSpec（36 张贴纸，24 个动作）。"""
    moves = []
    for move in ALL_MOVES:
        moves.append(
            PuzzleMove(
                name=move.notation,
                permutation=sticker_permutation(move),
                group=move.group,
                inverse=ALL_MOVES.index(inverse_move(move)),
            )
        )
    return PuzzleSpec(
        name="金字塔魔方",
        sticker_count=36,
        solved=tuple(range(36)),
        moves=tuple(moves),
    )


def solve_tips(state: PyraminxState):
    """用尖端转把 4 个尖端归位，返回 (动作列表, 新状态)。"""
    moves: list[PyraminxMove] = []
    for vertex in VERTEX_NAMES:
        vertex_index = VERTEX_INDEX[vertex]
        if state.to[vertex_index] == 0:
            continue
        need = (-state.to[vertex_index]) % 3
        plus = ORIENTATION_DELTA[(vertex, 1)]
        minus = ORIENTATION_DELTA[(vertex, -1)]
        if need == plus:
            move = PyraminxMove("tip", vertex, 1)
        elif need == minus:
            move = PyraminxMove("tip", vertex, -1)
        else:
            raise AssertionError(
                f"尖端 {vertex} 的朝向无法用一次尖端转归位"
            )
        moves.append(move)
        state = apply_move(state, move)
    return moves, state


def sanity_check() -> None:
    solved = solved_state()
    assert is_solved(solved)

    # 每个动作的阶：面转/尖端转都是 3
    for move in ALL_MOVES:
        state = solved
        for _ in range(3):
            state = apply_move(state, move)
        assert state == solved, move.notation

    # 逆动作成对抵消
    for move in ALL_MOVES:
        state = apply_move(apply_move(solved, move), inverse_move(move))
        assert state == solved, move.notation

    # 展开图每面 9 张，颜色数正确
    colors = face_colors(solved)
    assert len(colors) == 4 and all(len(face) == 9 for face in colors)
    for face in range(4):
        assert all(color == FACE_COLORS[face] for color in colors[face])

    # 贴纸置换是 36 个槽的排列
    for move in ALL_MOVES:
        assert sorted(sticker_permutation(move)) == list(range(36))


if __name__ == "__main__":
    sanity_check()
    print("金字塔模型自检通过")
    print("面颜色：", [color.name for color in FACE_COLORS])
    print("棱块状态数：", 6 * 5 * 4 * 3 * 2 * 1 * 2 ** 5 // 2)
