# Phase 2 Progress

Last updated: 2026-12-03 (Asia/Shanghai)

## Status

Phase 2 hardware and repository scaffolding is implemented locally. The
generated KiCad board is fully routed and was verified with both KiCad 10.0.8
and KiCad 8.0.9:

```text
0 DRC violations
0 unconnected pads
```

The KiCad 10 verification used `--severity-all`; the KiCad 8 verification used
the official KiCad 8.0.9 CLI after `ZONE_FILLER` materialization. The final
board is `28 × 50 mm` and contains 302 copper segments plus 45 vias.

This document is the release-status record for the current repository. It
separates what has actually been verified from what still requires a human,
manufacturing, or hosted-CI step.

## Completed

### Hardware / layout

- M2 holes: `H1 (2.2, 8.5)`, `H2 (25.8, 8.5)`, `H3 (2.2, 33.5)`,
  `H4 (25.8, 33.5)`, 2.2 mm NPTH, 4.0 mm nut-clearance envelope.
- Antenna keepout `Y=0..6 mm`; U1 pads were moved entirely below the keepout.
- U1 remains `13.2 × 16.6 mm` with antenna edge at `Y=0`.
- J1 is exactly on the left board edge (`X=0`, `Y=17.5..26.5`).
- J2 is at `X=13.0, Y=32.5` on the back; pad span is approximately
  `X=7.92..18.08`.
- HLK-LD2410C envelope is drawn as a 16 × 22 mm dashed rectangle on
  `B.Fab` at `X=5..21, Y=12.5..34.5`, and in `fit_check_1to1.pdf`. It is
  back-side-only so it does not add front silkscreen noise.
- AHT20 U3 is 3.0 × 3.0 mm with six package lands (two NC lands are
  Fab-only/no-copper/no-mask); BMP280 U4 has eight package lands.
- U-slot is a real left-edge U-notch in `Edge.Cuts`: `Y=36.5..38.5`,
  2.0 mm high, 4.0 mm bridge on the right.
- AHT20 and BMP280 and their decoupling capacitors are fully inside
  `Y>38.5 mm`.
- GND copper exists on F.Cu and B.Cu outside the antenna band and above the
  thermal slot. Copper fragments are retained only where the GND zone filler keeps them connected to the stitch network; GND stitching vias connect
  the retained F.Cu islands to the B.Cu plane.
- Thermal trace routing through the 4 mm bridge exists for `I2C_SDA`,
  `I2C_SCL`, `3V3`, and `GND`.
- Routed copper uses 0.5 mm for 5V/3V3, 0.5 mm for GND, 0.2–0.25 mm for
  signals, and 0.6/0.3 mm vias. The routing plan is stored in
  `spec/hardware.yaml:electrical.routing` (302 segments / 45 vias).
- 1:1 fit-check PDF includes the 30 mm calibration ruler and the radar
  envelope. The board is drawn at true scale.

### Verification

- `make all` runs `make build`, pytest, and documentation drift checks.
- Test suite includes electrical rules, zero-drift PCB/YAML/header checks,
  mechanical keepouts, routed-plan checks, DRC gate, and privacy hygiene checks.
- The zero-drift gate now parses all three generated surfaces directly:
  U1's PCB pad/net map, the ESPHome `substitutions` pin table, and the C header
  macros. It also compares the complete GPIO set back to the SSOT and verifies
  each GPIO's PCB net.
- Local last full run: **36 pytest cases passed**; `make check-drift` passes.
- Privacy tests passed: no personal LAN IP, city, coordinates, database, log,
  PID, or compiled menu-bar binary in tracked project sources.
- `build/drc.json` / `build/drc.rpt` are generated from the actual board.
- KiCad 8 direct check command used:

```bash
python3 generators/fill_zones.py --require   # KiCad 8 pcbnew
kicad-cli pcb drc --severity-all --exit-code-violations \
  --output build/drc-ci.rpt build/kicad/esp32_desk_copilot.kicad_pcb
```

### Dashboard migration

- Core files copied to `dashboard/`: `server.py`, `web/index.html`,
  `EnvMenu.swift`, `README.md`, start/stop helpers.
- No SQLite database, WAL/SHM files, logs, PID files, or compiled menu-bar
  binaries are included.
- `dashboard/config.example.json` has no real city, coordinates, LAN IP, or
  credentials.
- Dashboard defaults to `127.0.0.1`; IP geolocation is opt-in and disabled by
  default.
- `swiftc -typecheck dashboard/EnvMenu.swift` passes.
- `/api/health` returns `{"ok":true}` in a local launch test.

### Documentation / CI

- `generators/docs_gen.py` reads the SSOT and updates README pinout/BOM
  auto-generation markers.
- `make check-drift` validates the current README against regenerated SSOT
  content.
- `.github/workflows/hardware-ci.yml` contains:
  - Python build/test/drift job;
  - KiCad 8 container job that fills zones, runs DRC, exports Gerber/drill,
    exports SVG, and uploads artifacts.
- Workflow syntax was validated locally with `actionlint 1.7.12` (no findings).
- Official `kicad/kicad:8.0` image metadata was inspected: the image installs
  `python3`, contains `/usr/lib/python3/dist-packages/pcbnew.py`, and exposes
  `kicad-cli`; this matches the zone-fill step's runtime requirement.
- The exact KiCad container job was replayed locally with the official image.
  Runtime `kicad-cli 8.0.9` and `pcbnew 8.0.9`; zone fill, strict DRC, Gerber,
  drill, ZIP, and SVG export all completed successfully. DRC result was
  **0 violations / 0 unconnected items**.

## Explicitly not done yet

The following items are intentionally **not** claimed as complete:

1. Run the GitHub Actions workflow once on GitHub. The workflow is syntactically
   valid and its KiCad job has been replayed successfully in the official
   container locally, but this workspace is not a Git worktree with a remote,
   so no hosted run can be observed from here.
2. Before ordering boards, recheck the generated SSOT footprints against
   official supplier footprints in 立创 EDA:
   ESP32-C3-MINI-1, 16P Type-C, AHT20, BMP280.
3. The schematic is deliberately a minimal loadable KiCad sheet; PCB embedded
   pad/net data is the authoritative Phase 2 connectivity. A full graphical
   schematic, symbol-level ERC, and a human-readable schematic review are
   future work, not silently claimed as complete.
4. `fit_check_1to1.pdf` is a mechanical/envelope check, not a manufacturing
   drawing. Print at 100% and verify the 30 mm ruler before use.
5. No physical prototype has been fabricated, assembled, powered, thermally
   characterized, or RF-tested. DRC clean does not prove SI, RF, thermal, or
   connector-mechanics performance.
6. The migrated dashboard has source-level privacy checks and a health
   smoke test, but no full end-to-end test suite, packaging, code signing,
   or notarization for the macOS helper.

## Suggested next milestones

- Add a complete graphical KiCad schematic and run ERC in CI.
- Validate official footprints and fabrication outputs with the chosen PCB
  supplier before ordering.
- Build and bring up one physical prototype; record power, thermal, RF, and
  sensor measurements.
- Add dashboard integration tests and a documented launchd development flow.
- Run the hosted GitHub Actions workflow and retain its DRC/Gerber artifacts.

## Current delivery artifacts

- KiCad project ZIP: `build/esp32_desk_copilot_kicad.zip`
- KiCad source: `build/kicad/esp32_desk_copilot.kicad_pro`,
  `.kicad_sch`, `.kicad_pcb`
- Preview: `build/preview_top.png`, `build/preview_bottom.png`
- Mechanical check: `build/fit_check_1to1.pdf`
- BOM: `build/BOM.csv`
- DRC: `build/drc.rpt` (KiCad 10) and `build/drc-kicad8.rpt` (KiCad 8)
- Fabrication exports: `build/gerbers/`,
  `build/esp32-desk-copilot-gerbers.zip`, and
  `build/esp32-desk-copilot-preview.svg`

The local `.venv` is intentionally removed from the delivered tree after
verification. Run `make setup` (or `make all`) to recreate it.

## Reproducible commands

```bash
make setup
make build
make test
make check-drift
make all
```

Optional routing bridge:

```bash
KICAD_PYTHON=/path/to/kicad8-python \
FREEROUTING_CLI=/path/to/freerouting-cli \
python3 generators/routing_gen.py
```

The committed routing plan is what makes the normal build offline and
deterministic; the bridge is only for authoring a new plan.
