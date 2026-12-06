# Rev C (`v1.2.0`) — P0 Engineering Hardening Release

Rev C addresses every critical hardware, PCBA, firmware-compile, and routing-workflow bug discovered during the post-Rev-B adversarial audit.

## 1. Hardware & PCB Engineering Fixes

1. **ESP32-C3 Strapping Pull-Ups (`R_GPIO2` & `R_GPIO8`, 10 kΩ to `3V3`)**
   - `GPIO2` and `GPIO8` float by default at reset on `ESP32-C3-MINI-1`. Entering Joint Download Boot (USB Serial/JTAG or UART flashing when pressing `SW2`/`BOOT`) requires `GPIO2=1, GPIO8=1, GPIO9=0`.
   - Added dedicated `10 kΩ` pull-up resistors (`R_GPIO2` on `STRAP_GPIO2`, `R_GPIO8` on `STRAP_GPIO8`) while still keeping both pins strictly off-limits to external peripherals.
2. **Back-Side `J2` (`HLK-LD2410C`) Direct-Plug Pin Orientation Fix**
   - Flipped `J2` horizontal pad order so **back view (left-to-right)** is `TX / RX / OUT / GND / 5V` (with square Pin-1 pad + silkscreen dot on `TX`).
   - An `HLK-LD2410C` module now plugs directly into a back-side 1×5P female header with its **24 GHz patch antenna facing outward** away from the PCB ground plane — zero power/UART reversal risk.
3. **Power Integrity, Decoupling Proximity & Thermal/RF Ground Stitching**
   - Moved `C_ESP` (100 nF) from 21.8 mm away to **2.4 mm** beside `U1.3` (`3V3`).
   - Moved `C_VBUS` (22 µF) and `C_3V3` (10 µF) right below `U2` (`AP2112K-3.3`) at **3.1 mm / 6.0 mm** (down from 12.4 mm / 15.4 mm).
   - Added local `C_RADAR` (10 µF 0805 on `5V_VBUS`, JLCPCB Basic `C15850`) **3.8 mm** from `J2.5V` to buffer LD2410C 24 GHz TX current bursts.
   - Added **5 thermal/GND vias** inside `U1`'s central 3×3 exposed ground pad array (`49_1..49_9`) plus perimeter GND stitching vias (**18 GND vias** total, up from 1), yielding a continuous `B.Cu` ground plane under `U1`.
4. **AHT20 Sensor Body Keepout**
   - Added an explicit `AHT20_BODY_KEEPOUT` on `F.Cu` under `U3`'s center (`3.0 × 3.0 mm`) and an automated `pytest` assertion so zero copper traces pass underneath the AHT20 body, matching the ASAIR datasheet.
5. **Gerber Stencil Layers (`F.Paste` / `B.Paste`)**
   - Added `F.Paste` and `B.Paste` to both local (`generators/kicad_gen.py`) and CI (`.github/workflows/hardware-ci.yml`) Gerber exports, verified in `tests/test_schematic_erc.py`.

## 2. PCBA Extension & LCSC Part Number Fixes

- Fixed two wrong LCSC part numbers in [`extensions/fab_profiles/profiles/jlcpcb.yaml`](../extensions/fab_profiles/profiles/jlcpcb.yaml):
  - `J1` (`GCT USB4110-GF-A`): `C2988369` (wrong G-Switch part) → **`C5143397`** (official GCT `USB4110-GF-A`).
  - `SW1` / `SW2` (`Omron B3U-1000P`): `C439121` (invalid) → **`C231329`** (official Omron `B3U-1000P`).
- Added `R_GPIO2`, `R_GPIO8` (`C25804`, Basic) and `C_RADAR` (`C15850`, Basic) to both `generic_kicad.yaml` and `jlcpcb.yaml` (zero additional JLCPCB extended-part feeder fees).

## 3. ESPHome Firmware Compile Fixes & CI Validation Gate

- Fixed 4 real `esphome config` failures in [`generators/firmware_gen.py`](../generators/firmware_gen.py):
  - Replaced nonexistent `platform: aht20` with valid **`platform: aht10` + `variant: AHT20`**.
  - Moved `update_interval` from invalid nested sensor keys up to platform level on `aht10` and `bmp280_i2c`.
  - Replaced removed top-level `ld2410.throttle` with per-sensor `filters: - throttle: 1s`.
  - Replaced all-zero `api_encryption_key` in `secrets.yaml.example` (rejected by ESPHome 2026+) with a valid non-zero placeholder.
- Commented out continuous 256,000-baud `uart.debug: direction: RX` to prevent USB console log flooding in normal operation.
- Added a dedicated `firmware` CI job in [`.github/workflows/hardware-ci.yml`](../.github/workflows/hardware-ci.yml) running `esphome config` on every push/PR.

## 4. Reproducible SSOT Routing Round-Trip (`make route`)

- Upgraded [`generators/routing_gen.py`](../generators/routing_gen.py) and added `make route`:
  - Emits unrouted KiCad-8 board preserving fixed GND thermal/stitching vias from SSOT.
  - Exports Specctra `.dsn`, runs `freerouting-cli`, imports `.ses` into a temporary staged board, extracts deterministic rounded segments/vias back into `spec/hardware.yaml:electrical.routing`, and rebuilds + verifies strict KiCad DRC (0 violations / 0 unconnected) without leaking KiCad-10 file format into tracked artifacts.

## 5. End-to-End Firmware ↔ Dashboard & Multi-Fab Ecosystem (P1)

- **Firmware → Local Dashboard Telemetry Bridge**:
  - Generated [`firmware/esphome/desk_copilot.yaml`](../firmware/esphome/desk_copilot.yaml) now includes an optional `http_request` + `interval` block pushing JSON (`temp`, `humi`, `pres`, `presence`, `distance_cm`) to `!secret dashboard_ingest_url` (`POST /api/ingest`). Leaving the placeholder URL keeps the firmware Home-Assistant-only.
  - Raised `ONLINE_TIMEOUT_S` in [`dashboard/server.py`](../dashboard/server.py) from `20s` to **`75s`** (`ENV_DASHBOARD_ONLINE_TIMEOUT_S`) so 30s firmware pushes never flicker offline.
  - Updated [`dashboard/EnvMenu.swift`](../dashboard/EnvMenu.swift) to show live LD2410C radar presence/distance and honor `ENV_DASHBOARD_URL`.
  - Added zero-dependency [`dashboard/demo_ingest.py`](../dashboard/demo_ingest.py) simulator so users without hardware can preview the live dashboard and macOS menu bar immediately.
- **Schema-Driven Pluggable Fab Exporter + PCBWay & OSH Park Profiles**:
  - Removed hardcoded `jlcpcb` branching in [`extensions/fab_profiles/exporter.py`](../extensions/fab_profiles/exporter.py); BOM/CPL columns, field bindings, grouping, and assembly filters are now 100% YAML-driven and validated loudly on load.
  - Added built-in [`pcbway.yaml`](../extensions/fab_profiles/profiles/pcbway.yaml) and [`oshpark.yaml`](../extensions/fab_profiles/profiles/oshpark.yaml) profiles, and automatically bundled `esp32-desk-copilot-gerbers.zip` (including `F.Paste`/`B.Paste`) into each exported fab pack.
