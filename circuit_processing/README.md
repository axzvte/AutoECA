# 配置确定

本模块实现论文第 III-B 节和第 IV 节 Step II–III：从近似电路出发，在全局输出质量约束下自动确定误差注入位置、翻转位以及必要的精度补偿，并输出可复核的冻结配置。

支持的九个应用为：7×7 高斯、7×7 Sobel、复用 DCT、复用 9/7 DWT、7 抽头 FIR、8 点 FFT、16 抽头 FIR、3×3 卷积和 2×2 矩阵乘法。

## 处理流程

1. **电路解析**：将 C 内核编码为有类型的标量 SSA IR，保留加法器分组、位宽、舍入和饱和等语义。
2. **误差分析**：根据单元库中的审计误差界，沿 IR 传播误差并计算全局 MSE 上界与证书；同时估计节点响应和 ROI 内扰动。
3. **两阶段搜索**：先保持原基准近似配置，仅搜索误差注入候选；若没有候选满足全局约束，再按需把低精度单元替换为更高精度或精确单元，同时只接受降低全局误差上界的替换。搜索有候选数和评估次数上限，不声明全局最优。
4. **冻结与验证**：输出包含选点、翻转位、替换单元、证书、轨迹和源码指纹的 `frozen.json`；C++ 执行器用于生成图片 PSNR 对比，RTL/DC 流程用于面积评估。

近似加法器的操作数范围为有符号 12 位，输出为有符号 13 位；其他精确运算按声明的有符号 32/64 位进行范围认证。仅当完整计算块位于固定 ROI 内时才开启翻转，补偿单元在全图生效。

## 运行

在根目录 README 完成 ROI 统计和环境安装后，从仓库根目录设置 `ROI_RUN`、`ROI_THRESHOLD`、`IMAGE_DIR` 和新的 `RUN_DIR`，再运行：

```bash
bash run.sh prepare
bash run.sh verify-original
bash run.sh verify-changed
```

`prepare` 分别生成 `original`（原始近似基准）与 `changed`（提高误差等级后的基准）两套冻结配置及 RTL。ROI 阈值默认 90%，对应两轮 RC 850 张统计的 90% 外接矩形。

`ROI_RUN` 必须是已完成的两轮 RC 统计目录，至少包含 `protocol.json`、`rectangles.json` 和 `frequencies/dual_rc_count.npy`。可先检查：

```bash
python circuit_processing/scripts/fixed_roi_pipeline.py roi-info \
  --roi-run "$ROI_RUN" --threshold 90
```

需要独立复现精确、基准近似和植入后的面积对照时，在根目录配置 DC 环境后运行 `bash run.sh area-compare`。它不需要重新准备图片。

## 主要文件

| 文件 | 职责 |
|---|---|
| `kernels/*.c` | 九个应用的 C 内核 |
| `configs/circuits/*.json` | 应用接口与原近似基准 |
| `configs/unit_error_bounds.json` | 近似单元的全输入审计误差界及来源指纹 |
| `configs/nangate45_unit_costs.json` | 配置筛选使用的面积成本估计 |
| `scripts/c_kernel_encoder.py` | C→有类型 IR 编码 |
| `scripts/circuit_sources.py`、`circuit_ir.py` | 配置加载、结构校验与误差传播 |
| `scripts/circuit_energy.py` | 误差证书、线性尾部能量与相关翻转估计 |
| `scripts/unit_policy.py` | 基准优先的两阶段配置选择 |
| `scripts/fixed_roi_pipeline.py` | ROI 读取、图片准备、配置冻结、验证与报表 |
| `app/`、`include/`、`src/` | 通用 C++ IR 执行器与近似单元适配 |
| `hardware/scripts/generate_rtl.py`、`rtl_*.py` | 固定尺寸 RTL 生成 |
| `hardware/scripts/run_dc_core_area.sh`、`synth_core_area.tcl` | 串行 DC 综合 |
| `hardware/scripts/summarize_area.py` | 面积汇总 |
| `third_party/evoapproxlib/` | 近似加法器源码、来源与许可证 |

冻结配置的源码指纹覆盖 C 内核、C++ 执行器、误差库和编码/筛选脚本。修改这些文件后，旧冻结配置会拒绝复用，需要重新生成新的 `RUN_DIR` 并重新冻结。

## 测试

```bash
python -m unittest discover -s circuit_processing/tests -v
```

部分 RTL/DC 测试需要 `iverilog`、`vvp`、`tclsh`；缺少这些工具时会跳过对应测试。实际 DC 综合还需要本机的 Design Compiler、工艺库和许可证环境。
