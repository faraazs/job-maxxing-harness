#!/usr/bin/env bash
# Cloud environment setup for the job watcher's Claude tasks: pdfinfo, an Arial-metric font, Python deps.
# Chrome is not installed here: Claude's cloud image (Ubuntu 24.04) ships Chrome for Testing at
# /usr/bin/google-chrome and sets CHROME_PATH, which tools/render/build.py reads. Ubuntu's own
# chromium/chromium-browser packages are snap stubs that fail without snapd, so don't add them back.
set -euo pipefail
SUDO=""; [ "$(id -u)" = 0 ] || SUDO="sudo"
$SUDO apt-get update -y
$SUDO apt-get install -y poppler-utils fonts-liberation fontconfig
fc-cache -f >/dev/null 2>&1 || true
# Ubuntu 24.04 marks the system Python as externally managed (PEP 668); fall back if plain pip refuses.
python3 -m pip install -q jinja2 pyyaml || python3 -m pip install -q --break-system-packages jinja2 pyyaml
