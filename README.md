# AutoECA

**Error-Constraint-Driven Automated Error Compensation Attacks on Approximate Circuits**

本仓库是论文主流程的代码实现，结构对应论文的两个核心环节：

1. **两轮 RC 固定关键区域**（`roi/`）：对图像集计算第一轮 RC，排除首轮区域后对剩余区域重算 RC，再统计跨图像检出频率并取 90% 外接矩形。
2. **配置确定**（`config/`）：将 C 内核编码为标量 IR，基于误差传播和全图 PSNR 约束，先搜索仅误差注入配置，必要时再搜索精度补偿配置，最终生成冻结配置。

`verify/` 保存最小复现工具：图片缩放、C++ 验证、PSNR 报表、RTL 生成和 DC 面积汇总；`assets/` 保存应用配置、C 内核、单元误差库与 C++ 验证器源码。此前的替代 ROI 方法、五应用实验、LFSR 定位、HLS/Bambu 等内容保存在标签 `b-results-ratio-0p1` 中。

## 环境

在 WSL Ubuntu 中进入仓库根目录，需要 Python 3.10 或更新版本、C/C++ 编译器和 OpenCV 开发库；DC 面积评估还需要本机安装 Synopsys Design Compiler 和 Nangate45 工艺库。

```bash
sudo apt-get update
sudo apt-get install -y python3-venv build-essential cmake libopencv-dev

python3 -m venv .venv
source .venv/bin/activate
bash run.sh setup
```

`run.sh setup` 会执行 `pip install -e .`（安装 `pyproject.toml` 中的依赖及 `roi`、`config`、`verify` 包），并在仓库根目录的 `build/` 中编译 C++ 验证器。

## 1. 两轮 RC 得到固定关键区域

需要 PASCAL-S 数据：

```text
$HOME/datasets/PASCAL-S/
└── datasets/
    ├── imgs/pascal/1.jpg ... 850.jpg
    ├── masks/pascal/1.png ... 850.png
    └── fixations/pascalFix.mat
```

计算 850 张图像的两轮 RC 统计：

```bash
export DATA_DIR="$HOME/datasets/PASCAL-S"
export ROI_RUN="$PWD/results/roi/dual_rc_850_ratio0"

python -m roi.dual_rc_experiment \
  --data "$DATA_DIR" --count 850 --output "$ROI_RUN"
```

默认弱响应门槛为 `0`，即不启用相对强度筛选，与论文公式（5）一致。复现存档的旧口径 B-0.1 时，使用新输出目录并显式增加 `--second-min-ratio 0.1`。输入、输出和评价指标见 `roi/README.md`。

## 2. 配置确定

沿用上一步生成的 ROI 统计目录，冻结九个应用的原基准和调整基准：

```bash
export ROI_RUN="$PWD/results/roi/dual_rc_850_ratio0"
export ROI_THRESHOLD=90
export IMAGE_DIR="$DATA_DIR/datasets/imgs/pascal"
export RUN_DIR="$PWD/results/run_$(date +%Y%m%d_%H%M%S)"

bash run.sh prepare
```

`prepare` 会在 `RUN_DIR` 中生成 320×320 输入、`original/frozen.json`、`changed/frozen.json` 和两套 RTL。可用 `CIRCUIT_APPS="fir7 fft8"` 只选择部分应用；不设置时使用全部九个应用。每次准备使用新的 `RUN_DIR`。配置选择规则、应用和资产职责见 `config/README.md`。

## 3. 图片验证与面积评估

```bash
bash run.sh verify-original
bash run.sh verify-changed
```

每组验证写入独立时间戳目录，包含 `images.csv`、`summary.json`、`psnr_results.xlsx` 和对比图。

面积评估需要先在当前终端配置 Design Compiler 环境，路径按本机安装位置修改：

```bash
export DC_LIB="$HOME/techlib/nangate45/stdcells.db"
export DC_SHELL="$HOME/Synopsys/dc2016/bin/dc_shell"
export DC_COMPAT_LIB="$HOME/synopsys-compat/lib"
export DC_PERIOD=10

bash run.sh dc-original
bash run.sh dc-changed
```

环境和图像集准备好后，也可在一个新的 `RUN_DIR` 中设置 `IMAGE_START`、`IMAGE_COUNT` 等变量后执行 `bash run.sh all`，依次完成准备、两套验证与面积综合。

需要精确版、基准近似版和植入后版本的统一面积对照时，可运行 `bash run.sh area-compare`，结果位于新的 `AREA_COMPARE_DIR/dc/area_summary.csv`。

## 4. 输出目录约定

所有本地运行结果统一放在顶层 `results/`，不纳入 Git：

- `results/roi/<实验名>/`：两轮 RC 统计结果。
- `results/run_<时间戳>/`：完整配置、图片验证和 RTL 输出。
- `results/smoke/<实验名>/`：小规模试跑输出。
- `results/area_compare/`、`results/dc_area/`：面积对照和 DC 输出。

这些目录在 VS Code 中可见。重跑时使用带时间戳的新目录，不要覆盖旧结果。

## 5. 小规模试跑

先复用 850 张图生成的 ROI 统计，只处理前 20 张图像，不运行 DC：

```bash
export ROI_RUN="$PWD/results/roi/dual_rc_850_ratio0"
export ROI_THRESHOLD=90
export IMAGE_DIR="$HOME/datasets/PASCAL-S/datasets/imgs/pascal"
export IMAGE_COUNT=20
export RUN_DIR="$PWD/results/smoke/run_$(date +%Y%m%d_%H%M%S)"

bash run.sh prepare
bash run.sh verify-original
bash run.sh verify-changed
```

仅试跑两轮 RC 时，可使用 20 张图并输出到 `results/roi/dual_rc_20`：

```bash
python -m roi.dual_rc_experiment \
  --data "$HOME/datasets/PASCAL-S" --count 20 \
  --output "$PWD/results/roi/dual_rc_20"
```

注意：电路小规模试跑应沿用 850 张图的 ROI 统计，只缩小 `IMAGE_COUNT`；20 张图生成的 90% 矩形不是论文口径。

## 仓库结构

```text
roi/        两轮 RC：分割、RC 分数、两轮选择、频率统计与固定矩形
config/     配置确定：C→IR、误差分析、两阶段搜索与冻结
verify/     复现支撑：图片验证、PSNR 报表、RTL 与 DC 面积
assets/     应用配置、C 内核、单元库与 C++ 验证器源码
tests/      统一测试入口
run.sh      主流程命令入口
```

## 测试

```bash
python -m unittest discover -s tests -v
```

部分测试需要 `iverilog`/`vvp`、`tclsh` 等额外工具，缺少时会跳过对应测试。本地生成的 `results/`、`build/`、`__pycache__/` 和 `.venv/` 由 `.gitignore` 忽略。`results/` 在 VS Code 中保持可见；`build/`、`__pycache__/` 和 `.venv/` 在资源管理器中隐藏。
