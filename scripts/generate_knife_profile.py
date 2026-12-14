"""生成一条模拟“线激光扫描刀面剖面”的点云，并保存为 ASCII PLY。

用途：用于在 Pointcloud_check 的点云设备管理页（文件设备）里预览、验证渲染效果。

剖面约定（X 为激光线方向，Z 为高度，Y 恒为 0）：
  0.0 ~ 4.0     基准台面            z = 0
  4.0           刀刃（锋利边）       z = 0
  4.0 ~ 5.2     刀刃小刃面（微倒角）  z: 0 -> 0.28
  5.2 ~ 9.0     主刃面（平面磨）      z: 0.28 -> 1.8
  9.0 ~ 26.0    刀面平面            z = 1.8
  26.0 ~ 27.5   刀背圆角            z: 1.8 -> 0
  27.5 ~ 30.0   基准台面            z = 0

运行：
  python scripts/generate_knife_profile.py
输出：
  data/pointclouds/knife_profile_line.ply
"""

from __future__ import annotations

import math
import random
from pathlib import Path


POINT_COUNT = 3200
LINE_LENGTH_MM = 30.0

# 剖面关键点（毫米）
EDGE_X = 4.0          # 刀刃位置
MICRO_BEVEL_END = 5.2  # 小刃面结束
PRIMARY_BEVEL_END = 9.0  # 主刃面结束（进入平面刀面）
FLAT_FACE_END = 26.0  # 平面刀面结束（刀背起点）
SPINE_ROUND_END = 27.5  # 刀背圆角结束

BLADE_THICKNESS = 1.8  # 刀面厚度（半厚，毫米）
MICRO_BEVEL_HEIGHT = 0.28  # 小刃面抬升高度（毫米）

# 噪声（毫米，高斯标准差），让线条更像真实激光数据
NOISE_SIGMA = 0.004
OUTLIER_COUNT = 6
OUTLIER_MAGNITUDE = 0.06

OUTPUT_PATH = Path(__file__).resolve().parents[1] / "data" / "pointclouds" / "knife_profile_line.ply"


def profile_z(x: float) -> float:
    """返回激光线上坐标 x 处刀面剖面的高度 z。"""
    if x < EDGE_X:
        return 0.0  # 台面
    if x < MICRO_BEVEL_END:
        t = (x - EDGE_X) / (MICRO_BEVEL_END - EDGE_X)
        return MICRO_BEVEL_HEIGHT * t
    if x < PRIMARY_BEVEL_END:
        t = (x - MICRO_BEVEL_END) / (PRIMARY_BEVEL_END - MICRO_BEVEL_END)
        return MICRO_BEVEL_HEIGHT + (BLADE_THICKNESS - MICRO_BEVEL_HEIGHT) * t
    if x < FLAT_FACE_END:
        return BLADE_THICKNESS
    if x < SPINE_ROUND_END:
        t = (x - FLAT_FACE_END) / (SPINE_ROUND_END - FLAT_FACE_END)
        return BLADE_THICKNESS * math.sqrt(max(0.0, 1.0 - t * t))
    return 0.0  # 台面


def generate_points() -> list[tuple[float, float, float]]:
    rng = random.Random(42)  # 固定种子，结果可复现
    step = LINE_LENGTH_MM / (POINT_COUNT - 1)
    outlier_indices = set(rng.sample(range(POINT_COUNT), OUTLIER_COUNT))

    points: list[tuple[float, float, float]] = []
    for i in range(POINT_COUNT):
        x = i * step
        z = profile_z(x)
        noise = rng.gauss(0.0, NOISE_SIGMA)
        if i in outlier_indices:
            noise += rng.choice((-1.0, 1.0)) * OUTLIER_MAGNITUDE
        points.append((x, 0.0, z + noise))
    return points


def write_ply(points: list[tuple[float, float, float]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="ascii", newline="\n") as handle:
        handle.write("ply\n")
        handle.write("format ascii 1.0\n")
        handle.write("comment Synthetic line-laser profile of a knife blade\n")
        handle.write(f"element vertex {len(points)}\n")
        handle.write("property float x\n")
        handle.write("property float y\n")
        handle.write("property float z\n")
        handle.write("end_header\n")
        for x, y, z in points:
            handle.write(f"{x:.6f} {y:.6f} {z:.6f}\n")


def main() -> None:
    points = generate_points()
    write_ply(points, OUTPUT_PATH)

    xs = [p[0] for p in points]
    zs = [p[2] for p in points]
    print(f"已生成: {OUTPUT_PATH}")
    print(f"点数: {len(points)}")
    print(f"X 范围: {min(xs):.3f} ~ {max(xs):.3f} mm")
    print(f"Z 范围: {min(zs):.3f} ~ {max(zs):.3f} mm")


if __name__ == "__main__":
    main()
