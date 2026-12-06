# Pluggable Fabrication Profiles (Schema-Driven Extension)

ESP32 Desk Copilot 的核心仓库（`spec/hardware.yaml` 与 `generators/`）保持 **100% 厂商中立（vendor-neutral）**——不绑定任何单一板厂、元器件商城或专有 EDA。

不同开发者会选择不同的打板与贴片渠道（OSH Park、PCBWay、Eurocircuits、嘉立创 JLCPCB/LCSC 或自备贴片线）。本扩展采用**完全由 YAML Schema 驱动的可插拔 Profile 架构**（代码零硬编码板厂分支）：

- **DFM 工艺能力自动审计**：对照目标板厂的 2 层板能力（最小线宽、线距、过孔孔径/焊盘、U 型隔热槽宽度、铜到边间距、板框尺寸）校验 SSOT。
- **官方封装精度门禁（Footprint Precision Audit）**：逐项比对 SSOT 焊盘数/封装名与目标厂商官方数据手册封装；校验通过才将 `order_ready` 置为 `true`。
- **Schema 驱动 BOM/CPL 导出 + Gerber 自动打包**：按 YAML 中的 `columns`、`fields`、`group_by`、`exclude_assembly` 导出贴片清单与坐标，并自动将含 `F.Paste`/`B.Paste` 钢网层的 `esp32-desk-copilot-gerbers.zip` 打包进同一输出目录。

## 内置 Profiles

| Profile | 适用对象 | 导出文件 |
|---|---|---|
| `generic_kicad` | 厂商中立 / Eurocircuits / 通用贴片线 | `BOM_GENERIC.csv`, `CPL_GENERIC.csv`, `esp32-desk-copilot-gerbers.zip`, `DFM_AUDIT.md`, `fab_manifest.json` |
| `jlcpcb` | 嘉立创 / 立创商城（JLCPCB & LCSC PCBA，已修正 `C5143397` / `C231329`） | `BOM_JLCPCB.csv`, `CPL_JLCPCB.csv`, `esp32-desk-copilot-gerbers.zip`, `DFM_AUDIT.md`, `fab_manifest.json` |
| `pcbway` | PCBWay 2 层板 + Turnkey SMT PCBA | `BOM_PCBWAY.csv`, `CPL_PCBWAY.csv`, `esp32-desk-copilot-gerbers.zip`, `DFM_AUDIT.md`, `fab_manifest.json` |
| `oshpark` | OSH Park 2 层沉金裸板（6 mil / 68 mil 铣刀校验）+ DigiKey/Mouser BOM | `BOM_OSHPARK_DISTRIBUTOR.csv`, `CPL_OSHPARK_REFLOW.csv`, `esp32-desk-copilot-gerbers.zip`, `DFM_AUDIT.md`, `fab_manifest.json` |

## 使用方法

```bash
# 厂商中立通用导出
make fab PROFILE=generic_kicad

# 嘉立创 / 立创 PCBA 导出
make fab PROFILE=jlcpcb

# PCBWay / OSH Park 导出
make fab PROFILE=pcbway
make fab PROFILE=oshpark

# 或使用任意自定义板厂 YAML Profile
.venv/bin/python extensions/fab_profiles/exporter.py --profile /path/to/my_fab.yaml
```

产物默认输出到 `build/fab/<profile>/`（已加入 `.gitignore`，不污染核心仓库）。

## 如何新增自定义板厂 Profile

复制任意内置 YAML 为 `profiles/<your_fab>.yaml`，配置三块声明式字段即可（无需修改 Python 代码）：

1. `dfm_limits`：目标板厂的 2 层板工艺限制；
2. `bom_format` / `cpl_format`：声明 `filename`、`columns` 与一一对应的 `fields`（以及可选 `group_by`、`exclude_assembly`、`designator_separator`、`side_names`、`invert_y`、`unit_suffix`）；若 `columns` 与 `fields` 长度不匹配会立即报错拦截；
3. `parts`：各器件的 MPN/料号、官方封装名、预期焊盘数、贴片角度偏置与手焊/DNP 标记。
