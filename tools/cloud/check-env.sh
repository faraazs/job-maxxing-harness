#!/usr/bin/env bash
# Prints what the renderer will use in this environment.
set -uo pipefail
echo "chrome: $(python3 -c "import sys; sys.path.insert(0,'tools/render'); import build; print(build.find_chrome())" 2>&1)"
echo "arial resolves to: $(fc-match Arial 2>&1)"
echo "pdfinfo: $(pdfinfo -v 2>&1 | head -1)"
echo "uid: $(id -u)"
