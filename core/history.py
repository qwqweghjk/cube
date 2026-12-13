"""魔方旋转历史时间线：节点、快照与分支。

纯 Python，不依赖 Qt。每个节点记录一次基本旋转，以及那一刻的完整魔方
快照（贴纸颜色 + 块身份 + 贴纸身份），因此从任意节点都能恢复回当时的状态。

时间线是一棵树：从当前节点继续旋转时，如果不存在相同走法的子节点就新建
一个，于是同一个节点下可以长成多条分支。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .moves import Move


@dataclass(frozen=True)
class CubeSnapshot:
    """某一时刻的魔方完整状态（不可变，方便比较和保存）。"""

    colors: tuple
    block_at_slot: tuple[int, ...]
    sticker_ids: tuple[int, ...]


@dataclass(eq=False)
class HistoryNode:
    """时间线节点。``move`` 为 None 表示起点。"""

    index: int
    move: Move | None
    snapshot: CubeSnapshot
    parent: "HistoryNode | None" = None
    children: list["HistoryNode"] = field(default_factory=list)

    @property
    def depth(self) -> int:
        """从起点走到这里的步数（迭代实现，避免长历史触发递归上限）。"""
        depth = 0
        node = self.parent
        while node is not None:
            depth += 1
            node = node.parent
        return depth

    @property
    def notation(self) -> str:
        return "起点" if self.move is None else self.move.notation

    def path(self) -> list["HistoryNode"]:
        """从起点到当前节点的完整节点列表。"""
        nodes: list[HistoryNode] = []
        node: HistoryNode | None = self
        while node is not None:
            nodes.append(node)
            node = node.parent
        nodes.reverse()
        return nodes

    def moves(self) -> list[Move]:
        """从起点到当前节点的旋转序列。"""
        return [node.move for node in self.path() if node.move is not None]


class CubeTimeline:
    """一棵记录基本旋转的时间线。"""

    def __init__(self, snapshot: CubeSnapshot) -> None:
        self.root = HistoryNode(0, None, snapshot)
        self.current = self.root
        self._next_index = 1
        self._count = 1
        #: 断点：节点编号集合（自动播放到这些节点时暂停）
        self.breakpoints: set[int] = set()
        #: 撤销过的节点，按撤销顺序保存，供重做使用
        self._redo: list[HistoryNode] = []

    @property
    def node_count(self) -> int:
        """包含起点在内的节点总数。"""
        return self._count

    @property
    def can_undo(self) -> bool:
        return self.current.parent is not None

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def add_move(self, move: Move, snapshot: CubeSnapshot) -> HistoryNode:
        """在当前节点后记录一步。

        如果已有相同走法且结果状态一致的子节点，就沿旧分支前进；否则新建
        节点，自动形成一条新分支。新动作会清空重做栈。
        """
        self._redo.clear()
        for child in self.current.children:
            if child.move == move and child.snapshot == snapshot:
                self.current = child
                return child
        node = HistoryNode(self._next_index, move, snapshot, self.current)
        self._next_index += 1
        self._count += 1
        self.current.children.append(node)
        self.current = node
        return node

    def go_to(self, node: HistoryNode) -> bool:
        """把当前节点切到指定节点；外部传送会清空重做栈。"""
        if not self.contains(node):
            return False
        self.current = node
        self._redo.clear()
        return True

    def undo(self) -> bool:
        """撤销一步基本旋转：当前节点退回父节点。"""
        parent = self.current.parent
        if parent is None:
            return False
        self._redo.append(self.current)
        self.current = parent
        return True

    def redo(self) -> bool:
        """重做一步被撤销的基本旋转。"""
        if not self._redo:
            return False
        node = self._redo[-1]
        if not self.contains(node):
            self._redo.clear()
            return False
        self._redo.pop()
        self.current = node
        return True

    def reset(self, snapshot: CubeSnapshot) -> None:
        """以给定状态为新的起点重建时间线（丢弃旧记录、断点和重做栈）。"""
        self.root = HistoryNode(0, None, snapshot)
        self.current = self.root
        self._next_index = 1
        self._count = 1
        self.breakpoints.clear()
        self._redo.clear()

    def subtree_nodes(self, node: HistoryNode) -> list[HistoryNode]:
        """以 node 为根的整棵子树（深度优先，包含 node）。"""
        result: list[HistoryNode] = []
        stack = [node]
        while stack:
            item = stack.pop()
            result.append(item)
            stack.extend(reversed(item.children))
        return result

    def subtree_size(self, node: HistoryNode) -> int:
        return len(self.subtree_nodes(node))

    def remove_subtree(self, node: HistoryNode) -> bool:
        """删除 node 及其全部后续节点；起点不能删除。

        如果当前节点在被删掉的子树里，就把当前节点移到它的父节点。
        """
        if node is self.root or node.parent is None or not self.contains(node):
            return False
        removed = self.subtree_nodes(node)
        removed_set = set(removed)
        parent = node.parent
        parent.children.remove(node)
        node.parent = None  # 断开后 contains() 不会再把它当作本时间线的节点
        if self.current in removed_set:
            self.current = parent
        self._count -= len(removed)
        self.breakpoints -= {item.index for item in removed}
        self._redo.clear()
        return True

    def clone(self) -> "CubeTimeline":
        """复制整棵时间线（脚本单步回退用）。"""
        new = CubeTimeline(self.root.snapshot)
        new._next_index = self._next_index
        new._count = self._count
        new.breakpoints = set(self.breakpoints)
        mapping: dict[HistoryNode, HistoryNode] = {}
        stack: list[tuple[HistoryNode, HistoryNode]] = [(self.root, new.root)]
        while stack:
            old, copied = stack.pop()
            mapping[old] = copied
            for child in old.children:
                child_copy = HistoryNode(
                    child.index, child.move, child.snapshot, copied
                )
                copied.children.append(child_copy)
                stack.append((child, child_copy))
        new.current = mapping[self.current]
        return new

    def contains(self, node: HistoryNode) -> bool:
        """节点是否属于本时间线。"""
        current: HistoryNode | None = node
        while current is not None:
            if current is self.root:
                return True
            current = current.parent
        return False

    def nodes(self) -> list[HistoryNode]:
        """按深度优先顺序列出全部节点（起点在最前）。"""
        result: list[HistoryNode] = []
        stack = [self.root]
        while stack:
            node = stack.pop()
            result.append(node)
            stack.extend(reversed(node.children))
        return result

    def leaves(self) -> list[HistoryNode]:
        """所有分支末端（没有子节点的节点）。"""
        return [node for node in self.nodes() if not node.children]
