"""二阶魔方独立入口。

    python app2.py                 # 打开二阶窗口
    python app2.py --selftest      # 启动 1 秒后自动退出
    python app2.py --screenshot x.png   # 启动后截图并退出
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from core.enums import set_colorblind_friendly
from ui.app_controller import AppController
from ui.app_icon import app_icon
from ui.app_settings import load_settings
from ui.theme import DEFAULT_THEME_KEY, apply_to_app


def main() -> int:
    app = QApplication(sys.argv)
    app.setWindowIcon(app_icon())
    set_colorblind_friendly(bool(load_settings()["colorblind_friendly"]))
    apply_to_app(app, DEFAULT_THEME_KEY)

    controller = AppController(app)
    controller.start("cube2")
    window = controller.current
    if window is None:
        return 0

    if "--screenshot" in sys.argv:
        index = sys.argv.index("--screenshot")
        path = sys.argv[index + 1] if len(sys.argv) > index + 1 else "cube2.png"

        def capture() -> None:
            image = window.grab()
            if image.save(path):
                print(f"[截图] {path}  {image.width()}x{image.height()}")
            else:
                print(f"[截图失败] {path}")
            app.quit()

        QTimer.singleShot(900, capture)
    elif "--selftest" in sys.argv:
        QTimer.singleShot(1000, app.quit)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
