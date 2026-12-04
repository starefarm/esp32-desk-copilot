# Pluggable Fabrication Profiles (Phase 4 Extension)

ESP32 Desk Copilot 的核心仓库（`spec/hardware.yaml` 与 `generators/`）保持 **100% 厂商中立（vendor-neutral）**——不绑定任何单一板厂、元器件商城或专有 EDA。

不同开发者会选择不同的打板与贴片渠道（OSH Park、PCBWay、Eurocircuits、嘉立创 JLCPCB/LCSC、或自备贴片线）。本扩展以**外置可插拔 Profile** 的方式提供板厂适配层：

- **DFM 工艺能力自动审计**：对照目标板厂的 2 层板能力（最小线宽、线距、过孔孔径/焊盘、U 型隔热槽宽度、铜到边间距、板框尺寸）校验 SSOT。
- **官方封装精度门禁（Footprint Precision Audit）**：逐项比对 SSOT 当前焊盘数量/封装名与目标厂商的官方数据手册封装；若仍含原型占位封装，自动将 `order_ready` 置为 `false`，避免误下单。
- **按板厂格式导出 BOM 与 CPL**：无需修改核心 `spec/hardware.yaml`，一键输出对应板厂可直接导入的贴片清单与坐标文件。

## 内置 Profiles

| Profile | 适用对象 | 导出文件 |
|---|---|---|
| `generic_kicad` | 厂商中立 / OSH Park / PCBWay / DigiKey & Mouser | `BOM_GENERIC.csv`, `CPL_GENERIC.csv`, `DFM_AUDIT.md`, `fab_manifest.json` |
| `jlcpcb` | 嘉立创 / 立创商城（JLCPCB & LCSC PCBA，可选） | `BOM_JLCPCB.csv`, `CPL_JLCPCB.csv`, `DFM_AUDIT.md`, `fab_manifest.json` |

## 使用方法

```bash
# 厂商中立通用导出
make fab PROFILE=generic_kicad

# 嘉立创 / 立创 PCBA 外置扩展导出
make fab PROFILE=jlcpcb

# 或使用自定义板厂 YAML Profile
.venv/bin/python extensions/fab_profiles/exporter.py --profile /path/to/my_fab.yaml
```

产物默认输出到 `build/fab/<profile>/`（已加入 `.gitignore`，不污染核心仓库）。

## 如何新增其他板厂 Profile

复制 `profiles/generic_kicad.yaml` 为 `profiles/<your_fab>.yaml`，只需填写三块配置即可接入：

1. `dfm_limits`：目标板厂的 2 层板最小线宽/间距/过孔/槽宽/铜到边限制；
2. `bom_format` / `cpl_format`：目标板厂要求的 CSV 列名、坐标系方向与顶底层命名；
3. `parts`：各器件的 MPN/料号、官方封装名、预期焊盘数、贴片角度偏置与手焊/DNP 标记。
