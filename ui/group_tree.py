"""分组树（组 -> 条目）的公共构建逻辑。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

#: 名称为空时显示的文字
UNNAMED = "无名"


def display_name(name: str) -> str:
    return name.strip() or UNNAMED


def build_group_tree(
    tree: QTreeWidget,
    entries: list[dict],
    columns,
    groups: list[str] | None = None,
) -> None:
    """按 group 分两级重建树。

    ``groups`` 里的组即使没有条目也会显示（允许空分组）；条目引用了但不在
    ``groups`` 里的组会追加到末尾。columns(entry) 返回 (名称列文字, 说明列文字)。
    条目字典直接挂在 UserRole 上，便于选中后取回。
    """
    tree.clear()
    ordered: list[str] = []
    for group in groups or []:
        if group not in ordered:
            ordered.append(group)
    for entry in entries:
        group = entry.get("group", "")
        if group not in ordered:
            ordered.append(group)

    nodes: dict[str, QTreeWidgetItem] = {}
    for group in ordered:
        parent = QTreeWidgetItem([display_name(group), ""])
        parent.setData(0, Qt.ItemDataRole.UserRole, ("group", group))
        font = parent.font(0)
        font.setBold(True)
        parent.setFont(0, font)
        tree.addTopLevelItem(parent)
        tree.setFirstColumnSpanned(
            tree.indexOfTopLevelItem(parent), tree.rootIndex(), True
        )
        nodes[group] = parent

    for entry in entries:
        child = QTreeWidgetItem(list(columns(entry)))
        child.setData(0, Qt.ItemDataRole.UserRole, ("entry", entry))
        nodes[entry.get("group", "")].addChild(child)
    tree.expandAll()


def selected_item(tree: QTreeWidget):
    """返回 ("group", 组名) / ("entry", 条目字典)；没有选中返回 None。"""
    item = tree.currentItem()
    if item is None:
        return None
    return item.data(0, Qt.ItemDataRole.UserRole)
