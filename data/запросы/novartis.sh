#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
curl -fsSL --retry 1 --max-time 45 'https://www.novartis.com/investors/financial-data/product-sales' | \
  python3 "$here/извлечь.py" --table-heading 'Full year 2025 product sales' --product 'Pluvicto'
