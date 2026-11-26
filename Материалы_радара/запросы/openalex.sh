#!/usr/bin/env bash
set -euo pipefail
# Получить библиографическую карточку по DOI. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://api.openalex.org/works/https://doi.org/10.1200/JCO-25-00678' \
  --data-urlencode 'select=id,doi,display_name,publication_date,type'
