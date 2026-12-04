# Phase 4 Progress — External Pluggable Fab Extensions

Last updated: 2026-12-04 (Asia/Shanghai)

## Architectural Decision

Rather than hardcoding JLCPCB / LCSC (立创) part numbers, coordinate conventions,
or DFM rules into `spec/hardware.yaml`, Phase 4 is implemented as an **opt-in
external extension** under `extensions/fab_profiles/`:

- **Core stays 100% vendor-neutral**: `spec/hardware.yaml`, `generators/`,
  `build/kicad/`, `firmware/`, and `dashboard/` have zero dependency on any
  specific PCB manufacturer or parts distributor.
- **Fab adapters are pluggable YAML profiles**:
  - `extensions/fab_profiles/profiles/generic_kicad.yaml` — vendor-neutral
    profile for OSH Park, PCBWay, Eurocircuits, DigiKey/Mouser, or local SMT.
  - `extensions/fab_profiles/profiles/jlcpcb.yaml` — optional JLCPCB / LCSC
    profile exporting exact `BOM_JLCPCB.csv` (`Comment,Designator,Footprint,LCSC Part #`)
    and `CPL_JLCPCB.csv` (`Designator,Mid X,Mid Y,Layer,Rotation`).
  - Any user can add a custom fab house by dropping in a single YAML profile and
    running `make fab PROFILE=/path/to/custom.yaml`.

## Implemented in Phase 4 Extension

1. **DFM Capability Auditor (`extensions/fab_profiles/exporter.py`)**:
   - Checks SSOT layer count, board dimensions, minimum routed trace width,
     clearance, minimum via drill/diameter, thermal U-slot width, and copper-to-edge
     clearance against the selected fab profile's published limits.
2. **Official Footprint Precision Gate**:
   - Compares each SSOT component's pad count and footprint against the target
     official supplier/datasheet footprint (`ESP32-C3-MINI-1-N4`, 16P Type-C,
     `AP2112K-3.3` SOT-23-5, `AHT20` SMD-6, `BMP280` Bosch LGA-8).
   - Emits `DFM_AUDIT.md` and `fab_manifest.json` with `order_ready: false` while
     prototype footprints remain, preventing accidental fabrication orders.
3. **Vendor-Specific BOM & CPL Export**:
   - `make fab PROFILE=generic_kicad` → `build/fab/generic_kicad/`
   - `make fab PROFILE=jlcpcb` → `build/fab/jlcpcb/`
4. **Automated Tests (`tests/test_fab_extensions.py`)**:
   - Verifies both built-in profiles, JLCPCB BOM grouping & rotation offsets,
     DNP/THT exclusion from SMT CPL, DFM pass, footprint review gate, and error
     handling for unknown profiles.

## Next Step (Optional Hardware Rev B)

When ready to order physical Rev B boards:
1. Replace the flagged prototype footprints in `spec/hardware.yaml` with official
   datasheet pad coordinates and re-route with `generators/routing_gen.py`.
2. Re-run `make all` (`0 ERC`, `0 DRC`, `0 unconnected`) and `make fab PROFILE=<chosen_fab>`
   until `fab_manifest.json` reports `order_ready: true`.
