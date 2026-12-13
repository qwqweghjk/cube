"""主窗口：左侧控制面板 + 右侧多空间画布。

侧栏里的所有开关和按钮都只作用于**主空间**（最后选中的空间）。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.bindings import (
    action_for_key,
    binding_text,
    is_modifier_only,
    set_bindings,
)
from core.cube_states import state_after_sequence
from core.enums import (
    COLOR_HEX,
    BlockKind,
    Color,
    set_colorblind_friendly,
)
from core.history import CubeSnapshot
from core.layout import BLOCK_SLOTS, CORNER_SLOTS, EDGE_SLOTS
from core.moves import (
    FACES,
    Move,
    block_destinations,
    inverse_move,
    permute,
    sticker_destinations,
)
from core.solver import INDEX_TO_MOVE
from core.state import compute_colors, find_center_symmetry
from core.symmetry import (
    mirror_groups,
    rotation_groups,
    sticker_destinations as symmetry_sticker_destinations,
)
from render.gl_widget import CubeGLWidget, LAYER_LABELS, event_key_text
from ui.app_settings import load_settings, resolve_dir, save_settings
from ui.face_net import MODE_DISPLAY, MODE_FILL, FaceNetWidget
from ui.pause_guard import PauseGuard
from ui.permutation_panel import PermutationPanel
from ui.query_panel import QueryPanel
from ui.recorder import GifRecorder
from ui.script_panel import ScriptPanel
from ui.script_runner import STATE_PAUSED, STATE_RUNNING, ScriptRunner
from ui.search_tree_panel import SearchTreePanel
from ui.sequence_panel import SequencePanel
from ui.sequence_runner_widget import SequenceRunnerWidget
from ui.sequencer_panel import SequencerPanel
from ui.settings_panel import SettingsDialog
from ui.sounds import SoundPlayer
from ui.solver_panel import SolverPanel
from ui.space_canvas import SpaceCanvas
from ui.state_list_panel import StateListPanel
from ui.timeline_panel import TimelinePanel
from ui.theme import (
    DEFAULT_THEME_KEY,
    THEMES,
    apply_to_app,
    current as current_theme,
)
from ui.state_panel import StatePanel
from ui.video_preview import VideoPreviewWindow
from ui.video_recorder import VideoRecorder

#: 三类块的中文名（菜单标题用）
_KIND_TITLES = {
    BlockKind.CENTER: "中心块",
    BlockKind.EDGE: "棱块",
    BlockKind.CORNER: "角块",
}


def _safe_filename(name: str) -> str:
    """去掉文件名里的非法字符。"""
    safe = "".join(ch for ch in name if ch not in '\\/:*?"<>|').strip()
    return safe or "空间"


class _CheckMenu(QMenu):
    """可勾选菜单：点勾选项后菜单保持打开，方便连续勾选多个块。"""

    def mouseReleaseEvent(self, event) -> None:
        action = self.actionAt(event.position().toPoint())
        if action is not None and action.isCheckable() and action.isEnabled():
            action.trigger()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class MainWindow(QMainWindow):
    #: 返回启动器
    backRequested = Signal()
    #: 切换到其他魔方（"cube3-simple" / "cube2" / "pyraminx"）
    switchRequested = Signal(str)
    #: 用户关闭窗口（供启动器控制器决定是否退出）
    closed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("魔方空间")
        self.resize(1320, 840)

        # 设置必须在创建空间/3D 视图前加载，色盲配色和按键绑定才会从第一帧生效
        self.settings = load_settings()
        set_colorblind_friendly(bool(self.settings["colorblind_friendly"]))
        set_bindings(self.settings["bindings"])
        self._screenshot_dir = resolve_dir(
            self.settings["screenshot_dir"], "screenshot_dir"
        )
        self._recording_dir = resolve_dir(
            self.settings["recording_dir"], "recording_dir"
        )
        #: 脚本录屏：窗口 / 面板目标解析、字幕来源由主窗口提供
        self.video_recorder = VideoRecorder(self)
        self.video_recorder.set_output_dir(self._recording_dir)
        self.video_recorder.set_audio_enabled(
            bool(self.settings.get("recording_audio", True))
        )
        self.video_recorder.set_target_resolver(self._resolve_record_target)
        self.video_recorder.set_subtitle_provider(self._record_subtitle)
        #: 录制时实时查看最终合成效果
        self.video_preview = VideoPreviewWindow(self)
        self.video_recorder.previewFrame.connect(
            self.video_preview.set_frame
        )
        self.video_recorder.recordingChanged.connect(
            self._on_video_recording_changed
        )

        self.canvas = SpaceCanvas(self)
        self._bound_view: CubeGLWidget | None = None
        self._net_view: CubeGLWidget | None = None
        self._syncing = False
        #: 同步菜单勾选状态时暂时屏蔽动作回调
        self._syncing_menu = False
        self._fill_color: Color = Color.U
        self._live_fill = False
        #: 图层 / 块类型 / 单个块 的菜单动作
        self.layer_actions: dict[str, QAction] = {}
        self.kind_actions: dict[BlockKind, QAction] = {}
        self.block_actions: dict[int, QAction] = {}
        #: 魔方画面 GIF 录制
        self.recorder = GifRecorder(self)
        self.recorder.limitReached.connect(self._stop_recording)
        #: 正在录制的空间卡片
        self._recording_card = None
        #: 可开关的界面音效
        self.sounds = SoundPlayer(self)
        self.sounds.set_enabled(bool(self.settings["sound_enabled"]))
        #: 魔方状态列表窗口（常驻实例，便于从序列列表直接新增状态）
        self.state_list_panel = StateListPanel(self)
        self.state_list_panel.addCurrentRequested.connect(self._add_current_state)
        self.state_list_panel.loadRequested.connect(self._load_cube_state)
        self.state_list_panel.statesChanged.connect(self._refresh_solver_targets)
        #: 空间记录（时间线 + 分支）窗口
        self.timeline_panel: TimelinePanel | None = None
        #: 棱块 / 角块置换面板
        self.permutation_panel: PermutationPanel | None = None
        #: 最近一次要显示的置换：(旋转, 前快照, 后快照, 来源文字)
        self._permutation_data = None
        #: 旋转序列窗口与执行状态
        self.sequence_panel: SequencePanel | None = None
        self.sequencer_panel: SequencerPanel | None = None
        #: 当前控制执行的序列器
        self._seq_owner: SequenceRunnerWidget | None = None
        #: 当前选择的魔方类型（2 / 3）；其他魔方由启动器控制器切换
        self.cube_size = 3
        #: 每个序列器点击序列线时使用的起始状态
        self._sequence_bases: dict = {}
        self._seq_view: CubeGLWidget | None = None
        self._seq_moves: list[Move] = []
        self._seq_index = 0
        self._seq_running = False
        self._seq_paused = False
        #: 本次执行已经命中的序列断点（继续时跳过）
        self._seq_hit_breakpoints: set[int] = set()
        #: 求解器窗口与距离显示
        self.solver_panel: SolverPanel | None = None
        #: 搜索树窗口
        self.search_tree_panel: SearchTreePanel | None = None
        #: 动画脚本窗口与执行器
        self.script_panel: ScriptPanel | None = None
        self.script_runner: ScriptRunner | None = None
        self._script_views: list[CubeGLWidget] = []
        #: 正在预合成语音，完成后才真正开始脚本
        self._preparing_script = False
        #: 防止取消预合成后仍然启动旧脚本
        self._script_run_token = 0
        #: 暂停期间允许操作魔方，继续时恢复暂停瞬间的状态
        self.pause_guard = PauseGuard(self)
        self._solving_signature: tuple | None = None
        #: 点了求解但魔方动画还没结束，等空闲后再求解
        self._solve_pending = False

        self.side_panel = self._build_side_panel()
        self.net_panel = self._build_net_panel()

        self.left_toggle = self._make_panel_toggle(
            "◀", "收起左侧面板", self._toggle_left_panel
        )
        self.right_toggle = self._make_panel_toggle(
            "▶", "收起右侧面板", self._toggle_right_panel
        )

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_ops_bar(), 0)
        row = QWidget(central)
        hbox = QHBoxLayout(row)
        hbox.setContentsMargins(0, 0, 0, 0)
        hbox.setSpacing(0)
        hbox.addWidget(self.side_panel)
        hbox.addWidget(self.left_toggle)
        hbox.addWidget(self.canvas, 1)
        hbox.addWidget(self.right_toggle)
        hbox.addWidget(self.net_panel)
        layout.addWidget(row, 1)
        self.setCentralWidget(central)

        # 主空间相机角度：画布左下角常驻小标签
        self.camera_label = QLabel(self.canvas)
        self.camera_label.setObjectName("cameraAngle")
        self.camera_label.setStyleSheet(
            "background: #10141b;"
            " color: #f5f7fa;"
            " padding: 3px 8px;"
            " border-radius: 4px;"
            " font-family: Consolas, 'Microsoft YaHei';"
            " font-size: 11px;"
        )
        self.camera_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self.camera_label.raise_()
        self._camera_timer = QTimer(self)
        self._camera_timer.setInterval(50)
        self._camera_timer.timeout.connect(self._update_camera_label)
        self._camera_timer.start()
        self.canvas.installEventFilter(self)
        QTimer.singleShot(0, self._update_camera_label)

        self.canvas.activeChanged.connect(self._on_active_changed)
        self.canvas.selectionChanged.connect(self._on_selection_changed)
        self.canvas.zoomChanged.connect(self._on_zoom_changed)
        self.canvas.cardCommand.connect(self._on_card_command)
        self._on_active_changed(self.canvas.current_view)
        saved_theme = self.settings.get("theme", DEFAULT_THEME_KEY)
        if saved_theme not in THEMES:
            saved_theme = DEFAULT_THEME_KEY
        self._apply_theme(saved_theme, announce=False, persist=False)
        self._apply_material(self.material_combo.currentData())

        self.statusBar().showMessage(
            "点击卡片切换主空间 · Ctrl+点击多选 · 拖拽旋转视角 · 滚轮缩放 · "
            "Ctrl+滚轮缩放画布 · 顶部：单层旋转 / 显示图层 / 整体旋转 / 镜像 / 棱/角块翻转 / 主题 · "
            "撤销 / 重做用 Ctrl+Z / Ctrl+Y · Esc 复原 · 侧栏「设置」里有按键说明"
        )
        QTimer.singleShot(0, self._focus_current)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    # ------------------------------------------------------------------ 主空间
    @property
    def view(self) -> CubeGLWidget | None:
        return self.canvas.current_view

    def _focus_current(self) -> None:
        if self.view is not None:
            self.view.setFocus()

    def _selected_views(self) -> list[CubeGLWidget]:
        """所有选中空间的视图；没有选中时退回主空间。"""
        views = self.canvas.selected_views
        if views:
            return views
        return [self.view] if self.view is not None else []

    def _on_active_changed(self, view: CubeGLWidget | None) -> None:
        self._update_camera_label()
        if view is None:
            self._bound_view = None
            self._net_view = None
            if hasattr(self, "net"):
                self.net.set_colors([None] * 54)
            self.state_panel.clear()
            self._refresh_space_label()
            self._clear_permutation()
            return
        self._stop_sequence_for_space_change()
        self._syncing = True
        try:
            self.cube_check.setChecked(view.show_cube)
        finally:
            self._syncing = False
        self._refresh_space_label()
        self._sync_layer_menu(view)
        self._bind_view(view)
        self._bind_net(view)
        self._refresh_permutation_from_view()
        if not self._script_busy():
            view.setFocus()

    def _on_selection_changed(self) -> None:
        if hasattr(self, "dim_slider"):
            alpha = self.dim_slider.value() / 100.0
            for card in self.canvas.cards:
                card.view.set_unselected_opacity(alpha)
        if hasattr(self, "material_combo"):
            style = self.material_combo.currentData()
            for card in self.canvas.cards:
                card.view.set_material_style(style)
        self._refresh_space_label()
        if self.script_panel is not None and not self._script_paused():
            self.script_panel.set_target_names(
                [card.name for card in self.canvas.selected_cards]
            )
        # 暂停时点选其他空间只影响画面，不改变脚本的操作目标。
        if self._script_busy() and not self._script_paused():
            self._script_views = list(self.canvas.selected_views)
            for view in self._script_views:
                view.set_input_locked(True)
            if self.script_runner is not None:
                self.script_runner.sync_views()

    def _update_camera_label(self) -> None:
        """刷新画布左下角的主空间 yaw / pitch。"""
        view = self.view
        if view is None:
            text = "yaw  —    pitch  —"
        else:
            yaw = view.camera.yaw % 360.0
            pitch = view.camera.pitch
            text = f"yaw {yaw:6.1f}°   pitch {pitch:6.1f}°"
        if text != self.camera_label.text():
            self.camera_label.setText(text)
            self.camera_label.adjustSize()
            self._place_camera_label()
        self.camera_label.raise_()

    def _place_camera_label(self) -> None:
        """把角度标签放在画布左下角。"""
        if not hasattr(self, "camera_label"):
            return
        margin = 10
        x = margin
        y = max(
            margin,
            self.canvas.height() - self.camera_label.height() - margin,
        )
        self.camera_label.move(x, y)
        self.camera_label.raise_()

    def _refresh_space_label(self) -> None:
        name = self.canvas.current_name
        if not name:
            name = "未选择空间" if self.canvas.cards else "无空间"
        count = len(self.canvas.selected_cards)
        text = name
        if count > 1:
            text += f" · 已选 {count} 个"
        self.space_label.setText(text)

    def _bind_view(self, view: CubeGLWidget) -> None:
        """把图层开关的变化信号接到主空间上（只接一个）。"""
        if self._bound_view is view:
            return
        if self._bound_view is not None:
            for signal, slot in (
                (self._bound_view.layerVisibilityChanged, self._on_view_layer_visibility),
                (self._bound_view.turnFinished, self._on_turn_finished),
                (self._bound_view.resetPerformed, self._on_reset_performed),
                (self._bound_view.scrambleStarted, self._on_scramble_started),
                (self._bound_view.historyChanged, self._on_view_history_changed),
                (self._bound_view.cubieVisibilityChanged, self._on_view_cubie_visibility),
                (self._bound_view.showCubeChanged, self._on_view_show_cube),
            ):
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        view.layerVisibilityChanged.connect(self._on_view_layer_visibility)
        view.turnFinished.connect(self._on_turn_finished)
        view.resetPerformed.connect(self._on_reset_performed)
        view.scrambleStarted.connect(self._on_scramble_started)
        view.historyChanged.connect(self._on_view_history_changed)
        view.cubieVisibilityChanged.connect(self._on_view_cubie_visibility)
        view.showCubeChanged.connect(self._on_view_show_cube)
        self._bound_view = view

    def _sync_layer_menu(self, view: CubeGLWidget) -> None:
        """切换空间时，把菜单勾选状态同步成该空间自己的显示设置。"""
        previous = self._syncing_menu
        self._syncing_menu = True
        try:
            for name, action in self.layer_actions.items():
                action.setChecked(view.visible_layers.get(name, False))
            for index, action in self.block_actions.items():
                action.setChecked(index not in view.hidden_cubies)
            self._update_kind_actions()
        finally:
            self._syncing_menu = previous

    def _on_view_layer_visibility(self, name: str, visible: bool) -> None:
        """键盘 1~4 改图层 / 5 改中心块时，同步菜单里的勾选状态。"""
        action = self.layer_actions.get(name)
        if action is None:
            return
        previous = self._syncing_menu
        self._syncing_menu = True
        try:
            action.setChecked(visible)
        finally:
            self._syncing_menu = previous

    def _bind_net(self, view: CubeGLWidget) -> None:
        """展开图跟随主空间：状态和选择都重连。"""
        if self._net_view is view:
            self._refresh_net_colors()
            self._sync_net_selection()
            self._sync_state_panel()
            return
        if self._net_view is not None:
            for signal, slot in (
                (self._net_view.cubeChanged, self._sync_net_colors),
                (self._net_view.selectionChanged, self._sync_net_selection),
                (self._net_view.cubeChanged, self._sync_state_panel),
                (self._net_view.selectionChanged, self._sync_state_panel),
            ):
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        view.cubeChanged.connect(self._sync_net_colors)
        view.selectionChanged.connect(self._sync_net_selection)
        view.cubeChanged.connect(self._sync_state_panel)
        view.selectionChanged.connect(self._sync_state_panel)
        self._net_view = view
        self._refresh_net_colors()
        self._sync_net_selection()
        self._sync_state_panel()

    def _sync_net_colors(self) -> None:
        """魔方颜色变化时同步配色——只有显示模式才做。"""
        if self.view is not None and self.net.mode == MODE_DISPLAY:
            self.net.set_colors(self.view.sticker_colors())

    def _refresh_net_colors(self) -> None:
        """切换空间 / 切换模式时刷新一次；填色模式保持自己的配色。"""
        if self.view is not None and self.net.mode != MODE_FILL:
            self.net.set_colors(self.view.sticker_colors())

    def _sync_net_selection(self) -> None:
        if self.view is not None:
            self.net.set_selected(self.view.selected_sticker_slots())

    def _sync_state_panel(self) -> None:
        """逻辑状态面板始终跟随当前魔方（不受展开图模式影响）。"""
        if self.view is None:
            self.state_panel.clear()
            return
        blocks, stickers = self.view.identity_state()
        self.state_panel.set_state(compute_colors(self.view.sticker_colors()))
        self.state_panel.set_block_info(self.view.last_selected_cubie, blocks, stickers)
        self.state_panel.set_sticker_info(
            self.view.last_selected_sticker, blocks, stickers
        )

    # ------------------------------------------------------------------ 顶部操作栏
    def _build_ops_bar(self) -> QWidget:
        """顶部操作区：全部是下拉菜单，高度固定，不影响下面的布局。"""
        bar = QFrame(self)
        bar.setObjectName("opsBar")
        bar.setFixedHeight(56)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(10)

        self.launcher_button = QToolButton(self)
        self.launcher_button.setText("← 启动器")
        self.launcher_button.setToolTip("返回启动器，重新选择魔方")
        self.launcher_button.clicked.connect(self._request_back)
        self.move_button = self._make_move_button()
        self.layer_button = self._make_layer_button()
        layout.addWidget(
            self.launcher_button, 0, Qt.AlignmentFlag.AlignVCenter
        )
        layout.addWidget(self.move_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.layer_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addSpacing(14)

        layout.addWidget(self._make_menu_button("整体旋转 24", rotation_groups()))
        layout.addWidget(self._make_menu_button("镜像操作 24", mirror_groups()))
        self.block_twist_button = self._make_block_twist_button()
        layout.addWidget(
            self.block_twist_button, 0, Qt.AlignmentFlag.AlignVCenter
        )
        layout.addSpacing(14)

        theme_label = QLabel("主题")
        theme_label.setObjectName("opsTitle")
        layout.addWidget(theme_label, 0, Qt.AlignmentFlag.AlignVCenter)
        self.theme_combo = QComboBox()
        for key, theme in THEMES.items():
            self.theme_combo.addItem(theme.name, key)
        theme_key = self.settings.get("theme", DEFAULT_THEME_KEY)
        if theme_key not in THEMES:
            theme_key = DEFAULT_THEME_KEY
        self.theme_combo.setCurrentIndex(list(THEMES).index(theme_key))
        self.theme_combo.setFixedWidth(116)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        layout.addWidget(self.theme_combo, 0, Qt.AlignmentFlag.AlignVCenter)

        layout.addStretch(1)
        return bar

    def _make_block_twist_button(self) -> QToolButton:
        """棱块翻转 180° + 角块旋转 120°，共 28 项。"""
        button = QToolButton(self)
        button.setText("棱/角块翻转 28")
        button.setToolTip(
            "棱块原地翻转 180°，角块原地旋转 120°；"
            "操作后这个空间的记录会停止，手动清空记录后恢复"
        )
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)

        menu.addSection("棱块翻转（180°）")
        for slot_index, slot in enumerate(EDGE_SLOTS):
            action = menu.addAction(f"{slot.code} 翻转")
            action.setToolTip(f"把 {slot.code} 棱块原地翻转 180°")
            action.triggered.connect(
                lambda _checked=False, s=slot_index: self._flip_edge(s)
            )

        menu.addSection("角块旋转（120°）")
        for slot_index, slot in enumerate(CORNER_SLOTS):
            for label, turns in (("顺时针", 1), ("逆时针", -1)):
                action = menu.addAction(f"{slot.code} {label}")
                action.setToolTip(
                    f"从 {slot.code} 角外侧看，{label}旋转 120°"
                )
                action.triggered.connect(
                    lambda _checked=False, s=slot_index, t=turns: (
                        self._twist_corner(s, t)
                    )
                )
        button.setMenu(menu)
        return button

    def _flip_edge(self, slot: int) -> None:
        """把选中的每个空间里的指定棱块原地翻转 180°。"""
        self._run_block_twist(
            lambda view: view.flip_edge(slot),
            f"棱块 {EDGE_SLOTS[slot].code} 翻转 180°",
            "棱块翻转后已停止记录；手动清空记录后恢复",
        )

    def _twist_corner(self, slot: int, turns: int) -> None:
        """把选中的每个空间里的指定角块原地旋转 120°。"""
        direction = "顺时针" if turns > 0 else "逆时针"
        self._run_block_twist(
            lambda view: view.twist_corner(slot, turns),
            f"角块 {CORNER_SLOTS[slot].code} {direction}旋转 120°",
            "角块旋转后已停止记录；手动清空记录后恢复",
        )

    def _run_block_twist(self, start, status: str, message: str) -> None:
        """角块旋转 / 棱块翻转的公共入口：批量作用于选中空间。"""
        if self._script_busy() and not self._script_paused():
            self.statusBar().showMessage(
                "动画脚本运行中，请先停止脚本", 3000
            )
            return
        views = self._selected_views()
        if not views:
            self.statusBar().showMessage("没有选中的魔方空间", 3000)
            return
        if any(view.busy for view in views):
            self.statusBar().showMessage(
                "魔方动画还没结束，请稍后再试", 3000
            )
            return
        started = [view for view in views if start(view)]
        if not started:
            return
        for view in started:
            # 翻转 / 旋转无法用基本旋转记录，之后这个空间停止记录，
            # 只有手动清空记录才会恢复。
            view.record_enabled = False
        panel = self.timeline_panel
        if panel is not None and panel.view in started:
            panel.refresh()
            panel.set_message(message)
        self.statusBar().showMessage(status, 4000)
        if self.view is not None:
            self.view.setFocus()

    def _can_switch(self) -> bool:
        if self._script_busy():
            self.statusBar().showMessage(
                "动画脚本运行中，请先停止脚本", 4000
            )
            return False
        if self.solver_panel is not None and self.solver_panel.busy:
            self.statusBar().showMessage("求解进行中，请稍候", 4000)
            return False
        if (
            self.search_tree_panel is not None
            and self.search_tree_panel.busy
        ):
            self.statusBar().showMessage("搜索树正在搜索，请稍候", 4000)
            return False
        return True

    def _request_back(self) -> None:
        if not self._can_switch():
            return
        if getattr(self, "controller", None) is None:
            self.statusBar().showMessage("请从启动器启动程序", 3000)
            return
        self.backRequested.emit()

    def _make_move_button(self) -> QToolButton:
        """18 种单层旋转收进一个下拉菜单。"""
        button = QToolButton(self)
        button.setText("单层旋转 18")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        for title, turns in (("顺时针", 1), ("逆时针", -1), ("180°", 2)):
            menu.addSection(title)
            for face in FACES:
                move = Move(face, turns)
                action = menu.addAction(move.notation)
                action.setToolTip(f"{face} 面{title}")
                action.triggered.connect(
                    lambda _checked=False, m=move: self._apply_move(m)
                )
        button.setMenu(menu)
        return button

    def _make_layer_button(self) -> QToolButton:
        """显示图层：四个图层开关 + 中心块/棱块/角块逐块勾选。"""
        button = QToolButton(self)
        button.setText("显示图层")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = _CheckMenu(button)

        for name, label in LAYER_LABELS.items():
            action = menu.addAction(label)
            action.setCheckable(True)
            action.toggled.connect(
                lambda checked, n=name: self._on_layer_action(n, checked)
            )
            self.layer_actions[name] = action

        menu.addSeparator()
        for kind, label, key in (
            (BlockKind.CENTER, "中心块", "5"),
            (BlockKind.EDGE, "棱块", "6"),
            (BlockKind.CORNER, "角块", "7"),
        ):
            action = menu.addAction(f"{label} 显示/隐藏（{key}）")
            action.triggered.connect(
                lambda _checked=False, k=kind, text=label: self._toggle_kind(k, text)
            )
        menu.addSeparator()
        for kind, title in _KIND_TITLES.items():
            sub = _CheckMenu(menu)
            parent = menu.addMenu(sub)
            parent.setText(title)
            parent.setCheckable(True)
            parent.setToolTip("点击：整组显示/隐藏；悬停：展开逐块勾选")
            parent.toggled.connect(
                lambda checked, k=kind: self._on_kind_action(k, checked)
            )
            self.kind_actions[kind] = parent
            for index, slot in enumerate(BLOCK_SLOTS):
                if slot.kind != kind:
                    continue
                item = sub.addAction(slot.code)
                item.setCheckable(True)
                item.setChecked(True)
                item.setToolTip(f"{slot.code}（{_KIND_TITLES[kind]}下标 {slot.index}）")
                item.toggled.connect(
                    lambda checked, i=index: self._on_block_action(i, checked)
                )
                self.block_actions[index] = item

        button.setMenu(menu)
        return button

    def _toggle_kind(self, kind: BlockKind, label: str) -> None:
        """显示 / 隐藏一整类块（菜单和键盘共用）。"""
        view = self.view
        if view is None:
            return
        indices = [
            i for i, slot in enumerate(BLOCK_SLOTS) if slot.kind == kind
        ]
        will_show = all(i in view.hidden_cubies for i in indices)
        action_id = {
            BlockKind.CENTER: "toggle_centers",
            BlockKind.EDGE: "toggle_edges",
            BlockKind.CORNER: "toggle_corners",
        }[kind]
        if self.canvas.apply_action_to_selected(action_id):
            self.statusBar().showMessage(
                f"已显示{label}" if will_show else f"已隐藏{label}", 2000
            )

    def _on_view_history_changed(self) -> None:
        self._refresh_permutation_from_view()

    def _on_view_cubie_visibility(self) -> None:
        if self.view is not None:
            self._sync_layer_menu(self.view)

    def _on_view_show_cube(self, visible: bool) -> None:
        self._syncing = True
        try:
            self.cube_check.setChecked(bool(visible))
        finally:
            self._syncing = False

    def _on_layer_action(self, name: str, checked: bool) -> None:
        if self._syncing_menu:
            return
        for view in self._selected_views():
            view.set_layer_visible(name, checked)

    def _on_kind_action(self, kind: BlockKind, checked: bool) -> None:
        if self._syncing_menu:
            return
        for view in self._selected_views():
            view.set_kind_visible(kind, checked)
        previous = self._syncing_menu
        self._syncing_menu = True
        try:
            for index, action in self.block_actions.items():
                if BLOCK_SLOTS[index].kind == kind:
                    action.setChecked(checked)
        finally:
            self._syncing_menu = previous
        self._update_kind_actions()

    def _on_block_action(self, index: int, checked: bool) -> None:
        if self._syncing_menu:
            return
        for view in self._selected_views():
            view.set_cubie_visible(index, checked)
        self._update_kind_actions()

    def _update_kind_actions(self) -> None:
        """按主空间刷新三个类型开关：勾选=整类可见，标题显示可见数量。"""
        view = self.view
        if view is None:
            return
        previous = self._syncing_menu
        self._syncing_menu = True
        try:
            for kind, action in self.kind_actions.items():
                indices = [
                    i for i, slot in enumerate(BLOCK_SLOTS) if slot.kind == kind
                ]
                hidden = sum(1 for i in indices if i in view.hidden_cubies)
                shown = len(indices) - hidden
                action.setText(f"{_KIND_TITLES[kind]}（{shown}/{len(indices)} 可见）")
                action.setChecked(hidden == 0)
        finally:
            self._syncing_menu = previous

    def _make_menu_button(self, title: str, groups) -> QToolButton:
        """一个点开就是分组菜单的按钮（24 项太多，不铺成按钮）。"""
        button = QToolButton(self)
        button.setText(title)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        for group_title, operations in groups:
            menu.addSection(group_title)
            for operation in operations:
                action = menu.addAction(operation.name)
                action.triggered.connect(
                    lambda _checked=False, op=operation: self._apply_symmetry(op)
                )
        button.setMenu(menu)
        return button

    def _apply_move(self, move: Move) -> None:
        if self._script_busy() and not self._script_paused():
            self.statusBar().showMessage(
                "动画脚本运行中，请先停止脚本", 3000
            )
            return
        for view in self._selected_views():
            view.turn(move)
        if self.view is not None:
            self.view.setFocus()  # 点完按钮把焦点还给画布，键盘快捷键才能继续用

    def _apply_symmetry(self, operation) -> None:
        if self._script_busy() and not self._script_paused():
            self.statusBar().showMessage(
                "动画脚本运行中，请先停止脚本", 3000
            )
            return
        views = self._selected_views()
        if views:
            self.sounds.play("symmetry")
            for view in views:
                view.apply_symmetry(operation)
            if self.view is not None:
                self.view.setFocus()
            self.statusBar().showMessage(
                f"整体操作：{operation.name}", 3000
            )

    # ------------------------------------------------------------------ 展开图
    def _build_net_panel(self) -> QWidget:
        panel = QFrame(self)
        panel.setFixedWidth(330)
        panel.setObjectName("netPanel")

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 18, 16, 18)
        layout.setSpacing(10)

        self.net_mode = QComboBox()
        self.net_mode.addItem("显示", "display")
        self.net_mode.addItem("选择", "select")
        self.net_mode.addItem("填色", "fill")
        self.net_mode.currentIndexChanged.connect(self._on_net_mode_changed)
        layout.addWidget(self.net_mode)

        self.net = FaceNetWidget(panel)
        self.net.setFixedSize(280, 210)
        self.net.stickerClicked.connect(self._on_net_sticker_clicked)
        self.net.stickerRightClicked.connect(self._on_net_sticker_right_clicked)
        layout.addWidget(self.net, 0, Qt.AlignmentFlag.AlignHCenter)

        palette_row = QHBoxLayout()
        palette_row.setSpacing(6)
        self._palette_group = QButtonGroup(panel)
        self._palette_group.setExclusive(True)
        # 顺序按需求文档：白、绿、橙、红、黄、蓝
        palette_order = (Color.U, Color.F, Color.L, Color.R, Color.D, Color.B)
        for i, color in enumerate(palette_order):
            btn = QPushButton()
            btn.setCheckable(True)
            btn.setFixedSize(26, 26)
            btn.setToolTip(f"填色：{color.name}")
            btn.setProperty("hex", COLOR_HEX[color])
            btn.setStyleSheet(
                f"QPushButton {{ background: {COLOR_HEX[color]};"
                f" border: 2px solid #2E3644; border-radius: 5px; }}"
                f"QPushButton:checked {{ border: 2px solid #F5D78E; }}"
            )
            btn.clicked.connect(lambda _checked=False, c=color: self._on_palette_clicked(c))
            self._palette_group.addButton(btn, int(color))
            palette_row.addWidget(btn)
            if i == 0:
                btn.setChecked(True)
        layout.addLayout(palette_row)

        fill_row = QHBoxLayout()
        fill_row.setSpacing(6)
        restore_btn = QPushButton("恢复标准")
        restore_btn.setToolTip("把展开图恢复成标准配色")
        restore_btn.clicked.connect(self._restore_fill)
        clear_fill_btn = QPushButton("清空配色")
        clear_fill_btn.setToolTip("所有贴纸变成未填色")
        clear_fill_btn.clicked.connect(self._clear_fill)
        fill_row.addWidget(restore_btn)
        fill_row.addWidget(clear_fill_btn)
        layout.addLayout(fill_row)

        load_btn = QPushButton("加载到选中空间")
        load_btn.clicked.connect(self._apply_fill_to_cube)
        layout.addWidget(load_btn)

        self.live_fill_check = QCheckBox("实时加载到选中空间")
        self.live_fill_check.setToolTip(
            "勾选：每改一格立即写到所有选中空间；不勾：点上面的按钮才加载"
        )
        self.live_fill_check.toggled.connect(self._on_live_fill_toggled)
        layout.addWidget(self.live_fill_check)

        self.state_panel = StatePanel(panel)
        layout.addWidget(self.state_panel, 1)

        return panel

    def _on_net_mode_changed(self, index: int) -> None:
        mode = self.net_mode.itemData(index) or MODE_DISPLAY
        if mode == MODE_FILL:
            self.net.begin_fill()
        self.net.set_mode(mode)
        if mode != MODE_FILL:
            self._refresh_net_colors()

    def _on_net_sticker_clicked(self, index: int) -> None:
        if self.net.mode == MODE_FILL:
            self.net.set_fill_color(index, self._fill_color)
            self._live_apply_fill()
        else:
            for view in self._selected_views():
                view.add_sticker(index)

    def _on_net_sticker_right_clicked(self, index: int) -> None:
        if self.net.mode == MODE_FILL:
            self.net.set_fill_color(index, None)
            self._live_apply_fill()
        else:
            for view in self._selected_views():
                view.remove_sticker(index)

    def _on_palette_clicked(self, color: Color) -> None:
        self._fill_color = color
        if self.net.mode != MODE_FILL:
            index = self.net_mode.findData(MODE_FILL)
            if index >= 0:
                self.net_mode.setCurrentIndex(index)

    def _live_apply_fill(self) -> None:
        if self._live_fill and self.net.mode == MODE_FILL:
            self._apply_fill_to_cube()

    def _apply_fill_to_cube(self) -> None:
        if self._script_busy():
            self.statusBar().showMessage(
                "动画脚本运行中，请先停止脚本", 3000
            )
            return
        colors = self.net.fill_colors()
        for view in self._selected_views():
            view.set_sticker_colors(colors)

    def _on_live_fill_toggled(self, on: bool) -> None:
        self._live_fill = bool(on)
        if self._live_fill:
            self._live_apply_fill()

    def _restore_fill(self) -> None:
        self.net.restore_standard()
        self._live_apply_fill()

    def _clear_fill(self) -> None:
        self.net.clear_fill()
        self._live_apply_fill()

    @staticmethod
    def _make_separator() -> QFrame:
        line = QFrame()
        line.setObjectName("hline")
        line.setFrameShape(QFrame.Shape.HLine)
        return line

    # ------------------------------------------------------------------ 面板收缩
    def _make_panel_toggle(self, text, tooltip, slot) -> QToolButton:
        button = QToolButton(self)
        button.setObjectName("panelToggle")
        button.setText(text)
        button.setToolTip(tooltip)
        button.setFixedWidth(20)
        button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding
        )
        button.clicked.connect(lambda _checked=False: slot())
        return button

    def _toggle_left_panel(self) -> None:
        visible = not self.side_panel.isVisible()
        self.side_panel.setVisible(visible)
        self.left_toggle.setText("◀" if visible else "▶")
        self.left_toggle.setToolTip(
            "收起左侧面板" if visible else "展开左侧面板"
        )

    def _toggle_right_panel(self) -> None:
        visible = not self.net_panel.isVisible()
        self.net_panel.setVisible(visible)
        self.right_toggle.setText("▶" if visible else "◀")
        self.right_toggle.setToolTip(
            "收起右侧面板" if visible else "展开右侧面板"
        )

    # ------------------------------------------------------------------ 侧栏
    def _build_side_panel(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setObjectName("sideScroll")
        scroll.setFixedWidth(272)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        side = QFrame()
        side.setObjectName("sidePanel")
        layout = QVBoxLayout(side)
        layout.setContentsMargins(16, 18, 12, 18)
        layout.setSpacing(9)

        title = QLabel("魔方空间")
        title.setObjectName("title")
        layout.addWidget(title)

        layout.addWidget(self._make_separator())

        # --- 空间 ---
        self.space_label = QLabel("")
        self.space_label.setObjectName("spaceName")
        layout.addWidget(self.space_label)

        add_btn = QPushButton("新建空间")
        add_btn.clicked.connect(lambda: self.canvas.add_space())
        layout.addWidget(add_btn)

        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(8)
        zoom_row.addWidget(QLabel("缩放"))
        self.zoom_slider = QSlider(Qt.Orientation.Horizontal)
        self.zoom_slider.setRange(50, 150)
        self.zoom_slider.setValue(100)
        self.zoom_slider.setSingleStep(5)
        self.zoom_slider.setPageStep(10)
        self.zoom_slider.valueChanged.connect(self._on_zoom_slider)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setFixedWidth(40)
        self.zoom_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        zoom_row.addWidget(self.zoom_slider, 1)
        zoom_row.addWidget(self.zoom_label)
        layout.addLayout(zoom_row)

        speed_row = QHBoxLayout()
        speed_row.setSpacing(8)
        speed_row.addWidget(QLabel("速度"))
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(50, 300)
        self.speed_slider.setValue(100)
        self.speed_slider.setSingleStep(25)
        self.speed_slider.setPageStep(50)
        self.speed_slider.valueChanged.connect(self._on_speed_slider)
        self.speed_label = QLabel("1.0×")
        self.speed_label.setFixedWidth(42)
        self.speed_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        speed_row.addWidget(self.speed_slider, 1)
        speed_row.addWidget(self.speed_label)
        layout.addLayout(speed_row)

        dim_row = QHBoxLayout()
        dim_row.setSpacing(8)
        dim_row.addWidget(QLabel("未选透明"))
        self.dim_slider = QSlider(Qt.Orientation.Horizontal)
        self.dim_slider.setRange(5, 100)
        self.dim_slider.setValue(55)
        self.dim_slider.setSingleStep(5)
        self.dim_slider.setPageStep(10)
        self.dim_slider.setToolTip(
            "有选中块时，未选中块和贴纸的不透明度"
        )
        self.dim_slider.valueChanged.connect(self._on_dim_slider)
        self.dim_label = QLabel("55%")
        self.dim_label.setFixedWidth(42)
        self.dim_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        dim_row.addWidget(self.dim_slider, 1)
        dim_row.addWidget(self.dim_label)
        layout.addLayout(dim_row)

        material_row = QHBoxLayout()
        material_row.setSpacing(8)
        material_row.addWidget(QLabel("材质"))
        self.material_combo = QComboBox()
        for label, key in (
            ("经典亮面", "classic"),
            ("哑光", "matte"),
            ("磨砂", "frosted"),
            ("金属", "metal"),
        ):
            self.material_combo.addItem(label, key)
        material_key = self.settings.get("material", "classic")
        material_index = self.material_combo.findData(material_key)
        if material_index >= 0:
            self.material_combo.setCurrentIndex(material_index)
        self.material_combo.setToolTip("切换块和贴纸的材质高光")
        self.material_combo.currentIndexChanged.connect(
            self._on_material_changed
        )
        material_row.addWidget(self.material_combo, 1)
        layout.addLayout(material_row)

        layout.addWidget(self._make_separator())

        # --- 魔方 ---
        layout.addWidget(QLabel("魔方"))
        self.cube_check = QCheckBox("显示魔方实体")
        self.cube_check.toggled.connect(self._on_cube_toggled)
        layout.addWidget(self.cube_check)

        layout.addWidget(self._make_separator())

        states_btn = QPushButton("魔方状态列表")
        states_btn.clicked.connect(self._show_state_list)
        layout.addWidget(states_btn)

        solver_btn = QPushButton("求解器")
        solver_btn.clicked.connect(self._show_solver_panel)
        layout.addWidget(solver_btn)

        sequencer_btn = QPushButton("旋转序列器")
        sequencer_btn.clicked.connect(self._show_sequencer_panel)
        layout.addWidget(sequencer_btn)

        search_tree_btn = QPushButton("搜索树")
        search_tree_btn.clicked.connect(self._show_search_tree_panel)
        layout.addWidget(search_tree_btn)

        seq_btn = QPushButton("旋转序列列表")
        seq_btn.clicked.connect(self._show_sequence_panel)
        layout.addWidget(seq_btn)

        permutation_btn = QPushButton("置换面板")
        permutation_btn.setToolTip("查看上一次旋转的棱块 / 角块换位和方向值")
        permutation_btn.clicked.connect(self._show_permutation_panel)
        layout.addWidget(permutation_btn)

        script_btn = QPushButton("动画脚本")
        script_btn.clicked.connect(self._show_script_panel)
        layout.addWidget(script_btn)

        query_btn = QPushButton("查询面板")
        query_btn.clicked.connect(self._show_query_panel)
        layout.addWidget(query_btn)

        settings_btn = QPushButton("设置")
        settings_btn.clicked.connect(self._show_settings)
        layout.addWidget(settings_btn)

        layout.addStretch(1)

        scroll.setWidget(side)
        return scroll

    # ------------------------------------------------------------------ 侧栏动作
    def _on_cube_toggled(self, on: bool) -> None:
        if not self._syncing:
            for view in self._selected_views():
                view.set_show_cube(on)

    def _show_query_panel(self) -> None:
        QueryPanel(self).exec()

    # ------------------------------------------------------------------ 设置
    def _show_settings(self) -> None:
        dialog = SettingsDialog(self.settings, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        dialog.helpRequested.connect(
            lambda: self._show_shortcut_help(dialog)
        )
        dialog.settingsApplied.connect(self._apply_settings)
        dialog.exec()
        self._focus_current()

    def _apply_settings(self, data: dict) -> None:
        old_colorblind = bool(self.settings.get("colorblind_friendly", False))
        self.settings.update(data)
        saved = True
        try:
            save_settings(self.settings)
        except OSError as exc:
            saved = False
            self.statusBar().showMessage(f"设置保存失败：{exc}", 5000)
        self.sounds.set_enabled(bool(self.settings["sound_enabled"]))
        set_bindings(self.settings["bindings"])
        self._screenshot_dir = resolve_dir(
            self.settings["screenshot_dir"], "screenshot_dir"
        )
        self._recording_dir = resolve_dir(
            self.settings["recording_dir"], "recording_dir"
        )
        self.video_recorder.set_output_dir(self._recording_dir)
        self.video_recorder.set_audio_enabled(
            bool(self.settings.get("recording_audio", True))
        )
        if self.script_panel is not None:
            self.script_panel.set_default_dir(
                resolve_dir(
                    self.settings.get("script_dir", ""), "script_dir"
                )
            )
        if bool(self.settings["colorblind_friendly"]) != old_colorblind:
            self._apply_colorblind(
                bool(self.settings["colorblind_friendly"])
            )
        if saved:
            self.statusBar().showMessage("设置已保存", 3000)

    def _apply_colorblind(self, enabled: bool) -> None:
        set_colorblind_friendly(enabled)
        self.canvas.refresh_colors()
        if hasattr(self, "net"):
            self.net.update()
        if hasattr(self, "_palette_group"):
            self._update_palette_buttons()

    # ------------------------------------------------------------------ 求解器
    def _ensure_solver_panel(self) -> SolverPanel:
        if self.solver_panel is None:
            self.solver_panel = SolverPanel(self)
            self.solver_panel.solveRequested.connect(self._solve_current)
            self.solver_panel.resultReady.connect(self._on_solution_ready)
            self.solver_panel.set_targets(self.state_list_panel.entries())
        return self.solver_panel

    def _refresh_solver_targets(self) -> None:
        panel = self.solver_panel
        if panel is not None:
            panel.set_targets(self.state_list_panel.entries())

    def _show_solver_panel(self) -> None:
        panel = self._ensure_solver_panel()
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def _solve_current(self) -> None:
        if self.view is None:
            return
        if (
            self.script_runner is not None
            and self.script_runner.state == STATE_RUNNING
        ):
            self.statusBar().showMessage(
                "动画脚本运行中，请先暂停或停止脚本", 3000
            )
            return
        if self._seq_running:
            self.statusBar().showMessage(
                "旋转序列执行中，请先停止序列", 3000
            )
            return
        panel = self._ensure_solver_panel()
        if panel.busy:
            return
        if self.view.busy:
            # 整体旋转等动画还没落定，此时读到的是旧颜色。
            if not self._solve_pending:
                self._solve_pending = True
                self.statusBar().showMessage(
                    "等魔方动画结束再求解…", 2500
                )
                QTimer.singleShot(80, self._solve_when_idle)
            return
        self._solve_pending = False
        colors = list(self.view.sticker_colors())
        target = panel.selected_target_colors()
        symmetry = find_center_symmetry(colors)
        solver_symmetry = None
        if symmetry is not None:
            if symmetry.kind == "mirror":
                panel.show_error(
                    "当前状态是镜像状态（由合法状态镜像得到），无法求解"
                )
                return
            # 合法状态只是整体旋转：内部归一化后求解，画面和状态都不动。
            solver_symmetry = symmetry.symmetry
            dest = symmetry_sticker_destinations(solver_symmetry)
            colors = permute(colors, dest)
            if target is not None:
                target = permute(target, dest)
                if find_center_symmetry(target) is not None:
                    panel.show_error(
                        "当前状态与目标状态的配色方向不同，无法用面转到达"
                    )
                    return
        sequencer = self._show_sequencer_panel(below=panel)
        runner = sequencer.sequence_runner
        if self._seq_running or self._seq_index:
            self._stop_sequence_quietly()
        self._sequence_bases.pop(runner, None)
        runner.set_text("")
        self._solving_signature = tuple(self.view.sticker_colors())
        panel.start_solve(colors, target, symmetry=solver_symmetry)

    def _solve_when_idle(self) -> None:
        """等魔方动画结束后再真正开始求解。"""
        if not self._solve_pending:
            return
        if (
            self.view is None
            or self._seq_running
            or (
                self.script_runner is not None
                and self.script_runner.state == STATE_RUNNING
            )
        ):
            self._solve_pending = False
            return
        if self.view.busy:
            QTimer.singleShot(80, self._solve_when_idle)
            return
        self._solve_pending = False
        self._solve_current()

    def _on_solution_ready(self, result) -> None:
        signature = self._solving_signature
        if signature is None or self.view is None:
            return
        sequencer = self._ensure_sequencer_panel()
        runner = sequencer.sequence_runner
        runner.set_text(result.solution_text or "")
        if tuple(self.view.sticker_colors()) != signature:
            if self.solver_panel is not None:
                self.solver_panel.set_message(
                    "结果对应的不是当前魔方状态，请重新求解", error=True
                )
            self._sync_state_panel()

    # ------------------------------------------------------------------ 搜索树
    def _ensure_search_tree_panel(self) -> SearchTreePanel:
        if self.search_tree_panel is None:
            self.search_tree_panel = SearchTreePanel(self)
            self.search_tree_panel.searchRequested.connect(
                self._search_tree_current
            )
            self.search_tree_panel.activateSpaceRequested.connect(
                self._activate_search_tree_space
            )
            self.search_tree_panel.stateRequested.connect(
                self._show_search_tree_state
            )
            self.search_tree_panel.movesRequested.connect(
                self._play_search_tree_moves
            )
        return self.search_tree_panel

    def _show_search_tree_panel(self) -> None:
        panel = self._ensure_search_tree_panel()
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def _search_tree_current(self) -> None:
        if self.view is None:
            return
        panel = self._ensure_search_tree_panel()
        if panel.busy:
            return
        panel.start_search(
            self.view.sticker_colors(),
            name=self.canvas.current_name,
            card=self.canvas.current_card,
        )

    def _activate_search_tree_space(self, card) -> None:
        if card is not None and card in self.canvas.cards:
            self.canvas.make_main(card)

    def _show_search_tree_state(self, colors) -> None:
        if self.view is None or not colors:
            return
        if self.script_runner is not None and self.script_runner.busy:
            self._stop_script()
        if self._seq_running:
            self._stop_sequence_quietly()
        self.view.stop_animations()
        self.view.set_sticker_colors(colors)

    def _play_search_tree_moves(self, indices) -> None:
        if self.view is None or not indices:
            return
        if self.script_runner is not None and self.script_runner.busy:
            self._stop_script()
        if self._seq_running:
            self._stop_sequence_quietly()
        per_move = max(0.03, min(0.18, 0.4 / len(indices)))
        for index in indices:
            self.view.turn(INDEX_TO_MOVE[index], duration=per_move)

    # ------------------------------------------------------------------ 动画脚本
    def _script_busy(self) -> bool:
        return self.script_runner is not None and self.script_runner.busy

    def _script_paused(self) -> bool:
        return (
            self.script_runner is not None
            and self.script_runner.state == STATE_PAUSED
        )

    def _ensure_script_panel(self) -> ScriptPanel:
        if self.script_panel is None:
            self.script_runner = ScriptRunner(self)
            self.script_runner.set_canvas(self.canvas)
            self.script_runner.set_video_recorder(self.video_recorder)
            self.script_runner.recordStatus.connect(self._on_record_status)
            self.script_panel = ScriptPanel(
                self,
                default_dir=resolve_dir(
                    self.settings.get("script_dir", ""), "script_dir"
                ),
            )
            self.script_panel.set_print_output(
                bool(self.settings.get("script_print_output", True))
            )
            self.script_panel.printOutputChanged.connect(
                self._on_print_output_changed
            )
            self.script_panel.set_space_name_provider(
                lambda: [card.name for card in self.canvas.cards]
            )
            self.script_panel.set_space_size_provider(
                lambda: [
                    (card.view.width(), card.view.height())
                    for card in self.canvas.selected_cards
                ]
            )
            self.script_runner.warningRaised.connect(
                self.script_panel.show_warning
            )
            self.script_panel.runRequested.connect(self._run_script)
            self.script_panel.pauseRequested.connect(self._pause_script)
            self.script_panel.resumeRequested.connect(self._resume_script)
            self.script_panel.stopRequested.connect(self._stop_script)
            self.script_panel.stepForwardRequested.connect(
                self._script_step_forward
            )
            self.script_panel.stepBackwardRequested.connect(
                self._script_step_backward
            )
            self.script_runner.started.connect(self._on_script_started)
            self.script_runner.stateChanged.connect(
                self._on_script_state_changed
            )
            self.script_runner.breakpointHit.connect(self._on_script_breakpoint)
            self.script_runner.spaceConflict.connect(
                self._on_script_space_conflict
            )
            self.script_runner.set_voice_selector(
                self.script_panel.select_voice
            )
            self.script_runner.outputRequested.connect(
                self.script_panel.speak_output
            )
            self.script_panel.outputVisibilityChanged.connect(
                self._on_output_visibility_changed
            )
            self.script_runner.set_skip_waits(
                not self.script_panel.output_visible
            )
            self.script_panel.outputStarted.connect(
                self.script_runner._on_output_started
            )
            self.script_panel.outputFinished.connect(
                self.script_runner._on_output_finished
            )
            self.script_runner.waitWordRequested.connect(
                self.script_panel.wait_word
            )
            self.script_panel.wordReached.connect(
                self.script_runner._on_word_reached
            )
            self.script_runner.instructionChanged.connect(
                self.script_panel.set_current_line
            )
            self.script_runner.progress.connect(
                self.script_panel.set_progress
            )
            self.script_runner.waitStateChanged.connect(
                self._refresh_script_navigation
            )
            self.script_runner.skipOutputRequested.connect(
                self.script_panel.stop_output
            )
            self.script_panel.previewToggled.connect(
                self._on_video_preview_toggled
            )
            self.script_runner.finished.connect(self._on_script_finished)
            self.script_runner.failed.connect(self._on_script_failed)
        return self.script_panel

    # ------------------------------------------------------------------ 脚本录屏
    def _record_subtitle(self) -> str:
        """字幕取脚本输出框内容；输出框关闭或关闭文字显示时为空。"""
        panel = self.script_panel
        if panel is None:
            return ""
        return panel.subtitle_text()

    def _on_print_output_changed(self, enabled: bool) -> None:
        """记住「打印文字」开关，下次启动保持。"""
        self.settings["script_print_output"] = bool(enabled)
        try:
            save_settings(self.settings)
        except OSError as exc:
            self.statusBar().showMessage(f"设置保存失败：{exc}", 5000)

    def _resolve_record_target(self, name: str):
        """把录制画面名称解析成 (QWidget, 显示名称)。"""
        text = (name or "").strip()
        if not text:
            raise ValueError("录制画面名称不能为空")
        if text in ("当前空间", "主空间"):
            if self.view is None:
                raise ValueError("当前没有主空间")
            return self.view, text
        if text.startswith("空间 "):
            text = text[3:].strip()
        card = self.canvas.card_by_name(text)
        if card is not None:
            return card.view, f"空间 {card.name}"

        if text == "魔方空间":
            return self, text
        if text == "左侧面板":
            return self.side_panel, text
        if text == "右侧面板":
            return self.net_panel, text
        if text == "画布":
            return self.canvas, text
        if text == "动画脚本":
            return self._ensure_script_panel(), text
        if text == "脚本输出框":
            panel = self._ensure_script_panel()
            if not panel.output_btn.isChecked():
                raise ValueError("脚本输出框当前已关闭，请先打开输出框")
            return panel.output_box, text
        if text == "置换面板":
            return self._ensure_permutation_panel(), text
        if text == "记录":
            if self.view is None:
                raise ValueError("当前没有主空间，无法录制记录面板")
            panel = self._ensure_timeline_panel()
            panel.set_view(self.view, self.canvas.current_name)
            return panel, text
        if text == "求解器":
            return self._ensure_solver_panel(), text
        if text == "搜索树":
            return self._ensure_search_tree_panel(), text
        if text == "旋转序列列表":
            return self._ensure_sequence_panel(), text
        if text == "旋转序列器":
            return self._ensure_sequencer_panel(), text
        if text == "魔方状态列表":
            return self.state_list_panel, text

        for widget in QApplication.topLevelWidgets():
            if widget.windowTitle() == text:
                return widget, text
        raise ValueError(
            f"没有找到录制画面「{name}」，可用：当前空间 / 空间 名称 / "
            "魔方空间 / 左侧面板 / 右侧面板 / 画布 / 动画脚本 / "
            "脚本输出框 / 置换面板 / 记录 / 求解器 / 搜索树 / "
            "旋转序列列表 / 旋转序列器 / 魔方状态列表"
        )

    def _on_record_status(self, message: str) -> None:
        self.statusBar().showMessage(message, 10000)
        if self.script_panel is not None:
            self.script_panel.show_record_status(message)

    def _auto_finish_video(self, reason: str = "") -> None:
        """脚本结束 / 失败 / 关闭程序时自动保存视频。"""
        if not self.video_recorder.recording:
            return
        _ok, message = self.video_recorder.stop()
        if reason:
            message = f"{reason}；{message}"
        self._on_record_status(message)

    def _discard_video(self, reason: str = "") -> None:
        """丢弃正在录制的视频（脚本「停止」按钮用）。"""
        if not self.video_recorder.recording:
            return
        _ok, message = self.video_recorder.cancel()
        if reason:
            message = f"{reason}；{message}"
        self._on_record_status(message)

    def _on_video_recording_changed(self, recording: bool) -> None:
        if not recording:
            self.video_preview.hide()
            return
        if (
            self.script_panel is None
            or self.script_panel.preview_enabled()
        ):
            self.video_preview.show()
            self.video_preview.raise_()

    def _on_video_preview_toggled(self, visible: bool) -> None:
        if visible and self.video_recorder.recording:
            self.video_preview.show()
            self.video_preview.raise_()
        elif not visible:
            self.video_preview.hide()

    def _show_script_panel(self) -> None:
        panel = self._ensure_script_panel()
        panel.set_target_names(
            [card.name for card in self.canvas.selected_cards]
        )
        self._refresh_script_navigation()
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def _run_script(self, program, step_mode: bool = False) -> None:
        if self.script_runner is None or self.script_runner.busy:
            return
        if self._preparing_script:
            return
        panel = self.script_panel
        if panel is None:
            self._start_script(program, step_mode)
            return
        # 先把脚本里的 say / read 语音预合成好，再真正开始。
        self._script_run_token += 1
        token = self._script_run_token
        self._preparing_script = True
        panel.set_preparing(True)

        def done(ok: bool, message: str) -> None:
            if token != self._script_run_token:
                return
            self._preparing_script = False
            panel.set_preparing(False)
            self._refresh_script_navigation()
            if not ok:
                panel.status_label.setText(
                    message or "已取消语音预合成"
                )
                return
            if message:
                self.statusBar().showMessage(message, 3000)
            self._start_script(program, step_mode)

        panel.prepare_program(program, done)

    def _start_script(self, program, step_mode: bool = False) -> None:
        if self.script_runner is None or self.script_runner.busy:
            return
        self._auto_finish_video("重新运行脚本")
        self.video_recorder.clear_targets()
        if self._seq_running:
            self._stop_sequence_quietly()
        if self.search_tree_panel is not None:
            self.search_tree_panel.pause_playback()
        # 先清理上次未完成运行创建的空间，再取本次执行目标。
        if self.script_runner is not None:
            self.script_runner.remove_leftover_spaces()
        views = list(self.canvas.selected_views)
        self._script_views = views
        for view in self._script_views:
            view.set_input_locked(True)
        if self.script_panel is not None:
            # 新一次播放不沿用上一次尚未读完的语音。
            self.script_panel.stop_output()
        if self.script_panel is not None:
            self.script_panel.set_target_names(
                [card.name for card in self.canvas.selected_cards]
            )
        breakpoints = (
            self.script_panel.breakpoints()
            if self.script_panel is not None
            else set()
        )
        self.script_runner.start(
            views, program, breakpoints=breakpoints, step_mode=step_mode
        )
        self._refresh_script_navigation()

    def _on_script_state_changed(self, state: str) -> None:
        if state == STATE_PAUSED:
            self.video_recorder.pause()
            self.pause_guard.arm(
                [card.view for card in self.canvas.cards]
            )
            self.statusBar().showMessage(
                "脚本已暂停：可以操作魔方，继续时会恢复暂停时的状态",
                5000,
            )
        elif state == STATE_RUNNING:
            # 先恢复到暂停瞬间，再继续录制，避免录到手动操作后的画面。
            self.pause_guard.release()
            self.video_recorder.resume()
            if self.script_panel is not None:
                self.script_panel.set_target_names(
                    [
                        card.name
                        for card in self.canvas.cards
                        if card.view in self._script_views
                    ]
                )
        else:
            self.pause_guard.discard()
        if self.script_panel is not None:
            self.script_panel.set_paused(state == STATE_PAUSED)
        self._refresh_script_navigation()

    def _on_output_visibility_changed(self, visible: bool) -> None:
        """关闭输出框时跳过所有 wait，方便快速运行到断点。"""
        if self.script_runner is not None:
            self.script_runner.set_skip_waits(not visible)

    def _refresh_script_navigation(self) -> None:
        panel = self.script_panel
        runner = self.script_runner
        if panel is None or runner is None:
            return
        if runner.state == STATE_PAUSED:
            panel.set_navigation(runner.can_step_back(), True)
        elif runner.state == STATE_RUNNING:
            panel.set_navigation(False, runner.can_skip_wait)
        else:
            panel.set_navigation(False, True)

    def _script_step_forward(self) -> None:
        panel = self.script_panel
        runner = self.script_runner
        if panel is None:
            return
        if runner is not None and runner.busy:
            if runner.state == STATE_PAUSED:
                # 暂停时残留的朗读先停掉，下一步才能立刻继续。
                panel.stop_output()
                if not self._apply_paused_edits(step_mode=True):
                    return
                runner.step_forward()
            elif runner.state == STATE_RUNNING:
                if not runner.skip_wait():
                    panel.status_label.setText(
                        "当前没有可跳过的等待（等动画播完再点下一步）"
                    )
            return
        program = panel.validate_current()
        if program is not None:
            self._run_script(program, step_mode=True)

    def _script_step_backward(self) -> None:
        runner = self.script_runner
        if runner is None or not runner.busy:
            return
        if self._script_edited():
            if self.script_panel is not None:
                self.script_panel.status_label.setText(
                    "脚本已修改，不能回退；请点「继续」从头或从当前行运行"
                )
            return
        if not runner.can_step_back():
            if self.script_panel is not None:
                self.script_panel.status_label.setText(
                    "当前没有可回退的步骤（请等动画播完）"
                )
            return
        if self.script_panel is not None:
            # 回退前先停掉当前朗读，避免旧语音继续播放。
            self.script_panel.stop_output()
        if runner.step_backward():
            # 回退后以恢复出来的状态作为新的暂停基准。
            self.pause_guard.recapture()
        if self.script_panel is not None:
            self.script_panel.set_paused(True)
        self._refresh_script_navigation()

    def _on_script_breakpoint(self, line: int) -> None:
        if self.script_panel is not None:
            self.script_panel.set_current_line(line)
            self.script_panel.set_paused(True)
            self.script_panel.status_label.setText(f"已到断点：第 {line} 行")
        self._refresh_script_navigation()

    def _on_script_space_conflict(self, name: str, line: int) -> None:
        if self.script_panel is not None:
            self.script_panel.set_paused(True)
            self.script_panel.status_label.setText(
                f"已暂停：第 {line} 行创建的空间「{name}」已存在"
            )
        self._refresh_script_navigation()
        QMessageBox.warning(
            self,
            "空间名称重复",
            f"第 {line} 行要创建的空间「{name}」已存在。\n\n"
            "请删除或重命名该空间，然后点击「继续」。\n"
            "如果仍然重名，脚本会再次暂停提示。",
        )

    def _on_script_started(self) -> None:
        for view in self._script_views:
            view.set_input_locked(True)
        if self.script_panel is not None:
            self.script_panel.set_running(True)
        self.statusBar().showMessage("动画脚本运行中…")

    def _pause_script(self) -> None:
        if self.script_runner is not None:
            self.script_runner.pause()
        if self.script_panel is not None:
            self.script_panel.set_paused(True)
            # 正在朗读时立即停下，继续时重读同一段。
            self.script_panel.pause_output()

    def _script_edited(self) -> bool:
        panel = self.script_panel
        runner = self.script_runner
        if panel is None or runner is None or runner.program is None:
            return False
        return panel.editor.toPlainText() != runner.program.source

    def _apply_paused_edits(self, step_mode: bool = False) -> bool:
        """暂停期间修改了脚本时，继续前重新解析并应用到当前行。"""
        panel = self.script_panel
        runner = self.script_runner
        if (
            panel is None
            or runner is None
            or runner.state != STATE_PAUSED
            or not self._script_edited()
        ):
            return True
        program = panel.validate_current()
        if program is None:
            return False
        next_instruction = runner.next_instruction
        if next_instruction is not None:
            runner.set_breakpoints(panel.breakpoints())
            if runner.replace_program(
                program,
                next_instruction.line,
                next_instruction.op,
            ):
                panel.set_paused(True)
                self._refresh_script_navigation()
                session = "下一步" if step_mode else "继续"
                panel.status_label.setText(
                    f"脚本已更新，将执行第 {next_instruction.line} 行"
                    f"（点「{session}」继续）"
                )
                return True
        answer = QMessageBox.question(
            self,
            "脚本已修改",
            "当前执行行在新脚本中无法对应。\n"
            "是否从头重新运行修改后的脚本？",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        # 从头重跑前，先恢复到暂停瞬间，避免手动操作带进新一次运行。
        self.pause_guard.release()
        runner.stop()
        self._unlock_script_view()
        panel.set_stopped()
        self._run_script(program, step_mode=step_mode)
        return False

    def _resume_script(self) -> None:
        if not self._apply_paused_edits():
            return
        if self.script_runner is not None:
            self.script_runner.resume()
        if self.script_panel is not None:
            self.script_panel.set_paused(False)
            self.script_panel.resume_output()

    def _stop_script(self) -> None:
        if self._preparing_script:
            self._script_run_token += 1
            self._preparing_script = False
            if self.script_panel is not None:
                self.script_panel.cancel_prepare(notify=False)
                self.script_panel.status_label.setText(
                    "已取消语音预合成"
                )
            self._refresh_script_navigation()
            return
        if self.script_runner is None or not self.script_runner.busy:
            return
        self.script_runner.stop()
        self._discard_video("脚本已停止")
        self._unlock_script_view()
        if self.script_panel is not None:
            self.script_panel.set_stopped()
        self.statusBar().showMessage("动画脚本已停止", 3000)

    def _unlock_script_view(self) -> None:
        views = list(self._script_views)
        self._script_views = []
        # 脚本可能通过 space create 新建空间，统一解锁画布里的所有视图。
        for card in self.canvas.cards:
            views.append(card.view)
        for view in dict.fromkeys(views):
            try:
                view.set_input_locked(False)
            except RuntimeError:
                pass

    def _on_script_finished(self) -> None:
        self._auto_finish_video("脚本结束")
        self._unlock_script_view()
        if self.script_panel is not None:
            self.script_panel.set_finished()
        self.statusBar().showMessage("动画脚本播放完成", 4000)

    def _on_script_failed(self, message: str) -> None:
        self._auto_finish_video("脚本失败")
        self._unlock_script_view()
        if self.script_panel is not None:
            self.script_panel.show_error(message)
        self.statusBar().showMessage("动画脚本运行失败", 5000)

    # ------------------------------------------------------------------ 魔方状态列表
    def _show_state_list(self) -> None:
        self.state_list_panel.show()
        self.state_list_panel.raise_()
        self.state_list_panel.activateWindow()

    def _add_current_state(self) -> None:
        if self.view is None:
            return
        name = self.canvas.current_name
        self.state_list_panel.add_state(self.view.sticker_colors(), name=name)
        self.statusBar().showMessage(f"已新增空间「{name}」的魔方状态", 4000)

    def _load_cube_state(self, colors: list) -> None:
        if self.view is None:
            return
        if self._script_busy():
            self.state_list_panel.set_message(
                "动画脚本运行中，请先停止脚本", error=True
            )
            return
        try:
            self.view.set_sticker_colors(colors)
        except ValueError as exc:
            self.state_list_panel.set_message(f"加载失败：{exc}", error=True)
            return
        self.statusBar().showMessage("已加载魔方状态到主空间", 4000)

    def _add_state_from_sequence(self, moves: list, name: str = "") -> None:
        colors = state_after_sequence(moves)
        self.state_list_panel.add_state(colors, name=name)
        self.statusBar().showMessage("已从旋转序列新增魔方状态", 4000)

    # ------------------------------------------------------------------ 旋转序列
    def _ensure_sequence_panel(self) -> SequencePanel:
        if self.sequence_panel is None:
            self.sequence_panel = SequencePanel(self)
            self.sequence_panel.addStateFromSequenceRequested.connect(
                self._add_state_from_sequence
            )
            self.sequence_panel.loadRequested.connect(
                self._load_sequence_into_runner
            )
        return self.sequence_panel

    def _show_sequence_panel(self) -> None:
        panel = self._ensure_sequence_panel()
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def _ensure_sequencer_panel(self) -> SequencerPanel:
        if self.sequencer_panel is None:
            self.sequencer_panel = SequencerPanel(self)
            runner = self.sequencer_panel.sequence_runner
            runner.executeRequested.connect(
                lambda moves: self._start_sequence(moves, owner=runner)
            )
            runner.pauseRequested.connect(self._toggle_sequence_pause)
            runner.stepForwardRequested.connect(
                lambda: self._sequence_step_forward(runner)
            )
            runner.stepBackwardRequested.connect(
                lambda: self._sequence_step_backward(runner)
            )
            runner.saveRequested.connect(
                lambda moves: self._save_sequence_moves(
                    moves, self.canvas.current_name
                )
            )
            runner.finishRequested.connect(
                lambda: self._finish_sequence_now(runner)
            )
            runner.sequenceEdited.connect(
                lambda: self._refresh_sequence_bases(runner)
            )
            runner.nodeClicked.connect(
                lambda index: self._preview_sequence_step(runner, index)
            )
        return self.sequencer_panel

    def _show_sequencer_panel(
        self, below: QWidget | None = None
    ) -> SequencerPanel:
        panel = self._ensure_sequencer_panel()
        panel.show()
        panel.raise_()
        panel.activateWindow()
        if below is not None and below.isVisible():
            self._place_below(panel, below)
        return panel

    @staticmethod
    def _place_below(panel: QWidget, other: QWidget) -> None:
        """把 panel 放到 other 正下方；高度不够时压缩窗口，保证不重叠。"""
        screen = QApplication.screenAt(other.frameGeometry().center())
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        gap = 8

        def frame_height(widget: QWidget) -> int:
            return widget.frameGeometry().height()

        total = frame_height(other) + gap + frame_height(panel)
        if total > available.height():
            deficit = total - available.height()
            reduce = min(
                deficit,
                max(0, other.height() - other.minimumSizeHint().height()),
            )
            if reduce > 0:
                other.resize(other.width(), other.height() - reduce)
                deficit -= reduce
            if deficit > 0:
                reduce = min(
                    deficit,
                    max(0, panel.height() - panel.minimumSizeHint().height()),
                )
                if reduce > 0:
                    panel.resize(panel.width(), panel.height() - reduce)
            total = frame_height(other) + gap + frame_height(panel)

        frame_top = other.frameGeometry().top()
        max_frame_top = available.bottom() - total + 1
        if max_frame_top >= available.top():
            new_frame_top = min(frame_top, max_frame_top)
        else:
            new_frame_top = available.top()
        new_frame_top = max(available.top(), new_frame_top)
        if new_frame_top != frame_top:
            other.move(
                other.x(), other.y() + (new_frame_top - frame_top)
            )

        x = other.frameGeometry().left()
        x = max(available.left(), min(x, available.right() - panel.width() + 1))
        panel.move(x, other.frameGeometry().bottom() + 1 + gap)

    def _load_sequence_into_runner(self, text: str) -> None:
        """双击列表项：载入旋转序列器并关掉列表窗口。"""
        panel = self._show_sequencer_panel()
        runner = panel.sequence_runner
        if self._seq_running or self._seq_index:
            self._stop_sequence_quietly()
        self._sequence_bases.pop(runner, None)
        runner.set_text(text)
        runner.input_edit.setFocus()
        if self.sequence_panel is not None:
            self.sequence_panel.close()
        self.statusBar().showMessage("已载入到旋转序列器", 3000)

    def _save_sequence_moves(self, moves, name: str = "") -> None:
        if not moves:
            return
        panel = self._ensure_sequence_panel()
        panel.add_sequence(moves, name=name)
        self.statusBar().showMessage("序列已保存到旋转序列列表", 4000)

    # ------------------------------------------------------------ 序列器公共逻辑
    def _sequencer_runner(self) -> SequenceRunnerWidget | None:
        if self.sequencer_panel is None:
            return None
        return self.sequencer_panel.sequence_runner

    def _runner_target_view(self):
        return self.view

    def _runner_views(self) -> list:
        """序列线作用到的空间：所有选中空间。"""
        return self._selected_views()

    def _refresh_sequence_bases(self, owner) -> None:
        """输入变化时重新记录序列线的起始状态。"""
        if owner is None:
            return
        if self._seq_owner is owner and (self._seq_running or self._seq_index):
            return
        self._sequence_bases[owner] = {
            view: view.state_snapshot() for view in self._runner_views()
        }

    def _ensure_sequence_bases(self, owner) -> dict:
        views = self._runner_views()
        bases = self._sequence_bases.setdefault(owner, {})
        for view in views:
            if view not in bases:
                bases[view] = view.state_snapshot()
        return bases

    @staticmethod
    def _sequence_snapshot(base, moves, step) -> CubeSnapshot:
        colors = list(base.colors)
        blocks = list(base.block_at_slot)
        stickers = list(base.sticker_ids)
        for move in moves[: max(0, step)]:
            dest = sticker_destinations(move)
            colors = permute(colors, dest)
            stickers = permute(stickers, dest)
            blocks = permute(blocks, block_destinations(move))
        return CubeSnapshot(tuple(colors), tuple(blocks), tuple(stickers))

    def _preview_sequence_step(self, owner, index: int) -> None:
        """点击序列线节点：让选中的魔方回到该步状态。"""
        if owner is None:
            return
        moves = owner.current_moves()
        if not moves:
            return
        if self._seq_running or self._seq_index:
            self._stop_sequence_quietly()
        if self._script_busy():
            self._stop_script()
        bases = self._ensure_sequence_bases(owner)
        for view in self._runner_views():
            base = bases.get(view)
            if base is None:
                base = view.state_snapshot()
                bases[view] = base
            view.apply_sequence_snapshot(
                self._sequence_snapshot(base, moves, index)
            )
        owner.preview(index)
        self._show_sequence_permutation(bases, moves, index)
        self.statusBar().showMessage(f"已回到序列第 {index} 步", 3000)

    def _start_sequence(self, moves, owner=None, view=None) -> None:
        owner = owner or self._sequencer_runner()
        if owner is None:
            return
        view = view or self._runner_target_view()
        if view is None or not moves:
            return
        if self._seq_running or self._seq_index:
            self._stop_sequence_quietly()
        if self.script_runner is not None and self.script_runner.busy:
            self._stop_script()
        if self.search_tree_panel is not None:
            self.search_tree_panel.pause_playback()
        if view.busy:
            owner.set_message("魔方动画还没结束，请稍后再执行", error=True)
            return
        self._seq_owner = owner
        self._seq_view = view
        self._seq_moves = list(moves)
        self._seq_index = 0
        self._seq_running = True
        self._seq_paused = False
        self._seq_hit_breakpoints.clear()
        self._sequence_bases[owner] = {
            item: item.state_snapshot() for item in self._runner_views()
        }
        owner.set_message(f"开始执行，共 {len(moves)} 步")
        self._refresh_sequence_controls()
        self._play_next_sequence_move()

    def _play_next_sequence_move(self) -> None:
        view = self._seq_view
        if view is None or not self._seq_running or self._seq_paused:
            return
        if self._seq_index >= len(self._seq_moves):
            self._finish_sequence()
            return
        if view.busy:
            return
        owner = self._seq_owner
        if (
            owner is not None
            and owner.is_breakpoint(self._seq_index)
            and self._seq_index not in self._seq_hit_breakpoints
        ):
            self._seq_hit_breakpoints.add(self._seq_index)
            self._seq_paused = True
            owner.set_message(
                f"已到断点（第 {self._seq_index + 1} 步），点「继续」跳过"
            )
            self._refresh_sequence_controls()
            return
        move = self._seq_moves[self._seq_index]
        self._seq_index += 1
        view.turn(move)
        self._refresh_sequence_controls()

    def _finish_sequence(self) -> None:
        self._seq_running = False
        self._seq_paused = False
        self._seq_hit_breakpoints.clear()
        owner = self._seq_owner
        if owner is not None:
            owner.set_message(f"序列执行完成（共 {len(self._seq_moves)} 步）")
        self._refresh_sequence_controls()

    def _finish_sequence_now(self, owner=None) -> None:
        """跳过动画，直接从序列起点跳到执行完成后的状态。"""
        owner = owner or self._sequencer_runner()
        if owner is None:
            return
        moves = owner.current_moves()
        if not moves:
            owner.set_message("请先输入旋转序列", error=True)
            return
        if self._seq_running or self._seq_index:
            self._stop_sequence_quietly()
        if self._script_busy():
            self._stop_script()
        bases = self._ensure_sequence_bases(owner)
        for view in self._runner_views():
            base = bases.get(view)
            if base is None:
                base = view.state_snapshot()
                bases[view] = base
            view.apply_sequence_snapshot(
                self._sequence_snapshot(base, moves, len(moves))
            )
        owner.set_state(False, False, len(moves), len(moves))
        self._show_sequence_permutation(bases, moves, len(moves))
        owner.set_message(f"已立即完成（共 {len(moves)} 步）")
        self.statusBar().showMessage(
            f"旋转序列已立即完成（{len(moves)} 步）", 3000
        )

    def _on_turn_finished(self) -> None:
        """每步旋转结束后推进序列（暂停 / 单步时不动）。"""
        self.sounds.play("turn")
        if not self._seq_running or self._seq_paused:
            return
        if self._seq_view is not None and self.sender() is not self._seq_view:
            return
        self._play_next_sequence_move()

    def _toggle_sequence_pause(self) -> None:
        if not self._seq_running:
            return
        self._seq_paused = not self._seq_paused
        owner = self._seq_owner
        if owner is not None:
            owner.set_message(
                "已暂停，可单步前进 / 回退" if self._seq_paused else "继续执行"
            )
        if not self._seq_paused:
            self._play_next_sequence_move()
        self._refresh_sequence_controls()

    def _sequence_step_forward(self, owner=None) -> None:
        owner = owner or self._sequencer_runner()
        if owner is None:
            return
        if self._script_busy():
            owner.set_message("动画脚本运行中，请先停止脚本", error=True)
            return
        if self._seq_running and not self._seq_paused:
            return
        self._seq_hit_breakpoints.clear()
        if self._seq_owner is not owner or not self._seq_moves:
            moves = owner.current_moves()
            if not moves:
                return
            if self._seq_running or self._seq_index:
                self._stop_sequence_quietly()
            self._seq_owner = owner
            self._seq_view = self._runner_target_view()
            self._seq_moves = list(moves)
            self._seq_index = 0
            self._seq_running = False
            self._seq_paused = False
            self._sequence_bases[owner] = {
                item: item.state_snapshot() for item in self._runner_views()
            }
        view = self._seq_view
        if view is None or self._seq_index >= len(self._seq_moves):
            return
        if view.busy:
            owner.set_message("等当前动画结束再单步", error=True)
            return
        move = self._seq_moves[self._seq_index]
        self._seq_index += 1
        view.turn(move)
        self._refresh_sequence_controls()

    def _sequence_step_backward(self, owner=None) -> None:
        owner = owner or self._sequencer_runner()
        if owner is None:
            return
        if self._script_busy():
            owner.set_message("动画脚本运行中，请先停止脚本", error=True)
            return
        if self._seq_owner is not owner:
            return
        view = self._seq_view
        if view is None or self._seq_index <= 0:
            return
        self._seq_hit_breakpoints.clear()
        if view.busy:
            owner.set_message("等当前动画结束再单步", error=True)
            return
        if self._seq_running and not self._seq_paused:
            self._seq_paused = True
        self._seq_index -= 1
        view.turn(inverse_move(self._seq_moves[self._seq_index]))
        self._refresh_sequence_controls()

    def _refresh_sequence_controls(self) -> None:
        owner = self._seq_owner
        if owner is None:
            return
        owner.set_state(
            self._seq_running,
            self._seq_paused,
            self._seq_index,
            len(self._seq_moves),
        )

    # ------------------------------------------------------------------ 置换面板
    def _ensure_permutation_panel(self) -> PermutationPanel:
        if self.permutation_panel is None:
            self.permutation_panel = PermutationPanel(self)
            if self._permutation_data is not None:
                move, before, after, source = self._permutation_data
                self.permutation_panel.show_move(
                    move, before, after, source
                )
        return self.permutation_panel

    def _show_permutation_panel(self) -> None:
        panel = self._ensure_permutation_panel()
        if self._permutation_data is None:
            self._refresh_permutation_from_view()
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def _set_permutation(self, move, before, after, source: str) -> None:
        self._permutation_data = (move, before, after, source)
        if self.permutation_panel is not None:
            self.permutation_panel.show_move(move, before, after, source)

    def _clear_permutation(
        self, message: str = "当前没有可显示的旋转"
    ) -> None:
        self._permutation_data = None
        if self.permutation_panel is not None:
            self.permutation_panel.clear(message)

    def _refresh_permutation_from_view(self, source: str = "最近旋转") -> None:
        """按主空间时间线的当前位置刷新置换。"""
        view = self.view
        if view is None:
            self._clear_permutation()
            return
        node = view.timeline().current
        if node.move is None or node.parent is None:
            self._clear_permutation()
            return
        self._set_permutation(
            node.move, node.parent.snapshot, node.snapshot, source
        )

    def _show_node_permutation(self, node) -> None:
        """点击记录器节点时，显示进入该节点的那一步旋转。"""
        if node.move is None or node.parent is None:
            self._clear_permutation("记录起点：没有旋转")
            return
        self._set_permutation(
            node.move,
            node.parent.snapshot,
            node.snapshot,
            f"记录第 {node.depth} 步",
        )

    def _show_sequence_permutation(
        self, bases, moves, index: int, source: str = "旋转序列"
    ) -> None:
        """点击序列线节点 / 立即完成时，显示第 index 步的置换。"""
        if index <= 0 or not moves:
            self._clear_permutation(f"{source}起点：没有旋转")
            return
        views = self._runner_views()
        target = self.view if self.view in views else (
            views[0] if views else None
        )
        base = bases.get(target) if target is not None else None
        if base is None and bases:
            base = next(iter(bases.values()))
        if base is None:
            self._clear_permutation()
            return
        move = moves[index - 1]
        before = self._sequence_snapshot(base, moves, index - 1)
        after = self._sequence_snapshot(base, moves, index)
        self._set_permutation(
            move, before, after, f"{source}第 {index} 步"
        )

    # ------------------------------------------------------------------ 空间记录
    def _ensure_timeline_panel(self) -> TimelinePanel:
        if self.timeline_panel is None:
            self.timeline_panel = TimelinePanel(self)
            self.timeline_panel.teleportRequested.connect(self._teleport_timeline)
            self.timeline_panel.clearRequested.connect(self._clear_timeline)
            self.timeline_panel.saveRequested.connect(self._save_timeline)
            self.timeline_panel.deleteRequested.connect(self._delete_timeline_node)
        return self.timeline_panel

    def _show_timeline(self, card) -> None:
        """打开指定空间的记录窗口（单实例，切换到该空间）。"""
        panel = self._ensure_timeline_panel()
        panel.set_view(card.view, card.name)
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def _teleport_timeline(self, node) -> None:
        panel = self.timeline_panel
        view = panel.view if panel is not None else None
        if view is None:
            return
        if self._script_busy():
            self._stop_script()
        if self._seq_running or self._seq_index:
            self._stop_sequence_quietly()
        if self.search_tree_panel is not None:
            self.search_tree_panel.pause_playback()
        if view.go_to_history_node(node):
            self._show_node_permutation(node)
            panel.set_message(f"已传送回：{node.notation}（第 {node.depth} 步）")
            self.statusBar().showMessage(
                f"已传送回记录节点（第 {node.depth} 步）", 4000
            )

    def _delete_timeline_node(self, node) -> None:
        panel = self.timeline_panel
        view = panel.view if panel is not None else None
        if view is None:
            return
        if self._script_busy():
            self._stop_script()
        if self._seq_running or self._seq_index:
            self._stop_sequence_quietly()
        if self.search_tree_panel is not None:
            self.search_tree_panel.pause_playback()
        if view.delete_history_node(node):
            panel.set_message("已删除该节点及其后续分支")
            self.statusBar().showMessage("已删除时间线分支", 4000)
        else:
            panel.set_message("删除失败：节点不存在或不能删除起点", error=True)

    def _clear_timeline(self) -> None:
        panel = self.timeline_panel
        view = panel.view if panel is not None else None
        if view is None:
            return
        view.record_enabled = True
        view.clear_move_history()
        panel.refresh()
        panel.set_message("记录已清空，当前状态成为新的起点；记录已恢复")

    def _save_timeline(self) -> None:
        panel = self.timeline_panel
        view = panel.view if panel is not None else None
        if view is None:
            return
        moves = view.move_history()
        if not moves:
            panel.set_message("当前路径没有旋转记录，无法保存", error=True)
            return
        sequence_panel = self._ensure_sequence_panel()
        sequence_panel.add_sequence(moves, name=panel.space_name)
        panel.set_message(f"已保存当前分支（{len(moves)} 步）到旋转序列列表")
        self.statusBar().showMessage("记录已保存到旋转序列列表", 4000)

    def _stop_sequence_quietly(self) -> None:
        if not (self._seq_running or self._seq_index):
            return
        owner = self._seq_owner
        self._seq_running = False
        self._seq_paused = False
        self._seq_moves = []
        self._seq_index = 0
        self._seq_view = None
        self._seq_owner = None
        if owner is not None:
            owner.reset_execution()

    def _stop_sequence_for_space_change(self) -> None:
        if not (self._seq_running or self._seq_index):
            return
        owner = self._seq_owner
        self._stop_sequence_quietly()
        if owner is not None:
            owner.set_message("已切换空间，旋转序列已停止")

    # ------------------------------------------------------------------ 录制 GIF
    def _toggle_card_recording(self, card) -> None:
        if self.recorder.recording:
            recording_card = self._recording_card
            self._stop_recording()
            if recording_card is card:
                return
        self._recording_card = card
        card.set_recording(True)
        self.recorder.start(card.view)
        self.statusBar().showMessage(
            f"正在录制空间「{card.name}」：再点一次停止并保存 GIF"
        )

    def _stop_recording(self) -> None:
        card = self._recording_card
        error = None
        try:
            path = self.recorder.stop(self._recording_path())
        except OSError as exc:
            path = None
            error = str(exc)
        if card is not None:
            card.set_recording(False)
        self._recording_card = None
        if error is not None:
            self.statusBar().showMessage(f"录屏保存失败：{error}", 6000)
        elif path is None:
            self.statusBar().showMessage("录制未产生画面，已取消", 5000)
        else:
            self.statusBar().showMessage(f"GIF 已保存：{path}", 10000)

    def _recording_path(self) -> Path:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        name = self._recording_card.name if self._recording_card else "空间"
        safe = _safe_filename(name)
        return self._recording_dir / f"{safe}_录制_{stamp}.gif"

    def _show_shortcut_help(self, parent=None) -> None:
        """按键说明弹窗（按键内容跟随当前绑定）。"""
        face_text = "、".join(
            f"{face}：{binding_text(f'turn_{face}')}"
            f" / 逆：{binding_text(f'turn_{face}_prime')}"
            for face in "URFDLB"
        )
        command_text = (
            f"打乱：{binding_text('scramble')}　"
            f"立即打乱：{binding_text('scramble_instant')}　"
            f"复原：{binding_text('reset')}<br>"
            f"复位视角：{binding_text('reset_view')}　"
            f"撤销：{binding_text('undo')}　"
            f"重做：{binding_text('redo')}"
        )
        layer_text = (
            f"坐标系：{binding_text('axes')}　"
            f"块槽位：{binding_text('block_slots')}　"
            f"贴纸槽位：{binding_text('sticker_slots')}　"
            f"面槽位：{binding_text('face_slots')}<br>"
            f"中心块：{binding_text('toggle_centers')}　"
            f"棱块：{binding_text('toggle_edges')}　"
            f"角块：{binding_text('toggle_corners')}"
        )
        QMessageBox.information(
            parent or self,
            "按键说明",
            "<b>说明</b><br>"
            "以下按键均为默认设置下的按键，可在「设置 → 快捷键」中修改。<br><br>"
            "<b>视角</b><br>"
            "左键拖拽：旋转视角<br>"
            "滚轮：缩放视角<br>"
            "Ctrl + 滚轮：缩放整块画布<br>"
            f"双击鼠标 / {binding_text('reset_view')}：回到标准视角<br><br>"
            "<b>魔方操作</b><br>"
            f"{face_text}<br>"
            f"{command_text}<br>"
            "顶部操作栏：单层旋转 / 显示图层 / 整体旋转 / 镜像 / "
            "棱/角块翻转 / 主题<br>"
            "撤销 / 重做：顶部按钮已移除，仍可用 Ctrl+Z / Ctrl+Y（设置里可改）<br>"
            "切换魔方：点「← 启动器」重新选择<br>"
            "棱/角块翻转：12 个棱块各翻转 180°，8 个角块各分顺时针 / 逆时针 "
            "120°；操作后该空间停止记录，手动清空记录后恢复<br>"
            "显示图层菜单里可逐块勾选中心块、棱块、角块；5/6/7 分别一键开关<br>"
            "空间卡片：打乱 / 复原 / 保存 / 截图 / 记录 / 录制 / 改名 / 删除<br>"
            "设置 → 快捷键：自定义键盘按键和旋转序列<br><br>"
            "<b>选择与展开图</b><br>"
            "左键点块：选中块；再点已选中块的贴纸：选中贴纸<br>"
            "右键魔方：取消所有选择<br>"
            "展开图选择模式：左键选贴纸，右键取消<br>"
            "展开图填色模式：先选颜色再点贴纸，右键改成未填色<br><br>"
            "<b>旋转序列与求解</b><br>"
            "侧栏「旋转序列器」：输入序列，执行 / 暂停 / 单步 / 断点，<br>"
            "点击序列线节点可把魔方传送回该步状态，「立即完成」直接跳到序列末尾<br>"
            "侧栏「旋转序列列表」：保存 / 分组序列，双击载入旋转序列器并关闭列表<br>"
            "空间卡片「记录」：查看时间线、分支、断点，可传送或删除分支<br>"
            "侧栏「置换面板」：显示上一次旋转 / 记录节点 / 序列节点的<br>"
            "棱块、角块换位，以及各块方向值变化<br>"
            "侧栏「魔方状态列表」：保存 / 加载主空间状态，可命名、分组、删除<br>"
            "侧栏「求解器」：求当前魔方的最短解，自动打开下方旋转序列器并填入解法<br>"
            "侧栏「搜索树」：播放 / 暂停 / 上一步 / 下一步，点击节点查看魔方状态；<br>"
            "「跟随节点」会在播放时自动切换迭代树并把当前节点滚动到视野中央<br>"
            "侧栏「动画脚本」：用 turn / wait / reset / speed / layer 等指令<br>"
            "驱动魔方旋转和显示，可校验、播放、暂停、停止<br><br>"
            "<b>图层与空间</b><br>"
            f"{layer_text}<br>"
            "点击卡片：选中并设为主空间；Ctrl+点击：多选（最后选中的为主空间）<br>"
            "红色边框 = 主空间，金色边框 = 其他已选空间<br>"
            "卡片上的「改名」「删除」只作用于该空间；侧栏可新建空间<br>"
            "侧栏「设置」：色盲友好、音效、按键说明、截图 / 录屏保存路径",
        )

    def _on_zoom_slider(self, value: int) -> None:
        self.zoom_label.setText(f"{value}%")
        self.canvas.set_zoom(value / 100.0)

    def _on_speed_slider(self, value: int) -> None:
        self.speed_label.setText(f"{value / 100:.1f}×")
        self.canvas.set_animation_speed(value / 100.0)

    def _on_dim_slider(self, value: int) -> None:
        self.dim_label.setText(f"{value}%")
        alpha = value / 100.0
        for card in self.canvas.cards:
            card.view.set_unselected_opacity(alpha)

    def _apply_material(self, style: str) -> None:
        for card in self.canvas.cards:
            card.view.set_material_style(style)

    def _on_material_changed(self, _index: int) -> None:
        style = self.material_combo.currentData()
        self._apply_material(style)
        self.settings["material"] = style
        try:
            save_settings(self.settings)
        except OSError:
            pass

    def _on_reset_performed(self) -> None:
        self.sounds.play("reset")
        self._clear_permutation()

    def _on_scramble_started(self) -> None:
        self.sounds.play("scramble")

    def _on_card_command(self, card, action: str) -> None:
        """处理空间卡片上的打乱 / 复原 / 保存 / 截图 / 记录 / 录制 / 改名 / 删除。"""
        if action == "rename":
            text, ok = QInputDialog.getText(
                self, "重命名空间", "空间名称：", text=card.name
            )
            if not ok:
                return
            if self.canvas.rename_card(card, text):
                if card is self.canvas.current_card:
                    self._refresh_space_label()
                if (
                    self.timeline_panel is not None
                    and self.timeline_panel.view is card.view
                ):
                    self.timeline_panel.set_view(card.view, card.name)
                self.statusBar().showMessage(
                    f"空间已重命名为：{card.name}", 3000
                )
            else:
                self.statusBar().showMessage(
                    "空间名称不能为空，也不能与其他空间重名", 3000
                )
            return

        if action == "delete":
            # 正在录制这张卡时先停止并保存，避免引用已删除的视图
            if self._recording_card is card:
                self._stop_recording()
            # 删除脚本之外创建的空间不影响正在运行的脚本；
            # 画布的选中变化会同步给执行器，剩余空间继续执行。
            name = card.name
            card_view = card.view
            removed = self.canvas.remove_card(card)
            if removed:
                if (
                    self.timeline_panel is not None
                    and self.timeline_panel.view is card_view
                ):
                    self.timeline_panel.set_view(None)
                    self.timeline_panel.hide()
                self.statusBar().showMessage(f"已删除空间「{name}」", 3000)
            else:
                self.statusBar().showMessage("空间不存在或已被删除", 3000)
            return

        if self.script_runner is not None and self.script_runner.busy:
            self._stop_script()
        self.canvas.make_main(card)
        if action == "scramble":
            card.view.scramble(20)
            card.view.setFocus()
        elif action == "reset":
            card.view.reset_space()
            self._clear_permutation()
            card.view.setFocus()
        elif action == "save_state":
            self.state_list_panel.add_state(
                card.view.sticker_colors(), name=card.name
            )
            self.statusBar().showMessage(
                f"已保存空间「{card.name}」的状态到列表", 4000
            )
        elif action == "screenshot":
            self._capture_space(card)
        elif action == "timeline":
            self._show_timeline(card)
        elif action == "record":
            self._toggle_card_recording(card)

    def _capture_space(self, card=None) -> None:
        """把指定空间（默认主空间）的 3D 魔方画面保存成 PNG。"""
        if card is not None:
            view, name = card.view, card.name
        else:
            if self.view is None:
                return
            view, name = self.view, self.canvas.current_name
        image = view.grabFramebuffer()
        if image.isNull():
            self.statusBar().showMessage("截图失败：画面还没有准备好", 5000)
            return
        folder = self._screenshot_dir
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.statusBar().showMessage(f"截图保存失败：{exc}", 5000)
            return
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = folder / f"空间截图_{_safe_filename(name)}_{stamp}.png"
        if image.save(str(path)):
            self.statusBar().showMessage(f"截图已保存：{path}", 8000)
        else:
            self.statusBar().showMessage("截图保存失败", 5000)

    def _on_zoom_changed(self, zoom: float) -> None:
        value = int(round(zoom * 100))
        self.zoom_label.setText(f"{value}%")
        if self.zoom_slider.value() != value:
            self.zoom_slider.blockSignals(True)
            self.zoom_slider.setValue(value)
            self.zoom_slider.blockSignals(False)

    def _on_theme_changed(self, index: int) -> None:
        key = self.theme_combo.itemData(index)
        if key:
            self._apply_theme(key)

    def _apply_theme(
        self, key: str, announce: bool = True, persist: bool = True
    ) -> None:
        if key not in THEMES:
            key = DEFAULT_THEME_KEY
        theme = apply_to_app(QApplication.instance(), key)
        self.canvas.apply_theme(theme)
        if hasattr(self, "net"):
            self.net.set_theme(theme)
        self._update_palette_buttons(theme)
        if persist:
            self.settings["theme"] = key
            try:
                save_settings(self.settings)
            except OSError:
                pass
        if announce:
            self.statusBar().showMessage(f"已切换主题：{theme.name}", 3000)

    def _update_palette_buttons(self, theme=None) -> None:
        """把填色调色板按钮更新成当前配色（主题 / 色盲模式切换时调用）。"""
        if not hasattr(self, "_palette_group"):
            return
        theme = theme or current_theme()
        for button in self._palette_group.buttons():
            color = Color(self._palette_group.id(button))
            hex_color = COLOR_HEX[color]
            button.setProperty("hex", hex_color)
            button.setStyleSheet(
                f"QPushButton {{ background: {hex_color};"
                f" border: 2px solid {theme.border_soft};"
                f" border-radius: 5px; }}"
                f"QPushButton:checked {{ border: 2px solid"
                f" {theme.accent_strong}; }}"
            )

    def _key_should_forward(self, focus) -> bool:
        """焦点不在文本输入框 / 3D 视图时，把绑定按键交给主窗口处理。"""
        if focus is None:
            return True
        if isinstance(
            focus,
            (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox),
        ):
            return False
        if isinstance(focus, QComboBox) and focus.isEditable():
            return False
        if isinstance(focus, CubeGLWidget):
            return False
        return True

    def eventFilter(self, obj, event) -> bool:
        """应用级按键：记录窗口、搜索树等有焦点时也能直接转动魔方。"""
        if (
            obj is self.canvas
            and event.type() == QEvent.Type.Resize
        ):
            self._place_camera_label()
        if (
            event.type() == QEvent.Type.KeyPress
            and (not self._script_busy() or self._script_paused())
        ):
            app = QApplication.instance()
            if app is not None and (
                app.activeModalWidget() is not None
                or app.activePopupWidget() is not None
            ):
                return super().eventFilter(obj, event)
            focus = QApplication.focusWidget()
            if self._key_should_forward(focus) and not event.isAutoRepeat():
                text = event_key_text(event)
                if text and not is_modifier_only(text):
                    action_id = action_for_key(text)
                    if action_id is not None and self.view is not None:
                        if self.canvas.apply_action_to_selected(action_id):
                            return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:
        """视图没有焦点时也能触发自定义按键。"""
        if not self._script_busy() or self._script_paused():
            focus = QApplication.focusWidget()
            if not isinstance(
                focus,
                (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox),
            ):
                text = event_key_text(event)
                action_id = (
                    action_for_key(text)
                    if text and not is_modifier_only(text)
                    else None
                )
                if action_id is not None and self.view is not None:
                    if self.canvas.apply_action_to_selected(action_id):
                        event.accept()
                        return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        if self._preparing_script:
            self._script_run_token += 1
            self._preparing_script = False
            if self.script_panel is not None:
                self.script_panel.cancel_prepare(notify=False)
        if self.script_runner is not None and self.script_runner.busy:
            self._stop_script()
        if self.solver_panel is not None and self.solver_panel.busy:
            self.statusBar().showMessage("求解进行中，请稍候再关闭", 5000)
            event.ignore()
            return
        if (
            self.search_tree_panel is not None
            and self.search_tree_panel.busy
        ):
            self.statusBar().showMessage("搜索树正在搜索，请稍候再关闭", 5000)
            event.ignore()
            return
        if self.recorder.recording:
            self._stop_recording()
        self._auto_finish_video("关闭程序")
        self.video_preview.hide()
        if self.script_panel is not None:
            self.script_panel.shutdown()
        super().closeEvent(event)
        if event.isAccepted():
            self.closed.emit()

