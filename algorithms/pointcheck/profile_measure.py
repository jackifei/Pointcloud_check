"""二维剖面测量算法。

输入均为二维散点 (x, y)，用于波形图表中的测量工具：
直线拟合、圆拟合、直线夹角等。
"""

from __future__ import annotations

import math

import numpy as np


def fit_line(x, y) -> dict:
    """最小二乘直线拟合，返回 y = slope * x + intercept。

    返回字典：slope、intercept、rms、point_count。
    """
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if x.shape[0] < 2:
        raise ValueError("直线拟合至少需要 2 个点")

    design = np.column_stack([x, np.ones_like(x)])
    slope, intercept = np.linalg.lstsq(design, y, rcond=None)[0]
    residuals = y - (slope * x + intercept)
    rms = float(np.sqrt(np.mean(residuals ** 2)))
    return {
        "slope": float(slope),
        "intercept": float(intercept),
        "rms": rms,
        "point_count": int(x.shape[0]),
    }


def fit_circle(x, y) -> dict:
    """Kasa 代数法最小二乘圆拟合。

    返回字典：cx、cy、radius、rms、point_count。
    """
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if x.shape[0] < 3:
        raise ValueError("圆拟合至少需要 3 个点")

    design = np.column_stack([2.0 * x, 2.0 * y, np.ones_like(x)])
    target = x * x + y * y
    cx, cy, d = np.linalg.lstsq(design, target, rcond=None)[0]
    radius = float(np.sqrt(max(d + cx * cx + cy * cy, 0.0)))

    residuals = np.sqrt((x - cx) ** 2 + (y - cy) ** 2) - radius
    rms = float(np.sqrt(np.mean(residuals ** 2)))
    return {
        "cx": float(cx),
        "cy": float(cy),
        "radius": radius,
        "rms": rms,
        "point_count": int(x.shape[0]),
    }


def line_angle_deg(slope: float) -> float:
    """返回直线相对水平轴的角度（度，范围 -90~90）。"""
    return float(math.degrees(math.atan(slope)))


def split_at_valley(points: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """把区域点按最低点（谷底）所在 x 分成左右两段，返回 (左段, 右段, 分割 x)。"""
    x = points[:, 0]
    y = points[:, 1]
    valley_index = int(np.argmin(y))
    split_x = float(x[valley_index])

    left = points[x <= split_x]
    right = points[x >= split_x]
    if len(left) < 2 or len(right) < 2:
        midpoint = (float(x.min()) + float(x.max())) / 2.0
        left = points[x <= midpoint]
        right = points[x >= midpoint]
        split_x = midpoint
    return left, right, split_x
