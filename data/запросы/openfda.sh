#!/usr/bin/env bash
set -euo pipefail
# Найти историю заявки Pluvicto. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://api.fda.gov/drug/drugsfda.json' \
  --data-urlencode 'search=application_number:NDA215833' \
  --data-urlencode 'limit=1'
