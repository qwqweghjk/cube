"""18 种基本旋转与贴纸置换（纯 Python，不依赖 Qt）。

记号
====
``U R F D L B`` 表示对应面**顺时针**转 90°（从该面外面看），后缀 ``'`` 表示
逆时针、``2`` 表示 180°，一共 6 × 3 = 18 种基本旋转，与标准魔方记号一致。

左手系下的旋转规则
==================
坐标系是左手系（``X × Y = -Z``）。对正方向轴 ``a``（0=X, 1=Y, 2=Z），
"从外面看顺时针"等价于在另外两条轴的环序对 ``(a+1, a+2)`` 上做 +90° 旋转::

    (u, v) -> (-v, u)

反方向的面（D / L / B）取反，即 -90°。用这条规则算出的角块循环
（U: URF→UFL→ULB→UBR，R: URF→UBR→DRB→DFR，F: URF→DRB→DLF→UFL）
与参考实现 ``kociemba/`` 里的 ``cpU`` / ``cpR`` / ``cpF`` 完全一致。

状态模型
========
只跟踪 54 张贴纸的**颜色**：``colors[i]`` 是贴纸槽位 i 上的颜色。
一次旋转 = 把该层 21 张贴纸（9 个块：中心 1 + 棱 4 + 角 4，共 21 张贴纸）
的颜色按 ``sticker_destinations()`` 置换。
26 个块外观完全相同（深色塑料），不需要单独记身份。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .enums import Color
from .layout import BLOCK_SLOTS, BLOCK_SLOTS_BY_KIND, FACE_NORMAL_AXIS, STICKER_SLOTS

#: 六个面的代号
FACES: tuple[str, ...] = ("U", "R", "F", "D", "L", "B")

#: 贴纸槽位坐标 -> 槽位下标
_STICKER_BY_COORD = {s.coord: s.index for s in STICKER_SLOTS}

#: 块槽位坐标 -> 块槽位下标
_BLOCK_BY_COORD = {s.coord: i for i, s in enumerate(BLOCK_SLOTS)}


def rotate_vector(vector, axis: int, quarter_turns: int):
    """把坐标绕第 axis 条轴旋转 quarter_turns 个 +90°（规则见模块文档）。"""
    p, q = (axis + 1) % 3, (axis + 2) % 3
    values = list(vector)
    for _ in range(quarter_turns % 4):
        u, v = values[p], values[q]
        values[p], values[q] = -v, u
    return tuple(values)


@dataclass(frozen=True)
class Move:
    """一次基本旋转。

    face  : 'U'/'R'/'F'/'D'/'L'/'B'
    turns : 1 顺时针，-1 逆时针，2 一百八十度
    """

    face: str
    turns: int = 1

    def __post_init__(self) -> None:
        if self.face not in FACE_NORMAL_AXIS:
            raise ValueError(f"未知的面：{self.face!r}")
        if self.turns not in (1, -1, 2):
            raise ValueError(f"turns 只能是 1、-1 或 2：{self.turns!r}")

    @property
    def axis(self) -> int:
        """旋转轴：0=X, 1=Y, 2=Z。"""
        return FACE_NORMAL_AXIS[self.face][0]

    @property
    def layer(self) -> int:
        """该层沿旋转轴的位置：+1 或 -1。"""
        return FACE_NORMAL_AXIS[self.face][1]

    @property
    def quarter_turns(self) -> int:
        """绕 +axis 的有符号 90° 数（正轴顺时针 = +1）。"""
        return self.turns * self.layer

    @property
    def angle(self) -> float:
        """动画总角度（弧度，绕 +axis）。"""
        return self.quarter_turns * math.pi / 2.0

    @property
    def notation(self) -> str:
        """标准记号，例如 'U'、'R\\''、'F2'。"""
        suffix = "" if self.turns == 1 else ("'" if self.turns == -1 else "2")
        return self.face + suffix


def parse_move(text: str) -> Move:
    """解析单个记号，例如 'R\\''。"""
    token = text.strip()
    if not token:
        raise ValueError("空的旋转记号")
    face = token[0].upper()
    suffix = token[1:]
    if face not in FACE_NORMAL_AXIS:
        raise ValueError(f"未知的面：{token!r}")
    if suffix in ("", "1"):
        return Move(face, 1)
    if suffix == "'":
        return Move(face, -1)
    if suffix == "2":
        return Move(face, 2)
    raise ValueError(f"无法解析的记号：{text!r}")


def parse_algorithm(text: str) -> list[Move]:
    """解析一串记号，例如 "R U R' U'"。"""
    return [parse_move(part) for part in text.split()]


def inverse_move(move: Move) -> Move:
    """一次旋转的逆操作：U ↔ U'，U2 不变。"""
    return Move(move.face, move.turns if move.turns == 2 else -move.turns)


def inverse_algorithm(moves: list[Move]) -> list[Move]:
    """整段序列的逆序列：倒序并对每一步取逆。"""
    return [inverse_move(move) for move in reversed(moves)]


#: 相对的面（同一根轴，旋转可交换）
_OPPOSITE_FACE = {"U": "D", "D": "U", "R": "L", "L": "R", "F": "B", "B": "F"}


def _merge_same_face(first: Move, second: Move) -> Move | None:
    """同面两步合成一步；合计 0° 时返回 None（整步消失）。"""
    total = (first.quarter_turns + second.quarter_turns) % 4
    if total == 0:
        return None
    if total == 2:
        return Move(first.face, 2)
    turns = total * first.layer
    if turns == 3:
        turns = -1
    elif turns == -3:
        turns = 1
    return Move(first.face, turns)


def optimize_algorithm(moves: list[Move]) -> list[Move]:
    """把旋转序列化简成等价的更短序列。

    规则（反复应用直到无法再缩短）：

    - 同面旋转合并：``U U`` → ``U2``、``U U U`` → ``U'``、``U U U U`` → 删除
    - 相邻互逆旋转抵消（同面合并的特例）
    - 对面旋转可交换：``R L R'`` → ``L``、``R L R' L'`` → 删除
    """
    result = list(moves)
    changed = True
    while changed:
        changed = False

        # 1) 同面合并（顺带抵消互逆的一对）
        merged: list[Move] = []
        for move in result:
            if merged and merged[-1].face == move.face:
                combined = _merge_same_face(merged[-1], move)
                merged.pop()
                if combined is not None:
                    merged.append(combined)
                changed = True
            else:
                merged.append(move)
        result = merged

        # 2) 对面可交换：X Y X → X X Y，下一步就能合并掉
        for i in range(len(result) - 2):
            first, middle = result[i], result[i + 1]
            if (
                result[i + 2].face == first.face
                and _OPPOSITE_FACE.get(first.face) == middle.face
            ):
                result[i + 1], result[i + 2] = result[i + 2], result[i + 1]
                changed = True
                break
    return result


def sequence_order(moves: list[Move]) -> int:
    """旋转序列的阶：重复执行多少次后魔方回到原状态（空序列为 1）。

    把序列作用到 54 张贴纸上得到一个置换，阶 = 各环长度的最小公倍数。
    贴纸带着块的位置和朝向信息，所以结果就是整个序列的阶。
    """
    perm = list(range(len(STICKER_SLOTS)))
    for move in moves:
        dest = sticker_destinations(move)
        perm = [dest[index] for index in perm]

    seen = [False] * len(perm)
    order = 1
    for start in range(len(perm)):
        if seen[start]:
            continue
        length = 0
        index = start
        while not seen[index]:
            seen[index] = True
            index = perm[index]
            length += 1
        order = math.lcm(order, length)
    return order


def random_moves(count: int = 20, rng: random.Random | None = None) -> list[Move]:
    """随机打乱序列。相邻两步不用同一个面，避免原地抵消。"""
    rng = rng or random.Random()
    moves: list[Move] = []
    last: str | None = None
    for _ in range(count):
        face = rng.choice([f for f in FACES if f != last])
        last = face
        moves.append(Move(face, rng.choice((1, 2, -1))))
    return moves


def block_in_layer(coord, move: Move) -> bool:
    """块槽位坐标是否位于该次旋转的层里。"""
    return coord[move.axis] == move.layer


def sticker_block_coord(index: int):
    """贴纸所属块槽位的中心坐标。"""
    kind, kind_index = STICKER_SLOTS[index].owner
    return BLOCK_SLOTS_BY_KIND[kind][kind_index].coord


def stickers_in_layer(move: Move) -> list[int]:
    """该层里的 21 张贴纸（贴纸槽位下标）。"""
    return [i for i in range(len(STICKER_SLOTS)) if block_in_layer(sticker_block_coord(i), move)]


def blocks_in_layer(move: Move) -> list[int]:
    """该层里的 9 个块（BLOCK_SLOTS 里的下标，用于渲染动画）。"""
    return [i for i, slot in enumerate(BLOCK_SLOTS) if block_in_layer(slot.coord, move)]


def sticker_destinations(move: Move) -> list[int]:
    """length-54 的映射：``dest[i]`` = 槽位 i 的贴纸旋转后到达的槽位。

    不在该层的贴纸原地不动（dest[i] == i）。
    """
    dest = list(range(len(STICKER_SLOTS)))
    for index in stickers_in_layer(move):
        slot = STICKER_SLOTS[index]
        new_coord = rotate_vector(slot.coord, move.axis, move.quarter_turns)
        dest[index] = _STICKER_BY_COORD[new_coord]
    return dest


def block_destinations(move: Move) -> list[int]:
    """length-26 的映射：``dest[i]`` = 块槽位 i 上的块旋转后到达的块槽位。

    选择的是"块本身"而不是槽位，所以旋转后要用这张表把块的身份一起搬走。
    """
    dest = list(range(len(BLOCK_SLOTS)))
    for i, slot in enumerate(BLOCK_SLOTS):
        if slot.coord[move.axis] != move.layer:
            continue
        dest[i] = _BLOCK_BY_COORD[rotate_vector(slot.coord, move.axis, move.quarter_turns)]
    return dest


def permute(values: list, dest: list[int]) -> list:
    """按 dest 搬运列表：result[dest[i]] = values[i]。"""
    result: list = [None] * len(values)
    for src, dst in enumerate(dest):
        result[dst] = values[src]
    return result


def apply_move(colors: list[Color], move: Move) -> list[Color]:
    """返回旋转一次后的 54 个槽位颜色（不修改入参）。"""
    return permute(colors, sticker_destinations(move))  # type: ignore[return-value]


def sanity_check() -> None:
    """结构性自检，失败就抛 AssertionError。"""
    # 1) 三条轴的 +90° 与参考实现的角块循环一致
    assert rotate_vector((1, 1, 1), 2, +1) == (-1, 1, 1)  # U: URF -> UFL
    assert rotate_vector((1, 1, 1), 0, +1) == (1, -1, 1)  # R: URF -> UBR
    assert rotate_vector((1, 1, 1), 1, +1) == (1, 1, -1)  # F: URF -> DRB

    # 2) 四个 +90° = 恒等；两次 180° 也回到原地
    for axis in range(3):
        for coord in ((1, 1, 1), (-1.5, 0.0, 1.5)):
            assert rotate_vector(coord, axis, 4) == coord
            assert rotate_vector(coord, axis, 2) == rotate_vector(coord, axis, -2)

    # 3) 每种旋转都是置换，且贴纸法向也跟着转（换面后法向必须匹配新槽位）
    for face in FACES:
        for turns in (1, -1, 2):
            move = Move(face, turns)
            dest = sticker_destinations(move)
            assert sorted(dest) == list(range(54)), move.notation
            block_dest = block_destinations(move)
            assert sorted(block_dest) == list(range(26)), move.notation
            layer = stickers_in_layer(move)
            assert len(layer) == 21, (move.notation, len(layer))
            for index in layer:
                slot = STICKER_SLOTS[index]
                new_normal = rotate_vector(slot.normal, move.axis, move.quarter_turns)
                assert new_normal == STICKER_SLOTS[dest[index]].normal, (
                    move.notation,
                    slot.coord,
                )

    # 4) 块槽位的搬运与贴纸一致（U 把 URF 的块搬到 UFL）
    urf = next(i for i, s in enumerate(BLOCK_SLOTS) if s.code == "URF")
    ufl = next(i for i, s in enumerate(BLOCK_SLOTS) if s.code == "UFL")
    assert block_destinations(Move("U", 1))[urf] == ufl

    # 5) 记号解析
    assert parse_move("R'").turns == -1
    assert parse_move("u").face == "U"
    assert parse_move("F2").turns == 2
    assert [m.notation for m in parse_algorithm("R U R' U'")] == ["R", "U", "R'", "U'"]

    # 6) 逆序列与阶
    assert inverse_move(Move("R", 1)).turns == -1
    assert inverse_move(Move("R", 2)).turns == 2
    assert [
        m.notation for m in inverse_algorithm(parse_algorithm("R U R'"))
    ] == ["R", "U'", "R'"]
    assert sequence_order([]) == 1
    assert sequence_order(parse_algorithm("U")) == 4
    assert sequence_order(parse_algorithm("R U R' U'")) == 6

    # 7) 公式优化：等价且不更长
    assert [m.notation for m in optimize_algorithm(parse_algorithm("U U"))] == ["U2"]
    assert optimize_algorithm(parse_algorithm("U U U U")) == []
    assert [m.notation for m in optimize_algorithm(parse_algorithm("R L R'"))] == ["L"]


if __name__ == "__main__":
    sanity_check()
    print("18 种基本旋转自检通过")
    for face in FACES:
        for turns in (1, -1, 2):
            move = Move(face, turns)
            print(f"  {move.notation:>3}  轴={move.axis} 层={move.layer:+d} "
                  f"角度={math.degrees(move.angle):+6.1f}°  层内贴纸={len(stickers_in_layer(move))}")
