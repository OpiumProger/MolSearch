#!/usr/bin/env bash
set -euo pipefail
# Найти перечень по заявке Lynparza. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://api.fda.gov/drug/orangebook.json' \
  --data-urlencode 'search=products.application_number:208558' \
  --data-urlencode 'limit=3'
