"""旋转序列列表窗口：保存、分组、重命名、删除。

输入、执行、旋转序列线等在独立的旋转序列器窗口里。
"""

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

from core.formulas import DEFAULT_FORMULA_GROUP, DEFAULT_FORMULAS
from core.moves import parse_algorithm
from core.paths import app_root
from ui.group_tree import build_group_tree, display_name, selected_item

#: 保存的旋转序列列表（源码模式在项目根目录，打包后在 exe 旁边）
SEQUENCES_FILE = app_root() / "sequences.json"


class SequencePanel(QDialog):
    """非模态旋转序列列表窗口。"""

    #: 把选中序列在还原态下的结果状态加入魔方状态列表（序列, 序列名）
    addStateFromSequenceRequested = Signal(list, str)
    #: 双击列表项时载入到旋转序列器
    loadRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("旋转序列列表")
        self.resize(500, 620)
        self.setModal(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self.message = QLabel("")
        self.message.setObjectName("message")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        row3 = QHBoxLayout()
        row3.setSpacing(6)
        self.rename_btn = QPushButton("重命名")
        self.rename_btn.clicked.connect(self._rename_selected)
        self.group_btn = QPushButton("设置分组")
        self.group_btn.clicked.connect(self._set_group_selected)
        self.new_group_btn = QPushButton("新建分组")
        self.new_group_btn.clicked.connect(self._add_group)
        row3.addWidget(self.rename_btn)
        row3.addWidget(self.group_btn)
        row3.addWidget(self.new_group_btn)
        layout.addLayout(row3)

        row4 = QHBoxLayout()
        row4.setSpacing(6)
        self.add_state_btn = QPushButton("新增魔方状态")
        self.add_state_btn.clicked.connect(self._add_state_selected)
        self.delete_btn = QPushButton("删除选中")
        self.delete_btn.clicked.connect(self._delete_selected)
        row4.addWidget(self.add_state_btn)
        row4.addWidget(self.delete_btn)
        layout.addLayout(row4)

        layout.addWidget(QLabel("旋转序列列表（双击载入旋转序列器）"))
        self.saved_tree = QTreeWidget()
        self.saved_tree.setColumnCount(2)
        self.saved_tree.setHeaderLabels(["名称", "旋转序列"])
        self.saved_tree.setColumnWidth(0, 150)
        self.saved_tree.itemDoubleClicked.connect(self._load_item)
        layout.addWidget(self.saved_tree, 1)

        self._entries: list[dict] = []
        self._groups: list[str] = []
        self._formulas_initialized = False
        self._load_saved()
        self._rebuild_saved()

    def set_message(self, text: str, error: bool = False) -> None:
        self.message.setText(text)
        self.message.setProperty("error", "true" if error else "false")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)

    # ------------------------------------------------------------------ 列表
    def add_sequence(self, moves, name: str = "") -> None:
        """把外部传入的序列（例如求解器解法）加入列表。"""
        self._add_saved(
            " ".join(move.notation for move in moves), "已保存解法", name=name
        )

    def _add_saved(
        self, text: str, prefix: str, name: str = "", group: str = ""
    ) -> None:
        entry = {"name": name, "group": group, "moves": text}
        if entry in self._entries:
            self.set_message("该序列已在列表中")
            return
        if group not in self._groups:
            self._groups.append(group)
        self._entries.append(entry)
        self._write_saved()
        self._rebuild_saved()
        self.set_message(f"{prefix}：{text}")

    def _rebuild_saved(self) -> None:
        build_group_tree(
            self.saved_tree,
            self._entries,
            lambda entry: (display_name(entry["name"]), entry["moves"]),
            groups=self._groups,
        )

    def _delete_selected(self) -> None:
        data = selected_item(self.saved_tree)
        if data is None:
            self.set_message("先在列表里选中一条序列或分组", error=True)
            return
        kind, target = data
        if kind == "entry":
            if target in self._entries:
                self._entries.remove(target)
        else:
            members = [e for e in self._entries if e["group"] == target]
            if members:
                answer = QMessageBox.question(
                    self,
                    "删除分组",
                    f"删除分组「{display_name(target)}」及其中 "
                    f"{len(members)} 条旋转序列？",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
                self._entries = [
                    e for e in self._entries if e["group"] != target
                ]
            if target in self._groups:
                self._groups.remove(target)
        self._write_saved()
        self._rebuild_saved()
        self.set_message("已删除选中项")

    def _rename_selected(self) -> None:
        data = selected_item(self.saved_tree)
        if data is None:
            self.set_message("先选中一条序列或分组", error=True)
            return
        kind, target = data
        if kind == "entry":
            text, ok = QInputDialog.getText(
                self,
                "重命名旋转序列",
                "名称（留空为无名）：",
                text=target["name"],
            )
            if not ok:
                return
            target["name"] = text.strip()
            self.set_message(f"已重命名：{display_name(target['name'])}")
        else:
            old = target
            text, ok = QInputDialog.getText(
                self,
                "重命名分组",
                "组名（留空为无名）：",
                text=display_name(old),
            )
            if not ok:
                return
            new = "" if text.strip() == display_name("") else text.strip()
            for entry in self._entries:
                if entry["group"] == old:
                    entry["group"] = new
            if old in self._groups:
                self._groups[self._groups.index(old)] = new
            self._groups = list(dict.fromkeys(self._groups))
            self.set_message(f"分组已重命名为：{display_name(new)}")
        self._write_saved()
        self._rebuild_saved()

    def _set_group_selected(self) -> None:
        data = selected_item(self.saved_tree)
        if data is None or data[0] != "entry":
            self.set_message("先选中一条旋转序列", error=True)
            return
        entry = data[1]
        text, ok = QInputDialog.getText(
            self,
            "设置分组",
            "组名（留空为无名）：",
            text=display_name(entry["group"]),
        )
        if not ok:
            return
        entry["group"] = "" if text.strip() == display_name("") else text.strip()
        if entry["group"] not in self._groups:
            self._groups.append(entry["group"])
        self._write_saved()
        self._rebuild_saved()
        self.set_message(f"已移动到分组：{display_name(entry['group'])}")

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
        self._write_saved()
        self._rebuild_saved()
        self.set_message(f"已新建分组：{display_name(group)}")

    def _add_state_selected(self) -> None:
        data = selected_item(self.saved_tree)
        if data is None or data[0] != "entry":
            self.set_message("先选中一条旋转序列", error=True)
            return
        try:
            moves = parse_algorithm(data[1]["moves"])
        except ValueError as exc:
            self.set_message(f"该序列无法解析：{exc}", error=True)
            return
        self.addStateFromSequenceRequested.emit(moves, data[1]["name"])
        self.set_message(
            f"已新增魔方状态（{display_name(data[1]['name'])}，{len(moves)} 步后）"
        )

    def _load_item(self, item, _column: int = 0) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data is None or data[0] != "entry":
            return
        self.loadRequested.emit(data[1]["moves"])
        self.set_message("已载入到旋转序列器")

    def _load_saved(self) -> None:
        data = None
        try:
            data = json.loads(SEQUENCES_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None

        if isinstance(data, list):  # 旧版：纯字符串列表，自动迁移为无名称/无分组
            self._entries = [
                {"name": "", "group": "", "moves": text}
                for text in data
                if isinstance(text, str) and text.strip()
            ]
        elif isinstance(data, dict):
            self._formulas_initialized = bool(
                data.get("default_formulas_added", False)
            )
            raw_groups = data.get("groups", [])
            if isinstance(raw_groups, list):
                self._groups = [g for g in raw_groups if isinstance(g, str)]
            for item in data.get("sequences", []):
                if not isinstance(item, dict):
                    continue
                moves = item.get("moves")
                if not isinstance(moves, str) or not moves.strip():
                    continue
                self._entries.append(
                    {
                        "name": str(item.get("name", "")),
                        "group": str(item.get("group", "")),
                        "moves": moves.strip(),
                    }
                )
        for entry in self._entries:
            if entry["group"] not in self._groups:
                self._groups.append(entry["group"])
        self._ensure_default_formulas()

    def _ensure_default_formulas(self) -> None:
        """首次加载时写入默认公式库；用户删掉后不再重复添加。"""
        if self._formulas_initialized:
            return
        existing = {
            (entry["group"], entry["name"], entry["moves"])
            for entry in self._entries
        }
        for name, sequence in DEFAULT_FORMULAS:
            key = (DEFAULT_FORMULA_GROUP, name, sequence)
            if key in existing:
                continue
            self._entries.append(
                {
                    "name": name,
                    "group": DEFAULT_FORMULA_GROUP,
                    "moves": sequence,
                }
            )
        if DEFAULT_FORMULA_GROUP not in self._groups:
            self._groups.append(DEFAULT_FORMULA_GROUP)
        self._formulas_initialized = True
        self._write_saved()

    def _write_saved(self) -> None:
        data = {
            "default_formulas_added": self._formulas_initialized,
            "groups": self._groups,
            "sequences": self._entries,
        }
        try:
            SEQUENCES_FILE.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as exc:
            self.set_message(f"保存列表失败：{exc}", error=True)
