# config/：配置确定

`config/` 实现论文第 III-B 节和第 IV 节 Step II–III：从近似电路出发，在全局输出质量约束下确定误差注入位置、翻转位及必要的精度补偿，并输出冻结配置。

支持的九个应用：7×7 高斯、7×7 Sobel、复用 DCT、复用 9/7 DWT、7 抽头 FIR、8 点 FFT、16 抽头 FIR、3×3 卷积和 2×2 矩阵乘法。

## 流程

1. **电路解析**：把 `assets/applications/` 描述的 C 内核编码为有类型的标量 SSA IR，保留加法器分组、位宽、舍入和饱和语义。
2. **误差分析**：从 `assets/units/unit_error_bounds.json` 读取全输入审计误差界，沿 IR 传播误差并计算全图 MSE 上界；同时估计节点响应和 ROI 内扰动。
3. **两阶段搜索**：先保持基准近似配置，仅搜索误差注入；若没有候选满足全局约束，再按需把低精度单元换成更高精度或精确单元，只接受降低全局误差上界的替换。候选数和评估次数均有上限，不声明全局最优。
4. **冻结与验证**：生成 `frozen.json`（选点、翻转位、替换、证书、轨迹、源码指纹）；随后由 `verify/` 生成 PSNR 对比和 RTL/DC 面积结果。

近似加法器的操作数范围为有符号 12 位，输出为有符号 13 位；其他精确运算按声明的有符号 32/64 位范围认证。只有完整计算块位于固定 ROI 内时才开启翻转，补偿单元在全图生效。

## 运行

配置确定通常由仓库根目录的 `run.sh` 驱动，设置 `ROI_RUN`、`ROI_THRESHOLD`、`IMAGE_DIR` 和新的 `RUN_DIR` 后运行：

```bash
bash run.sh prepare
```

直接使用 CLI 时：

```bash
python config/cli.py roi-info --roi-run "$ROI_RUN" --threshold 90
python config/cli.py freeze --roi-run "$ROI_RUN" --threshold 90 \
  --baseline original --output /path/to/new/frozen.json
```

`ROI_RUN` 必须是已完成的两轮 RC 统计目录，至少包含 `protocol.json`、`rectangles.json` 和 `frequencies/dual_rc_count.npy`。冻结 schema 为 5，固定 320×320 网格；`original` 和 `changed` 两套基准由 `--baseline` 和 `--reference` 区分。

## 文件

| 文件 | 职责 |
|---|---|
| `c_kernel_encoder.py` | C→有类型 IR 编码 |
| `circuit_sources.py`、`circuit_ir.py` | 配置加载、结构校验与误差传播 |
| `circuit_energy.py` | 误差证书、线性尾部能量与相关翻转估计 |
| `unit_policy.py` | 基准优先的两阶段配置选择 |
| `roi_input.py` | 两轮 RC 结果读取与一致性校验 |
| `pipeline.py` | 冻结、源码指纹、证书复用检查 |
| `cli.py` | `roi-info`、`freeze`、`encode-c` 命令入口 |

资产位于 `assets/`：`applications/` 是九个应用配置，`kernels/` 是 C 内核，`units/` 是误差界、面积成本和 EvoApproxLib 单元，`native/` 是 C++ 验证器源码。`config/` 的源码指纹覆盖自身模块、内核、C++ 源码和单元库；修改这些文件后，旧冻结配置不能复用，需要在新 `RUN_DIR` 中重新冻结。
