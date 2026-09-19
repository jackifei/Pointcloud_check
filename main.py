"""三维点云视觉检测软件入口。

运行：python main.py（建议使用 conda 环境 python312pack）。
启动流程：创建 QApplication -> 应用全局深色主题 -> 打开主窗口。
"""

from __future__ import annotations

import sys

from PyQt6.QtWidgets import QApplication

from app.main_window import MainWindow
from app.theme import APP_STYLESHEET


def main() -> int:
    """创建应用与主窗口，进入 Qt 事件循环。"""
    app = QApplication(sys.argv)
    app.setApplicationName("single_check Demo")
    app.setOrganizationName("single_check")
    app.setStyleSheet(APP_STYLESHEET)

    window = MainWindow()
    window.show()
    return app.exec()

# 20260919
if __name__ == "__main__":
    raise SystemExit(main())
