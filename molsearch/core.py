import hashlib
import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from .connectors import NationalConnectors, PORTAL_SOURCES, SOURCE_INFO, ENTRY_URLS


ROOT = Path(__file__).resolve().parent.parent
SEARCHABLE = {"ctgov-search", "europe-pmc", "pubmed", "openfda", "openalex", "pmc", "drugs-fda"} | PORTAL_SOURCES
DEFAULT_SOURCES = ["ctgov-search", "europe-pmc", "pubmed", "openfda", "openalex", "jrct", "jprn", "pmda", "mhlw", "cde-trials", "cde-review", "chictr", "nmpa", "purple-book"]


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


class SourceHTTPError(RuntimeError):
    def __init__(self, status, host, evidence):
        super().__init__(f"HTTP {status} from {host}")
        self.http_status, self.evidence = status, evidence


class Transport:
    """Bounded GET transport, per-host pacing, immutable evidence and TTL cache."""

    def __init__(self, state, timeout=25, retries=2, ttl=3600):
        self.state = Path(state)
        self.timeout, self.retries, self.ttl = timeout, retries, ttl
        self.lock = threading.Lock()
        self.next_slot = {}

    def get(self, url, params=None, json_expected=True):
        params = dict(params or {})
        host = urlsplit(url).hostname
        # Secrets never enter persisted URLs, cache keys, reports or exceptions.
        public_url = url + (("&" if "?" in url else "?") + urlencode(params) if params else "")
        secret = os.getenv({"api.openalex.org": "OPENALEX_API_KEY",
                            "api.fda.gov": "OPENFDA_API_KEY",
                            "eutils.ncbi.nlm.nih.gov": "NCBI_API_KEY"}.get(host, "MOLSEARCH_UNUSED_KEY"))
        request_params = {**params, **({"api_key": secret} if secret else {})}
        request_url = url + (("&" if "?" in url else "?") + urlencode(request_params) if request_params else "")
        key = hashlib.sha256(public_url.encode()).hexdigest()
        cache = self.state / "cache" / (key + ".json")
        if cache.exists() and self.ttl > 0:
            entry = json.loads(cache.read_text("utf-8"))
            raw_path = self.state / entry["raw_file"]
            if time.time() - entry["saved_at"] < self.ttl and raw_path.exists():
                raw = raw_path.read_bytes()
                if hashlib.sha256(raw).hexdigest() == entry["sha256"]:
                    return self._decode(raw, json_expected), {**entry, "cached": True}
        for attempt in range(self.retries + 1):
            with self.lock:
                slot = max(time.monotonic(), self.next_slot.get(host, 0))
                self.next_slot[host] = slot + (0.4 if host == "eutils.ncbi.nlm.nih.gov" else 0.6)
            time.sleep(max(0, slot - time.monotonic()))
            headers = {"User-Agent": os.getenv("MOLSEARCH_USER_AGENT", "MolSearch-Orchestrator/1.0"),
                       "Accept": "application/json" if json_expected else "*/*"}
            try:
                with urlopen(Request(request_url, headers=headers), timeout=self.timeout) as response:
                    raw = response.read(50 * 1024 * 1024 + 1)
                    if len(raw) > 50 * 1024 * 1024:
                        raise ValueError("Response exceeds 50 MiB")
                    content_type = response.headers.get("Content-Type", "")
                    response_status = getattr(response, "status", 200)
                data = self._decode(raw, json_expected)
                digest = hashlib.sha256(raw).hexdigest()
                relative = "raw/" + digest + ".bin"
                path = self.state / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                entry = {"url": public_url, "retrieved_at": now(), "saved_at": time.time(),
                         "sha256": digest, "raw_file": relative, "content_type": content_type, "http_status": response_status}
                if response_status == 200:
                    write_json(cache, entry)
                return data, {**entry, "cached": False}
            except HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == self.retries:
                    raw_error = exc.read(1024 * 1024)
                    sha = hashlib.sha256(raw_error).hexdigest()
                    relative = "raw/" + sha + ".bin"
                    target = self.state / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(raw_error)
                    error_evidence = {"url": public_url, "retrieved_at": now(), "sha256": sha, "raw_file": relative,
                                      "http_status": exc.code, "content_type": exc.headers.get("Content-Type", ""), "cached": False}
                    raise SourceHTTPError(exc.code, host, [error_evidence]) from None
                retry_after = exc.headers.get("Retry-After", "")
                delay = min(float(retry_after), 30) if retry_after.isdigit() else min(2 ** attempt, 8)
            except (URLError, TimeoutError, OSError):
                if attempt == self.retries:
                    raise RuntimeError(f"Network error from {host}") from None
                delay = min(2 ** attempt, 8)
            time.sleep(delay)

    @staticmethod
    def _decode(raw, expected):
        if not expected:
            return {"bytes": len(raw), "extraction": "not_performed"}
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        if data.get("error") or data.get("esearchresult", {}).get("ERROR"):
            raise ValueError("Source returned an API error")
        return data


class Orchestrator:
    def __init__(self, data=None, state=None, transport=None, workers=4, **transport_options):
        self.data = Path(data or ROOT / "data")
        self.state = Path(state or ROOT / "state")
        self.manifest = json.loads((self.data / "Манифест.json").read_text("utf-8-sig"))
        self.sources = {item["id"]: item for item in self.manifest["queries"]}
        self.workers = workers
        self.transport = transport or Transport(self.state, **transport_options)

    def catalog(self):
        def last_check(sid):
            path = self.state / "access" / (sid + ".json")
            return json.loads(path.read_text("utf-8")) if path.exists() else None
        return [{"id": s["id"], "name": s["source"], "url": ENTRY_URLS.get(s["id"], s.get("url")), "archive_url": s.get("url"),
                 "archive_status": s["status"],
                 "connector": SOURCE_INFO.get(s["id"]), "last_check": last_check(s["id"]),
                 "capabilities": ["snapshot"] + (["search"] if s["id"] in SEARCHABLE else [])
                 + (["replay"] if s.get("method") == "GET" else ["manual"])}
                for s in self.sources.values()]

    def select(self, ids):
        ids = list(dict.fromkeys(ids))
        unknown = sorted(set(ids) - self.sources.keys())
        if unknown:
            raise ValueError("Unknown sources: " + ", ".join(unknown))
        return ids

    def manual_task(self, sid, query):
        s = self.sources[sid]
        request_file = self.data / s["request"]
        request = json.loads(request_file.read_text("utf-8-sig")) if request_file.suffix == ".json" else None
        return {"source_id": sid, "status": "access_required" if s["status"] == "access_required" else "manual_required",
                "query": query, "entry_url": s.get("url"), "guide": s["guide"],
                "request_template": request, "note": "Template belongs to the archive; apply the current query manually."}

    def run(self, mode, ids=None, query=None, limit=20, pages=1, since=None, until=None):
        if bool(since) != bool(until):
            raise ValueError("Both since and until are required")
        if since and date.fromisoformat(since) > date.fromisoformat(until):
            raise ValueError("since must not exceed until")
        if mode not in {"search", "snapshot", "replay", "plan"}:
            raise ValueError("Unknown mode")
        if not 1 <= limit <= 100 or not 1 <= pages <= 100:
            raise ValueError("limit and pages must be between 1 and 100")
        if mode in {"search", "plan"} and not (query and query.strip()):
            raise ValueError("A nonempty query is required")
        ids = self.select(ids if ids is not None else (DEFAULT_SOURCES if mode == "search" else self.sources))
        def task(sid):
            try:
                if mode == "plan":
                    if sid in SEARCHABLE:
                        access_path = self.state / "access" / (sid + ".json")
                        check = json.loads(access_path.read_text("utf-8")) if access_path.exists() else None
                        return {"source_id": sid, "status": "blocked" if check and check.get("status") in {"blocked", "error", "schema_changed", "rate_limited"} else "ready",
                                "query": query, "connector": SOURCE_INFO.get(sid), "last_check": check}
                    return self.manual_task(sid, query)
                if mode == "snapshot":
                    return self.snapshot(sid)
                if mode == "replay":
                    s = self.sources[sid]
                    if s.get("method") != "GET":
                        return self.manual_task(sid, None)
                    binary = sid in {"purple-book", "kaprin", "globocan", "russco", "pmda", "novartis"}
                    data, evidence = self.transport.get(s["url"], s.get("params"), not binary)
                    return {"source_id": sid, "status": "downloaded" if binary else "ok",
                            "mode": "replay", "data": data, "evidence": [evidence]}
                if sid not in SEARCHABLE:
                    return self.manual_task(sid, query)
                result = self.search(sid, query, limit, pages, since, until) if since else self.search(sid, query, limit, pages)
                access_path = self.state / "access" / (sid + ".json")
                previous = json.loads(access_path.read_text("utf-8")) if access_path.exists() else {}
                check = {"checked_at": now(), "status": result["status"], "query": query, "returned": result.get("returned"),
                         "scope": result.get("scope"), "notes": result.get("notes", []), "error": result.get("error"), "http_status": result.get("http_status")}
                if previous.get("browser_capture"):
                    check["browser_capture"] = previous["browser_capture"]
                write_json(access_path, check)
                return result
            except Exception as exc:
                return {"source_id": sid, "status": "error", "error": str(exc), "error_type": type(exc).__name__}
        started = now()
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            results = list(pool.map(task, ids))
        report = {"run_id": uuid.uuid4().hex, "mode": mode, "query": query,
                  "started_at": started, "finished_at": now(), "since": since, "until": until, "results": results,
                  "summary": {status: sum(r["status"] == status for r in results)
                              for status in sorted({r["status"] for r in results})}}
        write_json(self.state / "runs" / (report["run_id"] + ".json"), report)
        return report

    def snapshot(self, sid):
        s = self.sources[sid]
        path = self.data / s["result"]
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if s.get("file_sha256") and digest != s["file_sha256"]:
            raise ValueError("Archive checksum mismatch")
        return {"source_id": sid, "status": "snapshot", "archive_status": s["status"],
                "data": json.loads(raw.decode("utf-8-sig")),
                "evidence": [{"file": s["result"], "sha256": digest,
                              "retrieved_at": s.get("retrieved_at"), "checked_on": self.manifest.get("checked_on")}],
                "note": "Historical archive result; no live request performed."}

    def search(self, sid, query, limit, pages, since=None, until=None):
        if sid in PORTAL_SOURCES:
            return NationalConnectors(self).search(sid, query, limit, pages, since, until)
        if sid == "drugs-fda":
            result = self.search("openfda", query, limit, pages, since, until)
            result.update(source_id=sid, connector=SOURCE_INFO[sid], scope=SOURCE_INFO[sid]["scope"])
            return result
        records, evidence = [], []
        token, total, has_more = None, None, False
        for page in range(pages):
            if sid == "ctgov-search":
                url = "https://clinicaltrials.gov/api/v2/studies"
                params = {"query.term": query, "pageSize": limit, "countTotal": "true", "format": "json"}
                if token:
                    params["pageToken"] = token
            elif sid == "europe-pmc":
                url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
                params = {"query": query, "format": "json", "pageSize": limit, "cursorMark": token or "*"}
            elif sid in {"pubmed", "pmc"}:
                url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
                params = {"db": sid, "term": query, "retmode": "json", "retmax": limit, "retstart": page * limit}
            elif sid == "openalex":
                url = "https://api.openalex.org/works"
                params = {"search": query, "per_page": limit, "cursor": token or "*"}
            else:
                url = "https://api.fda.gov/drug/drugsfda.json"
                phrase = query.replace('\\', '\\\\').replace('"', '\\"')
                params = {"search": f'products.brand_name:"{phrase}" OR products.active_ingredients.name:"{phrase}"',
                          "limit": limit, "skip": page * limit}
            if since:
                if sid == "ctgov-search":
                    params["filter.advanced"] = f"AREA[LastUpdatePostDate]RANGE[{since}, {until}]"
                elif sid == "europe-pmc":
                    params["query"] = f"({query}) AND FIRST_PDATE:[{since} TO {until}]"
                elif sid in {"pubmed", "pmc"}:
                    params.update({"mindate": since.replace("-", "/"), "maxdate": until.replace("-", "/"), "datetype": "pdat"})
                elif sid == "openalex":
                    params["filter"] = f"from_publication_date:{since},to_publication_date:{until}"
                else:
                    params["search"] = "(" + params["search"] + f") AND submissions.submission_status_date:[{since.replace('-', '')} TO {until.replace('-', '')}]"
            try:
                data, ev = self.transport.get(url, params)
            except RuntimeError as exc:
                # openFDA uses HTTP 404 for no matching records.
                if sid == "openfda" and str(exc) == "HTTP 404 from api.fda.gov":
                    has_more = False
                    total = 0 if not records else total
                    break
                raise
            evidence.append(ev)
            required = {"ctgov-search": "studies", "europe-pmc": "resultList",
                        "pubmed": "esearchresult", "pmc": "esearchresult",
                        "openalex": "results", "openfda": "results"}[sid]
            if required not in data:
                raise ValueError("Unexpected source response schema: missing " + required)
            old_token = token
            if sid == "ctgov-search":
                items = data.get("studies", [])
                total, token = data.get("totalCount"), data.get("nextPageToken")
                for item in items:
                    info = item.get("protocolSection", {}).get("identificationModule", {})
                    records.append({"id": info.get("nctId"), "title": info.get("briefTitle"),
                                    "url": "https://clinicaltrials.gov/study/" + info.get("nctId", ""), "raw": item})
                has_more = bool(token and token != old_token)
            elif sid == "europe-pmc":
                items = data.get("resultList", {}).get("result", [])
                total, token = data.get("hitCount"), data.get("nextCursorMark")
                for item in items:
                    records.append({"id": item.get("id"), "title": item.get("title"), "doi": item.get("doi"),
                                    "url": f'https://europepmc.org/article/{item.get("source", "MED")}/{item.get("id", "")}', "raw": item})
                has_more = bool(items and token and token != old_token and len(records) < int(total or 0))
            elif sid in {"pubmed", "pmc"}:
                result = data.get("esearchresult", {})
                items = result.get("idlist", [])
                total = int(result.get("count", 0))
                if items:
                    detail, ev = self.transport.get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
                                                    {"db": sid, "id": ",".join(items), "retmode": "json"})
                    evidence.append(ev)
                    for uid in items:
                        item = detail.get("result", {}).get(uid, {})
                        if item.get("error"):
                            raise ValueError("NCBI summary returned a record error")
                        record_url = f"https://pubmed.ncbi.nlm.nih.gov/{uid}/" if sid == "pubmed" else f"https://pmc.ncbi.nlm.nih.gov/articles/PMC{uid}/"
                        records.append({"id": uid, "title": item.get("title"), "url": record_url, "raw": item})
                has_more = bool(items and (page + 1) * limit < total)
            elif sid == "openalex":
                items = data.get("results", [])
                total, token = data.get("meta", {}).get("count"), data.get("meta", {}).get("next_cursor")
                records.extend({"id": x.get("id"), "title": x.get("display_name"), "doi": x.get("doi"),
                                "url": x.get("doi") or x.get("id"), "raw": x} for x in items)
                has_more = bool(items and token and token != old_token and len(records) < int(total or 0))
            else:
                items = data.get("results", [])
                total = data.get("meta", {}).get("results", {}).get("total", 0)
                records.extend({"id": x.get("application_number"), "title": "; ".join(
                    p.get("brand_name", "") for p in x.get("products", [])), "raw": x} for x in items)
                has_more = bool(items and (page + 1) * limit < total)
            if not has_more:
                break
        return {"source_id": sid, "status": "ok", "query": query, "records": records,
                "total": total, "returned": len(records), "has_more": has_more,
                "next_cursor": token if has_more else None, "evidence": evidence}
