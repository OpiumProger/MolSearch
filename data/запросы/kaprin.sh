#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
curl -fsSL --retry 1 --max-time 45 'https://glavonco.ru/upload/onco2024.pdf' | \
  python3 "$here/извлечь.py" --page 32 --contains 'Таблица 20' --contains 'Территория: РОССИЯ' --contains 'Предстательная железа С61'
