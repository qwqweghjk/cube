"""逻辑状态面板：魔方 / 可见块 / 贴纸三个页签。"""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QLabel,
    QPlainTextEdit,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.enums import BLOCK_KIND_NAMES
from core.layout import BLOCK_SLOTS, BLOCK_SLOTS_BY_KIND, STICKER_SLOTS
from core.state import CubeState

def _array_text(values) -> str:
    return " ".join(str(v) for v in values)


def format_state(state: CubeState) -> str:
    edge_perm = "—" if state.edge_perm is None else str(state.edge_perm)
    slice_perm = "—" if state.slice_perm is None else str(state.slice_perm)
    lines = [
        f"状态：{state.status}    合法：{'是' if state.legal else '否'}"
    ]
    if state.symmetry_name:
        lines.append(f"对称操作：{state.symmetry_name}")
    lines += [
        f"方向总和：角 {state.corner_orientation_sum} / 棱 {state.edge_orientation_sum}",
        "",
        f"co {_array_text(state.co)}",
        f"eo {_array_text(state.eo)}",
        f"cp {_array_text(state.cp)}",
        f"ep {_array_text(state.ep)}",
        "",
        f"twist {state.corner_twist}   flip {state.edge_flip}   slice {state.slice}",
        f"corner_perm {state.corner_perm}",
        f"edge_perm {edge_perm}",
        f"slice_perm {slice_perm}",
    ]
    return "\n".join(lines)


def format_block_info(cubie, block_at_slot, sticker_ids) -> str:
    """最近一个被选择的可见块的逻辑状态。"""
    if cubie is None:
        return "未选择可见块"
    home = BLOCK_SLOTS[cubie]
    current_slot = block_at_slot.index(cubie)
    current = BLOCK_SLOTS[current_slot]
    kind_name = BLOCK_KIND_NAMES[home.kind]
    stickers = [slot.index for slot in STICKER_SLOTS if slot.owner == home.key]
    positions = [sticker_ids.index(sticker) for sticker in stickers]
    return "\n".join(
        [
            f"类型：{kind_name}",
            f"编号：{home.index}（{kind_name}内）",
            f"代号：{home.code}",
            f"当前槽位：{current.code}（{kind_name}下标 {current.index}）",
            f"贴纸下标：{' '.join(str(s) for s in stickers)}",
            f"贴纸当前槽位：{' '.join(str(p) for p in positions)}",
        ]
    )


def format_sticker_info(sticker, block_at_slot, sticker_ids) -> str:
    """最近一个被选择的贴纸的逻辑状态。"""
    if sticker is None:
        return "未选择贴纸"
    home = STICKER_SLOTS[sticker]
    current_slot = sticker_ids.index(sticker)
    current = STICKER_SLOTS[current_slot]
    kind, index = home.owner
    owner = BLOCK_SLOTS_BY_KIND[kind][index]
    return "\n".join(
        [
            f"贴纸下标：{sticker}",
            f"当前贴纸槽位：{current_slot}",
            f"所在面：{current.face}",
            f"原生面：{home.face}",
            f"关联可见块：{owner.code}（{BLOCK_KIND_NAMES[kind]}）",
        ]
    )


class StatePanel(QWidget):
    """魔方逻辑状态 + 可见块 + 贴纸，三个页签。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        title = QLabel("逻辑状态")
        title.setObjectName("stateTitle")
        layout.addWidget(title)

        self.tabs = QTabWidget()

        self.cube_view = self._make_edit()
        self.block_view = self._make_edit()
        self.sticker_view = self._make_edit()
        self.tabs.addTab(self.cube_view, "魔方")
        self.tabs.addTab(self.block_view, "可见块")
        self.tabs.addTab(self.sticker_view, "贴纸")
        layout.addWidget(self.tabs, 1)

        self.clear()

    @staticmethod
    def _make_edit() -> QPlainTextEdit:
        edit = QPlainTextEdit()
        edit.setReadOnly(True)
        edit.setFont(QFont("Consolas", 10))
        edit.setMinimumHeight(200)
        edit.document().setDocumentMargin(8)
        return edit

    def set_state(self, state: CubeState) -> None:
        self.cube_view.setPlainText(format_state(state))

    def set_block_info(self, cubie, block_at_slot, sticker_ids) -> None:
        self.block_view.setPlainText(
            format_block_info(cubie, block_at_slot, sticker_ids)
        )

    def set_sticker_info(self, sticker, block_at_slot, sticker_ids) -> None:
        self.sticker_view.setPlainText(
            format_sticker_info(sticker, block_at_slot, sticker_ids)
        )

    def clear(self) -> None:
        self.cube_view.setPlainText("—")
        self.block_view.setPlainText("未选择可见块")
        self.sticker_view.setPlainText("未选择贴纸")
