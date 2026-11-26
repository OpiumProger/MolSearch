#!/usr/bin/env bash
set -euo pipefail
# Проверка протокола pasritamig. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://clinicaltrials.gov/api/v2/studies/NCT04898634' \
  --data-urlencode 'fields=NCTId,BriefTitle,OrgStudyId,Phase,LeadSponsorName,OverallStatus,InterventionName,InterventionOtherName,PrimaryOutcomeMeasure,LastUpdatePostDate,LocationCountry'
