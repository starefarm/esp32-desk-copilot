# ESP32 Desk Copilot

**English** | [简体中文](README.zh-CN.md)

A **Hardware-as-Code** reference project and compact desktop environment + 24 GHz presence terminal. A single declarative specification ([`spec/hardware.yaml`](spec/hardware.yaml)) drives the **graphical KiCad schematic, 2-layer routed PCB, strict ERC/DRC gates, ESPHome firmware, C pin header, 1:1 mechanical fit-check PDF, documentation, and automated tests** — with vendor-neutral core files and pluggable fabrication-house extensions.

<p align="center">
  <img src="build/preview_3d.png" alt="ESP32 Desk Copilot 3D Render" width="780">
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="build/preview_top.png" alt="Top PCB Render" width="380"><br>
      <sub><b>Front</b>: ESP32-C3-MINI-1 · USB-C · AP2112K-3.3 · AHT20 · BMP280</sub>
    </td>
    <td align="center" width="50%">
      <img src="build/preview_bottom.png" alt="Bottom PCB Render" width="380"><br>
      <sub><b>Back</b>: HLK-LD2410C 1×5P Radar Header · Silkscreen Branding · Thermal U-Slot</sub>
    </td>
  </tr>
</table>

---

## Why This Project Exists (It Is Not Just "Auto-Drawing a PCB")

A fair first question is: *"KiCad already has a great GUI — why generate hardware from code? Is this just a script to auto-draw a PCB?"*

**No.** The goal is not to replace EDA tools with blind procedural layout. The goal is to bring **modern software engineering rigor — Single Source of Truth, executable regression tests, CI/CD gates, and reviewable text diffs — to hardware + firmware + companion software co-design.**

Open-source hardware projects routinely suffer from four structural failure modes. This repository provides a working, self-contained blueprint to solve all four:

1. **Eliminating 6-Way Drift (Single Source of Truth)**
   In traditional hardware repos, the schematic, PCB layout, firmware pin definitions, README pinout/BOM tables, and host software live in disconnected silos. Change one GPIO and miss one file, and the board comes back broken.
   Here, [`spec/hardware.yaml`](spec/hardware.yaml) is the sole authority. One change regenerates everything, and `pytest` enforces **zero drift across SSOT ↔ Schematic Netlist ↔ PCB Pads ↔ ESPHome YAML ↔ `pins_config.h` ↔ Bilingual READMEs**.
2. **Turning Tribal Hardware Wisdom Into Executable Tests**
   RF antenna copper keepout (`Y = 0..6 mm`), thermal isolation (2.0 mm U-slot + 4.0 mm bridge keeping heat away from AHT20/BMP280), ESP32-C3 boot strapping protection (`GPIO2`/`GPIO8` forced NC), independent dual 5.1 kΩ USB-C CC resistors, and 3D clearance between the back-side mmWave radar, M2 nuts, and front through-hole pins — every invariant is enforced by **46 `pytest` checks + strict KiCad ERC & DRC**, blocking regressions on every PR.
3. **Vendor-Neutral Core + Pluggable Fab Extensions**
   Not everyone orders from the same PCB fab or distributor. The core design stays 100% vendor-neutral, while fab-specific DFM capability checks, official footprint audits, part numbers, and BOM/CPL schemas live cleanly in external profiles under [`extensions/fab_profiles/`](extensions/fab_profiles/README.md) (`generic_kicad`, `jlcpcb`, or your own YAML).
4. **Human + AI-Agent Verifiable Hardware Collaboration**
   With [`AGENTS.md`](AGENTS.md), JSON Schema validation, offline deterministic builds, and strict KiCad ERC/DRC gates, both human engineers and AI coding agents can safely iterate on hardware through inspectable PR diffs instead of fragile GUI clicking.

> As a concrete device, it is also a practical **28 × 50 mm desk environment + presence node**: AHT20 temperature/humidity + BMP280 barometric pressure/altitude + HLK-LD2410C 24 GHz mmWave radar + ESPHome + a local dark-mode web dashboard & macOS menu-bar companion.

---

## Graphical Schematic

The A3 multi-block schematic is generated directly from the SSOT by [`generators/schematic_gen.py`](generators/schematic_gen.py) with self-contained embedded `lib_symbols` (opens cleanly in KiCad 8 and KiCad 10 with zero external library dependencies), passing strict ERC (**0 violations**) and **75 / 75 active pin netlist equivalence** against both the SSOT and PCB. Vector exports: [`build/schematic.pdf`](build/schematic.pdf) · [`build/schematic.svg`](build/schematic.svg).

![Graphical Schematic](build/schematic.png)

## System & Hardware-as-Code Architecture

```mermaid
flowchart LR
    SSOT["spec/hardware.yaml<br/>+ JSON Schema<br/>(Vendor-Neutral SSOT)"] --> SCH["generators/schematic_gen.py<br/>.kicad_sch · ERC · PDF/SVG/PNG"]
    SSOT --> PCB["generators/kicad_gen.py<br/>.kicad_pcb · Stackup · DRC · 3D · Gerbers"]
    SSOT --> BOM["generators/bom_pdf_gen.py<br/>BOM.csv · 1:1 fit_check PDF"]
    SSOT --> FW["generators/firmware_gen.py<br/>ESPHome YAML · pins_config.h"]
    SSOT --> DOCS["generators/docs_gen.py<br/>README.md & README.zh-CN.md"]

    SCH --> TEST["pytest (46 checks) + KiCad CI<br/>Schema · ERC · Netlist · DRC · Geometry · Privacy · Dashboard"]
    PCB --> TEST
    FW --> TEST
    DOCS --> TEST

    SSOT -. "Optional External Extension" .-> EXT["extensions/fab_profiles/<br/>generic_kicad.yaml · jlcpcb.yaml · custom.yaml"]
    EXT --> FAB["DFM Audit · Footprint Precision Gate<br/>Vendor BOM & CPL Export"]
```

## Verification Status (v1.0)

| Gate | Status | Details |
|---|---|---|
| `pytest -v tests` | **46 / 46 PASS** | Schema, electrical rules, 6-way zero-drift, mechanical/RF/thermal keepouts, ERC/netlist, privacy hygiene, dashboard integration, fab extensions |
| KiCad ERC (`--severity-all`) | **0 violations** | Full graphical A3 schematic with all electrical rules strictly enforced (`build/erc.rpt`) |
| Schematic ↔ SSOT ↔ PCB Netlist | **75 / 75 exact match** | Verified pin-for-pin via `kicad-cli sch export netlist` |
| KiCad DRC (`--severity-all`) | **0 violations / 0 unconnected** | 302 routed copper segments + 45 vias + dual-layer GND pours, KiCad 8 & 10 compatible (`build/drc.rpt`) |
| `make check-drift` | **Clean** | Auto-generated Pinout & BOM tables in both `README.md` and `README.zh-CN.md` stay synced with SSOT |
| GitHub Actions CI | **actionlint PASS** | Python verification job + official `kicad/kicad:8.0` container job (ERC, zone fill, DRC, Gerbers, CPL, schematic PDF/SVG) |

Detailed phase logs: [`docs/PHASE3_PROGRESS.md`](docs/PHASE3_PROGRESS.md) · [`docs/PHASE4_PROGRESS.md`](docs/PHASE4_PROGRESS.md).

## Pluggable Fabrication Extensions (Optional)

Because different makers use different PCB fabs (OSH Park, PCBWay, Eurocircuits, JLCPCB/LCSC, or in-house SMT), all fab-specific logic lives outside the core in [`extensions/fab_profiles/`](extensions/fab_profiles/README.md):

```bash
# Vendor-neutral export (OSH Park / PCBWay / Eurocircuits / DigiKey & Mouser)
make fab PROFILE=generic_kicad

# Optional: JLCPCB / LCSC PCBA export (BOM_JLCPCB.csv, CPL_JLCPCB.csv, DFM_AUDIT.md)
make fab PROFILE=jlcpcb

# Or supply your own custom fab YAML profile
.venv/bin/python extensions/fab_profiles/exporter.py --profile /path/to/custom_fab.yaml
```

Every run writes a `DFM_AUDIT.md` and `fab_manifest.json` checking both 2-layer DFM capability limits and **official footprint precision** — flagging `order_ready: false` whenever prototype placeholder pads remain so nothing is accidentally sent to fab.

## Hardware Specifications & Constraints

| Constraint | Value |
|---|---|
| Board outline | 28.0 × 50.0 mm, R2.5 corners, 2-layer 1.6 mm FR4 (Matte Black soldermask, ENIG finish, White silkscreen) |
| Antenna keepout | `Y = 0..6 mm` — no F.Cu/B.Cu copper, no tracks, no vias, no back-side occlusion |
| Thermal U-slot & bridge | Real `Edge.Cuts` left-edge notch at `Y = 36.5..38.5 mm` (2.0 mm wide), leaving a 4.0 mm right-side routing bridge |
| Thermal sensor island | `Y = 38.5..50.0 mm` housing AHT20 (`0x38`), BMP280 (`0x77`), and decoupling caps (no large copper pours) |
| Back-side mmWave radar | HLK-LD2410C 1×5P 2.54 mm header (`TX / RX / OUT / GND / 5V`), 16 × 22 mm envelope clear of RF band, M2 nuts, and front THT pins |
| Mounting holes | 4 × M2 NPTH (2.2 mm drill, 4.0 mm nut clearance), all clear of RF and thermal zones |
| Trace & via rules | `5V_VBUS` / `3V3`: 0.55 mm; `GND`: 0.50 mm; signals: 0.20–0.25 mm; vias: 0.6 / 0.3 mm; copper-to-edge: 0.25 mm |

## Repository Layout

```text
spec/                 Hardware SSOT (hardware.yaml) + JSON Schema
generators/           Schematic, PCB/3D/Gerber/CPL, zone-fill, BOM/PDF, firmware, and docs generators
extensions/           Pluggable external extensions (Phase 4 fab profiles & DFM/footprint audits)
build/                KiCad project, schematic PDF/SVG/PNG, 3D renders, Gerbers, ERC/DRC, BOM/CPL, 1:1 PDF
firmware/             Generated ESPHome YAML + C pin header (pins_config.h)
dashboard/            Sanitized local dashboard (Python stdlib HTTP + SQLite, Web UI, macOS menu bar, launchd template)
tests/                Schema, electrical/mechanical invariants, ERC/netlist zero-drift, privacy, dashboard, extension tests
docs/                 Phase progress & verification records
.github/workflows/    Hardware CI (Python + KiCad 8 container ERC/DRC/Gerber/CPL)
```

## Quick Start

### 1. Build & Verify Everything Locally

```bash
make setup       # Create local .venv and install lightweight Python dependencies
make build       # SSOT -> Schematic/ERC -> PCB/Zones/DRC/3D/Gerbers/CPL -> BOM/PDF -> Firmware -> READMEs
make test        # Run all 46 pytest checks
make check-drift # Verify README.md and README.zh-CN.md match the SSOT
make all         # Full regression (drift + build + test)
```

Override the local KiCad CLI path with `KICAD_CLI=/path/to/kicad-cli` if needed. The routed copper plan is committed in `spec/hardware.yaml:electrical.routing`, so normal builds are 100% offline and deterministic; `generators/routing_gen.py` provides an optional KiCad Specctra / FreeRouting bridge when re-routing.

### 2. Flash ESPHome Firmware

```bash
cp firmware/esphome/secrets.yaml.example firmware/esphome/secrets.yaml
# Fill in your Wi-Fi / API / OTA credentials, then:
esphome run firmware/esphome/desk_copilot.yaml
```

### 3. Run the Local Environment Dashboard

```bash
cp dashboard/config.example.json dashboard/config.json
python3 dashboard/server.py
# Open http://127.0.0.1:8765
```

See [`dashboard/README.md`](dashboard/README.md) for HTTP API endpoints (including optional LD2410C radar `presence` / `distance_cm` telemetry), optional macOS menu-bar compilation, and `launchd` setup.

## Auto-Generated Pinout

<!-- AUTO-GEN:PINOUT:START -->
| GPIO | SSOT Key | Function |
|---:|---|---|
| GPIO2 | `NC` | Reserved / unconnected (strapping pin) |
| GPIO3 | `LED` | D1 status LED via 1 kΩ to GND |
| GPIO4 | `I2C_SDA` | I2C0 SDA (AHT20 0x38 / BMP280 0x77) |
| GPIO5 | `I2C_SCL` | I2C0 SCL (AHT20 0x38 / BMP280 0x77) |
| GPIO6 | `UART_TX` | J2 RX (HLK-LD2410C, 256000 8N1) |
| GPIO7 | `UART_RX` | J2 TX (HLK-LD2410C, 256000 8N1) |
| GPIO8 | `NC` | Reserved / unconnected (strapping pin) |
| GPIO9 | `BOOT` | SW2 BOOT button (active low) |
| GPIO10 | `RADAR_OUT` | J2 OUT presence output |
| GPIO18 | `USB_DM` | USB Type-C D- |
| GPIO19 | `USB_DP` | USB Type-C D+ |
| GPIO20 | `U0RX` | U0RX debug test pad |
| GPIO21 | `U0TX` | U0TX debug test pad |
<!-- AUTO-GEN:PINOUT:END -->

## Auto-Generated BOM

<!-- AUTO-GEN:BOM:START -->
| Ref | Qty | Value | Footprint | Side |
|---|---:|---|---|---|
| U1 | 1 | ESP32-C3-MINI-1-N4 | `RF_Module:ESP32-C3-MINI-1` | front |
| J1 | 1 | 16P USB Type-C side-entry | `Connector_USB:USB_C_Receptacle_USB2.0` | front |
| U2 | 1 | AP2112K-3.3 | `Package_TO_SOT_SMD:SOT-23-5` | front |
| SW1 | 1 | RST | `Switch:SW_SPST_SKQG_WithStem` | front |
| SW2 | 1 | BOOT | `Switch:SW_SPST_SKQG_WithStem` | front |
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
| U3 | 1 | AHT20 | `Sensor:Sensor_AHT20` | front |
| C_AHT20 | 1 | 100nF | `Capacitor_SMD:C_0603_1608Metric` | front |
| U4 | 1 | BMP280 | `Sensor:Sensor_BMP280_LGA-8` | front |
| C_BMP280 | 1 | 100nF | `Capacitor_SMD:C_0603_1608Metric` | front |
<!-- AUTO-GEN:BOM:END -->

## Before Ordering PCBs (Read First)

**This v1.0 release demonstrates the complete Hardware-as-Code pipeline, graphical schematic, strict ERC/DRC gates, zero-drift testing, and pluggable fab extensions; key IC footprints in `spec/hardware.yaml` are still prototype pad abstractions.** Before sending files to a PCB manufacturer, run `make fab PROFILE=<your_fab>` and review `DFM_AUDIT.md`, then replace and verify official datasheet land patterns for:

- **ESP32-C3-MINI-1-N4**: official 53+9 LGA pad coordinates, antenna edge, and shield dimensions (`13.2 × 16.6 mm`).
- **16P USB Type-C**: exact receptacle footprint (prefer all-SMD shield or verify through-hole tab clearance against the back-side radar keepout).
- **AP2112K-3.3**: JEDEC MO-178 `SOT-23-5` land pattern.
- **AHT20**: ASAIR `3.0 × 3.0 mm` SMD-6 pad pitch.
- **BMP280**: Bosch `LGA-8 2.0 × 2.5 mm P0.65 mm` land pattern (`CSB`/`SDO` tied to `3V3` for `0x77`).

## Contributing & License

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`AGENTS.md`](AGENTS.md). Released under the [MIT License](LICENSE).
