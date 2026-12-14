"""基于 pyqtgraph 的二维投影图表与剖面测量工具。

用于模板编辑页右侧显示区：
- 显示当前视角投影后的点云波形
- 图表下方提供测量工具条（枚举选择）
- 两条可拖动竖线设置采样区域
- 点击“拟合”后在图上叠加显示拟合结果，并弹出数值结果
"""

from __future__ import annotations

import math
from enum import Enum

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from algorithms.pointcheck.profile_measure import (
    fit_circle,
    fit_circle_ransac,
    fit_line,
    fit_line_ransac,
    line_angle_deg,
    smooth_profile,
    split_at_valley,
)
from drivers.pointcloud import write_points_dxf


class MeasurementTool(Enum):
    """剖面测量工具枚举。"""

    LINE_FIT = "直线拟合"
    CORNER_FIT = "圆角拟合计算"
    LINE_ANGLE = "直线夹角"
    LINE_HEIGHT_DIFFERENCE = "直线高度差计算"
    TWO_LINE_DISTANCE = "两条直线间距"
    TWO_POINT_DISTANCE = "两点距离"
    SMOOTH_FILTER = "数据平滑滤波"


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

        # 图表下方：采样区域两条竖线的实时坐标
        self.region_label = QLabel("采样区域：--")
        self.region_label.setStyleSheet("color: #9d9d9d;")
        layout.addWidget(self.region_label)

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

        # 工具参数设定模块（随测量工具切换重建）
        self.tool_params_group = QGroupBox("工具参数设定")
        self.tool_params_form = QFormLayout(self.tool_params_group)
        layout.addWidget(self.tool_params_group)

        self._points: np.ndarray | None = None
        self._fit_items: list = []
        self._scatter_item = None
        self._flow_steps_ref: list[dict] = []
        self._pending_params: dict | None = None
        self._param_widgets: dict[str, QWidget] = {}
        self._range_value: QLabel | None = None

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

        self.region_line_a.sigPositionChanged.connect(self._on_region_line_changed)
        self.region_line_b.sigPositionChanged.connect(self._on_region_line_changed)
        self.tool_combo.currentTextChanged.connect(self._on_tool_changed)
        self.fit_button.clicked.connect(self._on_fit)
        self.clear_fit_button.clicked.connect(self.clear_fit)
        self.export_dxf_button.clicked.connect(self._on_export_dxf)
        self.add_to_flow_button.clicked.connect(self._on_add_to_flow)
        self._rebuild_tool_params()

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
            self._update_region_label()
            return

        self._points = np.asarray(points, dtype=np.float64)
        self._scatter_item = self._add_scatter(self._points)

        x_min = float(self._points[:, 0].min())
        x_max = float(self._points[:, 0].max())
        span = x_max - x_min if x_max > x_min else 1.0
        self.region_line_a.setValue(x_min + span * 0.2)
        self.region_line_b.setValue(x_min + span * 0.8)
        self.region_line_a.show()
        self.region_line_b.show()
        self._update_region_label()

    def has_data(self) -> bool:
        """返回图表当前是否已有投影数据。"""
        return self._points is not None and len(self._points) > 0

    def _add_scatter(self, points: np.ndarray):
        """按当前样式绘制散点波形并返回图形项。"""
        return self.plot.plot(
            points[:, 0],
            points[:, 1],
            pen=pg.mkPen("#4ec9b0", width=1.2),
            symbol="o",
            symbolSize=3,
            symbolBrush="#39d5a8",
            symbolPen=None,
        )

    def _replace_points(self, points: np.ndarray) -> None:
        """用新数据替换当前工作点并重绘散点波形。"""
        self._points = np.asarray(points, dtype=np.float64)
        if self._scatter_item is not None:
            try:
                self.plot.removeItem(self._scatter_item)
            except Exception:
                pass
        self._scatter_item = self._add_scatter(self._points)

    def set_flow_steps_ref(self, steps: list[dict]) -> None:
        """设置检测流程步骤列表引用，供“工具参数设定”选择拟合直线。"""
        self._flow_steps_ref = steps

    def refresh_tool_params(self) -> None:
        """重建工具参数模块（例如切换模板后刷新可选直线列表）。"""
        self._rebuild_tool_params()

    def _on_region_line_changed(self, *_args) -> None:
        self._update_region_label()

    def _update_region_label(self) -> None:
        if not self.has_data():
            self.region_label.setText("采样区域：--")
            if self._range_value is not None:
                self._range_value.setText("--")
            return
        x1 = float(self.region_line_a.value())
        x2 = float(self.region_line_b.value())
        low, high = (x1, x2) if x1 <= x2 else (x2, x1)
        self.region_label.setText(
            f"采样区域：左 X = {low:.4f}，右 X = {high:.4f}（宽度 {high - low:.4f}）"
        )
        if self._range_value is not None:
            self._range_value.setText(f"[{low:.4f} ~ {high:.4f}]")

    def _on_tool_changed(self, _text: str) -> None:
        self._rebuild_tool_params()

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

    def _apply_smoothing(self, low: float, high: float, method: str, width: int) -> None:
        """对 [low, high] 区间的点做平滑，并用平滑结果替换该区间的工作数据。"""
        if self._points is None or len(self._points) == 0:
            return
        region = self._points_in_range(min(low, high), max(low, high))
        if len(region) == 0:
            return
        smoothed = smooth_profile(region, method=method, width=width)
        mask = (self._points[:, 0] >= min(low, high)) & (
            self._points[:, 0] <= max(low, high)
        )
        outside = self._points[~mask]
        new_points = np.vstack([outside, smoothed])
        order = np.argsort(new_points[:, 0], kind="stable")
        self._replace_points(new_points[order])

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

    def _add_line(self, x0, y0, x1, y1, color: str = "#ff0000") -> None:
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

    def _rebuild_tool_params(self) -> None:
        """按当前测量工具重建参数设定模块。"""
        while self.tool_params_form.rowCount():
            self.tool_params_form.removeRow(0)
        self._param_widgets = {}
        self._range_value = None

        tool = MeasurementTool(self.tool_combo.currentText())

        if tool in (MeasurementTool.LINE_FIT, MeasurementTool.CORNER_FIT):
            algo = QComboBox()
            algo.addItems(["最小二乘", "RANSAC"])
            self.tool_params_form.addRow("拟合算法", algo)
            code = QLineEdit()
            code.setPlaceholderText("例如 L1 / R1")
            self.tool_params_form.addRow("结果代号", code)
            self._param_widgets["algorithm"] = algo
            self._param_widgets["code"] = code
            algo.currentTextChanged.connect(self._sync_params)
            code.textChanged.connect(self._sync_params)
            if tool is MeasurementTool.LINE_FIT:
                self._range_value = QLabel("--")
                self.tool_params_form.addRow("采样范围", self._range_value)
                length = QDoubleSpinBox()
                length.setRange(0.0, 100000.0)
                length.setDecimals(3)
                length.setSuffix(" mm")
                length.setSpecialValueText("自动")
                length.setValue(0.0)
                self.tool_params_form.addRow("显示长度", length)
                self._param_widgets["line_length"] = length
                length.valueChanged.connect(self._sync_params)
                self._update_region_label()

        elif tool in (
            MeasurementTool.LINE_ANGLE,
            MeasurementTool.LINE_HEIGHT_DIFFERENCE,
            MeasurementTool.TWO_LINE_DISTANCE,
        ):
            line_a = self._make_line_combo()
            line_b = self._make_line_combo()
            self.tool_params_form.addRow("直线 A", line_a)
            self.tool_params_form.addRow("直线 B", line_b)
            self._param_widgets["line_a"] = line_a
            self._param_widgets["line_b"] = line_b
            line_a.currentIndexChanged.connect(self._sync_params)
            line_b.currentIndexChanged.connect(self._sync_params)

        elif tool is MeasurementTool.SMOOTH_FILTER:
            method = QComboBox()
            method.addItems(["中值", "均值"])
            self.tool_params_form.addRow("滤波方式", method)
            width = QSpinBox()
            width.setRange(3, 101)
            width.setSingleStep(2)
            width.setValue(5)
            self.tool_params_form.addRow("窗口宽度", width)
            self._param_widgets["method"] = method
            self._param_widgets["width"] = width
            method.currentTextChanged.connect(self._sync_params)
            width.valueChanged.connect(self._sync_params)

        else:
            self.tool_params_form.addRow(QLabel("该工具无需额外参数"))

        self._sync_params()

    def _sync_params(self, *_args) -> None:
        """把参数模块当前值收集为 _pending_params。"""
        tool = MeasurementTool(self.tool_combo.currentText())
        widgets = self._param_widgets
        if not widgets:
            self._pending_params = None
            return

        if tool in (MeasurementTool.LINE_FIT, MeasurementTool.CORNER_FIT):
            algorithm_map = {"最小二乘": "least_squares", "RANSAC": "ransac"}
            params: dict = {
                "algorithm": algorithm_map.get(
                    widgets["algorithm"].currentText(), "least_squares"
                )
            }
            code = widgets["code"].text().strip()
            if code:
                params["code"] = code
            if (
                tool is MeasurementTool.LINE_FIT
                and "line_length" in widgets
                and widgets["line_length"].value() > 0
            ):
                params["line_length"] = float(widgets["line_length"].value())
            self._pending_params = params
            return

        if tool is MeasurementTool.SMOOTH_FILTER:
            self._pending_params = {
                "method": "mean" if widgets["method"].currentText() == "均值" else "median",
                "width": int(widgets["width"].value()),
            }
            return

        self._pending_params = {
            "line_a": widgets["line_a"].currentData(),
            "line_b": widgets["line_b"].currentData(),
        }

    def _line_fit_steps(self) -> list[dict]:
        """返回检测流程中可作为拟合直线来源的“直线拟合”步骤。"""
        return [
            step
            for step in (self._flow_steps_ref or [])
            if step.get("tool") is MeasurementTool.LINE_FIT
        ]

    def _line_step_label(self, step: dict) -> str:
        params = step.get("params") or {}
        code = params.get("code")
        if code:
            return f"{code}（步骤{self._step_display_index(step)}）"
        return f"步骤{self._step_display_index(step)} 直线拟合"

    def _make_line_combo(self) -> QComboBox:
        combo = QComboBox()
        combo.addItem("自动左段", "auto_left")
        combo.addItem("自动右段", "auto_right")
        for step in self._line_fit_steps():
            combo.addItem(self._line_step_label(step), f"step:{step.get('id')}")
        return combo

    def _find_step_by_id(self, step_id) -> dict | None:
        for step in self._flow_steps_ref or []:
            if str(step.get("id")) == str(step_id):
                return step
        return None

    def _step_display_index(self, step: dict) -> int:
        for index, candidate in enumerate(self._flow_steps_ref or [], start=1):
            if candidate is step:
                return index
        return 0

    def _resolve_line(self, ref, region) -> dict | None:
        """把直线引用解析为 {name, slope, intercept, x_min, x_max}。"""
        if ref in ("auto_left", "auto_right"):
            left, right, _ = split_at_valley(region)
            segment = left if ref == "auto_left" else right
            if len(segment) < 2:
                return None
            line = fit_line(segment[:, 0], segment[:, 1])
            return {
                "name": "自动左段" if ref == "auto_left" else "自动右段",
                "slope": float(line["slope"]),
                "intercept": float(line["intercept"]),
                "x_min": float(segment[:, 0].min()),
                "x_max": float(segment[:, 0].max()),
            }
        if isinstance(ref, str) and ref.startswith("step:"):
            step = self._find_step_by_id(ref.split(":", 1)[1])
            line = (step or {}).get("line")
            if not line:
                return None
            return {
                "name": self._line_step_label(step),
                "slope": float(line["slope"]),
                "intercept": float(line["intercept"]),
                "x_min": float(step.get("lo", 0.0)),
                "x_max": float(step.get("hi", 0.0)),
                "line_length": line.get("line_length"),
            }
        return None

    @staticmethod
    def _line_endpoints(k: float, b: float, x_min: float, x_max: float, length=None):
        """按给定显示长度计算线段端点；长度为 0/None 时使用采样区间。"""
        if not length or float(length) <= 0:
            return (x_min, k * x_min + b, x_max, k * x_max + b)
        x_mid = (x_min + x_max) / 2.0
        y_mid = k * x_mid + b
        theta = math.atan(k)
        half = float(length) / 2.0
        dx = half * math.cos(theta)
        dy = half * math.sin(theta)
        return (x_mid - dx, y_mid - dy, x_mid + dx, y_mid + dy)

    def _draw_resolved_line(self, line: dict) -> None:
        k, b = line["slope"], line["intercept"]
        x0, y0, x1, y1 = self._line_endpoints(
            k, b, line["x_min"], line["x_max"], line.get("line_length")
        )
        self._add_line(x0, y0, x1, y1)

    @staticmethod
    def _fit_line_with(x, y, params: dict | None):
        algorithm = (params or {}).get("algorithm", "least_squares")
        if algorithm == "ransac":
            return fit_line_ransac(x, y)
        return fit_line(x, y)

    @staticmethod
    def _fit_circle_with(x, y, params: dict | None):
        algorithm = (params or {}).get("algorithm", "least_squares")
        if algorithm == "ransac":
            return fit_circle_ransac(x, y)
        return fit_circle(x, y)

    def _on_add_to_flow(self) -> None:
        """把当前测量工具与采样区域作为一个步骤加入检测流程。"""
        if self._points is None or len(self._points) == 0:
            QMessageBox.information(self, "添加到流程", "当前没有可测量的投影点云。")
            return
        tool = MeasurementTool(self.tool_combo.currentText())
        low, high = sorted((self.region_line_a.value(), self.region_line_b.value()))
        self.add_to_flow_requested.emit(
            {
                "tool": tool,
                "lo": low,
                "hi": high,
                "result": None,
                "params": self._pending_params,
            }
        )
        self._pending_params = None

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
                step.pop("line", None)
                step.pop("circle", None)
                continue
            try:
                step["result"] = self._compute_and_draw(tool, region, step.get("params"))
            except ValueError as exc:
                step["result"] = {"错误": str(exc)}
                step.pop("line", None)
                step.pop("circle", None)
                continue
            if tool is MeasurementTool.LINE_FIT:
                line = self._fit_line_with(
                    region[:, 0], region[:, 1], step.get("params")
                )
                step["line"] = {
                    "slope": float(line["slope"]),
                    "intercept": float(line["intercept"]),
                    "code": (step.get("params") or {}).get("code", ""),
                    "line_length": (step.get("params") or {}).get("line_length"),
                }
                step.pop("circle", None)
            elif tool is MeasurementTool.CORNER_FIT:
                circle = self._fit_circle_with(
                    region[:, 0], region[:, 1], step.get("params")
                )
                step["circle"] = {
                    "cx": float(circle["cx"]),
                    "cy": float(circle["cy"]),
                    "radius": float(circle["radius"]),
                    "code": (step.get("params") or {}).get("code", ""),
                }
                step.pop("line", None)
            elif tool is MeasurementTool.SMOOTH_FILTER:
                params = step.get("params") or {}
                self._apply_smoothing(
                    low,
                    high,
                    params.get("method", "median"),
                    int(params.get("width", 5)),
                )
                step.pop("line", None)
                step.pop("circle", None)
            else:
                step.pop("line", None)
                step.pop("circle", None)
        return steps

    def _on_fit(self) -> None:
        region = self._region_points()
        if len(region) < 2:
            QMessageBox.information(self, "拟合", "采样区域内点数不足，请调整两条竖线。")
            return
        tool = MeasurementTool(self.tool_combo.currentText())
        self.clear_fit()
        try:
            result = self._compute_and_draw(tool, region, self._pending_params)
        except ValueError as exc:
            QMessageBox.warning(self, "拟合", str(exc))
            return
        if tool is MeasurementTool.SMOOTH_FILTER:
            params = self._pending_params or {}
            low, high = sorted(
                (self.region_line_a.value(), self.region_line_b.value())
            )
            self._apply_smoothing(
                low,
                high,
                params.get("method", "median"),
                int(params.get("width", 5)),
            )
        self._show_result_dialog(tool, result)

    def _compute_and_draw(
        self,
        tool: MeasurementTool,
        region: np.ndarray,
        params: dict | None = None,
    ) -> dict:
        """对区域内点执行指定测量，在图上叠加显示并返回结果。"""
        x = region[:, 0]
        y = region[:, 1]
        params = params or {}

        if tool is MeasurementTool.LINE_FIT:
            line = self._fit_line_with(x, y, params)
            k, b = line["slope"], line["intercept"]
            x0, y0, x1, y1 = self._line_endpoints(
                k, b, float(x.min()), float(x.max()), params.get("line_length")
            )
            self._add_line(x0, y0, x1, y1)
            result = {
                "拟合直线": f"y = {k:.6f}x + {b:.6f}",
                "斜率 k": f"{k:.6f}",
                "截距 b": f"{b:.6f}",
                "RMS": f"{line['rms']:.6f}",
                "点数": str(line["point_count"]),
            }
            if "inlier_count" in line:
                result["内点数"] = str(line["inlier_count"])
            return result

        if tool is MeasurementTool.CORNER_FIT:
            circle = self._fit_circle_with(x, y, params)
            self._add_circle(circle["cx"], circle["cy"], circle["radius"])
            result = {
                "圆心 x": f"{circle['cx']:.4f}",
                "圆心 y": f"{circle['cy']:.4f}",
                "半径 R": f"{circle['radius']:.4f}",
                "RMS": f"{circle['rms']:.6f}",
                "点数": str(circle["point_count"]),
            }
            if "inlier_count" in circle:
                result["内点数"] = str(circle["inlier_count"])
            return result

        if tool is MeasurementTool.LINE_ANGLE:
            line_a = self._resolve_line(params.get("line_a", "auto_left"), region)
            line_b = self._resolve_line(params.get("line_b", "auto_right"), region)
            if line_a is None or line_b is None:
                raise ValueError(
                    "所选拟合直线无结果，请先添加并执行“直线拟合”步骤"
                )
            self._draw_resolved_line(line_a)
            self._draw_resolved_line(line_b)
            angle_a = line_angle_deg(line_a["slope"])
            angle_b = line_angle_deg(line_b["slope"])
            angle = abs(angle_a - angle_b)
            return {
                "直线 A": line_a["name"],
                "直线 A 角度": f"{angle_a:.4f}°",
                "直线 B": line_b["name"],
                "直线 B 角度": f"{angle_b:.4f}°",
                "两直线夹角": f"{angle:.4f}°",
            }

        if tool is MeasurementTool.TWO_LINE_DISTANCE:
            ref_a = params.get("line_a", "auto_left")
            ref_b = params.get("line_b", "auto_right")
            line_a = self._resolve_line(ref_a, region)
            line_b = self._resolve_line(ref_b, region)
            if line_a is None or line_b is None:
                raise ValueError(
                    "所选拟合直线无结果，请先添加并执行“直线拟合”步骤"
                )
            self._draw_resolved_line(line_a)
            self._draw_resolved_line(line_b)
            if ref_a == "auto_left" and ref_b == "auto_right":
                _, _, measure_x = split_at_valley(region)
            else:
                measure_x = float((x.min() + x.max()) / 2.0)
            y_a = line_a["slope"] * measure_x + line_a["intercept"]
            y_b = line_b["slope"] * measure_x + line_b["intercept"]
            k_mean = (line_a["slope"] + line_b["slope"]) / 2.0
            distance = abs(y_b - y_a) / float(np.sqrt(1.0 + k_mean ** 2))
            self._add_marker(measure_x, (y_a + y_b) / 2.0)
            return {
                "直线 A": line_a["name"],
                "直线 B": line_b["name"],
                "测量位置 x": f"{measure_x:.4f}",
                "两条直线间距": f"{distance:.6f}",
            }

        if tool is MeasurementTool.LINE_HEIGHT_DIFFERENCE:
            ref_a = params.get("line_a", "auto_left")
            ref_b = params.get("line_b", "auto_right")
            line_a = self._resolve_line(ref_a, region)
            line_b = self._resolve_line(ref_b, region)
            if line_a is None or line_b is None:
                raise ValueError(
                    "所选拟合直线无结果，请先添加并执行“直线拟合”步骤"
                )
            self._draw_resolved_line(line_a)
            self._draw_resolved_line(line_b)
            if ref_a == "auto_left" and ref_b == "auto_right":
                _, _, measure_x = split_at_valley(region)
            else:
                measure_x = float((x.min() + x.max()) / 2.0)
            y_a = line_a["slope"] * measure_x + line_a["intercept"]
            y_b = line_b["slope"] * measure_x + line_b["intercept"]
            self._add_marker(measure_x, y_a, "#39d5a8")
            self._add_marker(measure_x, y_b, "#f48771")
            return {
                "直线 A": line_a["name"],
                "直线 B": line_b["name"],
                "测量位置 x": f"{measure_x:.4f}",
                "直线高度差": f"{abs(y_b - y_a):.6f}",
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

        if tool is MeasurementTool.SMOOTH_FILTER:
            method = params.get("method", "median")
            width = int(params.get("width", 5))
            smoothed = smooth_profile(region, method=method, width=width)
            item = self.plot.plot(
                smoothed[:, 0],
                smoothed[:, 1],
                pen=pg.mkPen("#ffd54f", width=2),
            )
            self._fit_items.append(item)
            return {
                "滤波方式": "中值" if method == "median" else "均值",
                "窗口宽度": str(width),
                "平滑点数": str(len(smoothed)),
            }

        raise ValueError(f"不支持的测量工具：{tool.value}")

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
