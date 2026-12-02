#!/usr/bin/env bash
set -euo pipefail
# Найти статью по DOI. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://www.ebi.ac.uk/europepmc/webservices/rest/search' \
  --data-urlencode 'query=DOI:10.1200/JCO-25-00678' \
  --data-urlencode 'format=json'
