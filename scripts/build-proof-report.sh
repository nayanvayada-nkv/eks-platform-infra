#!/usr/bin/env bash
# Builds the project proof report (docs/evidence/src/project-proof-report.md) into Word and PDF.
#   1. (optional) re-render terminal screenshots from raw outputs:  REFRESH_SHOTS=1
#   2. Markdown -> HTML + .docx  (docs/evidence/build_report.py)
#   3. HTML -> PDF with Chrome headless (Windows Chrome from WSL; set CHROME to override)
# Usage: scripts/build-proof-report.sh      Needs: pip install markdown python-docx pillow
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PYTHON:-python3}"
CHROME="${CHROME:-/mnt/c/Program Files/Google/Chrome/Application/chrome.exe}"
WIN_USER="${WIN_USER:-NAYAN}"
DAY="${DAY:-2026-12-03}"

if [ "${REFRESH_SHOTS:-0}" = "1" ]; then
  "$PY" "$ROOT/docs/evidence/shots.py" "$ROOT/docs/evidence/$DAY"
fi
"$PY" "$ROOT/docs/evidence/build_report.py"

WIN_TMP="/mnt/c/Users/$WIN_USER/AppData/Local/Temp/eks-report"
WIN_TMP_DOS="C:\\Users\\$WIN_USER\\AppData\\Local\\Temp\\eks-report"
mkdir -p "$WIN_TMP"
cp "$ROOT/docs/evidence/out/project-proof-report.html" "$WIN_TMP/report.html"
timeout 300 "$CHROME" --headless=new --disable-gpu --no-pdf-header-footer \
  --user-data-dir="$WIN_TMP_DOS\\profile" --print-to-pdf="$WIN_TMP_DOS\\report.pdf" \
  "file:///C:/Users/$WIN_USER/AppData/Local/Temp/eks-report/report.html" >/dev/null 2>&1 || true
cp "$WIN_TMP/report.pdf" "$ROOT/docs/evidence/out/project-proof-report.pdf"
pages="$(python3 -c 'import re,sys; print(len(re.findall(rb"/Type\s*/Page[^s]", open(sys.argv[1],"rb").read())))' "$ROOT/docs/evidence/out/project-proof-report.pdf")"
echo "out/project-proof-report.pdf  ($pages pages)"
