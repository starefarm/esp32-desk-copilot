# ESP32 Desk Copilot

[English](README.md) | **简体中文**

**Hardware-as-Code** 参考工程与桌面环境 / 存在感终端：以单一硬件事实源 [`spec/hardware.yaml`](spec/hardware.yaml) 同步驱动 **KiCad 图形化原理图、双层 PCB、严格 ERC/DRC、ESPHome 固件、C 头文件、1:1 机械核对图、文档与自动化测试**，并通过外置可插拔扩展适配任意 PCB 板厂。

<p align="center">
  <img src="build/preview_3d.png" alt="ESP32 Desk Copilot 3D Render" width="780">
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="build/preview_top.png" alt="Top PCB Render" width="380"><br>
      <sub><b>正面 (Front)</b>：ESP32-C3-MINI-1 · USB-C · AP2112K-3.3 · AHT20 · BMP280</sub>
    </td>
    <td align="center" width="50%">
      <img src="build/preview_bottom.png" alt="Bottom PCB Render" width="380"><br>
      <sub><b>背面 (Back)</b>：HLK-LD2410C 1×5P 雷达接口 · 板级丝印 · U 型隔热槽</sub>
    </td>
  </tr>
</table>

---

## 这个项目的意义是什么？（它不只是“自动画 PCB”）

很多人第一眼会问：**“KiCad 本身已经很好用了，为什么还要用代码来生成硬件？这个项目的意义是自动画 PCB 吗？”**

**不是为了用脚本替代 EDA 工具的图形设计，而是把现代软件工程的确定性、可测试性与 CI/CD 引入硬件-固件-软件联合开发（Hardware-as-Code）。**

传统开源硬件项目往往存在四个长期痛点，而本仓库给出了一个可直接运行、可复用的开源参考实现：

1. **彻底消除“六端漂移”（Single Source of Truth）**
   传统项目里，原理图、PCB、固件引脚宏、README 引脚表/BOM、上位机看板分散维护；改了一个 GPIO 却漏改一处，打板回来才发现无法启动或 I2C 失联。
   在本项目中，[`spec/hardware.yaml`](spec/hardware.yaml) 是唯一数据源，改动一处即可重新生成全部产物，并由自动化测试强校验 **SSOT ↔ 原理图网表 ↔ PCB 焊盘 ↔ ESPHome YAML ↔ `pins_config.h` ↔ 中英文 README** 六端零漂移。
2. **把“硬件老司机经验”变成可执行的回归测试（Executable Hardware Invariants）**
   射频天线禁铜区（`Y=0..6 mm`）、温湿度隔热岛与 2 mm U 型隔热槽（含 AHT20 芯片底部禁走线）、ESP32-C3 启动 Strapping 引脚保护（`GPIO2/GPIO8` 经 10 kΩ 上拉至 `3V3` 且禁接外设）、USB-C 独立双 5.1k CC 下拉、贴身去耦与地孔阵列、背面毫米波雷达天线朝外直插与 M2 螺母防干涉——这些平时全靠人眼 Review 的规则，全部写成了 **52 项 pytest 单元测试 + KiCad 严格 ERC/DRC + `esphome config` 固件校验门禁**，任何提交和 PR 都会自动拦截违规改动。
3. **核心设计厂商中立，板厂差异外置为可插拔扩展（Pluggable Fab Profiles）**
   不是所有开发者都用同一家板厂（嘉立创/立创、PCBWay、OSH Park、Eurocircuits 或自备贴片线）。本仓库核心保持 100% 厂商中立，而板厂专属的 DFM 能力审计、官方封装核对清单、料号映射与 BOM/CPL 格式放在外置扩展 [`extensions/fab_profiles/`](extensions/fab_profiles/README.md) 中，按需选用、互不污染。
4. **面向人类工程师与 AI Agent 协同的可验证硬件工作流（Agent-Ready Hardware）**
   在 [`AGENTS.md`](AGENTS.md) 契约与离线确定性流水线的约束下，人类开发者或 AI 编程助手都可以在代码评审（PR Diff）和自动化门禁的保护下安全迭代硬件，而不是在不可 Diff 的二进制或脆弱 GUI 操作中盲改。

> 作为一台具体设备，它本身也是一块实用的 **28 × 50 mm 桌面环境 + 24 GHz 存在感终端**（AHT20 温湿度 + BMP280 气压/海拔 + HLK-LD2410C 人体存在感 + ESPHome + 本地深色 Web 看板与 macOS 菜单栏）。

---

## 原理图预览

完整图形化 A3 原理图由 [`generators/schematic_gen.py`](generators/schematic_gen.py) 直接从 SSOT 生成，符号完全自包含（KiCad 8 / KiCad 10 免外部库直接打开），通过严格 ERC（`0 violations`）与 **111 / 111 活跃引脚网表一致校验**。矢量版见 [`build/schematic.pdf`](build/schematic.pdf) / [`build/schematic.svg`](build/schematic.svg)。

![Graphical Schematic](build/schematic.png)

## 整体架构（Core + Pluggable Fab Extensions）

```mermaid
flowchart LR
    SSOT["spec/hardware.yaml<br/>+ JSON Schema<br/>(Vendor-Neutral SSOT)"] --> SCH["generators/schematic_gen.py<br/>.kicad_sch · ERC · PDF/SVG/PNG"]
    SSOT --> PCB["generators/kicad_gen.py<br/>.kicad_pcb · Stackup · DRC · 3D · Gerbers"]
    SSOT --> BOM["generators/bom_pdf_gen.py<br/>BOM.csv · 1:1 fit_check PDF"]
    SSOT --> FW["generators/firmware_gen.py<br/>ESPHome YAML · pins_config.h"]
    SSOT --> DOCS["generators/docs_gen.py<br/>README.md & README.zh-CN.md"]

    SCH --> TEST["pytest (52 checks) + KiCad CI + ESPHome CI<br/>Schema · ERC · Netlist · DRC · Geometry · Privacy · Dashboard"]
    PCB --> TEST
    FW --> TEST
    DOCS --> TEST

    SSOT -. "Optional External Extension" .-> EXT["extensions/fab_profiles/<br/>generic_kicad · jlcpcb · pcbway · oshpark · custom.yaml"]
    EXT --> FAB["DFM Audit · Footprint Precision Gate<br/>Vendor BOM & CPL Export"]
```

## 当前验证状态（Rev C / v1.2.0）

| 验证门禁 | 结果 | 说明 |
|---|---|---|
| `pytest -v tests` | **52 / 52 PASS** | Schema、电气规则（含 Strapping 上拉、J2 交叉 UART、去耦距离、AHT20 底部禁走线、地孔阵列）、六端零漂移、机械净空、ERC/网表、隐私脱敏、看板+模拟器集成、Schema 驱动板厂扩展 |
| KiCad ERC (`--severity-all`) | **0 violations** | 完整图形化 A3 原理图，官方 53 脚 ESP32-C3-MINI-1 / GCT USB4110 / AHT20 / BMP280 / AP2112K-3.3（`build/erc.rpt`） |
| 原理图 ↔ SSOT ↔ PCB 网表 | **111 / 111 精确一致** | `kicad-cli sch export netlist` 覆盖全部 122 条 SSOT 焊盘连接逐引脚双向核对 |
| KiCad DRC (`--severity-all`) | **0 violations / 0 unconnected** | 309 段走线 + 52 个过孔（含 18 颗 GND 散热/缝合地孔）+ 双层 GND 铺铜，KiCad 8/10 兼容（`build/drc.rpt`） |
| ESPHome 固件配置门禁 | **`esphome config` PASS** | 已实测通过 ESPHome CLI 校验（`aht10` `variant: AHT20`、`bmp280_i2c`、`ld2410` 节流滤波、`USB_SERIAL_JTAG`、可选 `http_request` 直推本地看板） |
| 板厂 DFM & 官方封装审计 | **`order_ready: true`（0 待审核）** | `generic_kicad`、`jlcpcb`、`pcbway`、`oshpark` 全部通过 8 项 DFM 与官方封装校验，修正 LCSC 料号（`C5143397` / `C231329`），自动打包含 `F.Paste`/`B.Paste` 的 Gerber ZIP |
| `make check-drift` | **Clean** | `README.md` 与 `README.zh-CN.md` 自动生成引脚表与 BOM 与 SSOT 零漂移 |
| GitHub Actions CI | **PASS（KiCad 8.0 + Python + ESPHome）** | Python 测试 + 官方 `kicad/kicad:8.0` 容器 ERC/DRC/Gerber(含钢网)/CPL 导出 + `esphome config` 固件校验 |

详细记录见 [`docs/REVC_RELEASE.md`](docs/REVC_RELEASE.md) · [`docs/REVB_RELEASE.md`](docs/REVB_RELEASE.md) · [`docs/PHASE3_PROGRESS.md`](docs/PHASE3_PROGRESS.md) · [`docs/PHASE4_PROGRESS.md`](docs/PHASE4_PROGRESS.md)。

## 外置板厂扩展（Phase 4，按需启用）

由于不同开发者使用的板厂与贴片渠道各不相同，所有板厂相关逻辑均独立在 [`extensions/fab_profiles/`](extensions/fab_profiles/README.md) 中，**核心仓库零绑定**：

```bash
# 厂商中立导出（适用 Eurocircuits / DigiKey & Mouser / 自备贴片线）
make fab PROFILE=generic_kicad

# 内置主流板厂 Profile（各自动打包 BOM + CPL + Gerber含钢网 + DFM_AUDIT.md）
make fab PROFILE=jlcpcb
make fab PROFILE=pcbway
make fab PROFILE=oshpark

# 或接入任意自定义 Schema 驱动的板厂 Profile YAML
.venv/bin/python extensions/fab_profiles/exporter.py --profile /path/to/my_fab.yaml
```

每次导出都会自动生成 `DFM_AUDIT.md` 与 `fab_manifest.json`：既检查目标板厂的工艺能力，又执行**官方封装精度门禁**——在 **Rev C** 中全部器件均使用厂商官方精密封装与核实后的 LCSC 料号，并附带 `F.Paste`/`B.Paste` 钢网层，门禁通过并标记为 **`order_ready: true`**。

## 硬件亮点与设计约束

| 约束 | 值 |
|---|---|
| 板框尺寸 | 28.0 × 50.0 mm，R2.5 圆角，2 层，1.6 mm FR4（哑光黑阻焊 + ENIG 沉金 + 白色丝印） |
| 天线禁铜区 | `Y = 0..6 mm`，双层无铜、无走线、无过孔、无背面雷达遮挡 |
| 隔热槽与窄桥 | 左侧 `Y = 36.5..38.5 mm` 真实 `Edge.Cuts` U 型镂空（2.0 mm 宽），右侧 4.0 mm 窄桥 |
| 底部隔热岛 | `Y = 38.5..50.0 mm`，放置 AHT20 (`0x38`)、BMP280 (`0x77`) 及退耦电容，不做大面积铺铜 |
| 背面毫米波雷达 | HLK-LD2410C 1×5P 2.54 mm 接口（背面视角从左到右 `TX/RX/OUT/GND/5V`，天线朝外直插无反接）+ 本地 10 µF `C_RADAR`，16 × 22 mm 机械外框避开天线、安装孔螺母与隔热区 |
| 安装孔 | 4 × M2 NPTH（钻孔 2.2 mm，螺母净空 4.0 mm），全部避开天线与隔热区 |
| 电源与走线规则 | `5V_VBUS` / `3V3` 0.50 mm（BMP280 细间距扇出 0.35 mm），`GND` 0.45 mm，信号 0.20 mm，最小间距 0.15 mm，过孔 0.6/0.3 mm，铜到边 0.25 mm |

## 快速开始

```bash
make setup       # 创建目录内 .venv 并安装轻量依赖
make route       # (可选) 改布局后自动 FreeRouting 布线并回写 spec/hardware.yaml
make build       # SSOT -> 原理图/ERC -> PCB/灌铜/DRC/3D/Gerber(含钢网)/CPL -> BOM/PDF -> 固件 -> 双语 README
make test        # 运行 46 项 pytest 校验
make check-drift # 检查中英文 README 自动区块是否与 SSOT 同步
make all         # 完整回归：drift + build + test
```

烧录 ESPHome 固件与本地看板详见 [`dashboard/README.md`](dashboard/README.md)。

## 自动生成引脚表

<!-- AUTO-GEN:PINOUT:START -->
| GPIO | SSOT 键 | 用途 |
|---:|---|---|
| GPIO2 | `STRAP_GPIO2` | 启动 Strapping 引脚（10kΩ 上拉至 3V3，禁接外设） |
| GPIO3 | `LED` | D1 状态灯；经 1kΩ 到 GND |
| GPIO4 | `I2C_SDA` | I2C0 SDA；AHT20 0x38 / BMP280 0x77 |
| GPIO5 | `I2C_SCL` | I2C0 SCL；AHT20 0x38 / BMP280 0x77 |
| GPIO6 | `UART_TX` | J2 RX；LD2410C；256000 8N1 |
| GPIO7 | `UART_RX` | J2 TX；LD2410C；256000 8N1 |
| GPIO8 | `STRAP_GPIO8` | 启动 Strapping 引脚（10kΩ 上拉至 3V3，禁接外设） |
| GPIO9 | `BOOT` | SW2 BOOT；低有效 |
| GPIO10 | `RADAR_OUT` | J2 OUT；雷达存在检测 |
| GPIO18 | `USB_DM` | Type-C D- |
| GPIO19 | `USB_DP` | Type-C D+ |
| GPIO20 | `U0RX` | U0RX 测试焊盘 |
| GPIO21 | `U0TX` | U0TX 测试焊盘 |
<!-- AUTO-GEN:PINOUT:END -->

## 自动生成 BOM

<!-- AUTO-GEN:BOM:START -->
| Ref | Qty | Value | Footprint | Side |
|---|---:|---|---|---|
| U1 | 1 | ESP32-C3-MINI-1-N4 | `RF_Module:ESP32-C3-MINI-1` | front |
| J1 | 1 | 16P USB Type-C side-entry (GCT USB4110) | `Connector_USB:USB_C_Receptacle_GCT_USB4110` | front |
| U2 | 1 | AP2112K-3.3 | `Package_TO_SOT_SMD:SOT-23-5` | front |
| SW1 | 1 | RST | `Button_Switch_SMD:SW_SPST_B3U-1000P` | front |
| SW2 | 1 | BOOT | `Button_Switch_SMD:SW_SPST_B3U-1000P` | front |
| R_CC1 | 1 | 5.1k | `Resistor_SMD:R_0603_1608Metric` | front |
| R_CC2 | 1 | 5.1k | `Resistor_SMD:R_0603_1608Metric` | front |
| R_EN | 1 | 10k | `Resistor_SMD:R_0603_1608Metric` | front |
| R_SDA | 1 | 4.7k | `Resistor_SMD:R_0603_1608Metric` | front |
| R_SCL | 1 | 4.7k | `Resistor_SMD:R_0603_1608Metric` | front |
| R_LED | 1 | 1k | `Resistor_SMD:R_0603_1608Metric` | front |
| D1 | 1 | LED 0603 | `LED_SMD:LED_0603_1608Metric` | front |
| C_EN | 1 | 1uF | `Capacitor_SMD:C_0603_1608Metric` | front |
| C_ESP | 1 | 100nF | `Capacitor_SMD:C_0603_1608Metric` | front |
| C_VBUS | 1 | 22uF | `Capacitor_SMD:C_0805_2012Metric` | front |
| C_3V3 | 1 | 10uF | `Capacitor_SMD:C_0805_2012Metric` | front |
| TP_U0RX | 1 | GPIO20 U0RX | `TestPoint:TestPoint_Pad_D1.5mm` | front |
| TP_U0TX | 1 | GPIO21 U0TX | `TestPoint:TestPoint_Pad_D1.5mm` | front |
| J2 | 1 | HLK-LD2410C 1x5P 2.54mm | `Connector_PinHeader_2.54mm:PinHeader_1x05_P2.54mm_Vertical` | back |
| U3 | 1 | AHT20 | `Sensor:ASAIR_AHT20_SMD-6_3.0x3.0mm` | front |
| C_AHT20 | 1 | 100nF | `Capacitor_SMD:C_0603_1608Metric` | front |
| U4 | 1 | BMP280 | `Package_LGA:Bosch_LGA-8_2x2.5mm_P0.65mm_ClockwisePinNumbering` | front |
| C_BMP280 | 1 | 100nF | `Capacitor_SMD:C_0603_1608Metric` | front |
| R_GPIO2 | 1 | 10k | `Resistor_SMD:R_0603_1608Metric` | front |
| R_GPIO8 | 1 | 10k | `Resistor_SMD:R_0603_1608Metric` | front |
| C_RADAR | 1 | 10uF | `Capacitor_SMD:C_0805_2012Metric` | front |
<!-- AUTO-GEN:BOM:END -->

## 打板前检查清单

**Rev B（`v1.1.0`）已将 `spec/hardware.yaml` 中的全部器件升级为经核验的官方 KiCad / 数据手册精密封装**（`ESP32-C3-MINI-1-N4` 61 焊盘 LGA、全贴片 `GCT USB4110` 22 焊盘 Type-C、JEDEC `SOT-23-5`、Omron `B3U-1000P`、`ASAIR AHT20` SMD-6、Bosch `BMP280` LGA-8 及标准 0603/0805 阻容），`generic_kicad` 与 `jlcpcb` 审计均输出 **`order_ready: true`**。实际下单生产前仍建议完成以下常规人工复核：

- 运行 `make fab PROFILE=<your_fab>` 核对 `DFM_AUDIT.md`、`BOM_*.csv` 与 `CPL_*.csv`；
- 按 100% 比例打印 [`build/fit_check_1to1.pdf`](build/fit_check_1to1.pdf)（先用尺子量核 30 mm 标尺），确认外壳、安装孔与背面 HLK-LD2410C 净空；
- 在板厂 Gerber 预览与 3D 贴片预览中复核元器件极性与方向（尤其是 `D1` LED 阴极方向、`U1` 1 脚圆点、`J1` USB-C 悬出位以及 `U2/U3/U4` 1 脚标识）。

## 参与贡献与许可证

贡献流程与工程约束见 [`CONTRIBUTING.md`](CONTRIBUTING.md) 与 [`AGENTS.md`](AGENTS.md)。本项目基于 [MIT License](LICENSE) 开源。
