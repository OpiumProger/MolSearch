#!/usr/bin/env bash
set -euo pipefail
# Поиск ранних фаз по РПЖ в трёх странах. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://clinicaltrials.gov/api/v2/studies' \
  --data-urlencode 'query.cond=prostate cancer' \
  --data-urlencode 'filter.advanced=AREA[StudyType]INTERVENTIONAL AND (AREA[Phase]PHASE1 OR AREA[Phase]PHASE2 OR AREA[Phase]EARLY_PHASE1) AND (AREA[LocationCountry]"United States" OR AREA[LocationCountry]Japan OR AREA[LocationCountry]China)' \
  --data-urlencode 'fields=NCTId,BriefTitle,Phase,LocationCountry,LeadSponsorName,OverallStatus,LastUpdatePostDate' \
  --data-urlencode 'pageSize=5' \
  --data-urlencode 'countTotal=true'
