"""把 data/pointclouds/投影.txt 转成 Open3D / 本软件可读的 .xyz 点云。

投影.txt 是一个 13836 行 x 989 列的稀疏高度矩阵：
  - 列索引 -> X
  - 行索引 -> Z
  - Y 恒为 0
  - 值为 0 的单元视为背景，不输出

输出前对点云做旋转（右手系，逆时针为正）：
  依次为：Ry(90) -> Rx(90) -> Rx(90) -> Rz(90)。
  合成效果：(x, y, z) -> (y, z, x)。

输出：
  data/pointclouds/投影.xyz（每行 "x y z"，插值重采样到 3200 个点）
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


SOURCE = Path(__file__).resolve().parents[1] / "data" / "pointclouds" / "投影.txt"
TARGET = SOURCE.with_suffix(".xyz")
TARGET_POINT_COUNT = 3200


def resample_line(points: np.ndarray, target_count: int) -> np.ndarray:
    """按累积弧长对一条折线做线性插值，重采样为等弧长间隔的 target_count 个点。"""
    if len(points) < 2:
        return points
    # 先按 x 再按 y 排序，保证点沿扫描线有序
    order = np.lexsort((points[:, 1], points[:, 0]))
    ordered = points[order]
    segment_lengths = np.linalg.norm(np.diff(ordered, axis=0), axis=1)
    cumulative = np.concatenate(([0.0], np.cumsum(segment_lengths)))
    target_arc = np.linspace(0.0, cumulative[-1], target_count)
    resampled = np.column_stack([
        np.interp(target_arc, cumulative, ordered[:, 0]),
        np.interp(target_arc, cumulative, ordered[:, 1]),
        np.interp(target_arc, cumulative, ordered[:, 2]),
    ])
    return resampled


def main() -> None:
    matrix = np.loadtxt(SOURCE, dtype=np.float32)
    rows, cols = np.nonzero(matrix != 0)
    heights = matrix[rows, cols]

    # 旋转前：x = 列，y = 0，z = 行
    x0 = cols.astype(np.float64)
    y0 = np.zeros_like(cols, dtype=np.float64)
    z0 = rows.astype(np.float64)
    # 累积旋转：Ry(90) -> Rx(90) -> Rx(90) -> Rz(90)
    # 合成：(x, y, z) -> (y, z, x)
    points = np.column_stack([y0, z0, x0])
    points = resample_line(points, TARGET_POINT_COUNT)
    np.savetxt(TARGET, points, fmt="%.6f")

    print(f"已生成: {TARGET}")
    print(f"点数: {len(points)}")
    print(f"X 范围: {points[:, 0].min():.3f} ~ {points[:, 0].max():.3f}")
    print(f"Y 范围: {points[:, 1].min():.3f} ~ {points[:, 1].max():.3f}")
    print(f"Z 范围: {points[:, 2].min():.3f} ~ {points[:, 2].max():.3f}")


if __name__ == "__main__":
    main()
