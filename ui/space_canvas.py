"""多个「魔方空间」的画布。

一个魔方空间 = 一张卡片：

- 标题栏（空间名）
- 一个 `CubeGLWidget`（坐标系、槽位、一个魔方实体都画在里面）

卡片按网格排列。可以同时选中多张卡片：

- 普通点击：只选中该卡，并成为**主空间**
- Ctrl+点击：追加 / 取消选中，最后选中的卡成为主空间
- 主空间用红色边框，其他已选空间用金色边框

所有"只能对一个空间操作"的功能都以主空间为对象（`current_view` /
`current_name` 仍返回主空间）。

缩放是画布级的：改缩放时卡片尺寸和 3D 视图一起变，魔方、贴纸、叠加文字
都跟着等比放大缩小。
"""

from __future__ import annotations

import random

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.bindings import action_spec, sequence_moves
from core.enums import BlockKind
from core.moves import Move
from render.gl_widget import CubeGLWidget
from ui.theme import Theme, current

#: 缩放 100% 时卡片的尺寸
BASE_CARD_WIDTH = 420
BASE_CARD_HEIGHT = 340

#: 画布缩放范围
MIN_ZOOM = 0.5
MAX_ZOOM = 1.5

#: 主空间的红色边框
MAIN_BORDER = "#E5483F"


class SpaceCard(QFrame):
    """一张空间卡片：标题 + 操作栏 + 一个独立的魔方视图。"""

    #: (卡片, 是否追加选择)。普通点击追加=False，Ctrl+点击追加=True
    activated = Signal(object, bool)
    #: 用户操作了卡片里的 3D 视图，希望这张卡成为主空间
    interaction = Signal(object)
    #: (卡片, 操作名)：
    #: scramble / reset / save_state / screenshot / record / timeline / rename / delete
    command = Signal(object, str)

    def __init__(
        self, name: str, parent: QWidget | None = None, theme: Theme | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("spaceCard")
        self._name = name
        self._zoom = 1.0
        self._selected = False
        self._main = False
        self._theme = theme or current()

        self.title = QLabel(name, self)
        self.title.setObjectName("spaceTitle")
        # 标题不拦截鼠标，点标题也能切换空间
        self.title.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )

        self.view = CubeGLWidget(self)
        self.view.set_background(self._theme.canvas_bg)
        self.view.interacted.connect(self._on_interacted)
        # 3D 视图会吃掉鼠标事件，这里单独截获 Ctrl+左键做多选
        self.view.installEventFilter(self)

        # 改名 / 删除放在标题行右侧，避免底部操作栏太拥挤
        rename_btn = QToolButton(self)
        rename_btn.setText("改名")
        rename_btn.setObjectName("cardAction")
        rename_btn.setToolTip("重命名这个空间")
        rename_btn.clicked.connect(
            lambda _checked=False: self.command.emit(self, "rename")
        )
        self.delete_btn = QToolButton(self)
        self.delete_btn.setText("删除")
        self.delete_btn.setObjectName("cardAction")
        self.delete_btn.setToolTip("删除这个空间")
        self.delete_btn.clicked.connect(
            lambda _checked=False: self.command.emit(self, "delete")
        )
        self._action_buttons: list[QToolButton] = [rename_btn, self.delete_btn]

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(4)

        title_row = QHBoxLayout()
        title_row.setSpacing(3)
        title_row.addWidget(self.title, 1)
        title_row.addWidget(rename_btn)
        title_row.addWidget(self.delete_btn)
        layout.addLayout(title_row)

        action_row = QHBoxLayout()
        action_row.setSpacing(3)
        action_row.addStretch(1)
        self.record_btn = None
        for key, text, tip, object_name in (
            ("scramble", "打乱", "随机打乱这个空间", "cardAction"),
            ("reset", "复原", "回到这个空间刚创建时的状态", "cardPrimary"),
            ("save_state", "保存", "把当前状态保存到魔方状态列表", "cardAction"),
            ("screenshot", "截图", "把当前画面保存为 PNG", "cardAction"),
            ("timeline", "记录", "查看这个空间的旋转时间线和分支", "cardAction"),
            ("record", "录制", "开始 / 停止录制这个空间的 GIF", "cardAction"),
        ):
            button = QToolButton(self)
            button.setText(text)
            button.setObjectName(object_name)
            button.setToolTip(tip)
            button.clicked.connect(
                lambda _checked=False, k=key: self.command.emit(self, k)
            )
            if key == "record":
                self.record_btn = button
            self._action_buttons.append(button)
            action_row.addWidget(button)
        layout.addLayout(action_row)
        layout.addWidget(self.view, 1)

        self.set_zoom(1.0)

    @property
    def name(self) -> str:
        return self._name

    @property
    def selected(self) -> bool:
        return self._selected

    @property
    def is_main(self) -> bool:
        return self._main

    def _on_interacted(self) -> None:
        self.interaction.emit(self)

    def set_name(self, name: str) -> None:
        self._name = name
        self.title.setText(name)

    def set_recording(self, recording: bool) -> None:
        if self.record_btn is None:
            return
        self.record_btn.setText("停止" if recording else "录制")
        self.record_btn.setObjectName(
            "cardRecording" if recording else "cardAction"
        )
        self.record_btn.style().unpolish(self.record_btn)
        self.record_btn.style().polish(self.record_btn)

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        self._apply_style()

    def set_main(self, main: bool) -> None:
        self._main = bool(main)
        self._apply_style()

    def set_removable(self, removable: bool) -> None:
        if self.delete_btn is not None:
            self.delete_btn.setEnabled(bool(removable))

    def apply_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.view.set_background(theme.canvas_bg)
        self._apply_style()

    def set_zoom(self, zoom: float) -> None:
        self._zoom = zoom
        self.setFixedSize(
            max(200, int(BASE_CARD_WIDTH * zoom)),
            max(160, int(BASE_CARD_HEIGHT * zoom)),
        )
        self.view.set_ui_scale(zoom)
        self._apply_style()
        self._update_action_compact()

    def _update_action_compact(self) -> None:
        compact = self._zoom < 0.75
        for button in self._action_buttons:
            button.setProperty("compact", "true" if compact else "false")
            button.style().unpolish(button)
            button.style().polish(button)

    def _apply_style(self) -> None:
        theme = self._theme
        if self._main:
            border = MAIN_BORDER
        elif self._selected:
            border = theme.accent_strong
        else:
            border = theme.border_soft
        background = (
            theme.card_active_bg
            if (self._selected or self._main)
            else theme.card_bg
        )
        title_color = (
            theme.accent if (self._selected or self._main) else theme.dim
        )
        font_size = max(9, int(round(12 * self._zoom)))
        self.setStyleSheet(
            f"#spaceCard {{ background: {background}; border: 2px solid {border};"
            f" border-radius: 10px; }}"
            f"#spaceTitle {{ color: {title_color}; font-size: {font_size}px;"
            f" font-weight: 600; }}"
        )

    def eventFilter(self, obj, event) -> bool:
        if obj is self.view:
            mouse_types = (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonRelease,
                QEvent.Type.MouseButtonDblClick,
            )
            if (
                event.type() in mouse_types
                and event.button() == Qt.MouseButton.LeftButton
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier
            ):
                if event.type() == QEvent.Type.MouseButtonPress:
                    self.activated.emit(self, True)
                return True
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            additive = bool(
                event.modifiers() & Qt.KeyboardModifier.ControlModifier
            )
            self.activated.emit(self, additive)
        super().mousePressEvent(event)


class SpaceCanvas(QScrollArea):
    """可滚动的空间画布：网格排列 + 整体缩放 + 多选 + 主空间。"""

    #: 主空间变化，参数是主空间的 CubeGLWidget
    activeChanged = Signal(object)
    #: 选中集合变化（包括主空间变化）
    selectionChanged = Signal()
    zoomChanged = Signal(float)
    #: 空间卡片上的操作请求：(卡片, 操作名)
    cardCommand = Signal(object, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._theme = current()
        self._animation_speed = 1.0

        self._area = QWidget(self)
        self._area.setObjectName("spaceCanvasArea")
        self._grid = QGridLayout(self._area)
        self._grid.setContentsMargins(18, 18, 18, 18)
        self._grid.setSpacing(18)
        self._grid.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        self.setWidget(self._area)

        self._cards: list[SpaceCard] = []
        #: 选择顺序，最后一个为主空间
        self._selected: list[SpaceCard] = []
        #: 主空间（永远在 _selected 里，且是最后一个）
        self._active: SpaceCard | None = None
        self._zoom = 1.0
        self._columns = 0

        self.add_space()

    # ------------------------------------------------------------------ 查询
    @property
    def cards(self) -> list[SpaceCard]:
        return list(self._cards)

    @property
    def selected_cards(self) -> list[SpaceCard]:
        return list(self._selected)

    @property
    def selected_views(self) -> list[CubeGLWidget]:
        """所有选中空间的 3D 视图；允许为空。"""
        return [card.view for card in self._selected]

    @property
    def current_card(self) -> SpaceCard | None:
        return self._active

    @property
    def current_view(self) -> CubeGLWidget | None:
        return self._active.view if self._active is not None else None

    @property
    def current_name(self) -> str:
        return self._active.name if self._active is not None else ""

    @property
    def zoom(self) -> float:
        return self._zoom

    @property
    def can_remove(self) -> bool:
        return bool(self._cards)

    # ------------------------------------------------------------------ 空间
    def _new_space_name(self) -> str:
        used = {card.name for card in self._cards}
        for _ in range(1000):
            name = f"{random.randint(0, 999):03d}"
            if name not in used:
                return name
        return f"{len(used) + 1:03d}"

    def card_by_name(self, name: str) -> SpaceCard | None:
        """按名称查找空间；名称前后空白会被忽略。"""
        text = (name or "").strip()
        if not text:
            return None
        for card in self._cards:
            if card.name == text:
                return card
        return None

    def add_space(
        self,
        name: str | None = None,
        additive: bool = False,
        select_space: bool = True,
    ) -> SpaceCard:
        text = (name or "").strip()
        if text:
            if self.card_by_name(text) is not None:
                raise ValueError(f"空间名称已存在：{text}")
            space_name = text
        else:
            space_name = self._new_space_name()
        card = SpaceCard(space_name, parent=self._area, theme=self._theme)
        card.activated.connect(self.select)
        card.interaction.connect(self.make_main)
        card.command.connect(self.cardCommand.emit)
        card.view.set_animation_speed(self._animation_speed)
        card.view.action_fanout = self.apply_action_to_selected
        card.set_zoom(self._zoom)
        card.view.capture_initial_state()
        self._cards.append(card)
        card.show()
        self._update_removable()
        self._reflow()
        if select_space:
            if additive:
                self.select(card, additive=True)
            else:
                self.select(card)
        else:
            # 卡片数量变了，即使没有选中也要刷新空间标签和脚本目标。
            self.selectionChanged.emit()
        return card

    def select_by_name(self, name: str, additive: bool = True) -> bool:
        """按名称选中空间；additive=True 时保留其他已选空间。"""
        card = self.card_by_name(name)
        if card is None:
            return False
        if card in self._selected:
            self.make_main(card)
        else:
            self.select(card, additive=additive)
        return True

    def deselect_by_name(self, name: str) -> bool:
        """按名称取消选择；允许取消最后一个选中空间。"""
        card = self.card_by_name(name)
        if card is None:
            return False
        if card not in self._selected:
            return True
        self.select(card, additive=True)
        return card not in self._selected

    def deselect_all(self) -> None:
        """取消所有空间的选中，但不删除空间。"""
        for card in self._cards:
            card.set_selected(False)
            card.set_main(False)
        self._selected = []
        self._active = None
        self.activeChanged.emit(None)
        self.selectionChanged.emit()

    def set_selection(self, cards) -> bool:
        """恢复一组选中空间；空列表表示取消全部选中。"""
        valid: list[SpaceCard] = []
        for card in cards:
            if card in self._cards and card not in valid:
                valid.append(card)
        if not valid:
            self.deselect_all()
            return True
        for card in self._cards:
            card.set_selected(card in valid)
        self._selected = valid
        self._set_main(valid[-1])
        self.selectionChanged.emit()
        return True

    def rename_card(self, card: SpaceCard, name: str) -> bool:
        if card not in self._cards:
            return False
        name = name.strip()
        if not name:
            return False
        other = self.card_by_name(name)
        if other is not None and other is not card:
            return False
        card.set_name(name)
        return True

    def remove_card(
        self,
        card: SpaceCard,
        select_remaining: bool = True,
    ) -> bool:
        if card not in self._cards:
            return False
        was_main = card is self._active
        index = self._cards.index(card)
        if card in self._selected:
            self._selected.remove(card)
        self._cards.remove(card)
        card.set_selected(False)
        card.set_main(False)
        card.hide()  # 先藏起来，_reflow 会把它从布局里摘掉
        card.deleteLater()

        if was_main:
            self._active = None
            if self._selected:
                new_main = self._selected[-1]
            elif select_remaining and self._cards:
                new_main = self._cards[min(index, len(self._cards) - 1)]
                self._selected = [new_main]
                new_main.set_selected(True)
            else:
                new_main = None
            if new_main is not None:
                self._set_main(new_main)
            else:
                self.activeChanged.emit(None)

        self._update_removable()
        self._reflow()
        self.selectionChanged.emit()
        return True

    def delete_by_name(self, name: str) -> bool:
        """按名称删除空间；删除后不自动选中非脚本空间。"""
        card = self.card_by_name(name)
        if card is None:
            return False
        return self.remove_card(card, select_remaining=False)

    def clear_spaces(self) -> int:
        """删除全部空间，返回删除数量；之后画布为空。"""
        cards = list(self._cards)
        if not cards:
            return 0
        for card in cards:
            card.set_selected(False)
            card.set_main(False)
            card.hide()
            card.deleteLater()
        self._cards.clear()
        self._selected.clear()
        self._active = None
        self._update_removable()
        self._reflow()
        self.activeChanged.emit(None)
        self.selectionChanged.emit()
        return len(cards)

    def select(self, card: SpaceCard, additive: bool = False) -> None:
        """普通点击单选；additive=True（Ctrl）追加 / 取消选中。"""
        if card not in self._cards:
            return

        if additive:
            if card in self._selected:
                self._selected.remove(card)
                card.set_selected(False)
                if card is self._active:
                    if self._selected:
                        self._set_main(self._selected[-1])
                    else:
                        card.set_main(False)
                        self._active = None
                        self.activeChanged.emit(None)
                self.selectionChanged.emit()
            else:
                self._selected.append(card)
                card.set_selected(True)
                self._set_main(card)
                self.selectionChanged.emit()
            return

        if self._selected == [card] and self._active is card:
            card.view.setFocus()
            return
        for other in self._cards:
            other.set_selected(other is card)
        self._selected = [card]
        self._set_main(card)
        self.selectionChanged.emit()

    def make_main(self, card: SpaceCard) -> None:
        """让指定卡片成为主空间；它若已被选中则保留其他选中项。"""
        if card not in self._cards:
            return
        if card in self._selected:
            if card is self._active:
                card.view.setFocus()
                return
            self._selected.remove(card)
            self._selected.append(card)
            self._set_main(card)
            self.selectionChanged.emit()
        else:
            self.select(card)

    def _set_main(self, card: SpaceCard) -> None:
        if self._active is card:
            card.view.setFocus()
            return
        if self._active is not None:
            self._active.set_main(False)
        self._active = card
        card.set_selected(True)
        card.set_main(True)
        card.view.setFocus()
        self.activeChanged.emit(card.view)

    def _update_removable(self) -> None:
        removable = self.can_remove
        for card in self._cards:
            card.set_removable(removable)

    # ------------------------------------------------------------------ 缩放
    def apply_theme(self, theme: Theme) -> None:
        self._theme = theme
        for card in self._cards:
            card.apply_theme(theme)

    def refresh_colors(self) -> None:
        """贴纸配色方案变化后刷新所有空间的 3D 颜色。"""
        for card in self._cards:
            card.view.refresh_colors()

    def apply_action_to_selected(self, action_id: str) -> bool:
        """把键盘绑定动作应用到所有选中空间；画布不认识的动作返回 False。"""
        views = self.selected_views
        if not views:
            return False

        if action_id.startswith("seq:"):
            try:
                index = int(action_id[4:])
            except ValueError:
                return False
            moves = sequence_moves(index)
            if not moves:
                return False
            for view in views:
                for move in moves:
                    view.turn(move)
            return True

        spec = action_spec(action_id)
        if spec is None:
            return False
        if spec.kind == "face":
            move = Move(spec.face, spec.turns)
            for view in views:
                view.turn(move)
        elif spec.kind == "layer":
            main = self._active.view if self._active is not None else views[0]
            target = not main.visible_layers.get(action_id, False)
            for view in views:
                view.set_layer_visible(action_id, target)
        elif action_id == "scramble":
            for view in views:
                view.scramble()
        elif action_id == "scramble_instant":
            for view in views:
                view.scramble_instant()
        elif action_id == "reset":
            for view in views:
                view.reset_space()
        elif action_id == "reset_view":
            for view in views:
                view.reset_view()
        elif action_id == "undo":
            changed = False
            for view in views:
                changed = view.undo_move() or changed
            return changed
        elif action_id == "redo":
            changed = False
            for view in views:
                changed = view.redo_move() or changed
            return changed
        elif action_id in ("toggle_centers", "toggle_edges", "toggle_corners"):
            kind = {
                "toggle_centers": BlockKind.CENTER,
                "toggle_edges": BlockKind.EDGE,
                "toggle_corners": BlockKind.CORNER,
            }[action_id]
            for view in views:
                view.toggle_kind_visible(kind)
        else:
            return False
        return True

    def set_animation_speed(self, factor: float) -> None:
        self._animation_speed = max(0.25, min(4.0, float(factor)))
        for card in self._cards:
            card.view.set_animation_speed(self._animation_speed)

    def set_zoom(self, zoom: float) -> None:
        zoom = max(MIN_ZOOM, min(MAX_ZOOM, float(zoom)))
        if abs(zoom - self._zoom) < 1e-4:
            return
        self._zoom = zoom
        for card in self._cards:
            card.set_zoom(zoom)
        self._reflow()
        self.zoomChanged.emit(zoom)

    # ------------------------------------------------------------------ 布局
    def _column_count(self) -> int:
        step = int(BASE_CARD_WIDTH * self._zoom) + 18
        return max(1, (self.viewport().width() - 36) // step)

    def _reflow(self) -> None:
        """按当前列数重新摆卡片；多余的列/行留空，避免卡片被拉伸开。"""
        while self._grid.count():
            self._grid.takeAt(0)
        self._columns = self._column_count()
        for i, card in enumerate(self._cards):
            self._grid.addWidget(
                card,
                i // self._columns,
                i % self._columns,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )
        rows = (len(self._cards) + self._columns - 1) // self._columns
        for c in range(0, 32):
            self._grid.setColumnStretch(c, 1 if c == self._columns else 0)
        for r in range(0, 32):
            self._grid.setRowStretch(r, 1 if r == rows else 0)
        self._grid.activate()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._column_count() != self._columns:
            self._reflow()

    # ------------------------------------------------------------------ 事件
    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            step = 0.1 if event.angleDelta().y() > 0 else -0.1
            self.set_zoom(self._zoom + step)
            event.accept()
            return
        super().wheelEvent(event)
