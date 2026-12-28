# 两轮 RC 固定关键区域

本模块实现论文第 III-A 节和第 IV 节 Step I 的 ROI 确定流程。对每张输入图像只分割一次：

1. 用 Felzenszwalb 分割得到区域，按 Lab 颜色直方图差异、区域大小和质心距离计算区域对比（RC）分数。
2. 第一轮按像素数量加权做 Otsu 筛选，得到显著区域集合 \(A\)。
3. 第二轮把 \(A\) 同时从候选区域和比较参考中排除，在剩余区域 \(B\) 间重新计算 RC，并按剩余面积重新归一化。
4. 两轮结果取并集，按像素中心拉伸采样到统一网格（默认 320×320），统计每个位置的跨图像检出次数。
5. 对每个频率阈值求高频像素的最小轴对齐外接矩形，作为固定关键区域。

原图像素不会被修改。第二轮默认启用；弱响应门槛默认关闭。`--second-min-ratio 0.1` 仅用于复现旧口径 B-0.1 或做消融。

## 运行

数据约定与根目录 README 相同。先跑 20 张检查结果：

```bash
python roi_selection/dual_rc_experiment.py \
  --data "$HOME/datasets/PASCAL-S" --count 20 \
  --output roi_selection/results/dual_rc_20
```

再使用新的输出目录跑 850 张：

```bash
python roi_selection/dual_rc_experiment.py \
  --data "$HOME/datasets/PASCAL-S" --count 850 \
  --output roi_selection/results/dual_rc_850_ratio0
```

中断后，使用完全相同的命令并添加 `--resume` 继续。改变参数时使用新输出目录。只需要原图和物体标注时可使用 `--evaluation objects`，不需要评价数据时可使用 `--evaluation none`；默认 `full` 同时使用人工标注和原始注视点。

## 主要文件

| 文件 | 职责 |
|---|---|
| `dual_rc.py` | 两轮 RC 核心：首轮 Otsu、排除首轮区域、剩余区域重算与并集 |
| `color_saliency.py` | 图像分割、Lab 颜色特征与 RC 分数 |
| `mask_utils.py` | Otsu、掩码采样、频率与叠图工具 |
| `roi_geometry.py` | 整数频率阈值、二值区域与外接矩形计算 |
| `roi_evaluation.py` | 人工标注与原始注视点的 ROI 评价 |
| `dual_rc_experiment.py` | 批量运行入口：频率统计、评价、固定矩形与断点恢复 |
| `visualize_fixed_regions.py` | 对不同频率阈值生成 PNG/HTML 区域可视化 |

## 输出

实验目录中的主要文件：

- `protocol.json`：输入、参数（包括 `second_min_ratio`）、依赖版本与源码指纹。
- `summary.json`：最高检出频率与第二轮状态计数。
- `rectangles.json` / `rectangles.csv`：各方法、各频率阈值的矩形坐标（0-based 半开区间）、像素数与填充比例。
- `diagnostics.csv`：逐图区域数、两轮最大分数、第二轮阈值与状态。
- `frequencies/`：`single_rc`、`second_rc`、`dual_rc` 三组整数计数数组及频率图。
- `masks/`、`responses/`、`regions/`：逐图掩码、响应和区域中间结果，供复核使用。
- `per_image.csv`、`method_comparison.csv`、`fixed_per_image.csv`、`fixed_comparison.csv`：逐图与汇总评价。

## 测试

```bash
python -m unittest discover -s roi_selection/tests -v
```
