"""坐标系与槽位定义（对应需求文档「坐标系与槽位」「代号和下标」两节）。

坐标系
======
**左手系**，原点在魔方的几何中心，长度单位 = 相邻块槽位中心的间距（也就是
一个块的边长）::

    +X  指向红色中心块（R 面）—— 屏幕向右
    +Y  指向绿色中心块（F 面）—— 正对观察者
    +Z  指向白色中心块（U 面）—— 屏幕向上

    X × Y = -Z        ← 左手系

文档里"X 正方向向右、Z 正方向向上、Y 垂直于屏幕"这三条本身就确定了左手系：
观察者站在 +Y 面向原点时，按右手系算出的"屏幕向右"是 `Z × Y = -X`，
红面 (+X) 会跑到左边；而文档要求红面在右边，所以只能按左手系解释。
渲染层用"投影矩阵翻转 X"来实现，详见 `render/camera.py`。

在这个坐标系里放三类槽位。**槽位的位置永远不变，变的只是"谁占着它"**：

============  ====  ==================================================
块槽位         26   坐标 ∈ {-1,0,1}³ \\ {(0,0,0)}
面槽位          6   沿某条轴的 ±1.5 处
贴纸槽位       54   在所属面的平面上（法向 ±1.5），另外两轴取 -1/0/1
============  ====  ==================================================

约定说明
========
1. 需求文档里贴纸槽位的坐标一处写 ±1（`魔方软件需求.md`），一处写 ±1.5
   （`魔方的数字化.md`）。本模块统一取 **块槽位平面 = ±1、贴纸槽位平面 = ±1.5**，
   这样"贴纸槽位紧挨在块槽位上"在几何上真的成立。
2. 54 个贴纸槽位的编号 **严格按文档表格的顺序生成**，`tests/test_layout.py`
   里逐条比对了全部 54 个坐标。
3. 块槽位的下标是 **按类型分别编号** 的（角块 0~7、棱块 0~11、中心 0~5），
   所以 `(BlockKind, index)` 才是完整标识。
"""

from __future__ import annotations

from dataclasses import dataclass

from .enums import BlockKind, Color, STICKERS_PER_KIND

# =============================================================================
# 一、坐标系数值设定
# =============================================================================

#: 相邻块槽位中心的间距（= 单位长度 = 一个块的边长）
SLOT_PITCH = 1.0

#: 块槽位立方体的边长。略小于 SLOT_PITCH，使"每个块槽位之间留一点距离"
BLOCK_SLOT_SIZE = 0.98

#: 可见块的边长。要小于块槽位。
#: 取 0.94 让块之间只留很细的缝隙；块表面（±1.47）仍低于贴纸正面（±1.4825），
#: 贴纸背面嵌在块表面里，避免共面导致的 Z-fighting，同时缝隙更小。
BLOCK_SIZE = 0.94

#: 贴纸槽位（正方形）的边长。要小于块槽位边长
STICKER_SLOT_SIZE = 0.84

#: 贴纸的边长。要小于贴纸槽位
STICKER_SIZE = 0.82

#: 面槽位 / 贴纸槽位所在平面到原点的距离
FACE_PLANE = 1.5

#: 6 个面的代号，顺序即下标 0~5（同时也是 54 个贴纸槽位的分组顺序）
FACE_ORDER: tuple[str, ...] = ("U", "R", "F", "D", "L", "B")

#: 面代号 -> (坐标轴索引, 符号)。0=X, 1=Y, 2=Z
FACE_NORMAL_AXIS: dict[str, tuple[int, int]] = {
    "U": (2, +1),
    "R": (0, +1),
    "F": (1, +1),
    "D": (2, -1),
    "L": (0, -1),
    "B": (1, -1),
}


def face_normal(face: str) -> tuple[int, int, int]:
    """面代号 -> 单位法向量，例如 'U' -> (0, 0, 1)。"""
    axis, sign = FACE_NORMAL_AXIS[face]
    v = [0, 0, 0]
    v[axis] = sign
    return (v[0], v[1], v[2])


CoordI = tuple[int, int, int]
CoordF = tuple[float, float, float]


# =============================================================================
# 二、三条坐标轴（渲染和调试面板用）
# =============================================================================


@dataclass(frozen=True)
class Axis:
    """一条坐标轴。方向指向对应的中心块，颜色也用该面的颜色。"""

    name: str  # 'X' / 'Y' / 'Z'
    direction: CoordI  # 正方向单位向量
    face: str  # 正方向指向的面代号

    @property
    def color_hex(self) -> str:
        from .enums import COLOR_HEX, Color

        return COLOR_HEX[Color(FACE_ORDER.index(self.face))]


AXES: tuple[Axis, ...] = (
    Axis("X", (1, 0, 0), "R"),
    Axis("Y", (0, 1, 0), "F"),
    Axis("Z", (0, 0, 1), "U"),
)


# =============================================================================
# 三、块槽位（26 个）
# =============================================================================


@dataclass(frozen=True)
class BlockSlot:
    """一个块槽位：位置固定，用于保存一个可见块。"""

    kind: BlockKind
    index: int  # 该类型内的下标
    code: str  # 代号，例如 'URF' / 'UR' / 'U'
    coord: CoordI  # 中心坐标

    @property
    def key(self) -> tuple[BlockKind, int]:
        return (self.kind, self.index)


# --- 6 个中心块槽位（下标 0~5）---
CENTER_SLOTS: tuple[BlockSlot, ...] = (
    BlockSlot(BlockKind.CENTER, 0, "U", (0, 0, 1)),
    BlockSlot(BlockKind.CENTER, 1, "R", (1, 0, 0)),
    BlockSlot(BlockKind.CENTER, 2, "F", (0, 1, 0)),
    BlockSlot(BlockKind.CENTER, 3, "D", (0, 0, -1)),
    BlockSlot(BlockKind.CENTER, 4, "L", (-1, 0, 0)),
    BlockSlot(BlockKind.CENTER, 5, "B", (0, -1, 0)),
)

# --- 12 个棱块槽位（下标 0~11）---
EDGE_SLOTS: tuple[BlockSlot, ...] = (
    BlockSlot(BlockKind.EDGE, 0, "UR", (1, 0, 1)),
    BlockSlot(BlockKind.EDGE, 1, "UF", (0, 1, 1)),
    BlockSlot(BlockKind.EDGE, 2, "UL", (-1, 0, 1)),
    BlockSlot(BlockKind.EDGE, 3, "UB", (0, -1, 1)),
    BlockSlot(BlockKind.EDGE, 4, "DR", (1, 0, -1)),
    BlockSlot(BlockKind.EDGE, 5, "DF", (0, 1, -1)),
    BlockSlot(BlockKind.EDGE, 6, "DL", (-1, 0, -1)),
    BlockSlot(BlockKind.EDGE, 7, "DB", (0, -1, -1)),
    BlockSlot(BlockKind.EDGE, 8, "FR", (1, 1, 0)),
    BlockSlot(BlockKind.EDGE, 9, "FL", (-1, 1, 0)),
    BlockSlot(BlockKind.EDGE, 10, "BL", (-1, -1, 0)),
    BlockSlot(BlockKind.EDGE, 11, "BR", (1, -1, 0)),
)

# --- 8 个角块槽位（下标 0~7）---
CORNER_SLOTS: tuple[BlockSlot, ...] = (
    BlockSlot(BlockKind.CORNER, 0, "URF", (1, 1, 1)),
    BlockSlot(BlockKind.CORNER, 1, "UFL", (-1, 1, 1)),
    BlockSlot(BlockKind.CORNER, 2, "ULB", (-1, -1, 1)),
    BlockSlot(BlockKind.CORNER, 3, "UBR", (1, -1, 1)),
    BlockSlot(BlockKind.CORNER, 4, "DFR", (1, 1, -1)),
    BlockSlot(BlockKind.CORNER, 5, "DLF", (-1, 1, -1)),
    BlockSlot(BlockKind.CORNER, 6, "DBL", (-1, -1, -1)),
    BlockSlot(BlockKind.CORNER, 7, "DRB", (1, -1, -1)),
)

#: 全部 26 个块槽位（按类型分组）
BLOCK_SLOTS: tuple[BlockSlot, ...] = CENTER_SLOTS + EDGE_SLOTS + CORNER_SLOTS

BLOCK_SLOTS_BY_KIND: dict[BlockKind, tuple[BlockSlot, ...]] = {
    BlockKind.CENTER: CENTER_SLOTS,
    BlockKind.EDGE: EDGE_SLOTS,
    BlockKind.CORNER: CORNER_SLOTS,
}

BLOCK_SLOT_BY_CODE: dict[str, BlockSlot] = {s.code: s for s in BLOCK_SLOTS}

_BLOCK_SLOT_BY_COORD: dict[CoordI, BlockSlot] = {s.coord: s for s in BLOCK_SLOTS}


def block_slot_at(coord: CoordI) -> BlockSlot:
    """按坐标取块槽位。"""
    return _BLOCK_SLOT_BY_COORD[coord]


def block_faces(coord: CoordI) -> tuple[str, ...]:
    """块槽位朝向哪几个面。例如 (1,1,1) -> ('U','R','F')（按 FACE_ORDER 排序）。"""
    faces = []
    for face in FACE_ORDER:
        axis, sign = FACE_NORMAL_AXIS[face]
        if coord[axis] == sign:
            faces.append(face)
    return tuple(faces)


# =============================================================================
# 四、面槽位（6 个）
# =============================================================================


@dataclass(frozen=True)
class FaceSlot:
    """一个面槽位：保存一个"面"实体。面的位置会随魔方整体旋转而改变。"""

    index: int
    code: str
    coord: CoordF
    normal: CoordI

    @property
    def plane(self) -> float:
        return FACE_PLANE


FACE_SLOTS: tuple[FaceSlot, ...] = tuple(
    FaceSlot(
        index=i,
        code=face,
        coord=tuple(  # type: ignore[arg-type]
            FACE_PLANE * s for s in face_normal(face)
        ),
        normal=face_normal(face),
    )
    for i, face in enumerate(FACE_ORDER)
)

FACE_SLOT_BY_CODE: dict[str, FaceSlot] = {s.code: s for s in FACE_SLOTS}


# =============================================================================
# 五、贴纸槽位（54 个）
# =============================================================================
#
# 每个面的 9 个贴纸槽位都按"展开图阅读顺序"编号：从上到下、从左到右。
# 但每个面在展开图里的朝向不同，所以"行"和"列"分别对应哪条坐标轴、朝哪个
# 方向递增，是逐面规定的。下面的表就是把这些规定写成数据：
#
#   (法向轴, 法向符号, (列轴, 列的取值顺序), (行轴, 行的取值顺序))
#
# 下标 = 该面起始编号 + 行号 * 3 + 列号
_FACE_LAYOUT: dict[str, tuple[int, int, tuple[int, tuple[int, ...]], tuple[int, tuple[int, ...]]]] = {
    # U 面（z=+1.5）：行沿 +Y，列沿 +X
    "U": (2, +1, (0, (-1, 0, 1)), (1, (-1, 0, 1))),
    # R 面（x=+1.5）：行沿 -Z，列沿 -Y（展开图中 R 在 F 右侧）
    "R": (0, +1, (1, (1, 0, -1)), (2, (1, 0, -1))),
    # F 面（y=+1.5）：行沿 -Z，列沿 +X
    "F": (1, +1, (0, (-1, 0, 1)), (2, (1, 0, -1))),
    # D 面（z=-1.5）：行沿 -Y，列沿 +X
    "D": (2, -1, (0, (-1, 0, 1)), (1, (1, 0, -1))),
    # L 面（x=-1.5）：行沿 -Z，列沿 +Y
    "L": (0, -1, (1, (-1, 0, 1)), (2, (1, 0, -1))),
    # B 面（y=-1.5）：行沿 -Z，列沿 -X
    "B": (1, -1, (0, (1, 0, -1)), (2, (1, 0, -1))),
}


@dataclass(frozen=True)
class StickerSlot:
    """一个贴纸槽位：位置固定，用于保存一张贴纸。"""

    index: int  # 全局下标 0~53
    face: str  # 所属面代号
    coord: CoordF  # 中心坐标（在面上，法向 ±1.5）
    normal: CoordI  # 朝外的单位法向量
    owner: tuple[BlockKind, int]  # 所属块槽位（kind, index）

    @property
    def row_col(self) -> tuple[int, int]:
        """该贴纸在本面内的 (行, 列)，用于六面展开图布局。"""
        local = self.index - FACE_ORDER.index(self.face) * 9
        return divmod(local, 3)


#: (面代号, 块坐标) -> 贴纸槽位下标。用于推导"某块上有哪几张贴纸"
_STICKER_INDEX_BY_FACE_BLOCK: dict[tuple[str, CoordI], int] = {}


def _build_sticker_slots() -> tuple[StickerSlot, ...]:
    slots: list[StickerSlot] = []
    for face_base, face in enumerate(FACE_ORDER):
        axis, sign, (col_axis, col_values), (row_axis, row_values) = _FACE_LAYOUT[face]
        for row in range(3):
            for col in range(3):
                c = [0, 0, 0]
                c[axis] = sign * FACE_PLANE
                c[col_axis] = col_values[col]
                c[row_axis] = row_values[row]
                coord: CoordF = (float(c[0]), float(c[1]), float(c[2]))

                # 所属块槽位：把法向坐标从 ±1.5 改回 ±1
                owner_coord = list(c)
                owner_coord[axis] = sign * 1
                owner_coord_i: CoordI = (owner_coord[0], owner_coord[1], owner_coord[2])
                owner = _BLOCK_SLOT_BY_COORD[owner_coord_i].key

                index = face_base * 9 + row * 3 + col
                _STICKER_INDEX_BY_FACE_BLOCK[(face, owner_coord_i)] = index
                slots.append(
                    StickerSlot(
                        index=index,
                        face=face,
                        coord=coord,
                        normal=face_normal(face),
                        owner=owner,
                    )
                )
    return tuple(slots)


#: 全部 54 个贴纸槽位，按文档规定顺序排列
STICKER_SLOTS: tuple[StickerSlot, ...] = _build_sticker_slots()

#: 面代号 -> 该面的 9 个贴纸槽位
STICKERS_BY_FACE: dict[str, tuple[StickerSlot, ...]] = {
    face: tuple(s for s in STICKER_SLOTS if s.face == face) for face in FACE_ORDER
}

def stickers_of_block(kind: BlockKind, index: int) -> tuple[int, ...]:
    """该块上的贴纸下标（升序）。角块 3 个、棱块 2 个、中心 1 个。"""
    return tuple(sorted(s.index for s in STICKER_SLOTS if s.owner == (kind, index)))


def kociemba_stickers_of_block(kind: BlockKind, index: int) -> tuple[int, ...]:
    """该块上的贴纸下标，按 **代号字母顺序** 排列。

    这个顺序就是参考实现 `kociemba/defs.py` 里 cornerFacelet / edgeFacelet
    的约定，也是角块/棱块方向值定义的基础：

        角块 URF -> U 面贴纸, R 面贴纸, F 面贴纸
        棱块 FR  -> F 面贴纸, R 面贴纸
    """
    slot = BLOCK_SLOTS_BY_KIND[kind][index]
    return tuple(
        _STICKER_INDEX_BY_FACE_BLOCK[(face, slot.coord)] for face in slot.code
    )


# =============================================================================
# 六、渲染用的几何中心
# =============================================================================


def block_center_3d(kind: BlockKind, index: int) -> CoordF:
    """块槽位的三维中心（用于渲染）。"""
    c = BLOCK_SLOTS_BY_KIND[kind][index].coord
    return (float(c[0]) * SLOT_PITCH, float(c[1]) * SLOT_PITCH, float(c[2]) * SLOT_PITCH)


def sticker_center_3d(index: int) -> CoordF:
    """贴纸槽位的三维中心（用于渲染）。"""
    return STICKER_SLOTS[index].coord


def solved_sticker_colors() -> list[Color]:
    """还原态下 54 个槽位的颜色：每个面的 9 张同色。

    注意：这是"槽位 → 颜色"的初始快照。真正带身份的贴纸模型在
    `core/cubie.py` 里，那时颜色要跟着贴纸走，而不是跟着槽位走。
    """
    return [Color(FACE_ORDER.index(s.face)) for s in STICKER_SLOTS]


# =============================================================================
# 七、自检（tests/test_layout.py 会调用）
# =============================================================================


def sanity_check() -> None:
    """结构性自检，失败就抛 AssertionError。"""
    # 1) 三条轴取标准基（手性由物理约定决定，见模块文档）
    assert tuple(a.direction for a in AXES) == ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    assert tuple(a.face for a in AXES) == ("R", "F", "U")

    # 2) 26 个块槽位，坐标互不相同且在 {-1,0,1}³ 内、不含原点
    assert len(BLOCK_SLOTS) == 26
    assert len({s.coord for s in BLOCK_SLOTS}) == 26
    assert (0, 0, 0) not in {s.coord for s in BLOCK_SLOTS}
    for s in BLOCK_SLOTS:
        assert all(v in (-1, 0, 1) for v in s.coord)
        assert len(block_faces(s.coord)) == STICKERS_PER_KIND[s.kind]

    # 3) 54 个贴纸槽位
    assert len(STICKER_SLOTS) == 54
    assert len({s.coord for s in STICKER_SLOTS}) == 54
    for s in STICKER_SLOTS:
        assert s.face in FACE_ORDER
        axis, sign = FACE_NORMAL_AXIS[s.face]
        assert s.coord[axis] == sign * FACE_PLANE
        others = [s.coord[i] for i in range(3) if i != axis]
        assert all(v in (-1.0, 0.0, 1.0) for v in others)

    # 4) 每个块上的贴纸数正确，总数 54
    total = 0
    for s in BLOCK_SLOTS:
        n = len(stickers_of_block(s.kind, s.index))
        assert n == STICKERS_PER_KIND[s.kind], (s.code, n)
        total += n
    assert total == 54

    # 5) 代号字母顺序 = 距离参考实现的贴纸顺序
    assert kociemba_stickers_of_block(BlockKind.CORNER, 0) == (8, 9, 20)  # URF
    assert kociemba_stickers_of_block(BlockKind.CORNER, 2) == (0, 36, 47)  # ULB
    assert kociemba_stickers_of_block(BlockKind.EDGE, 0) == (5, 10)  # UR
    assert kociemba_stickers_of_block(BlockKind.EDGE, 8) == (23, 12)  # FR


if __name__ == "__main__":
    sanity_check()
    print("坐标系：左手系，X→红(R) 向右，Y→绿(F) 朝观察者，Z→白(U) 向上")
    print(f"块槽位 {len(BLOCK_SLOTS)} 个 / 面槽位 {len(FACE_SLOTS)} 个 / 贴纸槽位 {len(STICKER_SLOTS)} 个")
    print("\n26 个块槽位：")
    for s in BLOCK_SLOTS:
        print(f"  {s.code:>4}  {BLOCK_SLOTS_BY_KIND[s.kind][s.index].kind.name:<6} "
              f"下标={s.index:<2} 坐标={s.coord}")
    print("\n54 个贴纸槽位：")
    for s in STICKER_SLOTS:
        print(f"  #{s.index:<2} {s.face} 面  坐标={s.coord}  所属块={s.owner}")
