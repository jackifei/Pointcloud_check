"""仿 VSCode 的底部状态栏。

左侧显示系统就绪 / FPS / 点数 / 硬件 / 相机 / 当前页面，
右侧显示用户 / 模板 / 时钟。通过 add_item / set_status 动态更新。
"""

from __future__ import annotations

from PyQt6.QtCore import QDateTime, QTimer
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget


class StatusBar(QFrame):
    """仿 VSCode 的底部状态栏。

    继承 QFrame 以便主题中的 `QFrame#statusBar` 选择器生效，
    从而渲染出深蓝背景（若用 QWidget 该样式不会命中）。
    """

    COLORS = {
        "ok": "#d8f5e6",
        "warn": "#fff1cc",
        "error": "#ffd6d6",
        "info": "#ffffff",
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("statusBar")
        self.setFixedHeight(28)

        root = QHBoxLayout(self)
        root.setContentsMargins(8, 0, 8, 0)
        root.setSpacing(6)

        self.left_layout = QHBoxLayout()
        self.left_layout.setSpacing(6)
        self.right_layout = QHBoxLayout()
        self.right_layout.setSpacing(6)

        root.addLayout(self.left_layout)
        root.addStretch(1)
        root.addLayout(self.right_layout)

        self._items: dict[str, QLabel] = {}
        self._kinds: dict[str, str] = {}

        # 左侧状态项：用于系统就绪、硬件连接、相机连接和当前页面。
        self.add_item("ready", "就绪", kind="ok")
        self.add_item("fps", "FPS: --")
        self.add_item("image_size", "点数: --")
        self.add_item("hardware", "硬件: 未连接", kind="warn")
        # 设备状态更新示例：
        # self.set_status("camera", "设备: 已连接 TOF-3D-01", kind="ok")
        self.add_item("camera", "设备: 未连接", kind="warn")
        self.add_item("page", "界面: 点云设备管理")

        # 插入点：新增全局状态项时，在这里继续调用 add_item 即可。

        self.add_item("user", "用户: 管理员", side="right")
        self.add_item("template", "模板: 默认产品A", side="right")
        self.add_item("clock", "", side="right")

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start()
        self._update_clock()

    def add_item(
        self,
        key: str,
        text: str,
        *,
        side: str = "left",
        kind: str = "info",
    ) -> QLabel:
        label = QLabel(text)
        label.setObjectName("statusText")
        self._set_color(label, kind)

        layout = self.right_layout if side == "right" else self.left_layout
        layout.addWidget(label)
        self._items[key] = label
        self._kinds[key] = kind
        return label

    def set_status(self, key: str, text: str, kind: str = "info") -> None:
        """更新状态项。

        kind 可选 info / ok / warn / error。
        例如相机连接成功：set_status("camera", "相机: 已连接", "ok")
        """
        if key not in self._items:
            self.add_item(key, text, kind=kind)
            return
        self._items[key].setText(text)
        # 仅当状态类型变化时才重设样式，避免时钟等高频更新反复 setStyleSheet。
        if self._kinds.get(key) != kind:
            self._set_color(self._items[key], kind)
            self._kinds[key] = kind

    def show_message(self, message: str, timeout_ms: int = 5000) -> None:
        self.set_status("ready", message, kind="info")
        QTimer.singleShot(timeout_ms, lambda: self.set_status("ready", "就绪", kind="ok"))

    def _set_color(self, label: QLabel, kind: str) -> None:
        color = self.COLORS.get(kind, self.COLORS["info"])
        label.setStyleSheet(f"color: {color};")

    def _update_clock(self) -> None:
        now = QDateTime.currentDateTime().toString("yyyy-MM-dd HH:mm:ss")
        self.set_status("clock", now)
