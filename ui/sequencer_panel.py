"""旋转序列器窗口：输入、序列线、执行按钮，独立于求解器。"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QVBoxLayout, QWidget

from ui.sequence_runner_widget import SequenceRunnerWidget


class SequencerPanel(QDialog):
    """非模态旋转序列器窗口，执行控制交给主窗口。"""

    executeRequested = Signal(list)
    pauseRequested = Signal()
    stepForwardRequested = Signal()
    stepBackwardRequested = Signal()
    saveRequested = Signal(list)
    finishRequested = Signal()
    sequenceEdited = Signal()
    nodeClicked = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("旋转序列器")
        self.resize(520, 430)
        self.setModal(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)

        self.sequence_runner = SequenceRunnerWidget(self)
        runner = self.sequence_runner
        runner.executeRequested.connect(self.executeRequested.emit)
        runner.pauseRequested.connect(self.pauseRequested.emit)
        runner.stepForwardRequested.connect(self.stepForwardRequested.emit)
        runner.stepBackwardRequested.connect(self.stepBackwardRequested.emit)
        runner.saveRequested.connect(self.saveRequested.emit)
        runner.finishRequested.connect(self.finishRequested.emit)
        runner.sequenceEdited.connect(self.sequenceEdited.emit)
        runner.nodeClicked.connect(self.nodeClicked.emit)
        layout.addWidget(runner)
        layout.addStretch(1)
