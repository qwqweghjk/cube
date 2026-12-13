"""查询面板：坐标 ↔ 数组换算、压缩坐标（16 个对称操作）。"""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.coords import (
    ARRAY_HINTS,
    COORDINATE_MAX,
    KIND_LABELS,
    KINDS,
    array_to_coordinate,
    equivalent_coordinates,
    coordinate_to_array,
)
from core.solver import PRUNING_TABLES, TablesNotReady, pruning_value


class QueryPanel(QDialog):
    """坐标与数组互转 + 压缩坐标查询。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("查询面板")
        self.resize(600, 780)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        kind_row = QHBoxLayout()
        kind_row.addWidget(QLabel("坐标类型"))
        self.kind_combo = QComboBox()
        for key, label in KINDS:
            self.kind_combo.addItem(f"{label}（{key}）", key)
        self.kind_combo.currentIndexChanged.connect(self._on_kind_changed)
        kind_row.addWidget(self.kind_combo, 1)
        layout.addLayout(kind_row)

        self.hint = QLabel()
        self.hint.setObjectName("hint")
        layout.addWidget(self.hint)

        # --- 坐标与数组 ---
        convert_box = QGroupBox("坐标与数组")
        convert_layout = QVBoxLayout(convert_box)

        value_row = QHBoxLayout()
        value_row.addWidget(QLabel("坐标值"))
        self.value_edit = QLineEdit()
        self.value_edit.setPlaceholderText("例如 1234")
        value_row.addWidget(self.value_edit, 1)
        to_array_btn = QPushButton("坐标 → 数组")
        to_array_btn.clicked.connect(self._coordinate_to_array)
        value_row.addWidget(to_array_btn)
        convert_layout.addLayout(value_row)

        array_row = QHBoxLayout()
        array_row.addWidget(QLabel("数组"))
        self.array_edit = QLineEdit()
        self.array_edit.setPlaceholderText("用空格或逗号分隔")
        array_row.addWidget(self.array_edit, 1)
        to_value_btn = QPushButton("数组 → 坐标")
        to_value_btn.clicked.connect(self._array_to_coordinate)
        array_row.addWidget(to_value_btn)
        convert_layout.addLayout(array_row)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFont(QFont("Consolas", 9))
        self.output.setFixedHeight(110)
        convert_layout.addWidget(self.output)
        layout.addWidget(convert_box)

        # --- 压缩坐标 ---
        compress_box = QGroupBox("压缩坐标（16 个对称操作）")
        compress_layout = QVBoxLayout(compress_box)

        compress_row = QHBoxLayout()
        compress_row.addWidget(QLabel("原始坐标"))
        self.compress_edit = QLineEdit()
        self.compress_edit.setPlaceholderText("输入要压缩的坐标值")
        compress_row.addWidget(self.compress_edit, 1)
        compress_btn = QPushButton("算等价坐标")
        compress_btn.clicked.connect(self._compress)
        compress_row.addWidget(compress_btn)
        compress_layout.addLayout(compress_row)

        self.compress_output = QPlainTextEdit()
        self.compress_output.setReadOnly(True)
        self.compress_output.setFont(QFont("Consolas", 9))
        compress_layout.addWidget(self.compress_output)
        layout.addWidget(compress_box, 1)

        # --- 剪枝表查询 ---
        prune_box = QGroupBox("剪枝表")
        prune_layout = QVBoxLayout(prune_box)

        self.prune_combo = QComboBox()
        for spec in PRUNING_TABLES:
            self.prune_combo.addItem(spec["label"], spec["key"])
        self.prune_combo.currentIndexChanged.connect(self._on_prune_kind_changed)
        prune_layout.addWidget(self.prune_combo)

        prune_row = QHBoxLayout()
        self.prune_first_label = QLabel("twist")
        self.prune_first_edit = QLineEdit()
        self.prune_first_edit.setPlaceholderText("第一个坐标")
        self.prune_second_label = QLabel("slice")
        self.prune_second_edit = QLineEdit()
        self.prune_second_edit.setPlaceholderText("第二个坐标")
        prune_btn = QPushButton("查询")
        prune_btn.clicked.connect(self._query_pruning)
        prune_row.addWidget(self.prune_first_label)
        prune_row.addWidget(self.prune_first_edit, 1)
        prune_row.addWidget(self.prune_second_label)
        prune_row.addWidget(self.prune_second_edit, 1)
        prune_row.addWidget(prune_btn)
        prune_layout.addLayout(prune_row)

        self.prune_output = QLabel("")
        self.prune_output.setObjectName("hint")
        self.prune_output.setWordWrap(True)
        prune_layout.addWidget(self.prune_output)
        layout.addWidget(prune_box)

        self.error = QLabel()
        self.error.setObjectName("error")
        layout.addWidget(self.error)

        self._on_kind_changed()
        self._on_prune_kind_changed()

    # ------------------------------------------------------------------ 工具
    def _kind(self) -> str:
        return self.kind_combo.currentData()

    def _on_kind_changed(self) -> None:
        kind = self._kind()
        self.hint.setText(
            f"数组格式：{ARRAY_HINTS[kind]}；坐标范围 0~{COORDINATE_MAX[kind]}"
        )
        self.error.setText("")
        self.output.clear()
        self.compress_output.clear()

    def _parse_value(self, edit: QLineEdit) -> int | None:
        kind = self._kind()
        text = edit.text().strip()
        if not text:
            self.error.setText("请输入坐标值")
            return None
        try:
            value = int(text)
        except ValueError:
            self.error.setText("坐标值必须是整数")
            return None
        if not 0 <= value <= COORDINATE_MAX[kind]:
            self.error.setText(f"坐标超出范围：0~{COORDINATE_MAX[kind]}")
            return None
        self.error.setText("")
        return value

    # ------------------------------------------------------------------ 动作
    def _coordinate_to_array(self) -> None:
        kind = self._kind()
        value = self._parse_value(self.value_edit)
        if value is None:
            return
        values = coordinate_to_array(kind, value)
        self.output.setPlainText(
            f"{KIND_LABELS[kind]} {value} →\n" + " ".join(str(v) for v in values)
        )

    def _array_to_coordinate(self) -> None:
        kind = self._kind()
        text = self.array_edit.text().replace(",", " ").replace("，", " ")
        try:
            values = [int(part) for part in text.split()]
        except ValueError:
            self.error.setText("数组里只能有整数")
            return
        try:
            value = array_to_coordinate(kind, values)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.error.setText("")
        self.output.setPlainText(
            f"{KIND_LABELS[kind]} 数组 →\n坐标值 {value}"
        )

    def _compress(self) -> None:
        kind = self._kind()
        value = self._parse_value(self.compress_edit)
        if value is None:
            return
        equivalents = equivalent_coordinates(kind, value)
        self.compress_output.setPlainText(
            f"等价坐标（{len(equivalents)} 个，已排序）：\n"
            + " ".join(str(v) for v in equivalents)
            + f"\n\n压缩坐标：{equivalents[0]}"
        )

    # ------------------------------------------------------------------ 剪枝表
    def _prune_spec(self):
        key = self.prune_combo.currentData()
        return next(spec for spec in PRUNING_TABLES if spec["key"] == key)

    def _on_prune_kind_changed(self) -> None:
        spec = self._prune_spec()
        self.prune_first_label.setText(
            f"{spec['first']}（0~{spec['first_max']}）"
        )
        self.prune_second_label.setText(
            f"{spec['second']}（0~{spec['second_max']}）"
        )
        self.prune_output.setText("")

    def _query_pruning(self) -> None:
        spec = self._prune_spec()
        try:
            first = int(self.prune_first_edit.text().strip())
            second = int(self.prune_second_edit.text().strip())
        except ValueError:
            self.prune_output.setText("两个坐标都必须是整数")
            return
        try:
            value = pruning_value(spec["key"], first, second)
        except (TablesNotReady, ValueError) as exc:
            self.prune_output.setText(str(exc))
            return
        if value is None:
            self.prune_output.setText("该坐标组合不可达")
        else:
            self.prune_output.setText(
                f"{spec['first']}={first}，{spec['second']}={second}"
                f" → 距离 {value} 步"
            )
