#!/usr/bin/env bash
set -euo pipefail
# Найти клеточный продукт Provenge в месячном файле. JSON выводится в stdout.
curl -fsSLG --retry 1 --max-time 45 \
  --user-agent 'PharmaRadar-Educational/1.0' \
  'https://www.accessdata.fda.gov/drugsatfda_docs/PurpleBook/2026/purplebook-search-October-data-download.csv' | python3 -c 'import csv, json, sys
rows = csv.reader(sys.stdin)
headers_seen = 0
matches = []
for row in rows:
    if "BLA Number" in row:
        headers_seen += 1
        header = row
    elif headers_seen == 2:
        product = dict(zip(header, row))
        if product.get("BLA Number") == "125197":
            matches.append(product)
if headers_seen != 2:
    raise SystemExit("Изменилась структура месячного отчёта")
print(json.dumps(matches, ensure_ascii=False, indent=2))'
