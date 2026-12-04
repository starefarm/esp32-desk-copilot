# Contributing to ESP32 Desk Copilot

Thank you for your interest in contributing to **ESP32 Desk Copilot**!

## Core Principle: Single Source of Truth (SSOT)

`spec/hardware.yaml` is the **only** source of truth for hardware geometry,
pinouts, netlists, components, and routing.

- **Do not** hand-edit generated files under `build/`, `firmware/esphome/desk_copilot.yaml`,
  `firmware/generated/pins_config.h`, or the `AUTO-GEN` blocks in `README.md`.
- **Do** make hardware changes in `spec/hardware.yaml` (and `spec/hardware.schema.json`
  when extending the schema), then regenerate and verify everything with `make all`.

## Verification Checklist Before Opening a PR

```bash
make all
make check-drift
```

All of the following gates must pass:

1. **Pytest suite** (`make test`): schema, electrical rules, mechanical keepouts,
   schematic ERC & netlist zero-drift, privacy hygiene, and dashboard integration tests.
2. **KiCad ERC**: `0 violations` under `--severity-all --exit-code-violations`.
3. **KiCad DRC**: `0 violations` and `0 unconnected items` under `--severity-all --exit-code-violations`.
4. **Documentation drift**: `make check-drift` reports clean.
5. **Privacy hygiene**: never commit real Wi-Fi credentials, private LAN IPs,
   home directory paths, personal locations/coordinates, SQLite databases, logs,
   or compiled binaries.

## Non-Negotiable Hardware Invariants

See [`AGENTS.md`](AGENTS.md) for the complete list of RF keepout, thermal-slot,
strapping-pin, power-isolation, and mechanical clearance rules.
