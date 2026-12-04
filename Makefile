SHELL := /bin/sh
ROOT := $(CURDIR)
VENV := $(ROOT)/.venv
PYTHON ?= python3
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
PYTEST := $(VENV)/bin/pytest
KICAD_CLI ?= /Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
FREEROUTING_CLI ?= /tmp/copilot-fr/freerouting-cli

PROFILE ?= generic_kicad

.PHONY: setup build test all check-drift fab clean

setup:
	@if [ ! -x "$(PY)" ]; then $(PYTHON) -m venv "$(VENV)"; fi
	@$(PIP) install -q -r requirements.txt
	@echo "Python environment ready: $(PY)"

build: setup
	@$(PY) generators/kicad_gen.py
	@$(PY) generators/bom_pdf_gen.py
	@$(PY) generators/firmware_gen.py
	@$(PY) generators/docs_gen.py
	@find build/kicad -maxdepth 1 \( -name '*.kicad_prl' -o -name '*.lck' \) -delete

test: build
	@$(PYTEST) -v tests

check-drift: setup
	@$(PY) generators/docs_gen.py --check

fab: setup
	@$(PY) extensions/fab_profiles/exporter.py --profile $(PROFILE)

all: check-drift test
