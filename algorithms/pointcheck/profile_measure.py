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


def fit_line_ransac(x, y, iterations: int = 100, inlier_threshold: float | None = None) -> dict:
    """RANSAC 直线拟合，返回与 fit_line 相同的字段，并额外含 inlier_count。"""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if x.shape[0] < 2:
        raise ValueError("直线拟合至少需要 2 个点")

    n = x.shape[0]
    scale = float(np.ptp(y)) if n > 1 else 1.0
    if inlier_threshold is None:
        inlier_threshold = 0.02 * scale if scale > 0 else 1.0

    rng = np.random.default_rng(0)
    best: dict | None = None
    for _ in range(iterations):
        i, j = rng.choice(n, 2, replace=False)
        if x[i] == x[j]:
            continue
        slope = (y[j] - y[i]) / (x[j] - x[i])
        intercept = y[i] - slope * x[i]
        inliers = np.abs(y - (slope * x + intercept)) <= inlier_threshold
        count = int(inliers.sum())
        if best is None or count > best["count"]:
            best = {"slope": slope, "intercept": intercept, "count": count, "mask": inliers}

    if best is None:
        return fit_line(x, y)

    mask = best["mask"]
    if int(mask.sum()) >= 2:
        slope, intercept = np.polyfit(x[mask], y[mask], 1)
    else:
        slope, intercept = best["slope"], best["intercept"]

    residuals = y - (slope * x + intercept)
    return {
        "slope": float(slope),
        "intercept": float(intercept),
        "rms": float(np.sqrt(np.mean(residuals ** 2))),
        "point_count": int(n),
        "inlier_count": int(mask.sum()),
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


def fit_circle_ransac(x, y, iterations: int = 100, inlier_threshold: float | None = None) -> dict:
    """RANSAC 圆拟合，返回与 fit_circle 相同的字段，并额外含 inlier_count。"""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    if x.shape[0] < 3:
        raise ValueError("圆拟合至少需要 3 个点")

    n = x.shape[0]
    scale = max(float(np.ptp(x)), float(np.ptp(y)), 1e-9)
    if inlier_threshold is None:
        inlier_threshold = 0.02 * scale

    rng = np.random.default_rng(0)
    best: dict | None = None
    for _ in range(iterations):
        i, j, k = rng.choice(n, 3, replace=False)
        pts = np.column_stack([x[[i, j, k]], y[[i, j, k]]])
        design = np.column_stack([2.0 * pts[:, 0], 2.0 * pts[:, 1], np.ones(3)])
        target = pts[:, 0] ** 2 + pts[:, 1] ** 2
        if np.linalg.matrix_rank(design) < 3:
            continue
        try:
            cx, cy, d = np.linalg.solve(design, target)
        except np.linalg.LinAlgError:
            continue
        radius = float(np.sqrt(max(d + cx * cx + cy * cy, 0.0)))
        residual = np.abs(np.sqrt((x - cx) ** 2 + (y - cy) ** 2) - radius)
        inliers = residual <= inlier_threshold
        count = int(inliers.sum())
        if best is None or count > best["count"]:
            best = {"cx": cx, "cy": cy, "radius": radius, "count": count, "mask": inliers}

    if best is None:
        return fit_circle(x, y)

    mask = best["mask"]
    if int(mask.sum()) >= 3:
        result = fit_circle(x[mask], y[mask])
        result["inlier_count"] = int(mask.sum())
        return result
    return {
        "cx": float(best["cx"]),
        "cy": float(best["cy"]),
        "radius": float(best["radius"]),
        "rms": 0.0,
        "point_count": int(n),
        "inlier_count": int(mask.sum()),
    }


def smooth_profile(points, method: str = "median", width: int = 5) -> np.ndarray:
    """对二维剖面散点做滑动窗口平滑滤波。

    points : (N, >=2) array_like，前两列为 (x, y)。
    method : "median" 中值滤波 / "mean" 均值滤波。
    width  : 窗口宽度，偶数会自动加 1 变为奇数；1 表示不滤波。

    按 x 排序后沿剖面方向对 y 平滑，边缘采用最近邻填充，返回 (N, 2)。
    """
    points = np.asarray(points, dtype=np.float64)
    if points.ndim != 2 or points.shape[1] < 2:
        raise ValueError("points 形状应为 (N, >=2)")
    if points.shape[0] == 0:
        return np.empty((0, 2), dtype=np.float64)

    width = int(width)
    if width < 1:
        raise ValueError("窗口宽度至少为 1")
    if width % 2 == 0:
        width += 1
    if method not in ("median", "mean"):
        raise ValueError(f"不支持的滤波方式：{method}")

    order = np.argsort(points[:, 0], kind="stable")
    x = points[order, 0]
    y = points[order, 1]
    n = x.shape[0]
    if width == 1 or n < width:
        return np.column_stack([x, y])

    half = width // 2
    padded = np.pad(y, (half, half), mode="edge")
    if method == "mean":
        kernel = np.ones(width, dtype=np.float64) / width
        smoothed = np.convolve(padded, kernel, mode="valid")
    else:
        smoothed = np.asarray(
            [np.median(padded[i : i + width]) for i in range(n)],
            dtype=np.float64,
        )
    return np.column_stack([x, smoothed])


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
