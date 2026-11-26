"""Выделить контрольные строки из публичного PDF или таблицы HTML."""
import argparse
import hashlib
import io
import json
import sys

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--page", type=int, help="Номер страницы PDF, начиная с 1")
parser.add_argument("--contains", action="append", default=[])
parser.add_argument("--after", help="Включить строку сразу после точного заголовка")
parser.add_argument("--table-heading")
parser.add_argument("--product")
args = parser.parse_args()
body = sys.stdin.buffer.read()
output = {"source_sha256": hashlib.sha256(body).hexdigest()}

if args.table_heading:
    from lxml import html
    page = html.fromstring(body)
    headings = page.xpath("//h1|//h2|//h3|//h4|//h5|//h6")
    heading = next((node for node in headings
                    if args.table_heading.casefold() in node.text_content().casefold()), None)
    tables = heading.xpath("following::table[1]") if heading is not None else []
    if not tables:
        sys.exit("Таблица указанного периода не найдена")
    rows = [[" ".join(" ".join(cell.itertext()).split()) for cell in row.xpath("./td|./th")]
            for row in tables[0].xpath(".//tr")]
    matches = [row for row in rows if row and row[0] == args.product]
    if len(matches) != 1:
        sys.exit("Продукт не найден однозначно")
    output.update(period=heading.text_content().strip(), header=rows[0], row=matches[0])
else:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(body)) as pdf:
        page_text = pdf.pages[args.page - 1].extract_text() or ""
    lines = page_text.splitlines()
    matches = []
    for marker in args.contains:
        matching = [line for line in lines if marker.casefold() in line.casefold()]
        if not matching:
            sys.exit("Строка не найдена, проверьте редакцию документа: " + marker)
        matches.append(matching[0])
    if args.after:
        indices = [i for i, line in enumerate(lines) if line.strip() == args.after]
        if len(indices) != 1 or indices[0] + 1 >= len(lines):
            sys.exit("Не удалось однозначно найти строку после заголовка")
        matches.extend(lines[indices[0]:indices[0] + 2])
    output.update(pdf_page=args.page, matched_lines=matches)
print(json.dumps(output, ensure_ascii=False, indent=2))
