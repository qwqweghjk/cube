"""旋转历史时间线：节点、传送、分支的断言。"""

from __future__ import annotations

import unittest

from core.history import CubeSnapshot, CubeTimeline
from core.moves import Move


def snapshot(tag: str) -> CubeSnapshot:
    """构造一个内容可区分、形状真实的快照。"""
    return CubeSnapshot(
        colors=(tag,) * 54,
        block_at_slot=tuple(range(26)),
        sticker_ids=tuple(range(54)),
    )


class TestCubeTimeline(unittest.TestCase):
    def test_add_moves_and_path(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        timeline.add_move(Move("U"), snapshot("b"))
        timeline.add_move(Move("R"), snapshot("c"))
        self.assertEqual(timeline.node_count, 3)
        self.assertEqual(
            [move.notation for move in timeline.current.moves()], ["U", "R"]
        )
        self.assertEqual(timeline.current.depth, 2)

    def test_go_to_node(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        first = timeline.add_move(Move("U"), snapshot("b"))
        timeline.add_move(Move("R"), snapshot("c"))
        self.assertTrue(timeline.go_to(first))
        self.assertIs(timeline.current, first)
        self.assertEqual(
            [move.notation for move in timeline.current.moves()], ["U"]
        )

    def test_divergent_move_creates_branch(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        timeline.add_move(Move("U"), snapshot("b"))
        timeline.add_move(Move("R"), snapshot("c"))
        timeline.go_to(timeline.root)
        timeline.add_move(Move("F"), snapshot("d"))
        self.assertEqual(len(timeline.root.children), 2)
        self.assertEqual(
            [move.notation for move in timeline.current.moves()], ["F"]
        )
        self.assertEqual(len(timeline.leaves()), 2)

    def test_same_move_rejoins_existing_branch(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        first = timeline.add_move(Move("U"), snapshot("b"))
        timeline.go_to(timeline.root)
        again = timeline.add_move(Move("U"), snapshot("b"))
        self.assertIs(again, first)
        self.assertEqual(len(timeline.root.children), 1)

    def test_same_move_with_different_state_creates_branch(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        timeline.add_move(Move("U"), snapshot("b"))
        timeline.go_to(timeline.root)
        timeline.add_move(Move("U"), snapshot("x"))
        self.assertEqual(len(timeline.root.children), 2)

    def test_contains_rejects_foreign_node(self) -> None:
        first = CubeTimeline(snapshot("a"))
        other = CubeTimeline(snapshot("a"))
        node = first.add_move(Move("U"), snapshot("b"))
        self.assertFalse(other.contains(node))
        self.assertFalse(other.go_to(node))
        self.assertTrue(first.contains(node))
        self.assertTrue(first.go_to(node))

    def test_reset_starts_new_root(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        timeline.add_move(Move("U"), snapshot("b"))
        timeline.reset(snapshot("z"))
        self.assertEqual(timeline.node_count, 1)
        self.assertIs(timeline.current, timeline.root)
        self.assertEqual(timeline.root.snapshot, snapshot("z"))

    def test_remove_subtree(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        first = timeline.add_move(Move("U"), snapshot("b"))
        second = timeline.add_move(Move("R"), snapshot("c"))
        timeline.add_move(Move("F"), snapshot("d"))
        timeline.breakpoints.add(second.index)
        self.assertTrue(timeline.remove_subtree(second))
        self.assertEqual(timeline.node_count, 2)
        self.assertNotIn(second.index, timeline.breakpoints)
        self.assertTrue(timeline.contains(first))
        self.assertFalse(timeline.contains(second))
        self.assertIs(timeline.current, first)

    def test_remove_root_is_refused(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        timeline.add_move(Move("U"), snapshot("b"))
        self.assertFalse(timeline.remove_subtree(timeline.root))
        self.assertEqual(timeline.node_count, 2)

    def test_remove_other_branch_keeps_current(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        timeline.add_move(Move("U"), snapshot("b"))
        timeline.go_to(timeline.root)
        branch = timeline.add_move(Move("F"), snapshot("c"))
        timeline.go_to(timeline.root.children[0])
        self.assertTrue(timeline.remove_subtree(branch))
        self.assertEqual(timeline.node_count, 2)
        self.assertIs(timeline.current, timeline.root.children[0])

    def test_undo_redo(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        first = timeline.add_move(Move("U"), snapshot("b"))
        second = timeline.add_move(Move("R"), snapshot("c"))
        self.assertTrue(timeline.can_undo)
        self.assertFalse(timeline.can_redo)

        self.assertTrue(timeline.undo())
        self.assertIs(timeline.current, first)
        self.assertTrue(timeline.can_redo)
        self.assertTrue(timeline.undo())
        self.assertIs(timeline.current, timeline.root)
        self.assertFalse(timeline.undo())

        self.assertTrue(timeline.redo())
        self.assertIs(timeline.current, first)
        self.assertTrue(timeline.redo())
        self.assertIs(timeline.current, second)
        self.assertFalse(timeline.redo())

    def test_new_move_clears_redo(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        timeline.add_move(Move("U"), snapshot("b"))
        timeline.undo()
        self.assertTrue(timeline.can_redo)
        timeline.add_move(Move("F"), snapshot("c"))
        self.assertFalse(timeline.can_redo)

    def test_go_to_clears_redo(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        first = timeline.add_move(Move("U"), snapshot("b"))
        timeline.add_move(Move("R"), snapshot("c"))
        timeline.undo()
        self.assertTrue(timeline.can_redo)
        timeline.go_to(first)
        self.assertFalse(timeline.can_redo)

    def test_reset_clears_redo(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        timeline.add_move(Move("U"), snapshot("b"))
        timeline.undo()
        timeline.reset(snapshot("z"))
        self.assertFalse(timeline.can_redo)
        self.assertFalse(timeline.can_undo)

    def test_clone_is_independent(self) -> None:
        timeline = CubeTimeline(snapshot("a"))
        timeline.add_move(Move("U"), snapshot("b"))
        timeline.breakpoints.add(1)
        copied = timeline.clone()
        self.assertEqual(copied.node_count, timeline.node_count)
        self.assertEqual(copied.current.index, timeline.current.index)
        self.assertEqual(copied.breakpoints, {1})
        copied.add_move(Move("R"), snapshot("c"))
        self.assertEqual(copied.node_count, 3)
        self.assertEqual(timeline.node_count, 2)
        self.assertNotIn(2, timeline.breakpoints)


if __name__ == "__main__":
    unittest.main()
