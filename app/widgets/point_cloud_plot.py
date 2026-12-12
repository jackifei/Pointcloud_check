"""基于 pyqtgraph 的二维投影图表与剖面测量工具。

用于模板编辑页右侧显示区：
- 显示当前视角投影后的点云波形
- 图表下方提供测量工具条（枚举选择）
- 两条可拖动竖线设置采样区域
- 点击“拟合”后在图上叠加显示拟合结果，并弹出数值结果
"""

from __future__ import annotations

from enum import Enum

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from algorithms.pointcheck.profile_measure import (
    fit_circle,
    fit_line,
    line_angle_deg,
    split_at_valley,
)
from drivers.pointcloud import write_points_dxf


class MeasurementTool(Enum):
    """剖面测量工具枚举。"""

    LINE_FIT = "直线拟合"
    CORNER_FIT = "圆角拟合计算"
    LINE_ANGLE = "直线夹角"
    HEIGHT_DISTANCE = "高度距离计算"
    TWO_LINE_DISTANCE = "两直线距离"
    TWO_POINT_DISTANCE = "两点距离"


class PointCloudPlotWidget(QWidget):
    """二维点云投影图表，带剖面测量工具条。"""

    # 请求把当前测量配置加入检测流程列表：参数为步骤 dict
    add_to_flow_requested = pyqtSignal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.plot = pg.PlotWidget()
        self.plot.setBackground("#1e1e1e")
        self.plot.showGrid(x=True, y=True, alpha=0.2)
        self.plot.setLabel("bottom", "投影横轴（右方向）")
        self.plot.setLabel("left", "投影纵轴（上方向）")
        layout.addWidget(self.plot, 1)

        # 图表下方工具条
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        toolbar.addWidget(QLabel("测量工具"))
        self.tool_combo = QComboBox()
        self.tool_combo.addItems([tool.value for tool in MeasurementTool])
        toolbar.addWidget(self.tool_combo)
        self.fit_button = QPushButton("拟合")
        self.clear_fit_button = QPushButton("清除拟合")
        self.export_dxf_button = QPushButton("另存为 DXF")
        self.add_to_flow_button = QPushButton("添加到流程")
        toolbar.addWidget(self.fit_button)
        toolbar.addWidget(self.clear_fit_button)
        toolbar.addWidget(self.export_dxf_button)
        toolbar.addWidget(self.add_to_flow_button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        self._points: np.ndarray | None = None
        self._fit_items: list = []

        # 两条可拖动竖线，用于设置采样区域
        self.region_line_a = pg.InfiniteLine(
            angle=90,
            movable=True,
            pen=pg.mkPen("#e6a23c", width=1, style=Qt.PenStyle.DashLine),
        )
        self.region_line_b = pg.InfiniteLine(
            angle=90,
            movable=True,
            pen=pg.mkPen("#e6a23c", width=1, style=Qt.PenStyle.DashLine),
        )
        self.region_line_a.setZValue(10)
        self.region_line_b.setZValue(10)
        self.plot.addItem(self.region_line_a)
        self.plot.addItem(self.region_line_b)
        self.region_line_a.hide()
        self.region_line_b.hide()

        self.fit_button.clicked.connect(self._on_fit)
        self.clear_fit_button.clicked.connect(self.clear_fit)
        self.export_dxf_button.clicked.connect(self._on_export_dxf)
        self.add_to_flow_button.clicked.connect(self._on_add_to_flow)

    # ------------------------------------------------------------------ 数据

    def set_projected_points(self, points: np.ndarray | None) -> None:
        """设置 (N, 2) 投影点并重绘波形。"""
        self.clear_fit()
        self.plot.clear()
        self._points = None
        self.region_line_a.hide()
        self.region_line_b.hide()
        self.plot.addItem(self.region_line_a)
        self.plot.addItem(self.region_line_b)

        if points is None or len(points) == 0:
            return

        self._points = np.asarray(points, dtype=np.float64)
        self.plot.plot(
            self._points[:, 0],
            self._points[:, 1],
            pen=pg.mkPen("#4ec9b0", width=1.2),
            symbol="o",
            symbolSize=3,
            symbolBrush="#39d5a8",
            symbolPen=None,
        )

        x_min = float(self._points[:, 0].min())
        x_max = float(self._points[:, 0].max())
        span = x_max - x_min if x_max > x_min else 1.0
        self.region_line_a.setValue(x_min + span * 0.2)
        self.region_line_b.setValue(x_min + span * 0.8)
        self.region_line_a.show()
        self.region_line_b.show()

    def has_data(self) -> bool:
        """返回图表当前是否已有投影数据。"""
        return self._points is not None and len(self._points) > 0

    # ------------------------------------------------------------------ 拟合

    def _region_points(self) -> np.ndarray:
        x1 = self.region_line_a.value()
        x2 = self.region_line_b.value()
        return self._points_in_range(min(x1, x2), max(x1, x2))

    def _points_in_range(self, low: float, high: float) -> np.ndarray:
        if self._points is None or len(self._points) == 0:
            return np.zeros((0, 2), dtype=np.float64)
        mask = (self._points[:, 0] >= low) & (self._points[:, 0] <= high)
        return self._points[mask]

    def clear_fit(self) -> None:
        """移除图上所有拟合叠加元素。"""
        for item in self._fit_items:
            try:
                self.plot.removeItem(item)
            except Exception:
                pass
        self._fit_items = []

    def _on_export_dxf(self) -> None:
        """把当前图表中的投影点另存为 DXF 多段线。"""
        if self._points is None or len(self._points) == 0:
            QMessageBox.information(self, "导出 DXF", "当前没有可导出的投影点云。")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "另存为 DXF",
            "投影.dxf",
            "DXF 文件 (*.dxf)",
        )
        if not path:
            return
        try:
            write_points_dxf(path, self._points)
        except OSError as exc:
            QMessageBox.warning(self, "导出 DXF", f"导出失败：{exc}")
            return
        QMessageBox.information(self, "导出 DXF", f"已导出：{path}")

    def _add_line(self, x0, y0, x1, y1, color: str = "#f48771") -> None:
        item = self.plot.plot([x0, x1], [y0, y1], pen=pg.mkPen(color, width=2))
        self._fit_items.append(item)

    def _add_circle(self, cx, cy, radius, color: str = "#f48771") -> None:
        angles = np.linspace(0.0, 2.0 * np.pi, 360)
        item = self.plot.plot(
            cx + radius * np.cos(angles),
            cy + radius * np.sin(angles),
            pen=pg.mkPen(color, width=2),
        )
        self._fit_items.append(item)

    def _add_marker(self, x, y, color: str = "#f48771") -> None:
        item = self.plot.plot(
            [x],
            [y],
            pen=None,
            symbol="o",
            symbolSize=8,
            symbolBrush=color,
            symbolPen=None,
        )
        self._fit_items.append(item)

    def _on_add_to_flow(self) -> None:
        """把当前测量工具与采样区域作为一个步骤加入检测流程。"""
        if self._points is None or len(self._points) == 0:
            QMessageBox.information(self, "添加到流程", "当前没有可测量的投影点云。")
            return
        tool = MeasurementTool(self.tool_combo.currentText())
        low, high = sorted((self.region_line_a.value(), self.region_line_b.value()))
        self.add_to_flow_requested.emit(
            {"tool": tool, "lo": low, "hi": high, "result": None}
        )

    def execute_flow(self, steps: list[dict]) -> list[dict]:
        """按步骤列表依次执行测量，在图上叠加显示并回填结果。"""
        self.clear_fit()
        for step in steps:
            tool = step.get("tool")
            low = float(step.get("lo", 0.0))
            high = float(step.get("hi", 0.0))
            region = self._points_in_range(min(low, high), max(low, high))
            if len(region) < 2:
                step["result"] = {"错误": "采样区域内点数不足"}
                continue
            try:
                step["result"] = self._compute_and_draw(tool, region)
            except ValueError as exc:
                step["result"] = {"错误": str(exc)}
        return steps

    def _on_fit(self) -> None:
        region = self._region_points()
        if len(region) < 2:
            QMessageBox.information(self, "拟合", "采样区域内点数不足，请调整两条竖线。")
            return
        tool = MeasurementTool(self.tool_combo.currentText())
        self.clear_fit()
        try:
            result = self._compute_and_draw(tool, region)
        except ValueError as exc:
            QMessageBox.warning(self, "拟合", str(exc))
            return
        self._show_result_dialog(tool, result)

    def _compute_and_draw(self, tool: MeasurementTool, region: np.ndarray) -> dict:
        """对区域内点执行指定测量，在图上叠加显示并返回结果。"""
        x = region[:, 0]
        y = region[:, 1]

        if tool is MeasurementTool.LINE_FIT:
            line = fit_line(x, y)
            k, b = line["slope"], line["intercept"]
            self._add_line(x.min(), k * x.min() + b, x.max(), k * x.max() + b)
            return {
                "拟合直线": f"y = {k:.6f}x + {b:.6f}",
                "斜率 k": f"{k:.6f}",
                "截距 b": f"{b:.6f}",
                "RMS": f"{line['rms']:.6f}",
                "点数": str(line["point_count"]),
            }

        if tool is MeasurementTool.CORNER_FIT:
            circle = fit_circle(x, y)
            self._add_circle(circle["cx"], circle["cy"], circle["radius"])
            return {
                "圆心 x": f"{circle['cx']:.4f}",
                "圆心 y": f"{circle['cy']:.4f}",
                "半径 R": f"{circle['radius']:.4f}",
                "RMS": f"{circle['rms']:.6f}",
                "点数": str(circle["point_count"]),
            }

        if tool is MeasurementTool.LINE_ANGLE:
            left, right, split_x = split_at_valley(region)
            line_l = fit_line(left[:, 0], left[:, 1])
            line_r = fit_line(right[:, 0], right[:, 1])
            self._draw_two_lines(left, line_l, right, line_r)
            angle_l = line_angle_deg(line_l["slope"])
            angle_r = line_angle_deg(line_r["slope"])
            return {
                "分割位置 x": f"{split_x:.4f}",
                "左段角度": f"{angle_l:.4f}°",
                "右段角度": f"{angle_r:.4f}°",
                "两直线夹角": f"{abs(angle_l - angle_r):.4f}°",
            }

        if tool is MeasurementTool.TWO_LINE_DISTANCE:
            left, right, split_x = split_at_valley(region)
            line_l = fit_line(left[:, 0], left[:, 1])
            line_r = fit_line(right[:, 0], right[:, 1])
            self._draw_two_lines(left, line_l, right, line_r)
            y_l = line_l["slope"] * split_x + line_l["intercept"]
            y_r = line_r["slope"] * split_x + line_r["intercept"]
            distance = abs(y_r - y_l)
            self._add_marker(split_x, (y_l + y_r) / 2.0)
            return {
                "测量位置 x": f"{split_x:.4f}",
                "两直线距离": f"{distance:.6f}",
            }

        if tool is MeasurementTool.HEIGHT_DISTANCE:
            max_index = int(np.argmax(y))
            min_index = int(np.argmin(y))
            self._add_marker(x[max_index], y[max_index], "#39d5a8")
            self._add_marker(x[min_index], y[min_index], "#f48771")
            return {
                "最高点": f"({x[max_index]:.4f}, {y[max_index]:.4f})",
                "最低点": f"({x[min_index]:.4f}, {y[min_index]:.4f})",
                "高度差": f"{float(y.max() - y.min()):.6f}",
            }

        if tool is MeasurementTool.TWO_POINT_DISTANCE:
            p0 = region[0]
            p1 = region[-1]
            distance = float(np.linalg.norm(p1 - p0))
            self._add_marker(p0[0], p0[1])
            self._add_marker(p1[0], p1[1])
            self._add_line(p0[0], p0[1], p1[0], p1[1], "#39d5a8")
            return {
                "起点": f"({p0[0]:.4f}, {p0[1]:.4f})",
                "终点": f"({p1[0]:.4f}, {p1[1]:.4f})",
                "两点距离": f"{distance:.6f}",
            }

        raise ValueError(f"不支持的测量工具：{tool.value}")

    def _draw_two_lines(self, left, line_l, right, line_r) -> None:
        k_l, b_l = line_l["slope"], line_l["intercept"]
        k_r, b_r = line_r["slope"], line_r["intercept"]
        self._add_line(
            left[:, 0].min(), k_l * left[:, 0].min() + b_l,
            left[:, 0].max(), k_l * left[:, 0].max() + b_l,
        )
        self._add_line(
            right[:, 0].min(), k_r * right[:, 0].min() + b_r,
            right[:, 0].max(), k_r * right[:, 0].max() + b_r,
        )

    def _show_result_dialog(self, tool: MeasurementTool, result: dict[str, str]) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{tool.value} 结果")
        dialog.setMinimumWidth(320)
        form = QFormLayout(dialog)
        for key, value in result.items():
            form.addRow(QLabel(key), QLabel(value))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        dialog.exec()
