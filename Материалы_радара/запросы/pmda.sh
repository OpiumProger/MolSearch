#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
curl -fsSL --retry 1 --max-time 45 'https://www.pmda.go.jp/drugs/2025/P20250912001/300242000_30700AMX00239_A100_2.pdf' | \
  python3 "$here/извлечь.py" --page 1 --contains 'プルヴィクト静注' --contains '申請年月日'
