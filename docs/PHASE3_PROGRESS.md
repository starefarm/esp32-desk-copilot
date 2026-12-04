# Phase 3 Progress

Last updated: 2026-12-04 (Asia/Shanghai)

## Status

Phase 3 elevates **ESP32 Desk Copilot** from a Phase 2 board-only prototype to a
complete, GitHub-ready open-source **Hardware-as-Code** repository with:

- A full, readable, SSOT-driven **graphical KiCad 8/10 schematic** (`generators/schematic_gen.py`)
  with **0 ERC violations** (`--severity-all --exit-code-violations`) and
  **75 / 75 exact pin/net equivalence** across `spec/hardware.yaml`,
  `esp32_desk_copilot.kicad_sch`, and `esp32_desk_copilot.kicad_pcb`.
- Production-grade **PCB visuals, stackup, and silkscreen** (Matte Black soldermask,
  ENIG gold finish, white silkscreen component outlines, Pin-1 markers, LED cathode
  polarity bar, board-level silkscreen branding, and fixed back-side `J2` pin
  labels `TX / RX / OUT / GND / 5V`), passing strict DRC with **0 violations / 0 unconnected pads**.
- High-resolution **3D raytraced Top, Bottom, and Isometric renders**
  (`build/preview_top.png`, `build/preview_bottom.png`, `build/preview_3d.png`),
  plus vector schematic exports (`build/schematic.svg`, `build/schematic.pdf`,
  `build/schematic.png`) and fabrication exports (`build/esp32-desk-copilot-gerbers.zip`,
  `build/CPL.csv`).
- **43 / 43 pytest cases passing**, including new schematic/ERC/netlist zero-drift
  tests (`tests/test_schematic_erc.py`) and dashboard HTTP + SQLite integration
  tests (`tests/test_dashboard.py`).

## Completed in Phase 3

### 1. Graphical KiCad Schematic & Strict ERC
- Implemented `generators/schematic_gen.py` generating a 6-section A3 schematic
  entirely from `spec/hardware.yaml` with self-contained embedded `lib_symbols`
  (zero external KiCad library dependency; compatible with KiCad 8 and KiCad 10):
  1. USB-C Input & 3.3V LDO Power (`J1`, `R_CC1`, `R_CC2`, `C_VBUS`, `U2`, `C_3V3`, `PWR_FLAG`s)
  2. Reset, BOOT, Status LED & Debug (`R_EN`, `C_EN`, `SW1`, `SW2`, `R_LED`, `D1`, `TP_U0RX`, `TP_U0TX`)
  3. MCU Core (`U1` ESP32-C3-MINI-1-N4, `C_ESP`, explicit `no_connect` on `IO2`/`IO8`)
  4. Thermal Island I2C0 Sensors (`R_SDA`, `R_SCL`, `U3` AHT20 + `C_AHT20`, `U4` BMP280 + `C_BMP280`)
  5. Back-Side Radar Interface (`J2` HLK-LD2410C 1×5P header)
  6. Mechanical Mounting Holes (`H1..H4`)
- Verified strict `kicad-cli sch erc --severity-all --exit-code-violations`: **0 violations**.
- Verified `kicad-cli sch export netlist` against both `spec/hardware.yaml` and
  `esp32_desk_copilot.kicad_pcb`: **75 / 75 active pin connections match identically**,
  and all SSOT `NC_*` pins are explicitly unconnected in the schematic.
- Exported `build/schematic.svg`, `build/schematic.pdf`, and `build/schematic.png`.

### 2. PCB Stackup, Silkscreen, Zone-Fill & 3D Renders
- Added explicit 2-layer 1.6 mm FR4 stackup (`Black` soldermask, `White` silkscreen, `ENIG` copper finish) to `.kicad_pcb`.
- Removed the macOS-only `/Applications/KiCad/...` footprint graphics lookup from
  `generators/kicad_gen.py`; all `CrtYd`, `Fab`, and `SilkS` outlines are now
  generated deterministically from SSOT geometry.
- Added DRC-safe silkscreen outlines, Pin-1 dots (`U1`, `U2`, `U3`, `U4`, `J2`),
  LED cathode polarity bar (`D1`), dashed `Y=6.0 mm` antenna keepout line + `ANTENNA`
  label, and back-side thermal-island branding (`ESP32 Desk Copilot · Rev A`).
- Fixed Phase 2 silkscreen defects:
  - Fixed back-side `J2` reference and `TX/RX/OUT/GND/5V` pin labels that previously
    used board coordinates inside `fp_text` (placing them off-board).
  - Resolved `J1`/`D1` label crowding and `C_3V3` floating over the U-slot.
  - Restored visible `R_CC1` / `R_CC2` silkscreen references with **0 DRC violations**.
- Upgraded `generators/fill_zones.py` to support native KiCad 8 (CI), Docker KiCad 8,
  and local KiCad 10 polygon splicing while keeping `.kicad_pcb` strictly at KiCad 8
  format (`version 20240108`).
- Replaced flat white/red SVG previews with raytraced 3D renders
  (`build/preview_top.png`, `build/preview_bottom.png`, `build/preview_3d.png`) and
  added local Gerber ZIP + `build/CPL.csv` export.

### 3. Dashboard Polish, Radar Telemetry & Integration Tests
- Added backward-compatible optional `presence` and `distance_cm` fields to
  `dashboard/server.py` (SQLite schema auto-migration + `/api/ingest`, `/api/latest`,
  `/api/history`).
- Fixed leftover `"车内 / 室内环境"` label in `dashboard/web/index.html`.
- Added sanitized `dashboard/com.example.esp32-desk-copilot.plist.example` and
  documented the macOS `launchd` development flow and HTTP API in `dashboard/README.md`.
- Added `tests/test_dashboard.py` covering health, UI serving, 3-field & radar
  ingestion, history, offset/altitude calibration, and error handling without binding
  external network ports.

### 4. CI & Open-Source Repository Readiness
- Upgraded `.github/workflows/hardware-ci.yml` to enforce strict `kicad-cli sch erc`,
  export schematic PDF/SVG/netlist and `CPL.csv`, and upload all fabrication/review artifacts.
- Upgraded `README.md` with 3D renders, schematic preview, Mermaid architecture diagram,
  verification matrix, and quick-start guides; added `CONTRIBUTING.md`.

## Explicitly Remaining Before Fabrication (Phase 4)

The following items are intentionally tracked as Phase 4 and **not** claimed complete:

1. Replace SSOT prototype pad geometry for `U1` (ESP32-C3-MINI-1-N4 53+9 LGA),
   `J1` (e.g. HRO TYPE-C-31-M-12 with mechanical clearance audit against back-side radar),
   `U2` (JEDEC SOT-23-5), `U3` (AHT20 SMD-6), and `U4` (Bosch LGA-8 2.0×2.5 mm P0.65 mm)
   with supplier-verified official footprints and re-route the board cleanly.
2. Push to a hosted GitHub repository and verify the first live GitHub Actions
   `Hardware CI` run (`software` + `kicad/kicad:8.0` jobs).
3. Fabricate, assemble, power up, and measure one physical Rev A/B prototype
   (thermal isolation delta across the U-slot, RF RSSI, power consumption, radar accuracy).
