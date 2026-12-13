"""魔方状态列表窗口：命名、分组、新增当前状态、加载到主空间。"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QVBoxLayout,
    QWidget,
)

from core.cube_states import colors_from_text, colors_to_text
from core.paths import app_root
from ui.group_tree import build_group_tree, display_name, selected_item

#: 魔方状态列表的持久化文件
STATES_FILE = app_root() / "states.json"


class StateListPanel(QDialog):
    """魔方状态列表，新增/加载动作交给主窗口执行。"""

    addCurrentRequested = Signal()
    loadRequested = Signal(list)
    #: 状态列表内容变化（新增 / 删除 / 改名 / 分组）
    statesChanged = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("魔方状态列表")
        self.resize(540, 560)
        self.setModal(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        layout.addWidget(QLabel("魔方状态列表（双击载入到主空间）"))
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["名称", "说明"])
        self.tree.setColumnWidth(0, 240)
        self.tree.itemDoubleClicked.connect(self._load_item)
        layout.addWidget(self.tree, 1)

        self.message = QLabel("")
        self.message.setObjectName("message")
        layout.addWidget(self.message)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        add_btn = QPushButton("新增主空间状态")
        add_btn.clicked.connect(lambda: self.addCurrentRequested.emit())
        load_btn = QPushButton("加载到主空间")
        load_btn.clicked.connect(self._load_selected)
        row1.addWidget(add_btn)
        row1.addWidget(load_btn)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        rename_btn = QPushButton("重命名")
        rename_btn.clicked.connect(self._rename_selected)
        group_btn = QPushButton("设置分组")
        group_btn.clicked.connect(self._set_group_selected)
        new_group_btn = QPushButton("新建分组")
        new_group_btn.clicked.connect(self._add_group)
        delete_btn = QPushButton("删除选中")
        delete_btn.clicked.connect(self._delete_selected)
        row2.addWidget(rename_btn)
        row2.addWidget(group_btn)
        row2.addWidget(new_group_btn)
        row2.addWidget(delete_btn)
        layout.addLayout(row2)

        self._states: list[dict] = []
        self._groups: list[str] = []
        self._load()
        self._rebuild()

    # ------------------------------------------------------------------ 数据
    def add_state(self, colors, name: str = "", group: str = "") -> None:
        """新增一个魔方状态（colors 为 54 个 Color / None）。"""
        colors = list(colors)
        colors_to_text(colors)  # 校验长度和取值
        if group not in self._groups:
            self._groups.append(group)
        self._states.append({"name": name, "group": group, "colors": colors})
        self._save()
        self._rebuild()
        self.set_message(f"已新增魔方状态（共 {len(self._states)} 个）")
        self.statesChanged.emit()

    def entries(self) -> list[dict]:
        """当前状态列表的副本（供求解器选择目标状态）。"""
        return [
            {
                "name": entry["name"],
                "group": entry["group"],
                "colors": list(entry["colors"]),
            }
            for entry in self._states
        ]

    def _rebuild(self) -> None:
        build_group_tree(
            self.tree,
            self._states,
            lambda entry: (
                display_name(entry["name"]),
                self._describe(entry["colors"]),
            ),
            groups=self._groups,
        )

    @staticmethod
    def _describe(colors) -> str:
        filled = sum(1 for color in colors if color is not None)
        return f"{filled}/54 已填色"

    def _load(self) -> None:
        try:
            data = json.loads(STATES_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        raw_groups = data.get("groups", [])
        if isinstance(raw_groups, list):
            self._groups = [g for g in raw_groups if isinstance(g, str)]
        for item in data.get("states", []):
            if not isinstance(item, dict):
                continue
            try:
                colors = colors_from_text(str(item.get("colors", "")))
            except ValueError:
                continue
            self._states.append(
                {
                    "name": str(item.get("name", "")),
                    "group": str(item.get("group", "")),
                    "colors": colors,
                }
            )
        for entry in self._states:
            if entry["group"] not in self._groups:
                self._groups.append(entry["group"])

    def _save(self) -> None:
        data = {
            "groups": self._groups,
            "states": [
                {
                    "name": entry["name"],
                    "group": entry["group"],
                    "colors": colors_to_text(entry["colors"]),
                }
                for entry in self._states
            ]
        }
        try:
            STATES_FILE.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            self.set_message(f"保存状态列表失败：{exc}", error=True)

    # ------------------------------------------------------------------ 选中项
    def _selected_entry(self):
        data = selected_item(self.tree)
        if data is None or data[0] != "entry":
            self.set_message("先在列表里选中一个魔方状态", error=True)
            return None
        return data[1]

    def set_message(self, text: str, error: bool = False) -> None:
        self.message.setText(text)
        self.message.setProperty("error", "true" if error else "false")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)

    # ------------------------------------------------------------------ 动作
    def _load_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            return
        self.loadRequested.emit(list(entry["colors"]))
        self.set_message("已加载到主空间")

    def _load_item(self, item, _column: int = 0) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data is None or data[0] != "entry":
            return
        self.loadRequested.emit(list(data[1]["colors"]))
        self.set_message("已加载到主空间")

    def _rename_selected(self) -> None:
        data = selected_item(self.tree)
        if data is None:
            self.set_message("先选中一个魔方状态或分组", error=True)
            return
        kind, target = data
        if kind == "entry":
            text, ok = QInputDialog.getText(
                self, "重命名魔方状态", "名称（留空为无名）：", text=target["name"]
            )
            if not ok:
                return
            target["name"] = text.strip()
            self.set_message(f"已重命名：{display_name(target['name'])}")
        else:
            old = target
            text, ok = QInputDialog.getText(
                self, "重命名分组", "组名（留空为无名）：", text=display_name(old)
            )
            if not ok:
                return
            new = "" if text.strip() == display_name("") else text.strip()
            for entry in self._states:
                if entry["group"] == old:
                    entry["group"] = new
            if old in self._groups:
                self._groups[self._groups.index(old)] = new
            self._groups = list(dict.fromkeys(self._groups))
            self.set_message(f"分组已重命名为：{display_name(new)}")
        self._save()
        self._rebuild()
        self.statesChanged.emit()

    def _set_group_selected(self) -> None:
        entry = self._selected_entry()
        if entry is None:
            return
        text, ok = QInputDialog.getText(
            self,
            "设置分组",
            "组名（留空为无名）：",
            text=display_name(entry["group"]),
        )
        if not ok:
            return
        entry["group"] = "" if text.strip() == "无名" else text.strip()
        if entry["group"] not in self._groups:
            self._groups.append(entry["group"])
        self._save()
        self._rebuild()
        self.set_message(f"已移动到分组：{display_name(entry['group'])}")
        self.statesChanged.emit()

    def _add_group(self) -> None:
        text, ok = QInputDialog.getText(
            self, "新建分组", "组名（留空为无名）："
        )
        if not ok:
            return
        group = "" if text.strip() in ("", display_name("")) else text.strip()
        if group in self._groups:
            self.set_message("该分组已存在", error=True)
            return
        self._groups.append(group)
        self._save()
        self._rebuild()
        self.set_message(f"已新建分组：{display_name(group)}")
        self.statesChanged.emit()

    def _delete_selected(self) -> None:
        data = selected_item(self.tree)
        if data is None:
            self.set_message("先选中要删除的状态或分组", error=True)
            return
        kind, target = data
        if kind == "entry":
            if target in self._states:
                self._states.remove(target)
        else:
            members = [e for e in self._states if e["group"] == target]
            if members:
                answer = QMessageBox.question(
                    self,
                    "删除分组",
                    f"删除分组「{display_name(target)}」及其中 "
                    f"{len(members)} 个魔方状态？",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                self._states = [
                    e for e in self._states if e["group"] != target
                ]
            if target in self._groups:
                self._groups.remove(target)
        self._save()
        self._rebuild()
        self.set_message("已删除选中项")
        self.statesChanged.emit()
