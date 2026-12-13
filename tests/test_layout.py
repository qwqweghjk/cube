"""坐标系与槽位的正确性测试。

其中 GOLDEN_STICKER_COORDS 是 `需求/魔方的数字化.md` 里 54 个贴纸槽位坐标的
逐条抄录，用来保证"程序生成的编号"和"文档定义的编号"完全一致。

运行：python -m unittest discover -s tests -v
"""

import unittest

from core.enums import BlockKind
from core.layout import (
    AXES,
    BLOCK_SLOTS,
    FACE_ORDER,
    FACE_PLANE,
    FACE_SLOTS,
    STICKER_SLOTS,
    block_faces,
    kociemba_stickers_of_block,
    sanity_check,
    stickers_of_block,
)


# 文档里 54 个贴纸槽位的坐标，按下标 0~53 排列
GOLDEN_STICKER_COORDS = [
    # U 面
    (-1, -1, 1.5), (0, -1, 1.5), (1, -1, 1.5),
    (-1, 0, 1.5), (0, 0, 1.5), (1, 0, 1.5),
    (-1, 1, 1.5), (0, 1, 1.5), (1, 1, 1.5),
    # R 面
    (1.5, 1, 1), (1.5, 0, 1), (1.5, -1, 1),
    (1.5, 1, 0), (1.5, 0, 0), (1.5, -1, 0),
    (1.5, 1, -1), (1.5, 0, -1), (1.5, -1, -1),
    # F 面
    (-1, 1.5, 1), (0, 1.5, 1), (1, 1.5, 1),
    (-1, 1.5, 0), (0, 1.5, 0), (1, 1.5, 0),
    (-1, 1.5, -1), (0, 1.5, -1), (1, 1.5, -1),
    # D 面
    (-1, 1, -1.5), (0, 1, -1.5), (1, 1, -1.5),
    (-1, 0, -1.5), (0, 0, -1.5), (1, 0, -1.5),
    (-1, -1, -1.5), (0, -1, -1.5), (1, -1, -1.5),
    # L 面
    (-1.5, -1, 1), (-1.5, 0, 1), (-1.5, 1, 1),
    (-1.5, -1, 0), (-1.5, 0, 0), (-1.5, 1, 0),
    (-1.5, -1, -1), (-1.5, 0, -1), (-1.5, 1, -1),
    # B 面
    (1, -1.5, 1), (0, -1.5, 1), (-1, -1.5, 1),
    (1, -1.5, 0), (0, -1.5, 0), (-1, -1.5, 0),
    (1, -1.5, -1), (0, -1.5, -1), (-1, -1.5, -1),
]

# 参考实现 kociemba/defs.py 里的 cornerFacelet / edgeFacelet
GOLDEN_CORNER_FACELET = [
    (8, 9, 20), (6, 18, 38), (0, 36, 47), (2, 45, 11),
    (29, 26, 15), (27, 44, 24), (33, 53, 42), (35, 17, 51),
]
GOLDEN_EDGE_FACELET = [
    (5, 10), (7, 19), (3, 37), (1, 46),
    (32, 16), (28, 25), (30, 43), (34, 52),
    (23, 12), (21, 41), (50, 39), (48, 14),
]


class TestCoordinateSystem(unittest.TestCase):
    def test_axes_are_standard_basis(self):
        """三条轴取标准基；手性由物理约定决定（X 右、Z 上、Y 朝观察者 = 左手系）。"""
        self.assertEqual([a.direction for a in AXES], [(1, 0, 0), (0, 1, 0), (0, 0, 1)])

    def test_axis_meaning(self):
        """X→红(R)，Y→绿(F)，Z→白(U)。"""
        self.assertEqual([a.face for a in AXES], ["R", "F", "U"])

    def test_sanity_check(self):
        sanity_check()


class TestLeftHandedRendering(unittest.TestCase):
    def test_projection_is_mirrored(self):
        """世界坐标按左手系解释，所以投影矩阵必须翻转 X。

        翻转后标准视角下才是"绿在左、红在右、白在上"。
        """
        from render.camera import LEFT_HANDED, OrbitCamera

        self.assertTrue(LEFT_HANDED)

        # 翻转的效果：标准视角下红面 (+X) 的屏幕 x 坐标比绿面 (+Y) 更大
        cam = OrbitCamera()
        cam.reset()
        mvp = cam.mvp(1.0)
        from PySide6.QtGui import QVector3D

        red = mvp.map(QVector3D(1.0, 0.0, 0.0))
        green = mvp.map(QVector3D(0.0, 1.0, 0.0))
        self.assertGreater(red.x(), green.x(), "标准视角下红面应该在绿面右边")


class TestBlockSlots(unittest.TestCase):
    def test_count_and_placement(self):
        self.assertEqual(len(BLOCK_SLOTS), 26)
        coords = {s.coord for s in BLOCK_SLOTS}
        self.assertEqual(len(coords), 26)
        self.assertNotIn((0, 0, 0), coords)
        expected = {
            (x, y, z)
            for x in (-1, 0, 1)
            for y in (-1, 0, 1)
            for z in (-1, 0, 1)
            if (x, y, z) != (0, 0, 0)
        }
        self.assertEqual(coords, expected)

    def test_kind_by_nonzero_axes(self):
        """非零轴数量 1/2/3 分别对应中心块/棱块/角块。"""
        for s in BLOCK_SLOTS:
            nonzero = sum(1 for v in s.coord if v != 0)
            kind = {
                1: BlockKind.CENTER,
                2: BlockKind.EDGE,
                3: BlockKind.CORNER,
            }[nonzero]
            self.assertEqual(s.kind, kind, s.code)
            self.assertEqual(len(block_faces(s.coord)), nonzero)

    def test_sticker_count_per_block(self):
        total = 0
        for s in BLOCK_SLOTS:
            stickers = stickers_of_block(s.kind, s.index)
            expected = {BlockKind.CENTER: 1, BlockKind.EDGE: 2, BlockKind.CORNER: 3}[s.kind]
            self.assertEqual(len(stickers), expected, s.code)
            total += len(stickers)
        self.assertEqual(total, 54)


class TestStickerSlots(unittest.TestCase):
    def test_golden_coordinates(self):
        """逐条比对文档里的 54 个坐标。"""
        actual = [s.coord for s in STICKER_SLOTS]
        self.assertEqual(len(actual), 54)
        for i, (a, g) in enumerate(zip(actual, GOLDEN_STICKER_COORDS)):
            self.assertEqual(a, tuple(float(v) for v in g), f"贴纸槽位 #{i}")

    def test_nine_per_face_and_plane(self):
        for face in FACE_ORDER:
            group = [s for s in STICKER_SLOTS if s.face == face]
            self.assertEqual(len(group), 9, face)
            axis, sign = {"U": (2, 1), "R": (0, 1), "F": (1, 1),
                          "D": (2, -1), "L": (0, -1), "B": (1, -1)}[face]
            for s in group:
                self.assertEqual(s.coord[axis], sign * FACE_PLANE)
                others = [s.coord[i] for i in range(3) if i != axis]
                self.assertTrue(all(v in (-1.0, 0.0, 1.0) for v in others))

    def test_owner_matches_wing(self):
        """贴纸的所属块 = 同坐标但法向坐标从 ±1.5 变 ±1 的那个块槽位。"""
        by_coord = {s.coord: s for s in BLOCK_SLOTS}
        for s in STICKER_SLOTS:
            axis = {0: "x", 1: "y", 2: "z"}
            c = list(s.coord)
            normal_axis = [i for i in range(3) if s.normal[i] != 0][0]
            c[normal_axis] = float(s.normal[normal_axis])
            self.assertEqual(by_coord[tuple(c)].key, s.owner, f"贴纸槽位 #{s.index}")

    def test_face_slots(self):
        self.assertEqual(len(FACE_SLOTS), 6)
        for i, slot in enumerate(FACE_SLOTS):
            self.assertEqual(slot.index, i)
            self.assertEqual(slot.code, FACE_ORDER[i])
            self.assertAlmostEqual(max(abs(v) for v in slot.coord), FACE_PLANE)
            self.assertEqual(sum(abs(v) for v in slot.normal), 1)


class TestKociembaOrder(unittest.TestCase):
    def test_corner_facelets(self):
        for i, golden in enumerate(GOLDEN_CORNER_FACELET):
            self.assertEqual(kociemba_stickers_of_block(BlockKind.CORNER, i), golden)

    def test_edge_facelets(self):
        for i, golden in enumerate(GOLDEN_EDGE_FACELET):
            self.assertEqual(kociemba_stickers_of_block(BlockKind.EDGE, i), golden)


if __name__ == "__main__":
    unittest.main()
