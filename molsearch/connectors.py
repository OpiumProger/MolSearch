"""Public national sources: bounded HTML/CSV/JSON readers with explicit coverage.

No CAPTCHA solving, challenge-script execution, or replacement of national data
with ClinicalTrials.gov. Search interfaces were inspected on 2026-11-26.
"""
import calendar
import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit


PORTAL_SOURCES = {"jrct", "jprn", "pmda", "mhlw", "cde-trials", "cde-review", "chictr", "nmpa", "purple-book"}
SOURCE_INFO = {
    "jrct": {"country": "Japan", "channel": "public_html_search", "scope": "jRCT public search and English trial cards"},
    "jprn": {"country": "Japan", "channel": "public_html_cards", "scope": "JPRN cards; keyword discovery through jRCT, not a complete independent JPRN search"},
    "pmda": {"country": "Japan", "channel": "official_xlsx_and_html", "scope": "Japanese fiscal-year approval XLSX; English review catalog as a fallback"},
    "mhlw": {"country": "Japan", "channel": "public_html_documents", "scope": "Drug committees I/II public notices and minutes; not an approvals register"},
    "cde-trials": {"country": "China", "channel": "public_html_search", "scope": "CDE clinical trials registry; may return an access challenge"},
    "cde-review": {"country": "China", "channel": "public_html_register", "scope": "Public accepted applications register; may return an access challenge"},
    "chictr": {"country": "China", "channel": "public_html_search", "scope": "ChiCTR public registry; may reject automated requests"},
    "nmpa": {"country": "China", "channel": "official_english_search", "scope": "Official English publications, not the complete Chinese approval database"},
    "purple-book": {"country": "United States", "channel": "official_csv", "scope": "Latest available CSV linked by FDA, including product/presentation rows"},
    "drugs-fda": {"country": "United States", "channel": "openfda_drugsfda", "scope": "FDA Drugs@FDA dataset through openFDA"},
}
ENTRY_URLS = {
    "jrct": "https://jrct.mhlw.go.jp/search?language=en",
    "jprn": "https://rctportal.mhlw.go.jp/en/",
    "pmda": "https://www.pmda.go.jp/review-services/drug-reviews/review-information/p-drugs/0010.html",
    "mhlw": "https://www.mhlw.go.jp/stf/shingi-yakuji_39203.html",
    "cde-trials": "https://www.chinadrugtrials.org.cn/clinicaltrials.searchlist.dhtml",
    "cde-review": "https://www.cde.org.cn/main/xxgk/listpage/9f9c74c73e0f8f56a8bfbc646055026d",
    "chictr": "https://www.chictr.org.cn/searchproj.html",
    "nmpa": "https://english.nmpa.gov.cn/search.html",
    "purple-book": "https://purplebooksearch.fda.gov/index.cfm?event=downloads",
    "drugs-fda": "https://open.fda.gov/apis/drug/drugsfda/",
}
MONTHS = {name: index for index, name in enumerate(calendar.month_name) if name}
MONTHS.update({name: index for index, name in enumerate(calendar.month_abbr) if name})
MONTHS["Sept"] = 9
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class Element:
    def __init__(self, tag="root", attrs=None, parent=None):
        self.tag, self.attrs, self.parent = tag, dict(attrs or []), parent
        self.children = []

    def walk(self, tag=None):
        for child in self.children:
            if isinstance(child, Element):
                if tag is None or child.tag == tag:
                    yield child
                yield from child.walk(tag)

    def text(self):
        if self.tag in {"script", "style", "noscript"}:
            return ""
        return re.sub(r"\s+", " ", " ".join(c.text() if isinstance(c, Element) else c for c in self.children)).strip()

    def cells(self):
        return [c for c in self.children if isinstance(c, Element) and c.tag in {"td", "th"}]


class Document(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = Element()
        self.stack = [self.root]
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        # Recover common omitted table/list end tags without crossing sections.
        if tag in {"tr", "li"} and self.stack[-1].tag == tag:
            self.stack.pop()
        if tag in {"td", "th"} and self.stack[-1].tag in {"td", "th"}:
            self.stack.pop()
        element = Element(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(element)
        if tag not in VOID:
            self.stack.append(element)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                self.stack = self.stack[:index]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def clean(value):
    return Document(str(value or "")).root.text()


def parsed_date(value):
    """Exact days only. Month/year-only values are kept separately."""
    value = clean(value)
    match = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", value)
    if match:
        try:
            return datetime(*map(int, match.groups())).date().isoformat()
        except ValueError:
            return None
    match = re.search(r"([A-Za-z]+)\.?\s+(\d{1,2}),?\s+(\d{4})", value)
    if match and match[1] in MONTHS:
        try:
            return datetime(int(match[3]), MONTHS[match[1]], int(match[2])).date().isoformat()
        except ValueError:
            pass
    return None


def parsed_month(value):
    match = re.fullmatch(r"([A-Za-z]+)\s+(\d{4})", clean(value))
    if match and match[1] in MONTHS:
        return f"{int(match[2]):04d}-{MONTHS[match[1]]:02d}"
    return None


def in_period(day=None, month=None, since=None, until=None):
    if not since:
        return True
    if day:
        return since <= day <= until
    if month:
        year, mon = map(int, month.split("-"))
        return month + "-01" <= until and month + f"-{calendar.monthrange(year, mon)[1]:02d}" >= since
    return False


def blocked_html(html):
    text = Document(html).root.text()
    if re.search(r"captcha|verify you are human|access denied|security verification|request has been blocked|人机验证|访问验证|安全验证", text, re.I):
        return "captcha_or_access_check"
    if (not text or len(text) < 80) and (re.search(r'\br\s*=\s*[\"\']m[\"\']', html) or "document.cookie" in html):
        return "javascript_access_challenge"
    return None


def xlsx_rows(raw):
    """Read published worksheet values, never execute formulas or external links."""
    ns = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        def read(name):
            if archive.getinfo(name).file_size > 12 * 1024 * 1024:
                raise ValueError("XLSX XML part exceeds 12 MiB")
            return ET.fromstring(archive.read(name))
        strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            for item in read("xl/sharedStrings.xml").findall("x:si", ns):
                # Exclude phonetic rPh annotations from actual cell values.
                strings.append("".join((t.text or "") for t in item.findall("x:t", ns) + item.findall("x:r/x:t", ns)))
        sheet = read("xl/worksheets/sheet1.xml")
        rows = []
        for row in sheet.findall(".//x:sheetData/x:row", ns):
            cells = {}
            for cell in row.findall("x:c", ns):
                reference = cell.get("r", "")
                column = re.sub(r"\d", "", reference)
                value = cell.findtext("x:v", default="", namespaces=ns)
                if cell.get("t") == "s" and value:
                    value = strings[int(value)]
                elif cell.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in cell.findall("x:is/x:t", ns) + cell.findall("x:is/x:r/x:t", ns))
                cells[column] = value
            rows.append((int(row.get("r", len(rows) + 1)), cells))
        return rows


class ConnectorFailure(RuntimeError):
    def __init__(self, status, reason, evidence=None):
        super().__init__(reason)
        self.status, self.reason, self.evidence = status, reason, evidence or []


class NationalConnectors:
    def __init__(self, engine):
        self.engine = engine
        self.transport = engine.transport

    def fetch(self, url, params=None):
        _, evidence = self.transport.get(url, params, json_expected=False)
        raw = (self.engine.state / evidence["raw_file"]).read_bytes()
        return raw, evidence

    def html(self, url, params=None):
        raw, evidence = self.fetch(url, params)
        # Current national portals declare UTF-8; allow explicit legacy encodings.
        encoding = "utf-8"
        match = re.search(br'charset\s*=\s*["\']?([A-Za-z0-9_-]+)', raw[:4000], re.I)
        if match:
            encoding = match[1].decode("ascii")
        try:
            text = raw.decode(encoding, errors="replace")
        except LookupError:
            text = raw.decode("utf-8", errors="replace")
        blocked = blocked_html(text)
        if blocked:
            raise ConnectorFailure("blocked", blocked, [evidence])
        return text, evidence

    @staticmethod
    def record(sid, ident, title, url, fields, events=None, kind="regulatory", identifiers=None, evidence=None):
        payload = {"_connector": "national-v1", "source_id": sid, "kind": kind,
                   "identifiers": identifiers or [f"{kind}:{sid}:{ident}"], "title": title,
                   "source_url": url, "fields": {k: v for k, v in fields.items() if v is not None},
                   "events": events or []}
        result = {"id": ident, "title": title, "url": url, "raw": payload}
        if evidence is not None:
            result["evidence"] = evidence
        return result

    @staticmethod
    def result(sid, query, records, evidence, total=None, has_more=False, notes=None, scope=None, status="ok", **extra):
        return {"source_id": sid, "status": status, "query": query, "records": records, "returned": len(records),
                "total": total, "has_more": has_more, "evidence": evidence, "scope": scope or SOURCE_INFO[sid]["scope"],
                "notes": notes or [], "connector": SOURCE_INFO[sid], **extra}

    @staticmethod
    def terms(query):
        aliases = {
            "prostate cancer": ["prostate", "前立腺", "前列腺"],
            "рпж": ["prostate", "前立腺", "前列腺"],
            "pluvicto": ["Pluvicto", "vipivotide", "プルヴィクト"],
            "pasritamig": ["pasritamig", "JNJ-78278343"],
            "jnj-78278343": ["pasritamig", "JNJ-78278343"],
            "резвилутамид": ["rezvilutamide", "瑞维鲁胺"],
            "rezvilutamide": ["rezvilutamide", "瑞维鲁胺"],
        }
        return aliases.get(query.strip().casefold(), [query.strip()])

    def matches(self, query, text):
        return query.strip() == "*" or any(t.casefold() in text.casefold() for t in self.terms(query))

    def search(self, sid, query, limit, pages, since=None, until=None):
        try:
            return getattr(self, sid.replace("-", "_"))(query, limit, pages, since, until)
        except ConnectorFailure as exc:
            return self.result(sid, query, [], exc.evidence, total=None, status=exc.status, notes=[exc.reason],
                               search_completed=False, error=exc.reason)
        except Exception as exc:
            status_code = getattr(exc, "http_status", None)
            return self.result(sid, query, [], getattr(exc, "evidence", []), total=None,
                               status="blocked" if status_code in {401, 403, 405, 412} else "rate_limited" if status_code == 429 else "error",
                               search_completed=False, error=str(exc), http_status=status_code)

    def jrct(self, query, limit, pages, since, until):
        base = "https://jrct.mhlw.go.jp"
        terms = [t for t in self.terms(query) if t.isascii()] or self.terms(query)
        params = {"language": "en", "searched": "1", "page": 1, "free": " ".join(terms) if query != "*" else "", "free_op": "1"}
        evidence, records, total = [], [], None
        searched, more = 0, False
        detail_requests, detail_failed = 0, False
        for page in range(1, min(pages, 5) + 1):
            params["page"] = page
            html, ev = self.html(base + "/search", params)
            evidence.append(ev)
            doc = Document(html).root
            tables = [t for t in doc.walk("table") if "table-search" in t.attrs.get("class", "")]
            if not tables:
                raise ConnectorFailure("schema_changed", "jRCT results table not found", evidence)
            count = re.search(r"([\d,]+)\s+studies\b", doc.text())
            if count:
                total = int(count[1].replace(",", ""))
            rows = [row.cells() for row in tables[0].walk("tr") if row.cells() and row.cells()[0].tag == "td"]
            for cells in rows:
                trial = cells[0].text()
                if not re.fullmatch(r"jRCT\d+", trial, re.I):
                    continue
                searched += 1
                url = base + "/en-latest-detail/" + trial
                record = self.record("jrct", trial, cells[1].text(), url,
                                     {"conditions": [cells[2].text()], "status": cells[3].text(),
                                      "registry_updated_at": parsed_date(cells[4].text()), "countries": ["Japan"],
                                      "detail_status": "not_requested_bounded"}, kind="trial", identifiers=["trial:" + trial.upper()], evidence=[ev])
                if detail_requests < 5 and not detail_failed:
                    try:
                        detail_requests += 1
                        detail, detail_ev = self.html(url)
                        evidence.append(detail_ev)
                        detailed = self.parse_jrct(detail, url, [ev, detail_ev])
                        if detailed["id"].upper() != trial.upper():
                            raise ValueError("jRCT detail ID differs from search row")
                        record = detailed
                    except Exception as exc:
                        detail_failed = True
                        record["raw"]["fields"]["detail_error"] = str(exc)
                d = record["raw"]["fields"].get("registry_updated_at")
                registered = record["raw"]["fields"].get("first_posted_at")
                if not since or in_period(d, since=since, until=until) or in_period(registered, since=since, until=until):
                    records.append(record)
                if len(records) >= limit * pages:
                    break
            more = bool(total is not None and searched < total)
            if not more or len(records) >= limit * pages:
                break
        return self.result("jrct", query, records, evidence, total=total, has_more=more,
                           notes=["Dates filtered locally by registration/update after fetching records", "Bounded to five result pages and five full detail cards; further rows keep only actual list fields", "CSV bulk-download/consent flow is not used"],
                           terms_used=terms, rows_examined=searched, period_filtered=bool(since))

    def parse_jrct(self, html, url, evidence):
        doc = Document(html).root
        pairs = []
        for row in doc.walk("tr"):
            cells = row.cells()
            if len(cells) >= 2:
                pairs.append((cells[0].text(), cells[1].text()))
        fields = {}
        for key, value in pairs:
            fields.setdefault(key, value)
        trial = fields.get("Trial ID")
        if not trial or not re.fullmatch(r"jRCT\d+", trial, re.I):
            raise ConnectorFailure("schema_changed", "jRCT trial ID missing", evidence)
        title = fields.get("Scientific Title") or fields.get("Public Title")
        identifiers = ["trial:" + trial.upper()]
        for key, value in pairs:
            if key == "Secondary ID(s)":
                for match in re.finditer(r"NCT\d{8}|jRCT\d+|\d{4}-\d{6}-\d{2}-\d{2}", value, re.I):
                    identifiers.append("trial:" + match[0].upper())
        registered, updated = parsed_date(fields.get("Date of registration")), parsed_date(fields.get("Last modified on"))
        phase = re.search(r"\bPhase\s+([1234IV]+(?:\s*/\s*[1234IV]+)?)\b", title or "", re.I)
        roman = {"I": "1", "II": "2", "III": "3", "IV": "4"}
        phases = ["PHASE" + roman.get(p.upper().strip(), p.strip()) for p in phase[1].split("/")] if phase else None
        data = {"status": fields.get("Recruitment status"), "phases": phases, "phase_source_text": phase[1] if phase else None,
                "first_posted_at": registered, "registry_updated_at": updated,
                "start_date": parsed_date(fields.get("Actual date of first enrollment")),
                "anticipated_start_date": parsed_date(fields.get("Anticipated date of first enrollment")),
                "sponsor": fields.get("Primary Sponsor"), "enrollment_target": fields.get("Target sample size"),
                "conditions": [fields.get("Health Condition(s) or Problem(s) Studied", "")],
                "intervention_text": fields.get("Intervention(s)"), "study_type": fields.get("Study Type"),
                "primary_outcomes_text": fields.get("Primary Outcome(s)"),
                "secondary_ids": identifiers[1:], "countries": ["Japan"], "source_fields": fields,
                "irb_approval_date": parsed_date(fields.get("Date of approval")),
                "irb_note": "Date of approval belongs to the review board section; not marketing authorization"}
        return self.record("jrct", trial, title, url, data,
                           events=[{"type": "registry_posted", "value": "jRCT registration", "event_date": registered, "publication_date": registered},
                                   {"type": "registry_update", "value": fields.get("Recruitment status"), "event_date": updated, "publication_date": updated}],
                           kind="trial", identifiers=list(dict.fromkeys(identifiers)), evidence=evidence)

    def jprn(self, query, limit, pages, since, until):
        # The JPRN free-word result endpoint timed out; jRCT discovery + real
        # JPRN cards remains usable and is reported as a partial search channel.
        if re.fullmatch(r"jRCT\d+", query.strip(), re.I):
            trials = [query.strip()]
            discovery_evidence = []
            more = False
        else:
            discovery = self.jrct(query, limit, pages, since, until)
            discovery_evidence = discovery["evidence"]
            trials = [r["id"] for r in discovery["records"]]
            more = discovery["has_more"]
        evidence, records = list(discovery_evidence), []
        for trial in trials[:limit * min(pages, 5)]:
            url = "https://rctportal.mhlw.go.jp/detail/jr"
            html, ev = self.html(url, {"trial_id": trial})
            evidence.append(ev)
            doc = Document(html).root
            text = doc.text()
            if trial.casefold() not in text.casefold():
                raise ConnectorFailure("schema_changed", "JPRN trial identifier missing from response", [ev])
            title = next((h.text() for h in doc.walk("h1") if len(h.text()) > 20), None)
            if not title:
                title = next((h.text() for h in doc.walk("title")), trial).split("｜")[0]
            updated_match = re.search(r"最終情報更新日[：:]?\s*(\d{4}年\d+月\d+日)", text)
            registered_match = re.search(r"登録日[：:]?\s*(\d{4}年\d+月\d+日)", text)
            updated = parsed_date(updated_match[1]) if updated_match else None
            registered = parsed_date(registered_match[1]) if registered_match else None
            identifiers = ["trial:" + trial.upper()]
            # Cross-registry IDs are taken only from the explicitly labelled field.
            for row in doc.walk("tr"):
                cells = row.cells()
                if len(cells) >= 2 and "他の臨床研究登録機関発行の研究番号" in cells[0].text():
                    identifiers += ["trial:" + m[0].upper() for m in re.finditer(r"NCT\d{8}|\d{4}-\d{6}-\d{2}-\d{2}", cells[1].text())]
            secondary = re.search(r"他の臨床研究登録機関発行の研究番号\s*(.*?)\s*問い合わせ窓口", text)
            if secondary:
                identifiers += ["trial:" + m[0].upper() for m in re.finditer(r"NCT\d{8}|\d{4}-\d{6}-\d{2}-\d{2}", secondary[1])]
            fields = {"countries": ["Japan"], "first_posted_at": registered, "registry_updated_at": updated,
                      "source_text": text, "discovery_source": "jrct" if discovery_evidence else "direct_identifier"}
            records.append(self.record("jprn", trial, title, url + "?" + urlencode({"trial_id": trial}), fields,
                                       events=[{"type": "registry_update", "value": "JPRN record updated", "event_date": updated, "publication_date": updated}],
                                       kind="trial", identifiers=list(dict.fromkeys(identifiers)), evidence=[ev]))
        return self.result("jprn", query, records, evidence, has_more=more, status="partial",
                           notes=["Actual JPRN records fetched; keyword discovery is supplied by jRCT, so this is not an independent full JPRN search"])

    def pmda(self, query, limit, pages, since, until):
        jp_error = None
        try:
            japanese = self.pmda_japanese(query, limit, pages, since, until)
            if japanese["records"]:
                return japanese
        except Exception as exc:
            jp_error = str(exc)
        url = "https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html"
        html, ev = self.html(url)
        doc = Document(html).root
        matches = []
        recognized = 0
        for row in doc.walk("tr"):
            cells = row.cells()
            if len(cells) < 4 or cells[0].tag == "th":
                continue
            month = parsed_month(cells[2].text())
            if not month:
                continue
            recognized += 1
            if not self.matches(query, cells[0].text() + " " + cells[1].text()) or not in_period(month=month, since=since, until=until):
                continue
            links = [{"label": a.text(), "url": urljoin(url, a.attrs.get("href", ""))} for c in cells[3:] for a in c.walk("a") if a.attrs.get("href")]
            title, inn = cells[0].text(), cells[1].text()
            ident = "|".join([title, inn, month])
            clean_brand = re.sub(r"Initial Approval|Partial Change Approval", "", title).strip()
            matches.append(self.record("pmda", ident, title, url, {"brand_name": title, "inn": inn, "approval_month": month,
                                       "approval_date": None, "date_precision": "month", "review_reports": links, "countries": ["Japan"]},
                                       events=[{"type": "regulatory_event", "value": "Approval listed by PMDA", "event_date": None,
                                                "event_month": month, "date_precision": "month", "publication_date": None}],
                                       identifiers=["regulatory:pmda:" + clean_brand.casefold() + "|" + inn.casefold()], evidence=[ev]))
        if not recognized:
            raise ConnectorFailure("schema_changed", "PMDA approval table rows not recognized", [ev])
        bound = limit * pages
        prior = japanese.get("evidence", []) if jp_error is None else []
        return self.result("pmda", query, matches[:bound], prior + [ev], total=len(matches), has_more=len(matches) > bound, status="partial",
                           notes=["No Japanese matches in checked fiscal-year workbooks; English translated catalog checked as fallback", "English report catalog is a translated subset", "Approval month does not establish an exact day"],
                           japanese_error=jp_error, searched_fiscal_years=japanese.get("searched_fiscal_years", []) if jp_error is None else [], catalog_rows=recognized)

    def pmda_japanese(self, query, limit, pages, since, until):
        index = "https://www.pmda.go.jp/review-services/drug-reviews/review-information/p-drugs/0010.html"
        html, index_ev = self.html(index)
        years = {}
        for a in Document(html).root.walk("a"):
            match = re.fullmatch(r"(\d{4})年度", a.text())
            if match:
                years[int(match[1])] = urljoin(index, a.attrs.get("href", ""))
        if not years:
            raise ConnectorFailure("schema_changed", "PMDA fiscal-year index not recognized", [index_ev])
        last = int(until[:4]) if until else max(years)
        first = int(since[:4]) - 1 if since else last - 1
        selected = sorted((y for y in years if first <= y <= last), reverse=True)[:8]
        evidence, records, failed, scanned = [index_ev], [], [], 0
        for year in selected:
            try:
                page, ev = self.html(years[year])
                evidence.append(ev)
                links = [urljoin(years[year], a.attrs.get("href", "")) for a in Document(page).root.walk("a") if a.attrs.get("href", "").lower().endswith(".xlsx")]
                if not links:
                    failed.append({"year": year, "error": "No XLSX published on fiscal-year page"})
                    continue
                workbook_url = links[0]
                raw, book_ev = self.fetch(workbook_url)
                evidence.append(book_ev)
                header_seen = False
                for row_number, values in xlsx_rows(raw):
                    if values.get("B", "").strip() == "承認日":
                        header_seen = True
                        continue
                    if not header_seen:
                        continue
                    approval = parsed_date(values.get("B"))
                    if not approval:
                        continue
                    scanned += 1
                    text = " ".join(values.values())
                    if not self.matches(query, text) or not in_period(approval, since=since, until=until):
                        continue
                    brand = values.get("D", "").split("\n(")[0]
                    ingredient = values.get("F")
                    ident = f"{year}:{row_number}"
                    records.append(self.record("pmda", ident, re.sub(r"\s+", " ", brand), workbook_url,
                                               {"brand_name": brand, "inn": ingredient, "approval_date": approval,
                                                "approval_type_source": values.get("E"), "indication_source": values.get("G"),
                                                "source_cells": values, "source_row_number": row_number, "source_sheet": "sheet1",
                                                "fiscal_year": year, "countries": ["Japan"], "language": "ja"},
                                               events=[{"type": "regulatory_event", "value": "PMDA Japanese approval list", "event_date": approval, "publication_date": None}],
                                               identifiers=["regulatory:pmda-jp:" + re.sub(r"\s+", "", brand).casefold() + "|" + str(ingredient)],
                                               evidence=[index_ev, ev, book_ev]))
                if not header_seen:
                    failed.append({"year": year, "error": "Approval-date column not recognized"})
            except Exception as exc:
                failed.append({"year": year, "error": str(exc)})
        return self.result("pmda", query, records[:limit * pages], evidence, total=len(records), has_more=len(records) > limit * pages,
                           status="partial", searched_fiscal_years=selected, failed_fiscal_years=failed, rows_examined=scanned,
                           notes=["Official Japanese annual approval workbooks; at most eight fiscal years per run", "Brand/company multiline cells stay together; no invented split of presentations", "Keyword coverage depends on Japanese names and explicit aliases"])

    def purple_book(self, query, limit, pages, since, until):
        index_url = "https://purplebooksearch.fda.gov/index.cfm?event=downloads"
        html, index_ev = self.html(index_url)
        candidates = []
        asof = until or datetime.now(timezone.utc).date().isoformat()
        for a in Document(html).root.walk("a"):
            url = urljoin(index_url, a.attrs.get("href", ""))
            m = re.search(r"/PurpleBook/(\d{4})/purplebook-search-([A-Za-z]+)-data-download\.csv$", url, re.I)
            if m and m[2].title() in MONTHS:
                month = f"{int(m[1]):04d}-{MONTHS[m[2].title()]:02d}"
                if month <= asof[:7]:
                    candidates.append((month, url))
        if not candidates:
            raise ConnectorFailure("schema_changed", "No FDA CSV download links found", [index_ev])
        month, url = max(candidates)
        raw, ev = self.fetch(url)
        text = raw.decode("utf-8-sig", errors="replace")
        rows = list(csv.reader(io.StringIO(text)))
        header, found = None, {}
        for row in rows:
            if "BLA Number" in row and "Proprietary Name" in row:
                header = row
                continue
            if not header or len(row) < 10:
                continue
            product = dict(zip(header, row))
            if not re.fullmatch(r"\d+", product.get("BLA Number", "")):
                continue
            if not self.matches(query, " ".join(product.values())):
                continue
            day = parsed_date(product.get("Approval Date"))
            interchangeable = parsed_date(product.get("Inter. Approval Date"))
            if since and not (in_period(day, since=since, until=until) or in_period(interchangeable, since=since, until=until)):
                continue
            ident = "|".join(product.get(k, "") for k in ["BLA Number", "Product Number", "Supplement Number", "Strength", "Product Presentation", "Approval Date"])
            # The file contains a changes section and then the full product list.
            # One presentation is retained once, without collapsing formulations.
            fields = {"product": product, "brand_name": product.get("Proprietary Name"), "inn": product.get("Proper Name"),
                      "bla_number": product.get("BLA Number"), "approval_date": day, "interchangeable_approval_date": interchangeable,
                      "csv_release_month": month, "countries": ["United States"]}
            found[ident] = self.record("purple-book", ident, product.get("Proprietary Name"), url, fields,
                                      events=[{"type": "regulatory_event", "value": "BLA product approval", "event_date": day, "publication_date": None}],
                                      identifiers=["regulatory:BLA" + product["BLA Number"]], evidence=[index_ev, ev])
        if header is None:
            raise ConnectorFailure("schema_changed", "FDA CSV product header not found", [index_ev, ev])
        records = list(found.values())
        return self.result("purple-book", query, records[:limit * pages], [index_ev, ev], total=len(records), has_more=len(records) > limit * pages,
                           dataset_url=url, release_month=month, notes=["Current CSV discovered from FDA index; release month and actual approval dates are separate", "Product presentations remain distinct"])

    def nmpa(self, query, limit, pages, since, until):
        url = "https://english.nmpa.gov.cn/dataservice/api/search"
        english = next((t for t in self.terms(query) if t.isascii()), query)
        if query == "*":
            # Search service requires a keyword. '*' is a broad approval query,
            # explicitly not a complete enumeration of all NMPA decisions.
            english = "approved"
        records, evidence, raw_count = [], [], None
        more, excluded = False, 0
        for page in range(1, pages + 1):
            data, ev = self.transport.get(url, {"index": "2@NMPA", "keywords": english, "limit": min(limit, 20), "page": page})
            evidence.append(ev)
            if data.get("code") != 0 or not isinstance(data.get("data"), list):
                raise ConnectorFailure("schema_changed", "NMPA English search response schema not recognized", evidence)
            raw_count = data.get("count")
            for item in data["data"]:
                # Search includes general news and devices. Only the Drugs
                # section belongs to this pharmaceutical connector.
                if item.get("nodeName") != "Drugs":
                    excluded += 1
                    continue
                publication = parsed_date(item.get("pubTime"))
                if not in_period(publication, since=since, until=until):
                    continue
                title = clean(item.get("title"))
                article_url = item.get("pubUrl", "").replace("subsites.chinadaily.com.cn/nmpa/", "english.nmpa.gov.cn/")
                fields = {"publication_date": publication, "decision_date": None, "source_section": item.get("nodeName"),
                          "abstract": clean(item.get("abstractdesc")), "original_publisher": item.get("sourceName"),
                          "countries": ["China"], "language": "en"}
                reported_approval = bool(re.search(r"\bapproved\s+for\s+marketing\b", title, re.I))
                records.append(self.record("nmpa", str(item.get("id")), title, article_url, fields,
                                           events=[{"type": "regulatory_notice", "value": "Published marketing-approval report" if reported_approval else "NMPA drug publication",
                                                    "event_date": None, "publication_date": publication}],
                                           evidence=[ev]))
            more = page < int(data.get("pages") or 0)
            if not more:
                break
        return self.result("nmpa", query, records, evidence, total=None, has_more=more, status="partial", upstream_search_total=raw_count,
                           excluded_non_drug_records=excluded, terms_used=[english],
                           notes=["Official English site; Chinese registry completeness is not implied", "Dates are publication dates unless the decision date is explicitly supplied", "Filtering to the Drugs section can yield zero hits even when general news match"])

    def mhlw(self, query, limit, pages, since, until):
        evidence, records, examined, unread_pdf = [], [], 0, 0
        candidates = []
        for url in ["https://www.mhlw.go.jp/stf/shingi-yakuji_39203.html", "https://www.mhlw.go.jp/stf/shingi-yakuji_39204.html"]:
            html, index_ev = self.html(url)
            evidence.append(index_ev)
            doc = Document(html).root
            if not any("開催日" in t.text() for t in doc.walk("table")):
                raise ConnectorFailure("schema_changed", "MHLW drug committee table not recognized", [index_ev])
            for row in doc.walk("tr"):
                cells = row.cells()
                if len(cells) < 3:
                    continue
                meeting_day = parsed_date(cells[1].text())
                if not meeting_day or not in_period(meeting_day, since=since, until=until):
                    continue
                for a in row.walk("a"):
                    href = urljoin(url, a.attrs.get("href", ""))
                    if urlsplit(href).hostname == "www.mhlw.go.jp" and "/stf/" in href:
                        candidates.append((meeting_day, href, a.text(), index_ev))
        candidates.sort(key=lambda x: x[0], reverse=True)
        visited = set()
        document_bound = min(limit * pages, 10)
        for meeting_day, href, label, index_ev in candidates[:document_bound]:
            if href in visited:
                continue
            visited.add(href)
            if href.lower().endswith(".pdf"):
                unread_pdf += 1
                continue
            html, ev = self.html(href)
            evidence.append(ev)
            document = Document(html).root
            text = next((e.text() for e in document.walk() if e.attrs.get("id") == "content"), document.text())
            examined += 1
            unread_pdf += sum(a.attrs.get("href", "").lower().endswith(".pdf") for a in document.walk("a"))
            if not self.matches(query, text):
                continue
            title = next((h.text() for h in document.walk("h1")), label)
            publication = None
            # Meeting date and publication date are different; only labelled
            # source publication metadata can populate the latter.
            for meta in document.walk("meta"):
                if meta.attrs.get("name") in {"DC.date.issued", "date"}:
                    publication = parsed_date(meta.attrs.get("content"))
            records.append(self.record("mhlw", href, title, href,
                                       {"meeting_date": meeting_day, "publication_date": publication, "source_text": text,
                                        "document_type": label, "countries": ["Japan"], "not_marketing_authorization": True},
                                       events=[{"type": "regulatory_meeting", "value": "Drug committee document", "event_date": meeting_day, "publication_date": publication}],
                                       kind="document", evidence=[index_ev, ev]))
        return self.result("mhlw", query, records, evidence, total=None, has_more=len(candidates) > document_bound, status="partial",
                           documents_examined=examined, pdf_links_not_searched=unread_pdf,
                           notes=["Actual MHLW committees I/II documents, not a complete approvals register", "Meeting/discussion does not mean marketing approval", "PDF attachments are linked in source HTML but not searched by this HTML connector"])

    def cde_trials(self, query, limit, pages, since, until):
        return self.registry("cde-trials", "https://www.chinadrugtrials.org.cn/clinicaltrials.searchlist.dhtml", query, limit, pages, since, until, {"keywords": query})

    def chictr(self, query, limit, pages, since, until):
        # Parameters are published in the site's /js/searchproj.js.
        term = next((t for t in self.terms(query) if not t.isascii() and "列腺" in t), query)
        return self.registry("chictr", "https://www.chictr.org.cn/searchproj.html", query, limit, pages, since, until,
                             {"title": "" if query == "*" else term, "page": 1, "btngo": "btn"})

    def registry(self, sid, url, query, limit, pages, since, until, params):
        html, ev = self.html(url, params)
        records = self.parse_registry(sid, html, url, query, [ev])
        if not records:
            if not Document(html).root.text() or re.search(r'\br\s*=\s*[\"\']m[\"\']', html):
                raise ConnectorFailure("blocked", "Registry search is behind a JavaScript access challenge", [ev])
            raise ConnectorFailure("schema_changed", "No verifiable registry results for the requested query; search form needs an updated connector", [ev])
        return self.result(sid, query, records[:limit * pages], [ev], total=None, status="partial",
                           notes=["Only rows actually present in the response are retained", "Complete pagination was not verified"])

    def parse_registry(self, sid, html, url, query, evidence):
        blocked = blocked_html(html)
        if blocked:
            raise ConnectorFailure("blocked", blocked, evidence)
        doc = Document(html).root
        records = []
        for row in doc.walk("tr"):
            text = row.text()
            match = re.search(r"\b(CTR\d{8}|ChiCTR\d+)\b", text, re.I)
            if not match or not self.matches(query, text):
                continue
            trial = match[1]
            cells = row.cells()
            links = [urljoin(url, a.attrs["href"]) for a in row.walk("a") if a.attrs.get("href") and not a.attrs["href"].startswith("javascript:")]
            record_url = next((u for u in links if "/showproj.html" in u), links[0] if links else url)
            fields, events, title = {"source_row": text, "countries": ["China"]}, [], text
            if sid == "cde-trials" and len(cells) == 6 and "登记号" in doc.text() and "试验通俗题目" in doc.text():
                title = cells[5].text()
                fields.update(status=cells[2].text(), interventions=[{"name": cells[3].text()}], conditions=[cells[4].text()])
            elif sid == "chictr" and len(cells) == 5 and "注册时间" in doc.text():
                title = next((a.text() for a in cells[2].walk("a") if "showproj.html" in a.attrs.get("href", "")), cells[2].text())
                registered = parsed_date(cells[4].text())
                fields.update(study_type=cells[3].text(), first_posted_at=registered)
                events = [{"type": "registry_posted", "value": "ChiCTR registration", "event_date": registered, "publication_date": registered}]
            records.append(self.record(sid, trial, title, record_url, fields, events=events,
                                       kind="trial", identifiers=["trial:" + trial.upper()], evidence=evidence))
        # CDE detail pages use alternating labelled header and value cells.
        if sid == "cde-trials" and "首次公示信息日期" in doc.text() and not records:
            fields = {}
            for row in doc.walk("tr"):
                cells = row.cells()
                for index in range(0, len(cells) - 1, 2):
                    if cells[index].tag == "th":
                        fields[cells[index].text()] = cells[index + 1].text()
            trial = fields.get("登记号")
            if trial and re.fullmatch(r"CTR\d{8}", trial):
                registered = parsed_date(fields.get("首次公示信息日期"))
                records.append(self.record(sid, trial, fields.get("试验通俗题目") or trial, url,
                                           {"source_fields": fields, "first_posted_at": registered, "status": fields.get("试验状态"), "countries": ["China"]},
                                           events=[{"type": "registry_posted", "value": "CDE first public posting", "event_date": registered, "publication_date": registered}],
                                           kind="trial", identifiers=["trial:" + trial.upper()], evidence=evidence))
        return records

    def cde_review(self, query, limit, pages, since, until):
        url = "https://www.cde.org.cn/main/xxgk/listpage/9f9c74c73e0f8f56a8bfbc646055026d"
        html, ev = self.html(url)
        # The actual accepted-applications register is protected on this host.
        # A homepage or unrelated news feed must never stand in for the register.
        if not Document(html).root.text() or re.search(r'\br\s*=\s*[\"\']m[\"\']', html):
            raise ConnectorFailure("blocked", "CDE accepted-applications register requires browser verification", [ev])
        raise ConnectorFailure("schema_changed", "CDE register response needs verified column/search mapping", [ev])
