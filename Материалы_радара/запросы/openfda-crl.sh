#!/usr/bin/env bash
set -euo pipefail
# Проверить канал неблагоприятных решений. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://api.fda.gov/transparency/crl.json' \
  --data-urlencode 'search=letter_date:"02/18/2022"' \
  --data-urlencode 'limit=1'
