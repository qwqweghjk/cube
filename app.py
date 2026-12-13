"""程序入口。

    python app.py                 # 启动选择窗口：三阶 / 简易三阶 / 二阶 / 金字塔
    python app.py --cube3-simple  # 直接进入简易三阶
    python app.py --cube2         # 直接进入二阶
    python app.py --pyraminx      # 直接进入金字塔
    python app.py --selftest      # 三阶冒烟测试，启动 1 秒后退出

注意：QSurfaceFormat 必须在 QApplication 创建**之前**设置，否则 OpenGL 版本
和多重采样不会生效。
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtWidgets import QApplication


def configure_surface_format() -> None:
    fmt = QSurfaceFormat()
    fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    fmt.setDepthBufferSize(24)
    fmt.setStencilBufferSize(8)
    fmt.setSamples(16)  # 16x MSAA（驱动不支持时自动降级），减轻贴纸边缘锯齿
    fmt.setSwapInterval(1)
    QSurfaceFormat.setDefaultFormat(fmt)


def _capture(window, path: str) -> None:
    """截一张图并统计非背景像素，用来确认"确实画出了东西"。"""
    img = window.view.grabFramebuffer()
    img.save(path)

    bg = window.view.background_rgb()  # 跟随当前主题的 3D 背景色
    total = 0
    painted = 0
    step = 4
    for y in range(0, img.height(), step):
        for x in range(0, img.width(), step):
            c = img.pixelColor(x, y)
            total += 1
            if abs(c.red() - bg[0]) + abs(c.green() - bg[1]) + abs(c.blue() - bg[2]) > 20:
                painted += 1
    print(f"[截图] {path}  {img.width()}x{img.height()}  非背景像素 {painted}/{total} "
          f"({painted / max(total, 1):.1%})")


def _capture_widget(window, path: str) -> None:
    """截取普通 QWidget 窗口（二阶窗口用）。"""
    img = window.grab()
    img.save(path)
    print(f"[截图] {path}  {img.width()}x{img.height()}")


def main() -> int:
    configure_surface_format()
    app = QApplication(sys.argv)

    # 启动器 / 各魔方窗口需要主题和配色；三阶窗口随后会再应用一次
    from core.enums import set_colorblind_friendly
    from ui.app_controller import AppController
    from ui.app_icon import app_icon
    from ui.app_settings import load_settings
    from ui.theme import DEFAULT_THEME_KEY, THEMES, apply_to_app

    app.setWindowIcon(app_icon())

    settings = load_settings()
    set_colorblind_friendly(bool(settings["colorblind_friendly"]))
    theme_key = settings.get("theme", DEFAULT_THEME_KEY)
    if theme_key not in THEMES:
        theme_key = DEFAULT_THEME_KEY
    apply_to_app(app, theme_key)

    controller = AppController(app)

    # --cube3-simple / --cube2 / --pyraminx：直接打开对应窗口，跳过启动器
    direct_choice = None
    if "--cube3-simple" in sys.argv:
        direct_choice = "cube3-simple"
    elif "--pyraminx" in sys.argv:
        direct_choice = "pyraminx"
    elif "--cube2" in sys.argv:
        direct_choice = "cube2"
    if direct_choice is not None:
        controller.start(direct_choice)
        window = controller.current
        if window is None:
            return 0
        if "--screenshot" in sys.argv:
            index = sys.argv.index("--screenshot")
            path = (
                sys.argv[index + 1]
                if len(sys.argv) > index + 1
                else f"{direct_choice}.png"
            )
            capture = _capture if direct_choice == "cube3-simple" else _capture_widget
            QTimer.singleShot(
                900, lambda: (capture(window, path), app.quit())
            )
        elif "--selftest" in sys.argv:
            QTimer.singleShot(1000, app.quit)
        return app.exec()

    # 带三阶调试参数时直接进三阶，保持原有自动化行为
    three_flags = {
        "--moves",
        "--spaces",
        "--show",
        "--opacity",
        "--screenshot",
        "--selftest",
    }
    if any(flag in sys.argv for flag in three_flags):
        controller.start("cube3")
        window = controller.current
        if window is None:
            return 0

        # 在 QApplication 之后导入，避免 Qt 过早初始化
        from core.moves import parse_algorithm

        # --spaces 3   一次开多个空间（调试/截图用）
        if "--spaces" in sys.argv:
            idx = sys.argv.index("--spaces")
            try:
                count = int(sys.argv[idx + 1])
            except (IndexError, ValueError):
                count = 1
            for _ in range(max(0, count - 1)):
                window.canvas.add_space()

        # --moves "U R F'"   先执行几步旋转（不播动画），用于截图核对
        if "--moves" in sys.argv:
            idx = sys.argv.index("--moves")
            text = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else ""
            for move in parse_algorithm(text):
                window.view.apply_instant(move)

        # --show axes,block_slots,sticker_slots,face_slots   （调试/截图用）
        if "--show" in sys.argv:
            idx = sys.argv.index("--show")
            wanted = (
                set(sys.argv[idx + 1].split(","))
                if len(sys.argv) > idx + 1
                else set()
            )
            for name in window.view.visible_layers:
                window.view.visible_layers[name] = (
                    name in wanted or "all" in wanted
                )

        if "--opacity" in sys.argv:
            idx = sys.argv.index("--opacity")
            window.view.set_block_opacity(float(sys.argv[idx + 1]))

        window.show()

        if "--screenshot" in sys.argv:
            idx = sys.argv.index("--screenshot")
            path = (
                sys.argv[idx + 1]
                if len(sys.argv) > idx + 1
                else "screenshot.png"
            )
            QTimer.singleShot(
                900, lambda: (_capture(window, path), app.quit())
            )
        elif "--selftest" in sys.argv:
            QTimer.singleShot(1000, app.quit)

        return app.exec()

    # 正常启动：先显示启动器
    controller.start()
    if controller.current is None:
        return 0
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
