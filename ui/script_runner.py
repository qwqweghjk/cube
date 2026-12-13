"""动画脚本执行器：在 Qt 主线程里异步执行指令。

不能开线程、也不能用 sleep 阻塞事件循环，否则动画和界面都会停住。
执行器用 QTimer 等待时间，用视图的 turnFinished 信号等待旋转完成。
"""

from __future__ import annotations

import difflib
import time

from PySide6.QtCore import QObject, QTimer, Signal

from core.enums import BlockKind
from core.layout import BLOCK_SLOTS, STICKER_SLOTS
from core.script import Instruction, Program
from core.script.commands import (
    DEFAULT_TEXT_COLOR,
    DEFAULT_TEXT_SIZE,
    text_color_hex,
)

STATE_IDLE = "idle"
STATE_RUNNING = "running"
STATE_PAUSED = "paused"
STATE_ERROR = "error"


class ScriptRunner(QObject):
    """把 Program 逐条作用到当前选中的一组 CubeGLWidget 上。"""

    started = Signal()
    #: 当前指令所在行号（1 起）
    instructionChanged = Signal(int)
    #: (已执行的指令数, 总指令数)
    progress = Signal(int, int)
    finished = Signal()
    failed = Signal(str)
    #: 运行中的非致命警告（例如文本超出空间画面范围）
    warningRaised = Signal(str)
    stateChanged = Signal(str)
    #: 命中断点（行号）
    breakpointHit = Signal(int)
    #: space create 重名（名称, 行号）；脚本已暂停，等待用户处理后继续
    spaceConflict = Signal(str, int)
    #: say 指令：在脚本输出框打印并朗读
    outputRequested = Signal(str)
    #: waitword 指令：等待当前朗读读到指定词或字
    waitWordRequested = Signal(str)
    #: record 指令的提示 / 保存结果
    recordStatus = Signal(str)
    #: 等待状态变化（wait / waitword / read / say 串行），用于刷新「下一步」
    waitStateChanged = Signal()
    #: 跳过等待时要立刻停止当前朗读
    skipOutputRequested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        #: 当前参与脚本执行的视图列表
        self._views: list = []
        #: 空间画布；用于 space 指令
        self._canvas = None
        self._program: Program | None = None
        self._index = 0
        self._state = STATE_IDLE
        self._paused = False
        self._waiting_turns = 0
        self._waiting_symmetry = 0
        self._waiting_camera = 0
        self._waiting_twists = 0
        self._waiting_output = 0
        #: 正在等待 say 读到指定词（waitword）
        self._waiting_word = 0
        #: 当前是否有 say 正在朗读 / 显示
        self._output_busy = False
        #: 当前 say / read 在等上一条朗读结束
        self._waiting_prev_output = 0
        #: 跳过等待时抑制 outputFinished 自动续跑
        self._skipping = False
        #: 语音选择回调：由主窗口接到脚本窗口，返回 (是否成功, 失败原因)
        self._voice_selector = None
        #: 录屏控制器；record 指令通过它开始 / 停止视频
        self._video_recorder = None
        #: 正在执行单条指令（用于避免输出完成信号同步重入 _step）
        self._in_execute = False
        self._wait_timer = QTimer(self)
        self._wait_timer.setSingleShot(True)
        self._wait_timer.timeout.connect(self._on_wait_done)
        self._wait_remaining = 0.0
        self._wait_started = 0.0
        #: 输出框关闭时跳过所有 wait，便于快速跑到断点
        self._skip_waits = False
        #: text 指令的默认字号 / 颜色，由 text style 一次性设置
        self._text_size = DEFAULT_TEXT_SIZE
        self._text_color = text_color_hex(DEFAULT_TEXT_COLOR) or "#FFFFFF"
        self._connected_views: set = set()
        #: 单步模式：每执行完一条指令自动暂停
        self._step_mode = False
        #: 每条指令执行前的快照：(指令下标, [(card, ViewState), ...])
        self._snapshots: list[tuple[int, list]] = []
        #: 断点行号 / 本轮已经命中的断点
        self._breakpoints: set[int] = set()
        self._hit_breakpoints: set[int] = set()
        #: 本脚本创建的空间：{指令下标: 空间卡片}，供单步回退后重放
        self._created_cards: dict[int, object] = {}
        #: 本次运行中由脚本创建的空间卡片
        self._run_cards: list = []
        #: 上次未完成运行留下、下次开始前要清理的空间卡片
        self._leftover_cards: list = []

    # ------------------------------------------------------------------ 查询
    @property
    def state(self) -> str:
        return self._state

    @property
    def busy(self) -> bool:
        return self._state in (STATE_RUNNING, STATE_PAUSED)

    @property
    def program(self) -> Program | None:
        return self._program

    @property
    def next_instruction(self):
        """下一条待执行指令；已经到最后时返回 None。"""
        if self._program is None:
            return None
        if 0 <= self._index < len(self._program.instructions):
            return self._program.instructions[self._index]
        return None

    def set_breakpoints(self, breakpoints) -> None:
        self._breakpoints = set(breakpoints or ())

    def replace_program(
        self,
        program: Program,
        start_line: int,
        start_op: str | None = None,
    ) -> bool:
        """暂停编辑后替换脚本，从对应位置继续。"""
        if not self.busy or self._program is None:
            return False
        instructions = program.instructions
        if not instructions:
            start = 0
        else:
            start = self._locate_start(
                program, start_line, start_op
            )
            if start is None:
                return False
        self._program = program
        self._index = start
        self._snapshots.clear()
        # 保留刚命中的断点，避免继续时在同一行反复暂停。
        self._hit_breakpoints &= {
            item.line for item in instructions
        }
        total = len(instructions)
        self.progress.emit(start, total)
        if start < total:
            self.instructionChanged.emit(instructions[start].line)
        return True

    def _locate_start(
        self,
        program: Program,
        start_line: int,
        start_op: str | None,
    ) -> int | None:
        """把暂停位置映射到新脚本：优先按指令顺序，退回行号。"""
        instructions = program.instructions
        mapped = self._mapped_index(program)
        if mapped is not None and 0 <= mapped < len(instructions):
            return mapped
        for index, item in enumerate(instructions):
            if item.line == start_line and (
                start_op is None or item.op == start_op
            ):
                return index
        for index, item in enumerate(instructions):
            if item.line == start_line:
                return index
        return None

    def _mapped_index(self, program: Program) -> int | None:
        """用最长公共子序列，把旧程序的下一条指令映射到新程序。

        这样在暂停位置前面插入、删除或修改内容后，仍能落到正确的
        下一条指令，而不是靠行号猜。
        """
        old = self._program
        if old is None:
            return None
        matcher = difflib.SequenceMatcher(
            None,
            [item.raw for item in old.instructions],
            [item.raw for item in program.instructions],
            autojunk=False,
        )
        position = self._index
        for tag, old_start, old_end, new_start, new_end in (
            matcher.get_opcodes()
        ):
            if not (old_start <= position < old_end):
                if old_start > position:
                    return new_start
                continue
            if tag == "equal":
                return new_start + (position - old_start)
            if tag == "replace":
                offset = position - old_start
                return min(
                    new_start + offset, max(new_start, new_end - 1)
                )
            return new_end
        return None

    def set_canvas(self, canvas) -> None:
        """设置空间画布；space 指令和选中组同步依赖它。"""
        self._canvas = canvas

    def set_voice_selector(self, selector) -> None:
        """设置语音选择回调；voice 指令通过它操作脚本窗口的语音引擎。"""
        self._voice_selector = selector

    def set_video_recorder(self, recorder) -> None:
        """设置录屏控制器；record 指令通过它操作视频。"""
        self._video_recorder = recorder

    def set_skip_waits(self, skip: bool) -> None:
        """输出框关闭时跳过 wait：正在等待的也立即结束。"""
        self._skip_waits = bool(skip)
        if not self._skip_waits:
            return
        if self._state == STATE_PAUSED:
            self._wait_timer.stop()
            self._wait_remaining = 0.0
            return
        if self._state != STATE_RUNNING or self._paused:
            return
        if not self._wait_timer.isActive() and self._wait_remaining <= 0.0:
            return
        self._wait_timer.stop()
        self._wait_remaining = 0.0
        if self._idle_after_wait():
            self._step()

    def remove_leftover_spaces(self) -> None:
        """清理上次未完成运行创建的空间（开始运行前由主窗口调用）。"""
        self._remove_leftover_spaces()

    def _connect_views(self) -> None:
        for view in self._views:
            if view in self._connected_views:
                continue
            view.turnFinished.connect(self._on_turn_finished)
            view.symmetryFinished.connect(self._on_symmetry_finished)
            view.cameraFinished.connect(self._on_camera_finished)
            view.blockTwistFinished.connect(
                self._on_block_twist_finished
            )
            self._connected_views.add(view)

    def _disconnect_views(self) -> None:
        for view in list(self._connected_views):
            for signal, slot in (
                (view.turnFinished, self._on_turn_finished),
                (view.symmetryFinished, self._on_symmetry_finished),
                (view.cameraFinished, self._on_camera_finished),
                (view.blockTwistFinished, self._on_block_twist_finished),
            ):
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._connected_views.clear()

    def sync_views(self) -> None:
        """把执行目标同步为画布当前选中组。"""
        self._sync_views()

    def _sync_views(self) -> None:
        """space 指令执行后，把执行目标同步为画布当前选中组。"""
        if self._canvas is None:
            return
        views = list(self._canvas.selected_views)
        if views == self._views:
            return
        self._disconnect_views()
        self._views = views
        self._connect_views()

    def _capture_node_states(self) -> list:
        """当前选中组的快照，供上一步恢复。"""
        if self._canvas is not None:
            return [
                (card, card.view.capture_state())
                for card in self._canvas.selected_cards
            ]
        return [(None, view.capture_state()) for view in self._views]

    def _restore_node_states(self, states: list) -> None:
        if self._canvas is not None:
            cards = [card for card, _state in states if card is not None]
            self._canvas.set_selection(cards)
        for card, state in states:
            try:
                view = card.view if card is not None else None
            except RuntimeError:
                continue
            if view is None:
                continue
            try:
                view.restore_state(state)
            except RuntimeError:
                pass
        self._sync_views()

    # ------------------------------------------------------------------ 控制
    def start(
        self,
        views,
        program: Program,
        breakpoints=None,
        step_mode: bool = False,
    ) -> None:
        """开始执行；views 中的每个空间都会收到同一条指令。"""
        if program is None or not program.ok:
            self._fail("脚本还有错误，不能执行")
            return
        if self.busy:
            self.stop()
        # 上次没运行完时脚本创建的空间，重新运行前先清理。
        self._remove_leftover_spaces()

        if not isinstance(views, (list, tuple)):
            views = [views]
        views = [view for view in dict.fromkeys(views) if view is not None]

        self._disconnect_views()
        self._views = list(views)
        self._program = program
        self._index = 0
        self._paused = False
        self._waiting_turns = 0
        self._waiting_symmetry = 0
        self._waiting_camera = 0
        self._waiting_twists = 0
        self._waiting_output = 0
        self._waiting_word = 0
        self._output_busy = False
        self._waiting_prev_output = 0
        self._skipping = False
        self._wait_remaining = 0.0
        self._wait_timer.stop()
        # 每次运行都从默认样式开始，脚本里的 text style 再统一修改。
        self._text_size = DEFAULT_TEXT_SIZE
        self._text_color = text_color_hex(DEFAULT_TEXT_COLOR) or "#FFFFFF"
        self._step_mode = bool(step_mode)
        self._snapshots.clear()
        self._breakpoints = set(breakpoints or ())
        self._hit_breakpoints.clear()
        self._created_cards.clear()
        self._run_cards.clear()

        try:
            for view in self._views:
                view.stop_animations()
            self._connect_views()
        except Exception as exc:
            self._fail(f"无法操作目标空间：{exc}")
            return

        self._set_state(STATE_RUNNING)
        self.started.emit()
        self._step()

    def pause(self) -> None:
        if self._state != STATE_RUNNING:
            return
        self._paused = True
        if self._wait_timer.isActive():
            elapsed = time.monotonic() - self._wait_started
            self._wait_remaining = max(0.0, self._wait_remaining - elapsed)
            self._wait_timer.stop()
        self._set_state(STATE_PAUSED)

    def resume(self) -> None:
        if self._state != STATE_PAUSED:
            return
        self._step_mode = False
        self._paused = False
        self._set_state(STATE_RUNNING)
        if self._skip_waits:
            self._wait_timer.stop()
            self._wait_remaining = 0.0
        if self._wait_remaining > 0.0:
            self._start_wait(self._wait_remaining)
        elif self._idle_after_wait():
            self._step()

    def can_step_back(self) -> bool:
        """暂停后只要没有动画在播，就可以回退。

        朗读、等词和 wait 计时都不再阻止回退；回退时会一起清掉。
        """
        return (
            self._state == STATE_PAUSED
            and self._waiting_turns == 0
            and self._waiting_symmetry == 0
            and self._waiting_camera == 0
            and self._waiting_twists == 0
            and bool(self._snapshots)
        )

    @property
    def can_skip_wait(self) -> bool:
        """运行中是否正处于可跳过的等待（wait / waitword / read / say）。"""
        return self._state == STATE_RUNNING and (
            self._waiting_prev_output > 0
            or self._waiting_output > 0
            or self._waiting_word > 0
            or self._wait_timer.isActive()
        )

    def skip_wait(self) -> bool:
        """跳过当前等待：停止朗读，执行下一条指令后暂停。"""
        if not self.can_skip_wait:
            return False
        stopping_output = bool(
            self._waiting_prev_output
            or self._waiting_output
            or self._waiting_word
            or self._output_busy
        )
        self._skipping = True
        try:
            self._wait_timer.stop()
            self._wait_remaining = 0.0
            self._waiting_prev_output = 0
            self._waiting_output = 0
            self._waiting_word = 0
            if stopping_output:
                self.skipOutputRequested.emit()
            self._output_busy = False
        finally:
            self._skipping = False
        self.waitStateChanged.emit()
        # 「下一步」只执行一条指令就暂停。
        self._step_mode = True
        if self._state == STATE_RUNNING and not self._paused:
            self._step()
        return True

    def step_forward(self) -> None:
        """暂停状态下执行下一条指令（执行完继续暂停）。"""
        if self._state != STATE_PAUSED:
            return
        self._step_mode = True
        self._paused = False
        # 时间等待和朗读等待在「下一步」时直接跳过；动画仍等它播完。
        self._wait_timer.stop()
        self._wait_remaining = 0.0
        self._waiting_output = 0
        self._waiting_word = 0
        self._waiting_prev_output = 0
        self._set_state(STATE_RUNNING)
        if (
            self._waiting_turns
            or self._waiting_symmetry
            or self._waiting_camera
            or self._waiting_twists
        ):
            return
        self._step()

    def step_backward(self) -> bool:
        """恢复上一条指令执行前的完整状态，并把执行位置退回一步。"""
        if not self.can_step_back():
            return False
        # 回退时放弃当前朗读 / 等待；主窗口会同步停止朗读。
        self._wait_timer.stop()
        self._wait_remaining = 0.0
        self._waiting_output = 0
        self._waiting_word = 0
        self._waiting_prev_output = 0
        self._output_busy = False
        self._skipping = False
        index, states = self._snapshots.pop()
        self._restore_node_states(states)
        self._index = index
        if self._program is not None:
            total = len(self._program.instructions)
            self.progress.emit(index, total)
            if 0 <= index < total:
                self.instructionChanged.emit(
                    self._program.instructions[index].line
                )
        self._hit_breakpoints.clear()
        self._paused = True
        self._set_state(STATE_PAUSED)
        self.waitStateChanged.emit()
        return True

    def stop(self) -> None:
        if self._run_cards:
            self._remember_leftover_cards()
        self._run_cards.clear()
        self._wait_timer.stop()
        self._wait_remaining = 0.0
        self._waiting_turns = 0
        self._waiting_symmetry = 0
        self._waiting_camera = 0
        self._waiting_twists = 0
        self._waiting_output = 0
        self._waiting_word = 0
        self._output_busy = False
        self._waiting_prev_output = 0
        self._skipping = False
        self._paused = False
        self._step_mode = False
        self._snapshots.clear()
        self._created_cards.clear()
        views = list(self._views)
        self._disconnect_views()
        self._views = []
        for view in views:
            try:
                view.stop_animations()
            except RuntimeError:
                pass
        self._set_state(STATE_IDLE)
        self.waitStateChanged.emit()

    # ------------------------------------------------------------------ 执行
    def _step(self) -> None:
        try:
            while self._state == STATE_RUNNING and not self._paused:
                if self._program is None:
                    self._finish()
                    return
                total = len(self._program.instructions)
                if self._index >= total:
                    self._finish()
                    return
                instruction = self._program.instructions[self._index]

                if (
                    instruction.line in self._breakpoints
                    and instruction.line not in self._hit_breakpoints
                ):
                    self._hit_breakpoints.add(instruction.line)
                    self.instructionChanged.emit(instruction.line)
                    self._paused = True
                    self._set_state(STATE_PAUSED)
                    self.breakpointHit.emit(instruction.line)
                    return

                if self._has_space_conflict(instruction):
                    return

                # say / read 都要等上一条朗读结束再开始。
                if (
                    instruction.op in ("say", "read")
                    and self._output_busy
                ):
                    self.instructionChanged.emit(instruction.line)
                    self._waiting_prev_output = 1
                    self.waitStateChanged.emit()
                    return

                self._snapshots.append(
                    (self._index, self._capture_node_states())
                )
                self._index += 1
                self.instructionChanged.emit(instruction.line)
                self.progress.emit(self._index, total)
                self._in_execute = True
                try:
                    finished = self._execute(instruction)
                finally:
                    self._in_execute = False
                if not finished:
                    return
                if self._step_mode:
                    self._pause_after_instruction()
                    return
        except Exception as exc:
            self._fail(f"脚本执行失败：{exc}")

    def _has_space_conflict(self, instruction: Instruction) -> bool:
        """创建空间前检查重名；重名则暂停，继续时从同一行重新检查。"""
        if (
            instruction.op != "space"
            or instruction.args[0] != "create"
            or self._canvas is None
        ):
            return False
        name = instruction.args[1]
        card = self._canvas.card_by_name(name)
        if card is None or self._created_cards.get(self._index) is card:
            return False
        self.instructionChanged.emit(instruction.line)
        self._paused = True
        self._set_state(STATE_PAUSED)
        self.spaceConflict.emit(name, instruction.line)
        return True

    def _pause_after_instruction(self) -> None:
        """单步模式：一条指令执行完后暂停。"""
        self._paused = True
        self._set_state(STATE_PAUSED)

    def _execute(self, instruction: Instruction) -> bool:
        """执行一条指令；返回 False 表示需要等待动画或时间。"""
        op = instruction.op
        views = self._views
        if not views and op not in (
            "space",
            "say",
            "read",
            "waitread",
            "waitword",
            "voice",
            "wait",
            "record",
            "text",
        ):
            raise RuntimeError(
                "没有选中的魔方空间，请先用 space select 选中空间"
            )

        if op == "turn":
            moves = instruction.moves
            self._waiting_turns = len(moves) * len(views)
            for view in views:
                for move in moves:
                    view.turn(move)
            return self._waiting_turns == 0

        if op == "wait":
            seconds = float(instruction.args[0])
            if seconds <= 0 or self._skip_waits:
                return True
            self._start_wait(seconds)
            return False

        if op == "say":
            # 不等待朗读结束；需要同步时用 read 或 waitread。
            self.outputRequested.emit(instruction.args[0])
            return True

        if op == "read":
            # 朗读并且等读完再执行下一条。
            self.outputRequested.emit(instruction.args[0])
            if not self._output_busy:
                return True
            self._waiting_output = 1
            self.waitStateChanged.emit()
            return False

        if op == "waitread":
            if not self._output_busy:
                return True
            self._waiting_output = 1
            self.waitStateChanged.emit()
            return False

        if op == "waitword":
            # 没有正在朗读的内容（含输出框已关闭）时直接忽略。
            if not self._output_busy:
                return True
            self._waiting_word = 1
            self.waitWordRequested.emit(instruction.args[0])
            # 词可能已经读到，脚本窗口会同步发出 wordReached。
            self.waitStateChanged.emit()
            return self._waiting_word == 0

        if op == "voice":
            if self._voice_selector is None:
                raise RuntimeError("当前环境不支持选择语音")
            ok, message = self._voice_selector(*instruction.args)
            if not ok:
                raise RuntimeError(message)
            return True

        if op == "reset":
            for view in views:
                view.reset_space()
        elif op == "scramble":
            count = int(instruction.args[0])
            for view in views:
                view.scramble_instant(count)
        elif op == "speed":
            for view in views:
                view.set_animation_speed(float(instruction.args[0]))
        elif op == "layer":
            name, visible = instruction.args
            for view in views:
                view.set_layer_visible(name, bool(visible))
        elif op == "showcube":
            for view in views:
                view.set_show_cube(bool(instruction.args[0]))
        elif op == "opacity":
            for view in views:
                view.set_block_opacity(float(instruction.args[0]))
        elif op in ("rotation", "mirror"):
            symmetry = instruction.args[0]
            waiting = 0
            for view in views:
                if view.apply_symmetry(symmetry):
                    waiting += 1
            self._waiting_symmetry = waiting
            return waiting == 0
        elif op == "flip":
            block_index, turns = instruction.args
            waiting = 0
            for view in views:
                if view.flip_block(int(block_index), int(turns)):
                    waiting += 1
            self._waiting_twists = waiting
            return waiting == 0
        elif op == "camera":
            yaw, pitch, distance, seconds = instruction.args
            waiting = 0
            for view in views:
                if view.animate_camera(
                    float(yaw), float(pitch), float(distance), float(seconds)
                ):
                    waiting += 1
            self._waiting_camera = waiting
            return waiting == 0
        elif op == "orbit":
            dyaw, dpitch, seconds = instruction.args
            waiting = 0
            for view in views:
                if view.animate_orbit(
                    float(dyaw), float(dpitch), float(seconds)
                ):
                    waiting += 1
            self._waiting_camera = waiting
            return waiting == 0
        elif op == "zoom":
            factor, seconds = instruction.args
            waiting = 0
            for view in views:
                if view.animate_zoom(float(factor), float(seconds)):
                    waiting += 1
            self._waiting_camera = waiting
            return waiting == 0
        elif op == "resetview":
            waiting = 0
            for view in views:
                if view.animate_reset_view(float(instruction.args[0])):
                    waiting += 1
            self._waiting_camera = waiting
            return waiting == 0
        elif op == "record":
            if self._video_recorder is None:
                raise RuntimeError("当前环境不支持录制视频")
            action = instruction.args[0]
            if action == "select":
                ok, message = self._video_recorder.add_target(
                    instruction.args[1], instruction.args[2]
                )
            elif action == "clear":
                self._video_recorder.clear_targets()
                ok, message = True, "已清空录制画面"
            elif action == "start":
                ok, message = self._video_recorder.start()
            else:
                filename = (
                    instruction.args[1] if len(instruction.args) > 1 else None
                )
                ok, message = self._video_recorder.stop(filename)
            self.recordStatus.emit(message)
            if not ok:
                raise RuntimeError(message)
        elif op == "space":
            action = instruction.args[0]
            name = instruction.args[1] if len(instruction.args) > 1 else ""
            if self._canvas is None:
                raise RuntimeError("当前环境不支持空间指令")
            if action == "clear":
                self._canvas.deselect_all()
            elif action == "clearall":
                self._canvas.clear_spaces()
            elif action == "create":
                try:
                    self._canvas.add_space(name, select_space=False)
                except ValueError:
                    # 单步回退后重放 create 时，复用本脚本刚创建的空间。
                    card = self._canvas.card_by_name(name)
                    if (
                        card is None
                        or self._created_cards.get(self._index - 1) is not card
                    ):
                        raise RuntimeError(f"空间名称已存在：{name}") from None
                else:
                    card = self._canvas.card_by_name(name)
                    self._created_cards[self._index - 1] = card
                    if card is not None and not any(
                        card is item for item in self._run_cards
                    ):
                        self._run_cards.append(card)
            elif action == "select":
                if not self._canvas.select_by_name(name, additive=True):
                    raise RuntimeError(f"没有找到空间：{name}")
            elif action == "delete":
                if not self._canvas.delete_by_name(name):
                    raise RuntimeError(f"没有找到空间：{name}")
            else:
                if not self._canvas.deselect_by_name(name):
                    raise RuntimeError(
                        f"无法取消选择空间：{name}（不存在、未选中或只剩一个）"
                    )
            self._sync_views()
        elif op in ("centers", "edges", "corners"):
            kind = {
                "centers": BlockKind.CENTER,
                "edges": BlockKind.EDGE,
                "corners": BlockKind.CORNER,
            }[op]
            for view in views:
                view.set_kind_visible(kind, bool(instruction.args[0]))
        elif op == "blocks":
            visible, targets = instruction.args
            cubies = (
                range(len(BLOCK_SLOTS)) if targets is None else targets
            )
            for view in views:
                view.set_cubies_visible(cubies, bool(visible))
        elif op == "stickers":
            visible, targets = instruction.args
            stickers = (
                range(len(STICKER_SLOTS)) if targets is None else targets
            )
            for view in views:
                view.set_stickers_visible(stickers, bool(visible))
        elif op == "select":
            kind, targets = instruction.args
            for view in views:
                if kind == "clear":
                    view.clear_selection(snap=True)
                elif kind == "blocks":
                    cubies = (
                        range(len(BLOCK_SLOTS)) if targets is None else targets
                    )
                    view.set_selected_cubies(cubies)
                else:
                    stickers = (
                        range(len(STICKER_SLOTS))
                        if targets is None
                        else targets
                    )
                    view.set_selected_stickers(stickers)
        elif op == "fill":
            color, targets = instruction.args
            stickers = (
                range(len(STICKER_SLOTS)) if targets is None else targets
            )
            for view in views:
                view.set_sticker_colors_by_id(stickers, color)
        elif op == "text":
            action = instruction.args[0]
            if action == "style":
                _action, size, color = instruction.args
                self._text_size = int(size)
                self._text_color = str(color)
            else:
                if not views:
                    raise RuntimeError(
                        "没有选中的魔方空间，请先用 space select 选中空间"
                    )
                if action == "clear":
                    for view in views:
                        view.clear_space_texts()
                else:
                    _action, x, y, size, color, content = (
                        instruction.args
                    )
                    size = self._text_size if size is None else int(size)
                    color = self._text_color if color is None else color
                    overflow = ""
                    for view in views:
                        message = view.add_space_text(
                            content,
                            None if x is None else float(x),
                            None if y is None else float(y),
                            size,
                            color,
                        )
                        if message:
                            overflow = message
                    if overflow:
                        self.warningRaised.emit(
                            f"第 {instruction.line} 行：{overflow}"
                        )
        elif op == "setview":
            yaw, pitch, distance = instruction.args
            for view in views:
                view.animate_camera(
                    float(yaw), float(pitch), float(distance), 0.0
                )
        elif op == "setzoom":
            for view in views:
                view.animate_zoom(float(instruction.args[0]), 0.0)
        return True

    def _start_wait(self, seconds: float) -> None:
        self._wait_remaining = max(0.0, float(seconds))
        self._wait_started = time.monotonic()
        self._wait_timer.start(max(1, int(round(self._wait_remaining * 1000))))
        self.waitStateChanged.emit()

    def _on_wait_done(self) -> None:
        self._wait_remaining = 0.0
        self.waitStateChanged.emit()
        if self._state == STATE_RUNNING and not self._paused:
            self._continue_or_pause()

    def _continue_or_pause(self) -> None:
        """一条指令的等待结束后：单步模式暂停，普通模式继续。"""
        if self._step_mode:
            self._pause_after_instruction()
        else:
            self._step()

    def _idle_after_wait(self) -> bool:
        """当前没有在等任何动画 / 计时器。"""
        return (
            self._waiting_turns == 0
            and self._waiting_symmetry == 0
            and self._waiting_camera == 0
            and self._waiting_twists == 0
            and self._waiting_output == 0
            and self._waiting_word == 0
            and self._waiting_prev_output == 0
            and not self._wait_timer.isActive()
            and self._wait_remaining <= 0.0
        )

    def _on_output_started(self) -> None:
        self._output_busy = True
        self.waitStateChanged.emit()

    def _on_output_finished(self) -> None:
        self._output_busy = False
        if self._waiting_output > 0:
            self._waiting_output = 0
        # 朗读结束 / 输出框关闭时，等待指定词的指令也一并放行。
        self._waiting_word = 0
        if self._waiting_prev_output > 0:
            self._waiting_prev_output = 0
        self.waitStateChanged.emit()
        # 跳过等待时由 skip_wait 统一继续，避免重入。
        if self._skipping:
            return
        # 同步完成时由 _execute 的返回值继续，不能让 _step 重入。
        if self._in_execute:
            return
        if (
            self._state == STATE_RUNNING
            and not self._paused
            and self._idle_after_wait()
        ):
            self._continue_or_pause()

    def _on_word_reached(self) -> None:
        """waitword：当前朗读已经读到指定词，可以继续。"""
        if self._waiting_word > 0:
            self._waiting_word = 0
        self.waitStateChanged.emit()
        if self._in_execute:
            return
        if (
            self._state == STATE_RUNNING
            and not self._paused
            and self._idle_after_wait()
        ):
            self._continue_or_pause()

    def _on_turn_finished(self) -> None:
        if self._state not in (STATE_RUNNING, STATE_PAUSED):
            return
        if self._waiting_turns > 0:
            self._waiting_turns -= 1
        if (
            self._idle_after_wait()
            and self._state == STATE_RUNNING
            and not self._paused
        ):
            self._continue_or_pause()

    def _on_symmetry_finished(self) -> None:
        if self._state not in (STATE_RUNNING, STATE_PAUSED):
            return
        if self._waiting_symmetry > 0:
            self._waiting_symmetry -= 1
        if (
            self._idle_after_wait()
            and self._state == STATE_RUNNING
            and not self._paused
        ):
            self._continue_or_pause()

    def _on_camera_finished(self) -> None:
        if self._state not in (STATE_RUNNING, STATE_PAUSED):
            return
        if self._waiting_camera > 0:
            self._waiting_camera -= 1
        if (
            self._idle_after_wait()
            and self._state == STATE_RUNNING
            and not self._paused
        ):
            self._continue_or_pause()

    def _on_block_twist_finished(self) -> None:
        if self._state not in (STATE_RUNNING, STATE_PAUSED):
            return
        if self._waiting_twists > 0:
            self._waiting_twists -= 1
        if (
            self._idle_after_wait()
            and self._state == STATE_RUNNING
            and not self._paused
        ):
            self._continue_or_pause()

    # ------------------------------------------------------------------ 收尾
    def _finish(self) -> None:
        self._wait_timer.stop()
        self._wait_remaining = 0.0
        self._waiting_turns = 0
        self._waiting_symmetry = 0
        self._waiting_camera = 0
        self._waiting_twists = 0
        self._waiting_output = 0
        self._waiting_word = 0
        self._output_busy = False
        self._waiting_prev_output = 0
        self._skipping = False
        self._paused = False
        self._step_mode = False
        self._snapshots.clear()
        self._created_cards.clear()
        # 正常播放完成：脚本创建的空间留给用户，不再自动清理。
        self._run_cards.clear()
        self._leftover_cards.clear()
        self._disconnect_views()
        self._views = []
        self._set_state(STATE_IDLE)
        self.waitStateChanged.emit()
        self.finished.emit()

    def _fail(self, message: str) -> None:
        if self._run_cards:
            self._remember_leftover_cards()
        self._run_cards.clear()
        self._wait_timer.stop()
        self._wait_remaining = 0.0
        self._waiting_turns = 0
        self._waiting_symmetry = 0
        self._waiting_camera = 0
        self._waiting_twists = 0
        self._waiting_output = 0
        self._waiting_word = 0
        self._output_busy = False
        self._waiting_prev_output = 0
        self._skipping = False
        self._paused = False
        self._step_mode = False
        self._snapshots.clear()
        self._created_cards.clear()
        views = list(self._views)
        self._disconnect_views()
        self._views = []
        for view in views:
            try:
                view.stop_animations()
            except RuntimeError:
                pass
        self._set_state(STATE_ERROR)
        self.waitStateChanged.emit()
        self.failed.emit(message)

    # ------------------------------------------------------------------ 空间清理
    def _alive_run_cards(self) -> list:
        """本次运行创建、现在仍在画布上的空间卡片。"""
        if self._canvas is None:
            return []
        cards = list(self._canvas.cards)
        alive = []
        for card in self._run_cards:
            try:
                if any(card is item for item in cards):
                    alive.append(card)
            except RuntimeError:
                continue
        return alive

    def _remember_leftover_cards(self) -> None:
        """记录未完成运行留下的脚本空间，下次开始时清理。"""
        self._leftover_cards = self._alive_run_cards()

    def _remove_leftover_spaces(self) -> None:
        """删除上次未完成运行创建的脚本空间（只按对象身份删）。"""
        if not self._leftover_cards:
            return
        if self._canvas is not None:
            for card in list(self._leftover_cards):
                try:
                    if any(
                        card is item for item in self._canvas.cards
                    ):
                        self._canvas.remove_card(card)
                except (RuntimeError, TypeError):
                    continue
        self._leftover_cards.clear()

    def _set_state(self, state: str) -> None:
        if self._state == state:
            return
        self._state = state
        self.stateChanged.emit(state)
