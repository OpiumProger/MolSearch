#!/usr/bin/env bash
set -euo pipefail
# Найти метаданные публикации по PMID. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi' \
  --data-urlencode 'db=pubmed' \
  --data-urlencode 'id=40450573' \
  --data-urlencode 'retmode=json'
