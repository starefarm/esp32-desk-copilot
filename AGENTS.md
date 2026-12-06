# Agent Contract — ESP32 Desk Copilot

## Source of truth

`spec/hardware.yaml` is the only hardware SSOT. Never hardcode GPIO numbers,
pad coordinates, physical dimensions, netlists, component positions, or BOM
rows in generators, tests, firmware templates, README tables, or scripts.

All hardware-affecting changes must start in `spec/hardware.yaml` and the
JSON Schema where the shape changes.

## Required verification

After changing the SSOT, component geometry, nets, firmware pins, or layout:

```bash
make all
make check-drift
```

`make all` must produce:

- `build/kicad/esp32_desk_copilot.kicad_pro`
- `build/kicad/esp32_desk_copilot.kicad_sch` (full graphical schematic from SSOT)
- `build/kicad/esp32_desk_copilot.kicad_pcb`
- `build/esp32_desk_copilot_kicad.zip`
- `build/schematic.svg`, `build/schematic.pdf`, `build/schematic.png`
- `build/preview_top.png`, `build/preview_bottom.png`, `build/preview_3d.png`
- `build/fit_check_1to1.pdf`
- `build/BOM.csv`, `build/CPL.csv`
- `build/erc.rpt`, `build/drc.rpt`

The final KiCad ERC and DRC gates are strict. KiCad 8 requires a materialized
zone fill before DRC:

```bash
kicad-cli sch erc --severity-all --exit-code-violations \
  build/kicad/esp32_desk_copilot.kicad_sch
python3 generators/fill_zones.py --require
kicad-cli pcb drc --severity-all --exit-code-violations \
  build/kicad/esp32_desk_copilot.kicad_pcb
```

The expected summary is **0 ERC violations**, **0 DRC violations**, and
**0 unconnected pads/items**, with 100% netlist equivalence across
`spec/hardware.yaml`, `.kicad_sch`, and `.kicad_pcb`.
Do not ship an SSOT change while suppressing an electrical/manufacturing rule
or leaving unconnected copper. If a rule cannot be met, change the layout or
SSOT and explain why.

## Non-negotiable hardware rules

- Antenna keepout: `Y=0..6 mm`, no copper, tracks, vias, or back-side radar.
- Thermal slot: `Y=36.5..38.5 mm`, 2.0 mm wide, 4.0 mm bridge on the right.
- AHT20 and BMP280 must stay fully in the bottom thermal island.
- Mounting holes must not move into the antenna or thermal zones.
- GPIO2 and GPIO8 are strapping-only (pulled HIGH to 3V3 via 10 kΩ `R_GPIO2`/`R_GPIO8`; no peripheral signals).
- 5V_VBUS and 3V3 never short.
- J2 back-view pin order (left-to-right) is TX/RX/OUT/GND/5V so HLK-LD2410C plugs in antenna-outward with crossed UART.
- J1 opening stays at the board edge; U3 remains 3.0 × 3.0 mm with no copper traces under its body center.
- All silkscreen text must avoid pads and the board edge; use the SSOT offsets.

## Privacy and repository hygiene

Never commit dashboard databases, logs, compiled menu-bar binaries, real Wi-Fi
credentials, real LAN IPs, personal home paths, city names, or coordinates.
`dashboard/config.example.json` is the only public configuration file.
