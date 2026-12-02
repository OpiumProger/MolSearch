#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
curl -fsSL --retry 1 --max-time 45 'https://gco.iarc.who.int/media/globocan/factsheets/cancers/27-prostate-fact-sheet.pdf' | \
  python3 "$here/извлечь.py" --page 1 --contains 'GLOBOCAN' --after 'Rank Cases ASR (World) Rank Deaths ASR (World)'
