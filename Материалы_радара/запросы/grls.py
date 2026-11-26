"""Поиск по МНН в публичной форме ГРЛС. Выводит строки первой страницы."""
import argparse
import json
from http.cookiejar import CookieJar
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, build_opener

from lxml import html

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--inn", default="Олапариб")
args = parser.parse_args()
url = "https://grls.rosminzdrav.ru/GRLS.aspx"
client = build_opener(HTTPCookieProcessor(CookieJar()))
with client.open(url, timeout=20) as response:
    form = html.fromstring(response.read()).forms[0]
fields = dict(form.form_values())
inputs = [node for node in form.xpath('.//input[@name]') if node.get("name").endswith("$txtMNN")]
buttons = form.xpath('.//input[@type="submit" and @value="Найти"]')
if len(inputs) != 1 or len(buttons) != 1:
    raise SystemExit("Сайт не вернул ожидаемую форму поиска по МНН.")
fields[inputs[0].get("name")] = args.inn
button = buttons[0]
fields[button.get("name")] = button.get("value")
with client.open(url, data=urlencode(fields).encode(), timeout=25) as response:
    page = html.fromstring(response.read())
records = []
for tr in page.xpath("//tr[td and not(.//tr)]"):
    values = [" ".join(td.text_content().split()) for td in tr.xpath("./td")]
    if any(args.inn.casefold() in value.casefold() for value in values) and len(values) >= 3:
        records.append(values)
if not records:
    raise SystemExit("Строки по МНН не подтверждены. Проверьте результат в браузере.")
print(json.dumps({"source": url, "inn": args.inn, "page": 1, "rows": records},
                 ensure_ascii=False, indent=2))
