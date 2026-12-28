# verify/：验证、报表、RTL 与 DC 面积

`verify/` 是 `roi/` 与 `config/` 之外的复现支撑代码，不属于论文方法本身，但用于计算 PSNR、导出报表、生成 RTL 和获取 DC 面积。它通过已冻结的 `frozen.json` 读取配置，不参与配置选择。

## 组成

- `evaluation.py`：准备 320×320 图片、调用 C++ 验证器、计算 PSNR、写出逐图 CSV/汇总。
- `cli.py`：`images`、`verify`、`export-excel` 子命令。
- `comparison_images.py`、`excel_report.py`：对比图和 PSNR Excel 报表。
- `rtl/`：由冻结配置生成 RTL，包括共享 DCT/DWT、FFT 和近似单元。
- `dc/`：串行调用 Design Compiler 并汇总面积（`run_dc_core_area.sh`、`synth_core_area.tcl`、`summarize_area.py`）。

## 使用

一般通过根目录的 `run.sh` 调用：

```bash
bash run.sh setup
bash run.sh prepare
bash run.sh verify-original
bash run.sh verify-changed
bash run.sh dc-original
bash run.sh dc-changed
```

也可直接调用：

```bash
python verify/cli.py verify --config "$RUN_DIR/original/frozen.json" \
  --images "$RUN_DIR/input_320" --start 1 --count 850 \
  --output "$RUN_DIR/original/verify_new"
```

默认验证器是 `build/fixed_roi_verify`；`bash run.sh setup` 会从 `assets/native/CMakeLists.txt` 构建它。DC 需要本机安装许可证、工艺库并设置 `DC_LIB`、`DC_SHELL`、`DC_COMPAT_LIB` 和 `DC_PERIOD`。`bash run.sh area-compare` 额外生成精确版、基准近似版、仅翻转版和最终版的面积对照。
