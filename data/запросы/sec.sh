#!/usr/bin/env bash
set -euo pipefail
# Найти годовой отчёт Novartis за 2025 год. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://data.sec.gov/submissions/CIK0001114448.json' | python3 -c 'import json, sys
filings = json.load(sys.stdin)["filings"]["recent"]
fields = ["accessionNumber", "form", "reportDate", "filingDate", "primaryDocument"]
rows = [dict(zip(fields, row)) for row in zip(*(filings[field] for field in fields))]
result = [row for row in rows if row["form"] == "20-F" and row["reportDate"] == "2025-12-31"]
print(json.dumps(result, ensure_ascii=False, indent=2))'
