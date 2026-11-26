#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
curl -fsSL --retry 1 --max-time 45 'https://rosoncoweb.ru/standarts/RUSSCO/2025/2025-1-2-10.pdf' | \
  python3 "$here/извлечь.py" --page 1 --contains 'Версия 2025' --contains '10.18027'
