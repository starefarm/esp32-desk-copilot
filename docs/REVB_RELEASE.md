# Rev B (`v1.1.0`) — Official Datasheet Footprints & v1.0 Audit Bug Fixes

Rev B transitions `esp32-desk-copilot` from the Rev A prototype-pad reference (`v1.0.0`) to **verified official manufacturer / KiCad footprints** across every component while resolving all six bugs surfaced during the post-v1.0 full-stack audit.

## 1. Audited Bugs Fixed in Rev B

| # | Severity | Component | Root Cause in v1.0 (Rev A) | Fix in Rev B (`v1.1.0`) |
|---|---|---|---|---|
| 1 | **Critical (Hardware)** | `spec/hardware.yaml` + `tests/test_electrical_rules.py` | `J2` (`HLK-LD2410C`) wired `UART_TX -> J2.TX` and `UART_RX -> J2.RX` (TX-to-TX / RX-to-RX instead of crossed) | Crossed `J2.TX -> UART_RX` (GPIO7) and `J2.RX -> UART_TX` (GPIO6) in SSOT, schematic, PCB routing, and regression test |
| 2 | **High (Firmware)** | `generators/firmware_gen.py` | Redundant `template` sensor used `return id(radar).distance;` (invalid C++ member on ESPHome `LD2410Component`); `SW2` (`BOOT`) lacked internal pull-up and `inverted: true` | Removed broken template sensor, bound `id: radar_distance` to `ld2410` `detection_distance`, and added `mode: {input: true, pullup: true}` + `inverted: true` on `SW2` |
| 3 | **Medium (Geometry)** | `generators/common.py` (`pcb_summary`) | Pad world coordinates ignored footprint rotation (`x + px, y + py` without `rotated_point`) and pad orientation swap | Applied `rotated_point(px, py, angle)` and 90°/270° pad dimension swap in `pcb_summary()` |
| 4 | **Medium (Dashboard UI)** | `dashboard/web/index.html` | Displayed `Your City (0.00, 0.00)` when `lat`/`lon` were `null`; did not render radar `presence` / `distance_cm` | Guarded null/non-finite coordinates and added live radar presence badge (`在席 <cm>` / `无人`) in status header |
| 5 | **Medium (Dashboard API)** | `dashboard/server.py` | `_location()` and `_calibrate()` lacked `Content-Length <= 4096` caps; `/api/ingest` accepted `NaN`/`Infinity` | Enforced `0 <= Content-Length <= 4096` on all POST endpoints and `math.isfinite()` validation on all numeric fields, backed by unit tests |
| 6 | **Low (Mechanical PDF)** | `generators/bom_pdf_gen.py` | `fit_check_1to1.pdf` omitted the left-edge U-slot notch in the outline, drew rectangular pads as circles, and let `"THERMAL SLOT 2.0"` run into the right thermal bridge | Rendered exact U-slot outline notch, accurate rotated pad shapes, and centered slot label inside `X = 0..22 mm` |

## 2. Official Datasheet Footprint Upgrade

Every footprint in [`spec/hardware.yaml`](../spec/hardware.yaml) was upgraded from Rev A placeholders to verified KiCad 8/10 & manufacturer datasheet land patterns:

- **`U1` (`ESP32-C3-MINI-1-N4`)**: Official Espressif 61-pad LGA (`RF_Module:ESP32-C3-MINI-1`: 53 perimeter pads at 0.8 mm pitch + 3×3 thermal GND array on pin `49` + 4 corner GND pads `50..53`), body-centered at `(14.0, 8.75)` so all 61 copper pads remain strictly at `Y >= 6.15 mm > 6.0 mm` (preserving the RF keepout). Removed the Rev A duplicate `BOOT` pad (`GPIO9` is pin `23`).
- **`J1` (`GCT USB4110`)**: Official all-SMD 16P USB Type-C receptacle (`Connector_USB:USB_C_Receptacle_GCT_USB4110`, 22 pads: 16 SMD signal/power + 4 SMD shield pads + 2 recessed 0.65 mm NPTH plastic locating bosses shorter than the 1.6 mm PCB thickness) — eliminating rear through-hole metal protrusion into the back-side `HLK-LD2410C` envelope.
- **`U2` (`AP2112K-3.3`)**: Official JEDEC MO-178 `Package_TO_SOT_SMD:SOT-23-5` (`1.325 × 0.6 mm` pads, 0.95 mm pitch).
- **`SW1`, `SW2`**: Official Omron `Button_Switch_SMD:SW_SPST_B3U-1000P` compact 2-pin SMD tactile switches.
- **`U3` (`AHT20`)**: Official ASAIR `Sensor:ASAIR_AHT20_SMD-6_3.0x3.0mm` (`1=NC, 2=VDD, 3=SCL, 4=SDA, 5=GND, 6=NC`, 1.0 mm pitch).
- **`U4` (`BMP280`)**: Official Bosch `Package_LGA:Bosch_LGA-8_2x2.5mm_P0.65mm_ClockwisePinNumbering` (`1=GND, 2=CSB, 3=SDA, 4=SCL, 5=SDO, 6=VDDIO, 7=GND, 8=VDD`).
- **Passives & LED (`R_*`, `C_*`, `D1`)**: Official KiCad `0603_1608Metric` (`±0.825`), `0805_2012Metric` (`±0.95`), and `LED_0603_1608Metric` (`1=K, 2=A`).

## 3. Rev B Verification Summary

- **KiCad Schematic ERC (`--severity-all`)**: **0 violations** (`build/erc.rpt`), KiCad 8 & 10 compatible.
- **Schematic ↔ SSOT ↔ PCB Netlist Equivalence**: **103 / 103 active pins exact match** across 116 SSOT pad connections.
- **KiCad PCB DRC (`--severity-all`)**: **0 violations, 0 unconnected pads** (`build/drc.rpt`, 241 copper segments + 25 vias + dual-layer GND pours, routed via Specctra DSN → FreeRouting → committed deterministic SSOT plan).
- **Fabrication Audits (`extensions/fab_profiles/`)**:
  - `make fab PROFILE=generic_kicad`: 8/8 DFM PASS, **0 footprint reviews**, **`order_ready: true`**.
  - `make fab PROFILE=jlcpcb`: 8/8 DFM PASS, **0 footprint reviews**, **`order_ready: true`**.
- **Automated Test Suite**: **46 / 46 `pytest` PASS** (`make all`).
