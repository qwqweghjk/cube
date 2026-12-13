"""动画脚本窗口：编辑、校验、播放 / 暂停 / 停止、指令说明。"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QProcess,
    QRect,
    QSize,
    QStringListModel,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
    QShortcut,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtTextToSpeech import QTextToSpeech
from PySide6.QtWidgets import (
    QCheckBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.script import (
    Program,
    ScriptError,
    command_help_text,
    parse_program,
)
from render.text_layout import wrap_lines
from ui.app_settings import APP_ROOT
from ui.script_complete import completion_candidates, completion_prefix
from ui.edge_voice import (
    EDGE_VOICES,
    edge_available,
    edge_cache_path,
)
from ui.offline_voice import (
    OFFLINE_VOICES,
    OfflineTtsWorker,
    offline_available,
    offline_cache_path,
    offline_text_supported,
)
from ui.theme import current as current_theme

#: 朗读停顿明显的标点，估算进度时加权
_PAUSE_CHARS = "，。！？；：、,.!?;:…—\n"


def _text_weight(text: str) -> float:
    """估算朗读进度用的文本权重：标点额外算作一段停顿。"""
    total = 0.0
    for char in text:
        if char.isspace():
            continue
        total += 1.0
        if char in _PAUSE_CHARS:
            total += 1.5
    return total


def collect_speech_texts(program) -> tuple[list[str], bool]:
    """收集脚本里需要朗读的文本（去重）；有 voice 指令时返回提示标志。"""
    texts: list[str] = []
    seen: set[str] = set()
    has_voice = False
    if program is None:
        return texts, has_voice
    for instruction in program.instructions:
        if instruction.op == "voice":
            has_voice = True
            continue
        if instruction.op not in ("say", "read"):
            continue
        text = (instruction.args[0] or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        texts.append(text)
    return texts, has_voice


class _LineNumberArea(QWidget):
    """编辑器左侧的行号栏。"""

    def __init__(self, editor: "ScriptEditor") -> None:
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:
        self._editor.line_number_area_paint_event(event)


class ScriptEditor(QPlainTextEdit):
    """带行号的脚本编辑框。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.line_number_area = _LineNumberArea(self)
        self.blockCountChanged.connect(self.update_line_number_area_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.update_line_number_area_width()
        #: 由脚本窗口提供候选列表；返回空列表时不弹提示
        self._candidate_provider = None
        self._completion_model = QStringListModel(self)
        self._completer = QCompleter(self._completion_model, self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(
            QCompleter.CompletionMode.PopupCompletion
        )
        self._completer.setCaseSensitivity(
            Qt.CaseSensitivity.CaseInsensitive
        )
        self._completer.setWrapAround(False)
        self._completer.activated.connect(self._insert_completion)

    def set_candidate_provider(self, provider) -> None:
        """provider(光标前文本) -> 候选补全列表。"""
        self._candidate_provider = provider

    def _line_prefix(self) -> str:
        cursor = self.textCursor()
        return cursor.block().text()[: cursor.positionInBlock()]

    def _insert_completion(self, text: str) -> None:
        if not text:
            return
        cursor = self.textCursor()
        prefix = completion_prefix(self._line_prefix())
        if prefix:
            cursor.movePosition(
                QTextCursor.MoveOperation.Left,
                QTextCursor.MoveMode.KeepAnchor,
                len(prefix),
            )
        cursor.insertText(text)
        self.setTextCursor(cursor)

    def _update_completion(self, force: bool = False) -> None:
        """刷新补全弹窗；force=True 时 Ctrl+空格也能手动呼出。"""
        provider = self._candidate_provider
        completer = self._completer
        if provider is None:
            return
        popup = completer.popup()
        if self.textCursor().hasSelection():
            popup.hide()
            return
        line_prefix = self._line_prefix()
        if line_prefix.lstrip().startswith("#"):
            popup.hide()
            return
        candidates = provider(line_prefix)
        if not candidates:
            popup.hide()
            return
        prefix = completion_prefix(line_prefix)
        if (
            not force
            and not prefix
            and not line_prefix.endswith((" ", "\t"))
        ):
            popup.hide()
            return
        self._completion_model.setStringList(candidates)
        completer.setCompletionPrefix(prefix)
        if completer.completionCount() == 0:
            popup.hide()
            return
        popup.setCurrentIndex(completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(260)
        completer.complete(rect)

    def keyPressEvent(self, event) -> None:
        popup = self._completer.popup()
        if popup.isVisible():
            key = event.key()
            if key == Qt.Key.Key_Escape:
                popup.hide()
                return
            model = self._completer.completionModel()
            count = model.rowCount()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and count:
                row = popup.currentIndex().row()
                step = 1 if key == Qt.Key.Key_Down else -1
                popup.setCurrentIndex(
                    model.index((row + step) % count, 0)
                )
                return
            if key in (
                Qt.Key.Key_Return,
                Qt.Key.Key_Enter,
                Qt.Key.Key_Tab,
            ):
                index = popup.currentIndex()
                if index.isValid():
                    self._insert_completion(index.data())
                popup.hide()
                return
        if (
            event.key() == Qt.Key.Key_Space
            and event.modifiers()
            & Qt.KeyboardModifier.ControlModifier
        ):
            self._update_completion(force=True)
            return
        super().keyPressEvent(event)
        self._update_completion()

    def line_number_area_width(self) -> int:
        digits = len(str(max(1, self.blockCount())))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def update_line_number_area_width(self, _count: int = 0) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def update_line_number_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(
                0, rect.y(), self.line_number_area.width(), rect.height()
            )
        if rect.contains(self.viewport().rect()):
            self.update_line_number_area_width()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        area = self.contentsRect()
        self.line_number_area.setGeometry(
            QRect(area.left(), area.top(), self.line_number_area_width(), area.height())
        )

    def line_number_area_paint_event(self, event) -> None:
        theme = current_theme()
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), QColor(theme.input_bg))
        painter.setPen(QColor(theme.dim))
        painter.setFont(self.font())

        block = self.firstVisibleBlock()
        number = block.blockNumber() + 1
        top = round(
            self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        )
        bottom = top + round(self.blockBoundingRect(block).height())
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(
                    0,
                    top,
                    self.line_number_area.width() - 6,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight,
                    str(number),
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            number += 1
        painter.end()


class ScriptPanel(QDialog):
    """非模态脚本编辑器；实际执行交给主窗口的 ScriptRunner。"""

    runRequested = Signal(object)
    pauseRequested = Signal()
    resumeRequested = Signal()
    stopRequested = Signal()
    stepForwardRequested = Signal()
    stepBackwardRequested = Signal()
    #: 录制预览开关
    previewToggled = Signal(bool)
    #: 输出框显示 / 关闭；关闭时脚本跳过所有 wait
    outputVisibilityChanged = Signal(bool)
    #: 是否把 say / read 的文字打印到输出框（关闭后仍然朗读）
    printOutputChanged = Signal(bool)
    #: say 指令开始输出 / 朗读
    outputStarted = Signal()
    #: say 指令的输出 / 朗读结束
    outputFinished = Signal()
    #: waitword 等待的词已经读到
    wordReached = Signal()
    #: (请求编号, 文本, 说话人, 输出路径) 交给离线合成线程
    offlineRequested = Signal(int, str, int, str)
    #: (请求编号, 文本, 说话人, 临时路径, 最终路径) 预合成到缓存
    offlinePrefetchRequested = Signal(int, str, int, str, str)

    def __init__(
        self,
        parent: QWidget | None = None,
        default_dir: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("动画脚本")
        self.setModal(False)
        self.resize(800, 760)
        self._path: Path | None = None
        self._running = False
        self._paused = False
        self._current_line = 0
        #: 录制结束的保存提示；脚本收尾时保留在状态栏
        self._record_status = ""
        self._breakpoints: set[int] = set()
        self._output_active = False
        #: 防止 set_output_visible 和按钮 toggled 互相递归、重复发信号
        self._output_toggle_guard = False
        #: 是否把 say / read 的文字打印到输出框
        self._print_output = True
        self._speech_started = False
        self._output_text = ""
        #: 暂停时停下的朗读文本，继续时重读
        self._paused_output_text = ""
        #: waitword 目标词、它在文本里的起始下标和目标进度比例
        self._word_target = ""
        self._word_index = -1
        self._word_fraction = 1.0
        #: 本地系统语音当前读到的字符位置（sayingWord 回调）
        self._spoken_end = -1
        self._speech_started_at = 0.0
        self._tts = None
        self._default_voice = None
        #: 当前选中的本地音色；每次朗读前重新应用，避免中英文换声
        self._local_voice = None
        self._voice_mode = "local"
        self._online_voice = None
        self._offline_voice = None
        self._speech_token = 0
        self._edge_proc = None
        self._online_pending = False
        self._offline_pending = False
        self._offline_final = None
        self._offline_thread = None
        self._offline_worker = None
        self._playing_online = False
        self._player = None
        self._audio_output = None
        self._output_watchdog = QTimer(self)
        self._output_watchdog.setSingleShot(True)
        self._output_watchdog.timeout.connect(self._on_output_watchdog)
        #: 轮询朗读进度，判断 waitword 是否读到目标词
        self._word_timer = QTimer(self)
        self._word_timer.setInterval(60)
        self._word_timer.timeout.connect(self._check_word_progress)
        #: 编辑后稍等片刻再解析，避免每个按键都跑一遍校验
        self._validate_timer = QTimer(self)
        self._validate_timer.setSingleShot(True)
        self._validate_timer.setInterval(250)
        self._validate_timer.timeout.connect(self._validate)
        self._online_timer = QTimer(self)
        self._online_timer.setSingleShot(True)
        self._online_timer.timeout.connect(self._on_online_timeout)
        #: 语音预合成状态
        self._preparing = False
        self._prepare_token = 0
        self._prepare_callback = None
        self._prepare_texts: list[str] = []
        self._prepare_index = 0
        self._prepare_total = 0
        self._prepared_count = 0
        self._prepare_errors: list[str] = []
        self._prepare_proc = None
        self._prepare_tmp: Path | None = None
        self._prepare_timer = QTimer(self)
        self._prepare_timer.setSingleShot(True)
        self._prepare_timer.timeout.connect(self._on_prepare_timeout)
        self._default_dir_path = (
            Path(default_dir) if default_dir is not None else APP_ROOT / "scripts"
        )
        self._auto_save_path = self._default_dir_path / "自动保存.cube"
        #: 上次打开的脚本路径，重启后优先恢复原文件
        self._recent_path_file = self._default_dir_path / "上次脚本.txt"
        #: 上次选中的语音包，重启后自动恢复
        self._voice_file = self._default_dir_path / "语音包.json"
        #: 空间名提示：由主窗口接到画布里的空间列表
        self._space_name_provider = None
        #: 空间尺寸提示：用于检查文本是否越界
        self._space_size_provider = None
        self._build_ui()
        self.editor.set_candidate_provider(self._completion_candidates)
        self._init_speech()
        self._init_player()
        self._init_offline()
        self._load_voice_choice()
        self.save_shortcut = QShortcut(
            QKeySequence.StandardKey.Save, self
        )
        self.save_shortcut.activated.connect(self._save_file)
        self.editor.textChanged.connect(self._on_editor_changed)
        self.editor.installEventFilter(self)
        self._load_auto_script()

    # ------------------------------------------------------------------ 界面
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.target_label = QLabel("目标空间：—")
        self.target_label.setObjectName("spaceName")
        top.addWidget(self.target_label, 1)
        self.help_btn = QPushButton("指令说明")
        self.help_btn.clicked.connect(lambda _checked=False: self._show_help())
        top.addWidget(self.help_btn)
        self.new_btn = QPushButton("新建")
        self.new_btn.setToolTip("新建空白动画脚本")
        self.new_btn.clicked.connect(lambda _checked=False: self._new_file())
        top.addWidget(self.new_btn)
        self.open_btn = QPushButton("打开文件")
        self.open_btn.clicked.connect(lambda _checked=False: self._open_file())
        top.addWidget(self.open_btn)
        self.save_btn = QPushButton("保存文件")
        self.save_btn.setToolTip("保存当前脚本（Ctrl+S）")
        self.save_btn.clicked.connect(lambda _checked=False: self._save_file())
        top.addWidget(self.save_btn)
        self.output_btn = QPushButton("输出框")
        self.output_btn.setCheckable(True)
        self.output_btn.setChecked(True)
        self.output_btn.setToolTip("显示或隐藏脚本输出框")
        self.output_btn.toggled.connect(self.set_output_visible)
        top.addWidget(self.output_btn)
        self.preview_btn = QPushButton("录制预览")
        self.preview_btn.setCheckable(True)
        self.preview_btn.setChecked(True)
        self.preview_btn.setToolTip(
            "录制视频时弹出置顶窗口，实时查看最终合成画面"
        )
        self.preview_btn.toggled.connect(self.previewToggled.emit)
        top.addWidget(self.preview_btn)
        self.voice_btn = QPushButton("语音包")
        self.voice_btn.setToolTip("点击选择朗读语音")
        self.voice_btn.clicked.connect(
            lambda _checked=False: self._choose_voice()
        )
        top.addWidget(self.voice_btn)
        self.follow_view_btn = QPushButton("视角跟随")
        self.follow_view_btn.setCheckable(True)
        self.follow_view_btn.setChecked(True)
        self.follow_view_btn.setToolTip(
            "开启后，运行时自动把当前执行行滚动到编辑框中间"
        )
        self.follow_view_btn.toggled.connect(self._on_follow_view_toggled)
        top.addWidget(self.follow_view_btn)
        layout.addLayout(top)

        hint = QLabel(
            "一行一条指令，# 开头为注释；完整指令、参数、宏和语音用法见"
            "「指令说明」。关闭窗口会自动保存。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.editor = ScriptEditor()
        self.editor.setFont(QFont("Consolas", 10))
        self.editor.update_line_number_area_width()
        self.editor.setPlaceholderText("在这里编写动画脚本…")
        layout.addWidget(self.editor, 1)

        controls = QHBoxLayout()
        controls.setSpacing(6)
        self.step_back_btn = QPushButton("上一步")
        self.step_back_btn.setToolTip("恢复上一条指令执行前的状态")
        self.step_back_btn.clicked.connect(
            lambda _checked=False: self.stepBackwardRequested.emit()
        )
        self.step_back_btn.setEnabled(False)
        controls.addWidget(self.step_back_btn)
        self.step_fwd_btn = QPushButton("下一步")
        self.step_fwd_btn.setToolTip("单步执行下一条指令，执行完暂停")
        self.step_fwd_btn.clicked.connect(
            lambda _checked=False: self.stepForwardRequested.emit()
        )
        controls.addWidget(self.step_fwd_btn)
        self.breakpoint_btn = QPushButton("断点")
        self.breakpoint_btn.setToolTip("给光标所在指令行设置 / 取消断点")
        self.breakpoint_btn.clicked.connect(self._toggle_breakpoint)
        controls.addWidget(self.breakpoint_btn)
        self.play_btn = QPushButton("播放")
        self.play_btn.clicked.connect(lambda _checked=False: self._play())
        controls.addWidget(self.play_btn)
        self.pause_btn = QPushButton("暂停")
        self.pause_btn.clicked.connect(lambda _checked=False: self._toggle_pause())
        self.pause_btn.setEnabled(False)
        controls.addWidget(self.pause_btn)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.clicked.connect(lambda _checked=False: self.stopRequested.emit())
        self.stop_btn.setEnabled(False)
        controls.addWidget(self.stop_btn)
        self.progress_label = QLabel("— / —")
        self.progress_label.setObjectName("hint")
        controls.addWidget(self.progress_label)
        controls.addStretch(1)
        self.status_label = QLabel("边编辑边校验，点「播放」开始")
        self.status_label.setObjectName("status")
        controls.addWidget(self.status_label)
        layout.addLayout(controls)

        self.output_box = QWidget(self)
        output_layout = QVBoxLayout(self.output_box)
        output_layout.setContentsMargins(0, 0, 0, 0)
        output_layout.setSpacing(4)
        output_head = QHBoxLayout()
        output_title = QLabel("脚本输出")
        output_head.addWidget(output_title)
        self.print_check = QCheckBox("打印文字")
        self.print_check.setChecked(True)
        self.print_check.setToolTip(
            "取消勾选后，say / read 只朗读，不在输出框打印，"
            "录屏字幕也不显示"
        )
        self.print_check.toggled.connect(self._on_print_check_toggled)
        output_head.addWidget(self.print_check)
        output_head.addStretch(1)
        self.output_close_btn = QPushButton("关闭")
        self.output_close_btn.setToolTip(
            "关闭脚本输出框；关闭后 say 指令不打印也不朗读"
        )
        self.output_close_btn.clicked.connect(
            lambda _checked=False: self.set_output_visible(False)
        )
        output_head.addWidget(self.output_close_btn)
        output_layout.addLayout(output_head)
        self.output_view = QPlainTextEdit()
        self.output_view.setReadOnly(True)
        self.output_view.setFont(QFont("Consolas", 10))
        self.output_view.setFixedHeight(80)
        self.output_view.setPlaceholderText("say 指令的输出会显示在这里")
        output_layout.addWidget(self.output_view)
        layout.addWidget(self.output_box)

        self.error_view = QPlainTextEdit()
        self.error_view.setReadOnly(True)
        self.error_view.setFont(QFont("Consolas", 9))
        self.error_view.setFixedHeight(90)
        self.error_view.setPlaceholderText(
            "脚本有错误时会实时显示在这里"
        )
        layout.addWidget(self.error_view)

    # ------------------------------------------------------------------ 外部
    def set_space_name_provider(self, provider) -> None:
        """provider() -> 画布里已有的空间名，用于 space / record 补全。"""
        self._space_name_provider = provider

    def set_space_size_provider(self, provider) -> None:
        """provider() -> 选中空间的 (宽, 高)，用于文本越界警告。"""
        self._space_size_provider = provider

    def show_warning(self, message: str) -> None:
        """把运行中的非致命警告追加到错误框。"""
        text = (message or "").strip()
        if not text:
            return
        line = f"警告：{text}"
        current = self.error_view.toPlainText().strip()
        if line in current:
            return
        self.error_view.setPlainText(
            f"{current}\n{line}" if current else line
        )
        self.status_label.setText(f"运行警告：{text}")

    def _text_overflow_warnings(self, program: Program) -> list:
        """按当前选中空间尺寸检查 text 指令是否会越界。"""
        provider = self._space_size_provider
        if provider is None:
            return []
        try:
            sizes = [
                (int(width), int(height))
                for width, height in provider()
                if width > 1 and height > 1
            ]
        except Exception:
            return []
        if not sizes:
            return []
        warnings = []
        seen = set()
        default_size = 24
        for instruction in program.instructions:
            if instruction.op != "text":
                continue
            args = instruction.args
            if args[0] == "style":
                default_size = int(args[1])
                continue
            if args[0] != "add" or instruction.line in seen:
                continue
            _action, x, y, size, _color, content = args
            if x is None or y is None:
                # 自动排版的文本在运行时按实际空间检查。
                continue
            size = default_size if size is None else int(size)
            font = QFont("Segoe UI")
            font.setPixelSize(max(4, size))
            metrics = QFontMetrics(font)
            for width, height in sizes:
                margin = max(4.0, min(width, height) * 0.02)
                left = x / 100.0 * width
                top = y / 100.0 * height
                max_width = max(1.0, width - margin - left)
                lines = wrap_lines(content, font, max_width)
                text_width = max(
                    (
                        metrics.horizontalAdvance(line)
                        for line in lines
                    ),
                    default=0,
                )
                text_height = metrics.height() * max(1, len(lines))
                if (
                    left + text_width > width - margin + 0.5
                    or top + text_height > height - margin + 0.5
                ):
                    warnings.append(
                        ScriptError(
                            instruction.line,
                            "文本超出空间画面范围，可能显示不全",
                        )
                    )
                    seen.add(instruction.line)
                    break
        return warnings

    def _completion_candidates(self, line_prefix: str) -> list[str]:
        macros = re.findall(
            r"(?m)^\s*def\s+([^\s=；;]+)",
            self.editor.toPlainText(),
        )
        names = []
        if self._space_name_provider is not None:
            try:
                names = list(self._space_name_provider())
            except Exception:
                names = []
        return completion_candidates(line_prefix, names, macros)

    def set_target_name(self, name: str) -> None:
        self.target_label.setText(f"目标空间：{name or '—'}")

    def set_target_names(self, names) -> None:
        """显示脚本当前要操作的所有空间。"""
        text = " + ".join(name for name in names if name)
        self.target_label.setText(f"目标空间：{text or '—'}")

    # ------------------------------------------------------------------ 脚本输出
    def _init_speech(self) -> None:
        try:
            self._tts = QTextToSpeech(self)
            self._tts.stateChanged.connect(self._on_speech_state)
            self._tts.errorOccurred.connect(self._on_speech_error)
            # Qt 6.6+ 才有逐词回调；没有时 waitword 退回按时间估算。
            saying_word = getattr(self._tts, "sayingWord", None)
            if saying_word is not None:
                saying_word.connect(self._on_saying_word)
            self._default_voice = self._tts.voice()
            self._local_voice = self._default_voice
        except Exception:
            self._tts = None
            self._default_voice = None
            self._local_voice = None

    def _init_player(self) -> None:
        """网络语音生成的 MP3 用 QtMultimedia 播放。"""
        try:
            self._player = QMediaPlayer(self)
            self._audio_output = QAudioOutput(self)
            self._player.setAudioOutput(self._audio_output)
            self._player.mediaStatusChanged.connect(self._on_media_status)
            self._player.errorOccurred.connect(self._on_player_error)
        except Exception:
            self._player = None
            self._audio_output = None

    def _init_offline(self) -> None:
        self._offline_thread = QThread(self)
        self._offline_worker = OfflineTtsWorker()
        self._offline_worker.moveToThread(self._offline_thread)
        self.offlineRequested.connect(self._offline_worker.synthesize)
        self.offlinePrefetchRequested.connect(
            self._offline_worker.prefetch
        )
        self._offline_worker.done.connect(self._on_offline_done)
        self._offline_worker.failed.connect(self._on_offline_failed)
        self._offline_worker.prefetchDone.connect(
            self._on_prefetch_done
        )
        self._offline_worker.prefetchFailed.connect(
            self._on_prefetch_failed
        )
        self._offline_thread.finished.connect(
            self._offline_worker.deleteLater
        )
        self._offline_thread.start()

    # ------------------------------------------------------------------ 语音预合成
    def prepare_program(self, program, callback) -> bool:
        """开始前预合成 say / read 语音；返回是否异步进行。

        callback(是否继续, 提示文字) 只调用一次。
        """
        self.cancel_prepare(notify=False)
        texts, has_voice = collect_speech_texts(program)
        if not texts or not self.output_btn.isChecked():
            callback(True, "")
            return False
        if has_voice:
            callback(True, "脚本包含 voice 指令，跳过语音预合成")
            return False
        if self._voice_mode == "local":
            callback(True, "本地语音为实时合成，跳过预合成")
            return False
        if self._voice_mode == "edge":
            if self._online_voice is None or not edge_available():
                callback(True, "网络语音不可用，跳过语音预合成")
                return False
        elif self._voice_mode == "offline":
            if self._offline_voice is None or not offline_available():
                callback(True, "离线语音不可用，跳过语音预合成")
                return False
        else:
            callback(True, "未知语音模式，跳过语音预合成")
            return False

        self._prepare_token += 1
        self._prepare_callback = callback
        self._prepare_texts = texts
        self._prepare_index = 0
        self._prepare_total = len(texts)
        self._prepared_count = 0
        self._prepare_errors = []
        self.set_preparing(True)
        self.status_label.setText(
            f"正在预合成语音 0/{len(texts)}…"
        )
        self._prepare_next(self._prepare_token)
        return True

    def _prepare_next(self, token: int) -> None:
        if token != self._prepare_token:
            return
        while self._prepare_index < len(self._prepare_texts):
            text = self._prepare_texts[self._prepare_index]
            self._prepare_index += 1
            self.status_label.setText(
                f"正在预合成语音 {self._prepare_index}/{self._prepare_total}…"
            )
            if self._voice_mode == "edge":
                voice_id = self._online_voice[1]
                final = edge_cache_path(voice_id, text)
                if final.exists() and final.stat().st_size > 0:
                    self._prepared_count += 1
                    continue
                self._prepare_edge(token, text, voice_id, final)
                return
            speaker = self._offline_voice[1]
            if not offline_text_supported(text):
                self._prepare_errors.append("纯英文跳过")
                continue
            final = offline_cache_path(speaker, text)
            if final.exists() and final.stat().st_size > 0:
                self._prepared_count += 1
                continue
            self._prepare_offline(token, text, speaker, final)
            return
        self._finish_prepare(token)

    def _prepare_edge(
        self, token: int, text: str, voice_id: str, final: Path
    ) -> None:
        try:
            final.parent.mkdir(parents=True, exist_ok=True)
            tmp = final.with_name(
                f"{final.stem}.prepare{token}.part.mp3"
            )
            proc = QProcess(self)
        except OSError as exc:
            self._prepare_errors.append(str(exc))
            self._prepare_next(token)
            return
        self._prepare_proc = proc
        self._prepare_tmp = tmp
        proc.finished.connect(
            lambda code, _status: self._on_prepare_edge_done(
                token, code, tmp, final, proc
            )
        )
        proc.errorOccurred.connect(
            lambda _error: self._on_prepare_edge_error(token, proc)
        )
        proc.start(
            sys.executable,
            [
                "-m",
                "edge_tts",
                "--voice",
                voice_id,
                "--text",
                text,
                "--write-media",
                str(tmp),
            ],
        )
        self._prepare_timer.start(30000)

    def _on_prepare_edge_done(
        self, token, code, tmp: Path, final: Path, proc
    ) -> None:
        proc.deleteLater()
        if token != self._prepare_token or proc is not self._prepare_proc:
            tmp.unlink(missing_ok=True)
            return
        self._prepare_timer.stop()
        self._prepare_proc = None
        self._prepare_tmp = None
        if code == 0 and tmp.exists() and tmp.stat().st_size > 0:
            try:
                os.replace(tmp, final)
                self._prepared_count += 1
            except OSError as exc:
                self._prepare_errors.append(str(exc))
                tmp.unlink(missing_ok=True)
        else:
            self._prepare_errors.append("网络语音预合成失败")
            tmp.unlink(missing_ok=True)
        self._prepare_next(token)

    def _on_prepare_edge_error(self, token, proc) -> None:
        if token != self._prepare_token or proc is not self._prepare_proc:
            return
        self._prepare_timer.stop()
        self._prepare_proc = None
        tmp = self._prepare_tmp
        self._prepare_tmp = None
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        try:
            proc.finished.disconnect()
            proc.errorOccurred.disconnect()
        except (RuntimeError, TypeError):
            pass
        try:
            if proc.state() != QProcess.ProcessState.NotRunning:
                proc.kill()
        except RuntimeError:
            pass
        proc.deleteLater()
        self._prepare_errors.append("网络语音预合成启动失败")
        self._prepare_next(token)

    def _on_prepare_timeout(self) -> None:
        proc = self._prepare_proc
        token = self._prepare_token
        if proc is None:
            return
        self._prepare_proc = None
        tmp = self._prepare_tmp
        self._prepare_tmp = None
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        try:
            proc.finished.disconnect()
            proc.errorOccurred.disconnect()
        except (RuntimeError, TypeError):
            pass
        try:
            if proc.state() != QProcess.ProcessState.NotRunning:
                proc.kill()
        except RuntimeError:
            pass
        proc.deleteLater()
        self._prepare_errors.append("网络语音预合成超时")
        self._prepare_next(token)

    def _prepare_offline(
        self, token: int, text: str, speaker: int, final: Path
    ) -> None:
        try:
            final.parent.mkdir(parents=True, exist_ok=True)
            tmp = final.with_name(
                f"{final.stem}.prepare{token}.part.wav"
            )
        except OSError as exc:
            self._prepare_errors.append(str(exc))
            self._prepare_next(token)
            return
        self._prepare_tmp = tmp
        self.offlinePrefetchRequested.emit(
            token, text, speaker, str(tmp), str(final)
        )

    def _on_prefetch_done(self, token: int) -> None:
        if token != self._prepare_token:
            return
        self._prepared_count += 1
        self._prepare_tmp = None
        self._prepare_next(token)

    def _on_prefetch_failed(self, token: int, message: str) -> None:
        if token != self._prepare_token:
            return
        self._prepare_errors.append(message)
        self._prepare_tmp = None
        self._prepare_next(token)

    def _finish_prepare(self, token: int) -> None:
        if token != self._prepare_token:
            return
        self._prepare_timer.stop()
        callback = self._prepare_callback
        self._prepare_callback = None
        total = self._prepare_total
        prepared = self._prepared_count
        errors = len(self._prepare_errors)
        self._prepare_texts = []
        self._prepare_index = 0
        self._prepare_tmp = None
        self.set_preparing(False)
        if errors:
            message = (
                f"语音预合成完成：{prepared}/{total} 条，"
                f"{errors} 条失败，播放时自动回退"
            )
        else:
            message = f"语音预合成完成：{total} 条"
        self.status_label.setText(message)
        if callback is not None:
            callback(True, message)

    def cancel_prepare(self, notify: bool = True) -> None:
        """取消尚未完成的语音预合成。"""
        if not self._preparing and self._prepare_callback is None:
            return
        self._prepare_token += 1
        self._prepare_timer.stop()
        proc = self._prepare_proc
        self._prepare_proc = None
        if proc is not None:
            try:
                proc.finished.disconnect()
                proc.errorOccurred.disconnect()
            except (RuntimeError, TypeError):
                pass
            try:
                if proc.state() != QProcess.ProcessState.NotRunning:
                    proc.kill()
            except RuntimeError:
                pass
            proc.deleteLater()
        tmp = self._prepare_tmp
        self._prepare_tmp = None
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        callback = self._prepare_callback
        self._prepare_callback = None
        self._prepare_texts = []
        self._prepare_index = 0
        self.set_preparing(False)
        if notify and callback is not None:
            callback(False, "已取消语音预合成")

    def set_preparing(self, preparing: bool) -> None:
        """预合成期间锁定播放和编辑。"""
        self._preparing = bool(preparing)
        self._update_editor_lock()
        for button in (
            self.new_btn,
            self.open_btn,
            self.save_btn,
            self.play_btn,
            self.voice_btn,
        ):
            button.setEnabled(not self._preparing and not self._running)
        if self._preparing:
            self.step_back_btn.setEnabled(False)
            self.step_fwd_btn.setEnabled(False)
            self.pause_btn.setEnabled(False)
            # 预合成期间可以用「停止」取消。
            self.stop_btn.setEnabled(True)
        else:
            self.stop_btn.setEnabled(self._running)

    def preview_enabled(self) -> bool:
        """是否允许录制时自动弹出预览窗口。"""
        return self.preview_btn.isChecked()

    @property
    def output_visible(self) -> bool:
        """输出框当前是否显示。"""
        return self.output_btn.isChecked()

    def set_output_visible(self, visible: bool) -> None:
        """显示 / 关闭脚本输出框；关闭后 say 既不打印也不朗读。"""
        visible = bool(visible)
        if self._output_toggle_guard:
            self.output_box.setVisible(visible)
            return
        self._output_toggle_guard = True
        try:
            if self.output_btn.isChecked() != visible:
                self.output_btn.setChecked(visible)
            self.output_box.setVisible(visible)
            if not visible:
                self.cancel_prepare()
                self.stop_output()
        finally:
            self._output_toggle_guard = False
        self.outputVisibilityChanged.emit(visible)

    @property
    def print_output_enabled(self) -> bool:
        """是否把 say / read 的文字打印到输出框。"""
        return self._print_output

    def set_print_output(self, enabled: bool) -> None:
        """设置打印开关；初始化时使用，不发出 printOutputChanged。"""
        enabled = bool(enabled)
        self.print_check.blockSignals(True)
        self.print_check.setChecked(enabled)
        self.print_check.blockSignals(False)
        self._apply_print_output(enabled)

    def _on_print_check_toggled(self, enabled: bool) -> None:
        self._apply_print_output(bool(enabled))
        self.printOutputChanged.emit(bool(enabled))

    def _apply_print_output(self, enabled: bool) -> None:
        self._print_output = bool(enabled)
        self.output_view.setPlaceholderText(
            "say 指令的输出会显示在这里"
            if enabled
            else "已关闭文字显示：say / read 仍会朗读"
        )
        if not enabled:
            self.output_view.clear()
        elif self._output_active and self._output_text:
            self.output_view.setPlainText(self._output_text)

    def subtitle_text(self) -> str:
        """录屏字幕：输出框关闭或关闭文字显示时为空。"""
        if not self.output_btn.isChecked() or not self._print_output:
            return ""
        return self.output_view.toPlainText()

    def speak_output(self, text: str, keep_word: bool = False) -> None:
        """在输出框打印文本并朗读；朗读结束（或关闭输出框）后通知执行器。"""
        text = (text or "").strip()
        target = self._word_target if keep_word else ""
        if not text or not self.output_btn.isChecked():
            self._reset_output()
            self.outputFinished.emit()
            return
        self._reset_output()
        self._output_active = True
        self._speech_started = False
        self._output_text = text
        self._speech_started_at = time.monotonic()
        if target:
            index = text.find(target)
            if index >= 0:
                self._word_target = target
                self._arm_word_target(text, index)
                self._word_timer.start()
        if self._print_output:
            self.output_view.setPlainText(text)
        else:
            self.output_view.clear()
        self.outputStarted.emit()
        if self._voice_mode == "edge" and self._online_voice is not None:
            self._speak_online(text, self._online_voice[1])
        elif (
            self._voice_mode == "offline"
            and self._offline_voice is not None
        ):
            self._speak_offline(text, self._offline_voice[1])
        else:
            self._speak_local(text)

    def _speak_local(self, text: str) -> None:
        self._spoken_end = -1
        self._speech_started_at = time.monotonic()
        if self._tts is None or not self._tts.availableVoices():
            self._output_watchdog.start(self._read_ms(text))
            return
        # 每次朗读前固定同一个本地音色，中文和英文不再换声。
        if self._local_voice is not None:
            try:
                self._tts.setVoice(self._local_voice)
            except Exception:
                pass
        try:
            # 先停掉可能还在播的上一条，保证这次从第一个字重新读。
            if self._tts.state() != QTextToSpeech.State.Ready:
                self._tts.stop()
            self._tts.say(text)
        except Exception:
            self._output_watchdog.start(self._read_ms(text))
            return
        # 引擎无声失败时不会进入 Speaking，用看门狗兜底。
        self._output_watchdog.start(1500)

    def _speak_online(self, text: str, voice_id: str) -> None:
        """用 Edge TTS 生成 MP3；同音色同文本命中缓存。"""
        if not edge_available():
            self._fallback_local("在线语音不可用，已改用本地语音")
            return
        token = self._speech_token
        try:
            path = edge_cache_path(voice_id, text)
            if path.exists() and path.stat().st_size > 0:
                QTimer.singleShot(
                    0, lambda: self._play_online(path, token)
                )
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(
                f"{path.stem}.{self._speech_token}.part.mp3"
            )
            proc = QProcess(self)
        except OSError as exc:
            self._fallback_local(f"无法创建语音缓存：{exc}")
            return
        self._edge_proc = proc
        self._online_pending = True
        proc.finished.connect(
            lambda code, _status: self._on_edge_finished(
                token, code, tmp, path, proc
            )
        )
        proc.errorOccurred.connect(
            lambda error: self._on_edge_error(token, error)
        )
        proc.start(
            sys.executable,
            [
                "-m",
                "edge_tts",
                "--voice",
                voice_id,
                "--text",
                text,
                "--write-media",
                str(tmp),
            ],
        )
        self._online_timer.start(30000)

    def _speak_offline(self, text: str, speaker: int) -> None:
        """用本地神经网络模型生成 WAV；同音色同文本命中缓存。"""
        if not offline_available():
            self._fallback_local("离线语音不可用，已改用本地语音")
            return
        if not offline_text_supported(text):
            # 纯英文、表情等不在中文模型词表里，直接交给本地系统语音。
            self._fallback_local(
                "离线音色不支持纯英文/符号，已改用本地语音"
            )
            return
        token = self._speech_token
        try:
            path = offline_cache_path(speaker, text)
            if path.exists() and path.stat().st_size > 0:
                QTimer.singleShot(
                    0, lambda: self._play_online(path, token)
                )
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f"{path.stem}.{token}.part.wav")
        except OSError as exc:
            self._fallback_local(f"无法创建离线语音缓存：{exc}")
            return
        self._offline_pending = True
        self._offline_final = path
        self.offlineRequested.emit(token, text, speaker, str(tmp))
        self._online_timer.start(60000)

    def _on_offline_done(self, token: int, out_path: str) -> None:
        tmp = Path(out_path)
        if (
            token != self._speech_token
            or not self._output_active
            or not self._offline_pending
        ):
            tmp.unlink(missing_ok=True)
            return
        self._offline_pending = False
        self._online_timer.stop()
        final = self._offline_final
        if (
            final is None
            or not tmp.exists()
            or tmp.stat().st_size == 0
        ):
            tmp.unlink(missing_ok=True)
            self._fallback_local("离线语音生成失败，已改用本地语音")
            return
        try:
            os.replace(tmp, final)
        except OSError:
            tmp.unlink(missing_ok=True)
            self._fallback_local("离线语音缓存失败，已改用本地语音")
            return
        self._play_online(final, token)

    def _on_offline_failed(self, token: int, message: str) -> None:
        if (
            token != self._speech_token
            or not self._output_active
            or not self._offline_pending
        ):
            return
        self._offline_pending = False
        self._online_timer.stop()
        self.error_view.setPlainText(
            f"离线语音生成失败：{message}\n"
            "已自动改用本地语音。\n"
            "请确认已安装 sherpa-onnx，并检查 "
            "assets/voice_models/fanchen 模型文件是否完整。"
        )
        self._fallback_local(
            f"离线语音生成失败：{message}，已改用本地语音"
        )

    def _shutdown_offline(self) -> None:
        thread = self._offline_thread
        if thread is None:
            return
        self._offline_thread = None
        thread.quit()
        thread.wait(10000)

    def _on_edge_finished(
        self, token, code, tmp: Path, final: Path, proc
    ) -> None:
        proc.deleteLater()
        if token != self._speech_token or not self._output_active:
            tmp.unlink(missing_ok=True)
            return
        if not self._online_pending:
            return
        self._online_pending = False
        self._online_timer.stop()
        self._edge_proc = None
        if code != 0 or not tmp.exists() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            self._fallback_local("网络语音生成失败，已改用本地语音")
            return
        try:
            os.replace(tmp, final)
        except OSError:
            tmp.unlink(missing_ok=True)
            self._fallback_local("网络语音缓存失败，已改用本地语音")
            return
        self._play_online(final, token)

    def _on_edge_error(self, token, _error) -> None:
        if token != self._speech_token or not self._output_active:
            return
        if not self._online_pending:
            return
        self._online_pending = False
        self._online_timer.stop()
        self._stop_edge()
        self._fallback_local("网络语音启动失败，已改用本地语音")

    def _on_online_timeout(self) -> None:
        if not self._output_active:
            return
        if self._online_pending:
            self._online_pending = False
            self._stop_edge()
            message = "网络语音生成超时，已改用本地语音"
        elif self._offline_pending:
            self._offline_pending = False
            message = "离线语音生成超时，已改用本地语音"
        else:
            return
        self._online_timer.stop()
        self._fallback_local(message)

    def _stop_edge(self) -> None:
        proc = self._edge_proc
        self._edge_proc = None
        if proc is None:
            return
        try:
            proc.finished.disconnect()
            proc.errorOccurred.disconnect()
        except (RuntimeError, TypeError):
            pass
        try:
            if proc.state() != QProcess.ProcessState.NotRunning:
                proc.kill()
        except RuntimeError:
            pass
        proc.deleteLater()

    def _play_online(self, path: Path, token=None) -> None:
        if token is not None and token != self._speech_token:
            return
        if not self._output_active:
            return
        if self._player is None:
            self._fallback_local("音频播放不可用，已改用本地语音")
            return
        self._speech_started = True
        self._playing_online = True
        self._spoken_end = -1
        self._speech_started_at = time.monotonic()
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()
        self._output_watchdog.start(180000)

    def _fallback_local(self, message: str) -> None:
        if not self._output_active:
            return
        self._online_pending = False
        self._offline_pending = False
        self._online_timer.stop()
        self._playing_online = False
        if self._player is not None:
            try:
                self._player.stop()
                self._player.setSource(QUrl())
            except RuntimeError:
                pass
        self.status_label.setText(message)
        self._speak_local(self._output_text)

    def _on_media_status(self, status) -> None:
        if (
            status == QMediaPlayer.MediaStatus.EndOfMedia
            and self._playing_online
            and self._output_active
        ):
            self._finish_output()

    def _on_player_error(self, *_args) -> None:
        if self._output_active and self._playing_online:
            self._playing_online = False
            self._fallback_local("音频播放失败，已改用本地语音")

    def pause_output(self) -> None:
        """暂停时立刻停止朗读，并记住文本供「继续」重读。"""
        if not self._output_active:
            return
        self._paused_output_text = self._output_text
        self._word_timer.stop()
        self._reset_output(clear_view=False, keep_word=True)
        # _reset_output 在引擎 Ready 时可能跳过 stop，这里再停一次。
        self._stop_speech_engine()

    def resume_output(self) -> None:
        """「继续」后从第一个字重新朗读暂停时被打断的内容。"""
        text = self._paused_output_text
        self._paused_output_text = ""
        if not text:
            return
        # 恢复执行时可能已经开始了新的 say；只有同一条文本才强制重读。
        if self._output_active and self._output_text != text:
            return
        self._stop_speech_engine()
        self.speak_output(text, keep_word=True)

    def _stop_speech_engine(self) -> None:
        """停止本地语音和在线 / 离线音频播放。"""
        if self._tts is not None:
            try:
                self._tts.stop()
            except Exception:
                pass
        if self._player is not None:
            try:
                self._player.stop()
                self._player.setSource(QUrl())
            except RuntimeError:
                pass

    def stop_output(self) -> None:
        """停止朗读并清空输出；如果脚本正在等朗读，通知它继续。"""
        active = self._output_active or bool(self._paused_output_text)
        self._paused_output_text = ""
        self._reset_output()
        if active:
            self.outputFinished.emit()

    def _reset_output(
        self, clear_view: bool = True, keep_word: bool = False
    ) -> None:
        self._speech_token += 1
        self._output_active = False
        self._speech_started = False
        self._output_text = ""
        self._online_pending = False
        self._offline_pending = False
        self._offline_final = None
        self._playing_online = False
        self._spoken_end = -1
        self._speech_started_at = 0.0
        self._word_timer.stop()
        if not keep_word:
            self._word_target = ""
            self._word_index = -1
            self._word_fraction = 1.0
        self._output_watchdog.stop()
        self._online_timer.stop()
        self._stop_edge()
        if self._player is not None:
            try:
                self._player.stop()
                self._player.setSource(QUrl())
            except RuntimeError:
                pass
        if self._tts is not None:
            try:
                if self._tts.state() != QTextToSpeech.State.Ready:
                    self._tts.stop()
            except Exception:
                pass
        if clear_view:
            self.output_view.clear()

    def _finish_output(self) -> None:
        if not self._output_active:
            return
        self._reset_output()
        self.outputFinished.emit()

    def _on_output_watchdog(self) -> None:
        if self._output_active:
            self._finish_output()

    def _on_speech_state(self, state) -> None:
        if not self._output_active:
            return
        if state in (
            QTextToSpeech.State.Speaking,
            QTextToSpeech.State.Synthesizing,
        ):
            self._speech_started = True
            self._output_watchdog.stop()
        elif state == QTextToSpeech.State.Ready and self._speech_started:
            self._finish_output()

    def _on_speech_error(self, *_args) -> None:
        if self._output_active:
            self._finish_output()

    # ------------------------------------------------------------------ waitword
    def wait_word(self, keyword: str) -> None:
        """等当前朗读读到指定词或字；没有朗读 / 关闭输出框时直接通过。"""
        keyword = (keyword or "").strip()
        if (
            not keyword
            or not self._output_active
            or not self.output_btn.isChecked()
        ):
            self.wordReached.emit()
            return
        index = self._output_text.find(keyword)
        if index < 0:
            self.status_label.setText(
                f"当前朗读里没有「{keyword}」，waitword 直接通过"
            )
            self.wordReached.emit()
            return
        self._word_target = keyword
        self._arm_word_target(self._output_text, index)
        self._word_timer.start()
        self._check_word_progress()

    def _arm_word_target(self, text: str, index: int) -> None:
        """记录目标词位置，并换算成朗读进度比例。"""
        self._word_index = index
        total = _text_weight(text)
        self._word_fraction = (
            _text_weight(text[:index]) / total if total > 0 else 1.0
        )

    def _check_word_progress(self) -> None:
        if not self._word_target:
            self._word_timer.stop()
            return
        if not self._output_active or not self.output_btn.isChecked():
            self._finish_word_wait()
            return
        # 音频还在合成时先不判断，避免用等待时间误触发。
        if self._online_pending or self._offline_pending:
            return
        if self._voice_mode == "local" and self._spoken_end >= 0:
            # 本地系统语音有逐词回调，按字符位置精确判断。
            if self._spoken_end > self._word_index:
                self._finish_word_wait()
            return
        if self._playing_online and self._player is not None:
            duration = self._player.duration()
            if duration > 0:
                progress = self._player.position() / duration
                if progress >= self._word_fraction:
                    self._finish_word_wait()
            return
        elapsed_ms = (time.monotonic() - self._speech_started_at) * 1000.0
        total_ms = max(1000.0, _text_weight(self._output_text) * 180.0)
        if elapsed_ms / total_ms >= self._word_fraction:
            self._finish_word_wait()

    def _finish_word_wait(self) -> None:
        self._word_timer.stop()
        self._word_target = ""
        self._word_index = -1
        self._word_fraction = 1.0
        self.wordReached.emit()

    def _on_saying_word(self, _word, _word_id, start, length) -> None:
        """本地系统语音的逐词回调：记录当前读到第几个字符。"""
        if not self._output_active:
            return
        try:
            self._spoken_end = int(start) + int(length)
        except (TypeError, ValueError):
            return
        self._check_word_progress()

    @staticmethod
    def _read_ms(text: str) -> int:
        """没有语音时，文本在输出框里保留的阅读时间。"""
        return max(1500, min(6000, 700 + len(text) * 120))

    def _voice_entries(self) -> list[tuple[str, str, object]]:
        """统一编号表：10 个网络语音 + 10 个离线语音 + 本地系统语音。"""
        entries: list[tuple[str, str, object]] = [
            ("edge", label, voice_id)
            for label, voice_id in EDGE_VOICES
        ]
        entries.extend(
            ("offline", label, speaker)
            for label, speaker in OFFLINE_VOICES
        )
        if self._tts is not None:
            entries.extend(
                ("local", voice.name(), voice)
                for voice in self._tts.availableVoices()
            )
        return entries

    def _voice_labels(self, entries) -> list[str]:
        """语音包列表的显示文字，带网络 / 离线 / 本地标记。"""
        labels = []
        for mode, label, item in entries:
            if mode == "edge":
                text = f"网络 · {label}"
            elif mode == "offline":
                text = f"离线 · {label}"
            else:
                text = f"本地 · {item.name()}（{item.locale().name()}）"
            labels.append(text)
        return labels

    def _choose_voice(self) -> None:
        """点击「语音包」按钮，从列表里选择朗读语音。"""
        entries = self._voice_entries()
        if not entries:
            self.status_label.setText("当前系统没有可用语音")
            return
        labels = self._voice_labels(entries)
        current = 0
        for index, (mode, _label, item) in enumerate(entries):
            if self._is_current_voice(mode, item):
                current = index
                break
        choice, ok = QInputDialog.getItem(
            self,
            "选择语音",
            "语音包：",
            labels,
            current,
            False,
        )
        if not ok or choice not in labels:
            return
        ok, message = self.select_voice("index", labels.index(choice))
        if not ok:
            self.status_label.setText(message)
            QMessageBox.warning(self, "选择语音失败", message)

    def _is_current_voice(self, mode: str, value) -> bool:
        if mode == "edge":
            return (
                self._voice_mode == "edge"
                and self._online_voice is not None
                and self._online_voice[1] == value
            )
        if mode == "offline":
            return (
                self._voice_mode == "offline"
                and self._offline_voice is not None
                and self._offline_voice[1] == value
            )
        if self._voice_mode != "local" or self._tts is None:
            return False
        current = self._tts.voice()
        return (
            current is not None
            and current.name() == value.name()
            and current.locale() == value.locale()
        )

    def _voice_file_data(self) -> dict:
        """当前语音包的保存内容；没有选中过时返回空字典。"""
        if self._voice_mode == "edge" and self._online_voice is not None:
            return {"mode": "edge", "value": self._online_voice[1]}
        if (
            self._voice_mode == "offline"
            and self._offline_voice is not None
        ):
            return {"mode": "offline", "value": self._offline_voice[1]}
        voice = self._local_voice
        if self._voice_mode == "local" and voice is not None:
            return {
                "mode": "local",
                "value": [voice.name(), voice.locale().name()],
            }
        return {}

    def _save_voice_choice(self) -> None:
        """记住当前语音包，下次启动自动恢复。"""
        data = self._voice_file_data()
        if not data:
            return
        try:
            self._voice_file.parent.mkdir(parents=True, exist_ok=True)
            self._voice_file.write_text(
                json.dumps(data, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass

    def _find_voice_index(self, mode: str, value) -> int | None:
        """按保存的内容找到语音包编号；找不到时返回 None。"""
        for index, (entry_mode, _label, item) in enumerate(
            self._voice_entries()
        ):
            if entry_mode != mode:
                continue
            if mode == "local":
                if not isinstance(value, list) or len(value) != 2:
                    continue
                if (
                    item.name() == value[0]
                    and item.locale().name() == value[1]
                ):
                    return index
            elif item == value:
                return index
        return None

    def _load_voice_choice(self) -> None:
        """恢复上次选中的语音包；文件缺失或不匹配时保持默认。"""
        try:
            data = json.loads(
                self._voice_file.read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        mode = data.get("mode")
        if mode == "offline" and not offline_available():
            return
        index = self._find_voice_index(mode, data.get("value"))
        if index is not None:
            self.select_voice("index", index)

    def select_voice(self, kind: str, value=None) -> tuple[bool, str]:
        """列出或选择语音包；返回 (是否成功, 失败原因)。"""
        entries = self._voice_entries()
        if kind == "list":
            lines = ["网络热门语音（需联网）："]
            for index, (mode, label, item) in enumerate(entries):
                if mode != "edge":
                    continue
                mark = "  ← 当前" if self._is_current_voice(mode, item) else ""
                lines.append(f"  {index}  {label}  {item}{mark}")
            lines.append("")
            lines.append("离线神经网络语音（无需联网）：")
            if not offline_available():
                lines.append(
                    "  （不可用：请安装 sherpa-onnx，并检查 "
                    "assets/voice_models/fanchen 是否完整）"
                )
            for index, (mode, label, item) in enumerate(entries):
                if mode != "offline":
                    continue
                mark = "  ← 当前" if self._is_current_voice(mode, item) else ""
                lines.append(f"  {index}  {label}{mark}")
            lines.append("")
            lines.append("本地系统语音：")
            local_started = False
            for index, (mode, label, item) in enumerate(entries):
                if mode != "local":
                    continue
                local_started = True
                mark = "  ← 当前" if self._is_current_voice(mode, item) else ""
                locale = item.locale().name()
                lines.append(f"  {index}  {label}（{locale}）{mark}")
            if not local_started:
                lines.append("  （当前系统没有本地语音）")
            lines.append("用法：voice 编号 / voice 名称 / voice default")
            if self.output_btn.isChecked() and not self._output_active:
                self.output_view.setPlainText("\n".join(lines))
            self.status_label.setText(f"可用语音：{len(entries)} 个")
            return True, ""
        if kind == "default":
            if self._tts is None:
                return False, "当前系统没有可用的语音引擎"
            voices = list(self._tts.availableVoices())
            if not voices:
                return False, "当前系统没有可用的本地语音"
            voice = self._default_voice or voices[0]
            self._voice_mode = "local"
            self._online_voice = None
            self._offline_voice = None
            self._local_voice = voice
            self._tts.setVoice(voice)
            self.status_label.setText(f"本地语音：{voice.name()}")
            self._save_voice_choice()
            return True, ""
        if kind == "index":
            index = int(value)
            if index < 0 or index >= len(entries):
                return False, f"语音编号必须在 0~{len(entries) - 1} 之间"
            entry = entries[index]
        else:
            needle = str(value).casefold()
            entry = next(
                (
                    item
                    for item in entries
                    if needle == item[1].casefold()
                    or (
                        item[0] == "edge"
                        and needle == str(item[2]).casefold()
                    )
                ),
                None,
            )
            if entry is None:
                entry = next(
                    (
                        item
                        for item in entries
                        if needle in item[1].casefold()
                        or (
                            item[0] == "edge"
                            and needle in str(item[2]).casefold()
                        )
                    ),
                    None,
                )
            if entry is None:
                return (
                    False,
                    f"没有找到语音包：{value}；可先运行 voice list 查看",
                )
        mode, label, item = entry
        if mode == "edge":
            self._voice_mode = "edge"
            self._online_voice = (label, item)
            self._offline_voice = None
            self.status_label.setText(f"网络语音：{label}（需联网）")
        elif mode == "offline":
            if not offline_available():
                return (
                    False,
                    "离线语音不可用：请安装 sherpa-onnx，并确认 "
                    "assets/voice_models/fanchen 模型文件完整",
                )
            self._voice_mode = "offline"
            self._online_voice = None
            self._offline_voice = (label, item)
            self.status_label.setText(f"离线语音：{label}（无需联网）")
        else:
            if self._tts is None:
                return False, "当前系统没有可用的语音引擎"
            self._voice_mode = "local"
            self._online_voice = None
            self._offline_voice = None
            self._local_voice = item
            self._tts.setVoice(item)
            self.status_label.setText(f"本地语音：{label}")
        self._save_voice_choice()
        return True, ""

    def _update_editor_lock(self) -> None:
        locked = self._preparing or (self._running and not self._paused)
        self.editor.setReadOnly(locked)
        if locked:
            tip = "脚本运行过程中不能编辑；暂停后可以编辑"
        elif self._running:
            tip = "已暂停，可以编辑；继续时会重新解析脚本"
        else:
            tip = ""
        self.editor.setToolTip(tip)

    def set_running(self, running: bool, paused: bool = False) -> None:
        self._running = bool(running)
        self._paused = bool(paused)
        self._update_editor_lock()
        for button in (
            self.new_btn,
            self.open_btn,
            self.save_btn,
        ):
            button.setEnabled(not self._running)
        self.play_btn.setEnabled(not self._running)
        self.pause_btn.setEnabled(self._running)
        self.stop_btn.setEnabled(self._running)
        self.step_back_btn.setEnabled(False)
        self.step_fwd_btn.setEnabled(False)
        self.pause_btn.setText("继续" if self._paused else "暂停")
        if self._running:
            self._record_status = ""
            self.status_label.setText(
                "已暂停（编辑已锁定）" if self._paused else "脚本运行中（编辑已锁定）"
            )
        else:
            self.set_current_line(0)

    def set_paused(self, paused: bool) -> None:
        if not self._running:
            return
        self._paused = bool(paused)
        self._update_editor_lock()
        self.pause_btn.setText("继续" if self._paused else "暂停")
        self.status_label.setText(
            "已暂停（可编辑脚本）" if self._paused
            else "脚本运行中（编辑已锁定）"
        )

    def _finish_text(self, default: str) -> str:
        text = self._record_status or default
        self._record_status = ""
        return text

    def set_finished(self) -> None:
        # 脚本结束后允许最后一条 say 继续读完，读完再自动清空。
        self.set_running(False)
        self.status_label.setText(self._finish_text("脚本播放完成"))
        self.set_current_line(0)
        self.set_navigation(False, True)

    def set_stopped(self) -> None:
        self.stop_output()
        self.set_running(False)
        self.status_label.setText(self._finish_text("已停止"))
        self.set_current_line(0)
        self.set_navigation(False, True)

    def show_error(self, message: str) -> None:
        self.stop_output()
        self.set_running(False)
        self.error_view.setPlainText(message)
        self.status_label.setText(self._finish_text("运行失败"))
        self.set_current_line(0)
        self.set_navigation(False, True)

    def show_record_status(self, message: str) -> None:
        """显示 record 指令的开始 / 保存结果。"""
        self.status_label.setText(message)
        if (
            "视频已保存" in message
            or "视频保存失败" in message
            or "未保存视频" in message
            or "录制没有产生画面" in message
            or "编码失败" in message
        ):
            self._record_status = message

    def set_current_line(self, line: int) -> None:
        self._current_line = line if (line > 0 and self._running) else 0
        self._refresh_extra_selections()
        if (
            self._current_line > 0
            and self.follow_view_btn.isChecked()
        ):
            self._scroll_to_current_line()

    def _on_follow_view_toggled(self, checked: bool) -> None:
        if checked and self._running and self._current_line > 0:
            self._scroll_to_current_line()

    def _scroll_to_current_line(self) -> None:
        """把当前执行行滚动到编辑框垂直中央；末尾自动停在最大滚动位置。"""
        block = self.editor.document().findBlockByLineNumber(
            self._current_line - 1
        )
        if not block.isValid():
            return
        bar = self.editor.verticalScrollBar()
        # QPlainTextEdit 的滚动条以“首个可见行”为单位，不是像素。
        visible = max(1, self.editor.blockCount() - bar.maximum())
        bar.setValue(block.blockNumber() - visible // 2)

    def _refresh_extra_selections(self) -> None:
        """当前执行行（金色）+ 断点行（红色）一起显示。"""
        theme = current_theme()
        document = self.editor.document()
        selections: list[QTextEdit.ExtraSelection] = []

        if self._current_line > 0:
            block = document.findBlockByLineNumber(self._current_line - 1)
            if block.isValid():
                selection = QTextEdit.ExtraSelection()
                selection.cursor = QTextCursor(block)
                fmt = QTextCharFormat()
                fmt.setBackground(QColor(theme.selected_bg))
                fmt.setProperty(
                    QTextFormat.Property.FullWidthSelection, True
                )
                selection.format = fmt
                selections.append(selection)

        breakpoint_color = QColor(theme.error)
        breakpoint_color.setAlpha(120)
        for line in sorted(self._breakpoints):
            block = document.findBlockByLineNumber(line - 1)
            if not block.isValid():
                continue
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(block)
            fmt = QTextCharFormat()
            fmt.setBackground(breakpoint_color)
            fmt.setProperty(QTextFormat.Property.FullWidthSelection, True)
            selection.format = fmt
            selections.append(selection)

        self.editor.setExtraSelections(selections)

    def eventFilter(self, obj, event) -> bool:
        """运行中尝试编辑时给出明确提示；编辑框本身仍是只读的。"""
        if (
            obj is self.editor
            and self._running
            and not self._paused
            and event.type() == QEvent.Type.KeyPress
        ):
            editing = (
                event.matches(QKeySequence.StandardKey.Paste)
                or event.matches(QKeySequence.StandardKey.Cut)
                or event.key()
                in (
                    Qt.Key.Key_Backspace,
                    Qt.Key.Key_Delete,
                    Qt.Key.Key_Return,
                    Qt.Key.Key_Enter,
                )
                or bool(event.text() and event.text().isprintable())
            )
            if editing:
                self.status_label.setText("脚本运行过程中不能编辑")
        return super().eventFilter(obj, event)

    def _on_editor_changed(self) -> None:
        """行号可能变化，编辑内容时清空断点，并实时校验。"""
        if (not self._running or self._paused) and self._breakpoints:
            self._breakpoints.clear()
            self._refresh_extra_selections()
        self._validate_timer.start()

    def _toggle_breakpoint(self) -> None:
        program = parse_program(self.editor.toPlainText())
        instruction_lines = {item.line for item in program.instructions}
        if self._running and self._current_line > 0:
            line = self._current_line
        else:
            line = self.editor.textCursor().blockNumber() + 1
        if line not in instruction_lines:
            self.status_label.setText("这一行没有可执行的指令")
            return
        if line in self._breakpoints:
            self._breakpoints.discard(line)
            self.status_label.setText(f"已取消断点：第 {line} 行")
        else:
            self._breakpoints.add(line)
            self.status_label.setText(f"已设置断点：第 {line} 行")
        self._refresh_extra_selections()

    def breakpoints(self) -> set[int]:
        return set(self._breakpoints)

    def set_navigation(self, back: bool, forward: bool) -> None:
        """由主窗口根据执行器状态刷新上一步 / 下一步按钮。"""
        self.step_back_btn.setEnabled(bool(back))
        self.step_fwd_btn.setEnabled(bool(forward))

    def set_progress(self, index: int, total: int) -> None:
        self.progress_label.setText(f"{index} / {total}")

    # ------------------------------------------------------------------ 动作
    def _validate(self) -> Program | None:
        program = parse_program(self.editor.toPlainText())
        warnings = list(program.warnings)
        warnings.extend(self._text_overflow_warnings(program))
        warning_lines = [
            f"警告：{warning}" for warning in warnings
        ]
        if program.errors:
            lines = [str(error) for error in program.errors]
            lines.extend(warning_lines)
            self.error_view.setPlainText("\n".join(lines))
            self.status_label.setText(f"校验失败：{len(program.errors)} 个错误")
            return None
        if warning_lines:
            self.error_view.setPlainText("\n".join(warning_lines))
            self.status_label.setText(
                f"校验通过：{len(program.instructions)} 条指令"
                f"（{len(warnings)} 个警告）"
            )
        else:
            self.error_view.clear()
            self.status_label.setText(
                f"校验通过：{len(program.instructions)} 条指令"
            )
        return program

    def validate_current(self) -> Program | None:
        """校验编辑框内容（主窗口单步启动时用）。"""
        return self._validate()

    def _play(self) -> None:
        if self._running:
            return
        program = self._validate()
        if program is None:
            return
        # 保留校验框里的警告，不要一开始播放就清空。
        self.runRequested.emit(program)

    def _toggle_pause(self) -> None:
        if not self._running:
            return
        if self._paused:
            self.resumeRequested.emit()
        else:
            self.pauseRequested.emit()

    def _show_help(self) -> None:
        """弹出指令说明（含 48 个对称操作编号）。"""
        dialog = QDialog(self)
        dialog.setWindowTitle("指令说明")
        dialog.resize(700, 660)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setFont(QFont("Consolas", 9))
        text.setPlainText(command_help_text())
        layout.addWidget(text, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        row.addWidget(close_btn)
        layout.addLayout(row)
        dialog.exec()

    def set_default_dir(self, path: Path) -> None:
        """设置脚本默认目录；自动保存文件也跟着移动。"""
        self._default_dir_path = Path(path)
        self._auto_save_path = self._default_dir_path / "自动保存.cube"
        self._recent_path_file = self._default_dir_path / "上次脚本.txt"
        self._voice_file = self._default_dir_path / "语音包.json"

    def _default_dir(self) -> Path:
        if self._path is not None:
            return self._path.parent
        return self._default_dir_path

    def _recent_path(self) -> Path | None:
        """上次打开 / 保存的脚本路径；不存在时返回 None。"""
        try:
            text = self._recent_path_file.read_text(
                encoding="utf-8"
            ).strip()
        except OSError:
            return None
        if not text:
            return None
        path = Path(text)
        return path if path.is_file() else None

    def _save_recent_path(self) -> None:
        """记住原文件路径；新建脚本时清掉记录。"""
        try:
            if self._path is None:
                self._recent_path_file.unlink(missing_ok=True)
                return
            self._recent_path_file.parent.mkdir(
                parents=True, exist_ok=True
            )
            self._recent_path_file.write_text(
                str(self._path), encoding="utf-8"
            )
        except OSError:
            pass

    def _load_auto_script(self) -> None:
        """启动时优先恢复上次的原文件；没有时再载入自动保存。"""
        path = self._recent_path()
        if path is not None:
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                path = None
            else:
                self._path = path
                self.editor.setPlainText(text)
                self.status_label.setText(
                    f"已打开上次脚本：{path.name}"
                )
                return
        try:
            text = self._auto_save_path.read_text(encoding="utf-8")
        except OSError:
            return
        self.editor.setPlainText(text)
        self.status_label.setText(
            f"已载入自动保存：{self._auto_save_path.name}"
        )

    def save_auto(self) -> bool:
        """自动保存：有原文件就写原文件，只有新建脚本写自动保存文件。"""
        text = self.editor.toPlainText()
        target = self._auto_save_path
        if self._path is not None:
            target = self._path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        except OSError as exc:
            self.status_label.setText(f"自动保存失败：{exc}")
            return False
        self._save_recent_path()
        return True

    def _new_file(self) -> None:
        """新建空白脚本；内容非空时先确认，避免误删。"""
        if self._running:
            self.status_label.setText("脚本运行过程中不能新建")
            return
        if self.editor.toPlainText().strip() or self._path is not None:
            answer = QMessageBox.question(
                self,
                "新建动画脚本",
                "新建会清空当前编辑内容，是否继续？",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.stop_output()
        self._path = None
        self._save_recent_path()
        self.editor.clear()
        self.error_view.clear()
        self.progress_label.setText("— / —")
        self._breakpoints.clear()
        self._refresh_extra_selections()
        self.status_label.setText("已新建空白脚本")

    def _open_file(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "打开动画脚本",
            str(self._default_dir()),
            "动画脚本 (*.cube *.cubescript *.txt);;所有文件 (*)",
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "打开失败", str(exc))
            return
        self.editor.setPlainText(text)
        self._path = Path(path)
        self._save_recent_path()
        self.error_view.clear()
        self.progress_label.setText("— / —")
        self.status_label.setText(f"已打开：{self._path.name}")

    def _save_file(self) -> None:
        path = self._path
        if path is None:
            suggested = str(self._default_dir() / "动画.cube")
            selected, _filter = QFileDialog.getSaveFileName(
                self,
                "保存动画脚本",
                suggested,
                "动画脚本 (*.cube *.cubescript);;所有文件 (*)",
            )
            if not selected:
                return
            path = Path(selected)
            if not path.suffix:
                path = path.with_suffix(".cube")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.editor.toPlainText(), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self._path = path
        self._save_recent_path()
        self.status_label.setText(f"已保存：{path.name}")

    def shutdown(self) -> None:
        """保存脚本、停止朗读并结束离线合成线程。"""
        self._validate_timer.stop()
        self.cancel_prepare(notify=False)
        self.save_auto()
        self.stop_output()
        self._shutdown_offline()

    def closeEvent(self, event) -> None:
        # 只关闭窗口，不结束离线合成线程；再次打开脚本窗口还要继续使用。
        self.cancel_prepare(notify=False)
        self.save_auto()
        self.stopRequested.emit()
        self.stop_output()
        super().closeEvent(event)
