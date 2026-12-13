"""设置对话框：常规选项 + 自定义键盘快捷键。"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.bindings import (
    ACTION_SPECS,
    DEFAULT_KEYBOARD,
    is_modifier_only,
    normalize_bindings,
    validate_bindings,
)
from ui.app_settings import APP_ROOT, DEFAULT_SETTINGS

#: 只按修饰键时不结束捕获，等用户真正按下主键
_MODIFIER_KEYS = {
    Qt.Key.Key_Shift,
    Qt.Key.Key_Control,
    Qt.Key.Key_Alt,
    Qt.Key.Key_Meta,
    Qt.Key.Key_CapsLock,
    Qt.Key.Key_NumLock,
    Qt.Key.Key_ScrollLock,
}


def _event_key_text(event) -> str:
    """与 render.gl_widget 保持一致的按键文本。"""
    try:
        return QKeySequence(event.keyCombination()).toString(
            QKeySequence.SequenceFormat.PortableText
        )
    except (AttributeError, TypeError):
        return ""


class KeyCaptureButton(QPushButton):
    """点击后进入捕获状态，按下一个键即绑定；右键清除。"""

    def __init__(self, binding: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._binding = binding or ""
        self._capturing = False
        self.setMinimumWidth(105)
        self.setToolTip("点击后按下新按键；右键清除绑定")
        self._refresh_text()
        self.clicked.connect(lambda _checked=False: self._begin_capture())

    def binding(self) -> str:
        return self._binding

    def set_binding(self, binding: str) -> None:
        self._binding = binding or ""
        self._capturing = False
        self._refresh_text()

    def _refresh_text(self) -> None:
        self.setText(self._binding or "未绑定")

    def _begin_capture(self) -> None:
        self._capturing = True
        self.setText("按下按键…")
        self.setFocus(Qt.FocusReason.MouseFocusReason)

    def keyPressEvent(self, event) -> None:
        if not self._capturing:
            super().keyPressEvent(event)
            return
        if event.key() in _MODIFIER_KEYS:
            # 继续等待：按住 Shift 后还要再按 U
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self.set_binding("")
            self.clearFocus()
            event.accept()
            return
        text = _event_key_text(event)
        if not text or is_modifier_only(text):
            event.accept()
            return
        self.set_binding(text)
        self.clearFocus()
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.set_binding("")
            self.clearFocus()
            event.accept()
            return
        super().mousePressEvent(event)

    def focusOutEvent(self, event) -> None:
        if self._capturing:
            self._capturing = False
            self._refresh_text()
        super().focusOutEvent(event)


class SettingsDialog(QDialog):
    """确定后通过 settingsApplied 返回完整设置字典。"""

    settingsApplied = Signal(dict)
    helpRequested = Signal()

    def __init__(self, settings: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setModal(True)
        self.resize(720, 640)

        bindings = normalize_bindings(settings.get("bindings"))
        self._binding_widgets: dict[str, KeyCaptureButton] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_general_tab(settings), "常规")
        self.tabs.addTab(self._build_shortcut_tab(bindings), "快捷键")
        layout.addWidget(self.tabs, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        cancel_btn = QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(cancel_btn)
        ok_btn = QPushButton("确定")
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self._apply)
        button_row.addWidget(ok_btn)
        layout.addLayout(button_row)

    # ------------------------------------------------------------------ 常规
    def _build_general_tab(self, settings: dict) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.setSpacing(10)

        display_box = QGroupBox("显示与声音")
        display_layout = QVBoxLayout(display_box)
        display_layout.setSpacing(6)

        self.colorblind_check = QCheckBox("红绿色盲友好模式")
        self.colorblind_check.setChecked(
            bool(settings.get("colorblind_friendly", False))
        )
        self.colorblind_check.setToolTip(
            "把红色/绿色贴纸换成色盲更容易区分的配色"
        )
        display_layout.addWidget(self.colorblind_check)
        colorblind_hint = QLabel(
            "使用 Okabe-Ito 色盲友好配色，同时作用于 3D 魔方、六面展开图和填色板；"
            "不改变魔方状态和旋转记号。"
        )
        colorblind_hint.setObjectName("hint")
        colorblind_hint.setWordWrap(True)
        display_layout.addWidget(colorblind_hint)

        self.sound_check = QCheckBox("启用界面音效")
        self.sound_check.setChecked(bool(settings.get("sound_enabled", True)))
        display_layout.addWidget(self.sound_check)

        help_row = QHBoxLayout()
        help_row.addWidget(QLabel("查看全部鼠标、键盘和面板操作"))
        help_row.addStretch(1)
        help_btn = QPushButton("按键说明")
        help_btn.clicked.connect(lambda _checked=False: self.helpRequested.emit())
        help_row.addWidget(help_btn)
        display_layout.addLayout(help_row)
        layout.addWidget(display_box)

        path_box = QGroupBox("保存位置")
        path_layout = QVBoxLayout(path_box)
        path_layout.setSpacing(8)
        shot_row, self.screenshot_edit = self._make_path_row(
            "截图保存路径",
            str(settings.get("screenshot_dir", DEFAULT_SETTINGS["screenshot_dir"])),
        )
        path_layout.addLayout(shot_row)
        record_row, self.recording_edit = self._make_path_row(
            "录屏保存路径",
            str(settings.get("recording_dir", DEFAULT_SETTINGS["recording_dir"])),
        )
        path_layout.addLayout(record_row)
        script_row, self.script_edit = self._make_path_row(
            "脚本保存路径",
            str(settings.get("script_dir", DEFAULT_SETTINGS["script_dir"])),
        )
        path_layout.addLayout(script_row)
        self.audio_check = QCheckBox(
            "录制系统声音（关闭后视频无声音，停止时保存更快）"
        )
        self.audio_check.setChecked(
            bool(settings.get("recording_audio", True))
        )
        self.audio_check.setToolTip(
            "取消勾选后，脚本录屏不检查声卡，也不生成音轨；"
            "say / read 仍然照常朗读，只是视频里听不到。"
        )
        path_layout.addWidget(self.audio_check)
        path_hint = QLabel(
            "目录不存在时会自动创建；留空则使用项目下的默认目录。"
            "脚本窗口关闭时会自动保存到该目录的「自动保存.cube」。"
        )
        path_hint.setObjectName("hint")
        path_hint.setWordWrap(True)
        path_layout.addWidget(path_hint)
        layout.addWidget(path_box)

        reset_row = QHBoxLayout()
        reset_btn = QPushButton("恢复常规默认值")
        reset_btn.clicked.connect(self._restore_general_defaults)
        reset_row.addWidget(reset_btn)
        reset_row.addStretch(1)
        layout.addLayout(reset_row)
        layout.addStretch(1)
        return tab

    def _make_path_row(self, label: str, value: str):
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel(label))
        edit = QLineEdit(value)
        edit.setPlaceholderText("默认目录")
        row.addWidget(edit, 1)
        browse_btn = QPushButton("浏览…")
        browse_btn.clicked.connect(lambda _checked=False: self._browse(edit))
        row.addWidget(browse_btn)
        return row, edit

    def _browse(self, edit: QLineEdit) -> None:
        start = edit.text().strip() or str(APP_ROOT)
        folder = QFileDialog.getExistingDirectory(self, "选择保存目录", start)
        if folder:
            edit.setText(folder)

    def _restore_general_defaults(self) -> None:
        self.colorblind_check.setChecked(
            bool(DEFAULT_SETTINGS["colorblind_friendly"])
        )
        self.sound_check.setChecked(bool(DEFAULT_SETTINGS["sound_enabled"]))
        self.audio_check.setChecked(bool(DEFAULT_SETTINGS["recording_audio"]))
        self.screenshot_edit.setText(str(DEFAULT_SETTINGS["screenshot_dir"]))
        self.recording_edit.setText(str(DEFAULT_SETTINGS["recording_dir"]))
        self.script_edit.setText(str(DEFAULT_SETTINGS["script_dir"]))

    # ------------------------------------------------------------------ 快捷键
    def _build_shortcut_tab(self, bindings: dict) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(4, 8, 4, 4)
        layout.setSpacing(8)

        hint = QLabel(
            "点击按钮后按下新按键即可绑定；右键或 Backspace / Delete 清除。"
            "自定义序列表格里双击「名称」「旋转序列」单元格可以直接编辑。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.action_tree = QTreeWidget()
        self.action_tree.setColumnCount(2)
        self.action_tree.setHeaderLabels(["操作", "键盘"])
        header = self.action_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.action_tree.setMinimumHeight(250)

        groups: dict[str, QTreeWidgetItem] = {}
        keyboard = bindings.get("keyboard", {})
        for spec in ACTION_SPECS:
            parent = groups.get(spec.group)
            if parent is None:
                parent = QTreeWidgetItem(self.action_tree, [spec.group])
                parent.setFirstColumnSpanned(True)
                parent.setExpanded(True)
                parent.setFlags(
                    parent.flags() & ~Qt.ItemFlag.ItemIsSelectable
                )
                groups[spec.group] = parent
            item = QTreeWidgetItem(parent, [spec.label])
            key_button = KeyCaptureButton(keyboard.get(spec.id, ""))
            self.action_tree.setItemWidget(item, 1, key_button)
            self._binding_widgets[spec.id] = key_button
        self.action_tree.expandAll()
        layout.addWidget(self.action_tree, 3)

        sequence_header = QHBoxLayout()
        sequence_header.addWidget(QLabel("自定义序列（可绑定到键盘按键）"))
        sequence_header.addStretch(1)
        add_seq_btn = QPushButton("添加序列")
        add_seq_btn.clicked.connect(
            lambda _checked=False: self._add_sequence_row()
        )
        sequence_header.addWidget(add_seq_btn)
        layout.addLayout(sequence_header)

        self.seq_table = QTableWidget(0, 4)
        self.seq_table.setHorizontalHeaderLabels(
            ["名称", "旋转序列", "键盘", "删除"]
        )
        seq_header = self.seq_table.horizontalHeader()
        seq_header.setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        seq_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        seq_header.setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        seq_header.setSectionResizeMode(
            3, QHeaderView.ResizeMode.ResizeToContents
        )
        self.seq_table.verticalHeader().setDefaultSectionSize(32)
        self.seq_table.setMinimumHeight(120)
        layout.addWidget(self.seq_table, 2)

        for sequence in bindings.get("sequences", []):
            self._add_sequence_row(sequence)

        reset_row = QHBoxLayout()
        reset_keys_btn = QPushButton("恢复默认按键")
        reset_keys_btn.clicked.connect(self._restore_default_bindings)
        reset_row.addWidget(reset_keys_btn)
        reset_row.addStretch(1)
        layout.addLayout(reset_row)
        return tab

    def _add_sequence_row(self, sequence=None) -> None:
        if sequence is None:
            sequence = {"name": "新序列", "moves": "", "key": ""}
        row = self.seq_table.rowCount()
        self.seq_table.insertRow(row)
        self.seq_table.setItem(
            row, 0, QTableWidgetItem(str(sequence.get("name", "")))
        )
        self.seq_table.setItem(
            row, 1, QTableWidgetItem(str(sequence.get("moves", "")))
        )
        key_button = KeyCaptureButton(str(sequence.get("key", "")))
        self.seq_table.setCellWidget(row, 2, key_button)
        delete_btn = QPushButton("删除")
        delete_btn.clicked.connect(
            lambda _checked=False, button=delete_btn: self._remove_sequence_widget(
                button
            )
        )
        self.seq_table.setCellWidget(row, 3, delete_btn)
        self.seq_table.setCurrentCell(row, 0)

    def _remove_sequence_widget(self, button: QPushButton) -> None:
        for row in range(self.seq_table.rowCount()):
            if self.seq_table.cellWidget(row, 3) is button:
                self.seq_table.removeRow(row)
                return

    def _restore_default_bindings(self) -> None:
        for action_id, key_button in self._binding_widgets.items():
            key_button.set_binding(DEFAULT_KEYBOARD.get(action_id, ""))

    def _collect_bindings(self) -> dict:
        keyboard = {}
        for action_id, key_button in self._binding_widgets.items():
            keyboard[action_id] = key_button.binding().strip()
        sequences = []
        for row in range(self.seq_table.rowCount()):
            name_item = self.seq_table.item(row, 0)
            moves_item = self.seq_table.item(row, 1)
            key_button = self.seq_table.cellWidget(row, 2)
            sequences.append(
                {
                    "name": name_item.text().strip() if name_item else "",
                    "moves": moves_item.text().strip() if moves_item else "",
                    "key": key_button.binding().strip() if key_button else "",
                }
            )
        return {"keyboard": keyboard, "sequences": sequences}

    # ------------------------------------------------------------------ 确定
    def _apply(self) -> None:
        bindings = self._collect_bindings()
        errors = validate_bindings(bindings)
        if errors:
            QMessageBox.warning(
                self,
                "快捷键设置",
                "\n".join(errors),
            )
            self.tabs.setCurrentIndex(1)
            return
        self.settingsApplied.emit(
            {
                "colorblind_friendly": self.colorblind_check.isChecked(),
                "sound_enabled": self.sound_check.isChecked(),
                "recording_audio": self.audio_check.isChecked(),
                "screenshot_dir": (
                    self.screenshot_edit.text().strip()
                    or str(DEFAULT_SETTINGS["screenshot_dir"])
                ),
                "recording_dir": (
                    self.recording_edit.text().strip()
                    or str(DEFAULT_SETTINGS["recording_dir"])
                ),
                "script_dir": (
                    self.script_edit.text().strip()
                    or str(DEFAULT_SETTINGS["script_dir"])
                ),
                "bindings": normalize_bindings(bindings),
            }
        )
        self.accept()
