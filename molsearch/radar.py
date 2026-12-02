"""Deterministic, provenance-preserving radar. No model-generated clinical facts."""
import copy
import calendar
import hashlib
import json
import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .core import ROOT, now


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def iso_date(value):
    if not value:
        return None
    value = str(value)
    if re.fullmatch(r"\d{8}", value):
        value = f"{value[:4]}-{value[4:6]}-{value[6:]}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    return None


CRITERIA = [
    {"id": "clinical", "label": "Клинические доказательства", "weight": 0.30,
     "rubric": "0: отрицательный результат; 1: ранние данные; 2: сигнал с ограничениями; 3: сравнительные данные; 4: убедительное подтверждение"},
    {"id": "competition", "label": "Отличие от конкурентов", "weight": 0.15,
     "rubric": "0: преимущества нет; 1: неясно; 2: гипотеза; 3: подтверждённое отличие в той же когорте; 4: существенное отличие"},
    {"id": "russian_practice", "label": "Российская практика", "weight": 0.20,
     "rubric": "0: неприменимо; 1: доступ ограничен; 2: путь доступа понятен; 3: подтверждены альтернативы и финансирование; 4: подтверждена неудовлетворённая потребность"},
    {"id": "feasibility", "label": "Права и возможности компании", "weight": 0.20,
     "rubric": "0: подтверждённое препятствие; 1: существенные ограничения; 2: план устранения; 3: права и технология подтверждены; 4: готовность к реализации"},
    {"id": "economics", "label": "Экономика и спрос", "weight": 0.15,
     "rubric": "0: отрицательная экономика; 1: учебный сценарий; 2: частичные исходные данные; 3: проверенная модель; 4: устойчивая экономика в низком сценарии"},
]
GATES = ["cohort", "clinical", "rights", "technology", "russian_access"]
ACTIONS = {"develop": "Разрабатывать", "license": "Лицензировать", "manufacture": "Производить", "watch": "Наблюдать", "deprioritize": "Снизить приоритет"}


def compare_cohorts(left, right):
    dimensions = ["population", "line", "biomarker", "comparator", "endpoint", "followup"]
    checks = []
    for key in dimensions:
        a, b = left.get(key), right.get(key)
        status = "unknown" if a is None or b is None or a == "" or b == "" else "same" if a == b else "different"
        checks.append({"dimension": key, "left": a, "right": b, "status": status})
    return {"checks": checks, "quantitative_comparison_allowed": all(x["status"] == "same" for x in checks),
            "note": "Совпадение заполненных полей — техническая предпосылка, а не подтверждение валидности непрямого сравнения. При различиях или неизвестных полях — только описательная оценка."}


def score_assessment(assessment, evidence_ids):
    """Unknown values never become zeros or implicit approvals."""
    ratings = assessment.get("ratings", {})
    gates = assessment.get("gates", {})
    if not isinstance(ratings, dict) or not isinstance(gates, dict):
        raise ValueError("ratings and gates must be objects")
    valid, issues = {}, []
    for criterion in CRITERIA:
        entry = ratings.get(criterion["id"], {})
        if not isinstance(entry, dict):
            raise ValueError("A rating must be an object")
        value = entry.get("value")
        refs = entry.get("evidence_ids", [])
        if not isinstance(refs, list) or not all(isinstance(x, str) for x in refs):
            raise ValueError("evidence_ids must be a list of record IDs")
        if value is None:
            continue
        if type(value) not in (int, float) or not 0 <= value <= 4 or not math.isfinite(value):
            raise ValueError("Ratings must be between 0 and 4 or null")
        if not refs or not set(refs) <= evidence_ids or not entry.get("rationale"):
            raise ValueError("Each rating requires existing evidence IDs and a rationale")
        valid[criterion["id"]] = value
    weighted = sum(c["weight"] * valid[c["id"]] / 4 * 100 for c in CRITERIA if c["id"] in valid)
    known_weight = sum(c["weight"] for c in CRITERIA if c["id"] in valid)
    checked_gates = {}
    for gate in GATES:
        item = gates.get(gate, {})
        if not isinstance(item, dict):
            raise ValueError("A gate must be an object")
        if not isinstance(item.get("evidence_ids", []), list) or not all(isinstance(x, str) for x in item.get("evidence_ids", [])):
            raise ValueError("Gate evidence_ids must be a list of record IDs")
        status = item.get("status", "unknown")
        if status not in {"pass", "fail", "unknown"}:
            raise ValueError("Gate status must be pass, fail or unknown")
        if status != "unknown" and (not item.get("rationale") or not item.get("evidence_ids") or not set(item["evidence_ids"]) <= evidence_ids):
            raise ValueError("A resolved gate requires evidence and a rationale")
        checked_gates[gate] = status
    requested = assessment.get("action", "watch")
    if requested not in ACTIONS:
        raise ValueError("Unknown action")
    missing = [c["id"] for c in CRITERIA if c["id"] not in valid]
    if missing:
        issues.append("Не оценены критерии: " + ", ".join(missing))
    blocked = [k for k, v in checked_gates.items() if v != "pass"]
    if blocked:
        issues.append("Не пройдены гейты: " + ", ".join(blocked))
    actionable = not missing and not blocked and weighted >= 60
    effective = requested if requested in {"watch", "deprioritize"} or actionable else "watch"
    if requested in {"develop", "license", "manufacture"} and effective == "watch":
        issues.append("Продуктовое действие заблокировано до заполнения доказательств, гейтов и достижения 60 баллов")
    return {"score": round(weighted, 1) if not missing else None,
            "score_interval": [round(weighted, 1), round(weighted + (1 - known_weight) * 100, 1)],
            "completeness": round(known_weight * 100), "confidence": "low" if missing or blocked else "reviewed",
            "confidence_note": "Полнота экспертной оценки; не вероятность успеха препарата",
            "gates": checked_gates, "effective_action": effective,
            "action_label": ACTIONS[effective], "issues": issues, "methodology_version": "prototype-1"}


def calculate_market(inputs):
    """Twelve-month stock/flow model, a single non-overlapping cohort."""
    defaults = {"annual_patients": 1000, "access": 0.6, "share": 0.2, "duration_months": 6,
                "packs_per_month": 1, "net_price": 40000, "launch_year": 2027, "launch_month": 1,
                "model_year": 2027, "distribution": "january", "continuing_patients": 0,
                "continuing_months_remaining": 6, "price_basis": "Учебная чистая выручка за упаковку",
                "input_status": "assumption", "cohort_id": "teaching-cohort", "currency": "RUB"}
    p = {**defaults, **inputs}
    p["input_status"] = "assumption"
    p["currency"] = "RUB"
    for key in ("annual_patients", "access", "share", "packs_per_month", "net_price", "continuing_patients"):
        value = p[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{key}: expected a finite nonnegative number")
    if p["access"] > 1 or p["share"] > 1:
        raise ValueError("access and share must be between 0 and 1")
    for key in ("duration_months", "continuing_months_remaining", "launch_year", "model_year", "launch_month"):
        if type(p[key]) is not int:
            raise ValueError(key + " must be an integer")
    if not 1 <= p["duration_months"] <= 120 or not 0 <= p["continuing_months_remaining"] <= 120:
        raise ValueError("Invalid treatment duration")
    if not 1 <= p["launch_month"] <= 12 or not 2000 <= p["launch_year"] <= 2100 or not 2000 <= p["model_year"] <= 2100:
        raise ValueError("Invalid model or launch date")
    if p["distribution"] not in {"january", "uniform"}:
        raise ValueError("distribution must be january or uniform")
    launch_offset = (p["launch_year"] - p["model_year"]) * 12 + p["launch_month"] - 1
    if launch_offset > 0 and p["continuing_patients"]:
        raise ValueError("Pre-launch continuing patients are inconsistent with the launch date")
    eligible = p["annual_patients"] * p["access"] * p["share"]
    starts = [eligible / 12 if p["distribution"] == "uniform" else eligible if m == 0 else 0 for m in range(12)]
    starts = [n if m >= launch_offset else 0 for m, n in enumerate(starts)]
    rows = []
    for month in range(12):
        continuing = p["continuing_patients"] if month < p["continuing_months_remaining"] else 0
        active_new = sum(starts[max(0, month - p["duration_months"] + 1): month + 1])
        active = active_new + continuing
        packs = active * p["packs_per_month"]
        rows.append({"month": month + 1, "new_patients": round(starts[month], 6),
                     "continuing_from_previous_year": continuing,
                     "active_patients": round(active, 6), "packs": round(packs, 6),
                     "revenue": round(packs * p["net_price"], 2)})
    return {"inputs": p, "monthly": rows,
            "totals": {"new_patients": round(sum(starts), 6),
                       "unique_treated_patients": round(sum(starts) + (p["continuing_patients"] if p["continuing_months_remaining"] else 0), 6),
                       "packs": round(sum(x["packs"] for x in rows), 6), "revenue": round(sum(x["revenue"] for x in rows), 2)},
            "formula": "new = annual_patients × access × share × monthly_distribution; active = uncompleted new courses + continuing; packs = active × packs_per_month; revenue = packs × net_price",
            "assumptions": ["Одна непересекающаяся когорта; результаты разных когорт не складываются автоматически",
                            "Продолжающие лечение уже получают препарат и не умножаются на доступ и долю повторно",
                            "Дробные пациенты — математическое ожидание; округление упаковок по пациентам не моделируется",
                            "Нет отмен лечения, смерти, роста популяции, затрат, дисконтирования и налоговой модели",
                            "Цена — чистая выручка компании за упаковку; это не стоимость тендера и не прибыль",
                            "Невостребованные до запуска назначения не переносятся автоматически на последующие месяцы"]}


def market_scenarios(inputs):
    base = calculate_market(inputs)
    p = base["inputs"]
    variants = [("low", "Низкий", 0.8, 0.75, 1), ("base", "Базовый", 1, 1, 0), ("high", "Высокий", 1.2, 1.25, 0)]
    results = []
    for sid, label, price, share, delay in variants:
        values = {**p, "net_price": p["net_price"] * price, "share": min(1, p["share"] * share), "launch_year": min(2100, p["launch_year"] + delay)}
        if delay and values["launch_year"] > values["model_year"]:
            values["continuing_patients"] = 0
        result = calculate_market(values)
        results.append({"id": sid, "label": label, **result})
    return {"base": base, "scenarios": results,
            "note": "Все сценарии — изменяемые допущения. Низкий: цена −20%, доля −25%, запуск на год позже; высокий: цена +20%, доля +25%."}


def normalize(sid, raw, evidence, catalog):
    """Return a fact record; infer no efficacy, trial equivalence or approval dates."""
    if not isinstance(raw, dict):
        return None
    refs = copy.deepcopy(evidence)
    url = raw.get("evidence_url") or catalog.get("url")
    result = {"source_id": sid, "source_url": url, "identifiers": [], "kind": "document",
              "title": raw.get("title"), "fields": {}, "evidence": refs, "events": [], "molecules": []}
    fields = result["fields"]
    if raw.get("_clinical_schema") == "clinical-v1":
        study = raw["study"]
        result.update(kind="clinical_evidence", identifiers=["clinical:" + study["id"]], title=raw["title"])
        fields.update(product_name=study["product"], clinical_study=study)
    elif raw.get("_connector") == "national-v1":
        result.update(kind=raw["kind"], identifiers=raw["identifiers"], title=raw["title"], source_url=raw["source_url"], events=raw.get("events", []))
        fields.update(raw.get("fields", {}))
    elif raw.get("verification") == "expert_supplied_not_independently_verified":
        result.update(kind="manual_evidence", identifiers=["manual:" + sid + ":" + digest(raw)], title=sid + " · экспертная запись")
        fields.update(raw["observation"])
        result["interpretation"] = raw.get("interpretation")
    elif "protocolSection" in raw:
        p = raw["protocolSection"]
        ident, status = p.get("identificationModule", {}), p.get("statusModule", {})
        nct = ident.get("nctId")
        if not nct:
            return None
        result.update(kind="trial", identifiers=["trial:" + nct.upper()], title=ident.get("briefTitle"), source_url="https://clinicaltrials.gov/study/" + nct)
        for alt in ident.get("secondaryIdInfos", []):
            other = alt.get("id", "")
            if re.fullmatch(r"(?i)(jRCT\d+|CTR\d+|NCT\d{8})", other):
                result["identifiers"].append("trial:" + other.upper())
        design = p.get("designModule", {})
        fields.update(status=status.get("overallStatus"), phases=design.get("phases"),
                      study_type=design.get("studyType"), start_date=status.get("startDateStruct", {}).get("date"),
                      registry_updated_at=status.get("lastUpdatePostDateStruct", {}).get("date"),
                      first_posted_at=status.get("studyFirstPostDateStruct", {}).get("date"),
                      sponsor=p.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name"),
                      enrollment=design.get("enrollmentInfo"),
                      interventions=p.get("armsInterventionsModule", {}).get("interventions"),
                      eligibility=p.get("eligibilityModule", {}).get("eligibilityCriteria"),
                      conditions=p.get("conditionsModule", {}).get("conditions"),
                      design=design.get("designInfo"),
                      primary_outcomes=p.get("outcomesModule", {}).get("primaryOutcomes"),
                      countries=sorted({x["country"] for x in p.get("contactsLocationsModule", {}).get("locations", []) if x.get("country")}))
        for event_type, value, d in [("registry_posted", "Новая запись реестра", fields["first_posted_at"]),
                                    ("registry_update", fields["status"], fields["registry_updated_at"])]:
            result["events"].append({"type": event_type, "value": value, "event_date": iso_date(d), "publication_date": iso_date(d)})
    elif sid in {"pubmed", "pmc", "europe-pmc", "openalex"} and (raw.get("doi") or raw.get("uid") or raw.get("id")) and "observation" not in raw:
        doi = raw.get("doi")
        pmid = raw.get("pmid") or (raw.get("uid") if sid == "pubmed" else None)
        pmcid = raw.get("pmcid") or ("PMC" + raw["uid"] if sid == "pmc" and raw.get("uid") else None)
        for item in raw.get("articleids", []):
            if item.get("idtype") == "doi":
                doi = item.get("value")
            if item.get("idtype") == "pubmed":
                pmid = item.get("value")
        for key, prefix in ((doi, "doi:"), (pmid, "pmid:"), (pmcid, "pmcid:")):
            if key:
                result["identifiers"].append(prefix + str(key).lower().removeprefix("https://doi.org/"))
        if not result["identifiers"]:
            result["identifiers"] = [sid + ":" + str(raw.get("id"))]
        result.update(kind="publication", title=raw.get("title") or raw.get("display_name"))
        pub = raw.get("firstPublicationDate") or raw.get("publication_date") or raw.get("epubdate") or raw.get("pubdate")
        fields.update(publication_date=pub, doi=doi, pmid=pmid, pmcid=pmcid, abstract=raw.get("abstractText"))
        result["events"] = [{"type": "publication", "value": "Публикация", "event_date": None, "publication_date": iso_date(pub)}]
    elif sid in {"openfda", "drugs-fda"} and raw.get("application_number"):
        app = raw["application_number"]
        result.update(kind="regulatory", identifiers=["regulatory:" + app], title=app)
        fields.update(application_number=app, sponsor=raw.get("sponsor_name"), products=raw.get("products"))
        for sub in raw.get("submissions", []):
            result["events"].append({"type": "regulatory_event", "event_date": iso_date(sub.get("submission_status_date")),
                                     "publication_date": None, "value": sub.get("submission_status"),
                                     "submission_type": sub.get("submission_type"), "submission_number": sub.get("submission_number"),
                                     "documents": sub.get("application_docs", [])})
    elif "observation" in raw:
        obs = raw["observation"]
        fields.update(obs)
        result["title"] = raw.get("source", sid)
        result["interpretation"] = raw.get("interpretation")
        if sid in {"jrct", "jprn", "ctis", "cde-trials", "chictr"}:
            trial = obs.get("trial_id") or obs.get("euct")
            if not trial:
                return None
            result.update(kind="trial", identifiers=["trial:" + trial.upper()])
            fields.update(phases=["PHASE" + str(obs["phase"])] if obs.get("phase") else None,
                          countries=["Japan"] if sid in {"jrct", "jprn"} else ["China"] if sid in {"cde-trials", "chictr"} else [])
            result["events"] = [{"type": "registry_posted", "value": "Национальная запись", "event_date": iso_date(obs.get("registered")), "publication_date": None}]
        elif sid == "fda-oncology":
            result.update(kind="regulatory", identifiers=["regulatory:" + obs["application_number"]])
            result["events"] = [{"type": "regulatory_event", "value": "AP", "event_date": iso_date(obs.get("event_date")), "publication_date": None, "description": obs.get("event")}]
        elif sid == "nmpa":
            result.update(kind="regulatory", identifiers=["regulatory:nmpa:" + str(obs.get("product"))])
            result["events"] = [{"type": "regulatory_event", "value": obs.get("event"), "event_date": iso_date(obs.get("decision_date")), "publication_date": iso_date(obs.get("published_at"))}]
        elif sid == "pmc":
            result.update(kind="clinical_evidence", identifiers=["evidence:PMC12288886:cutoff:" + str(obs.get("data_cutoff"))])
            result["events"] = [{"type": "clinical_cutoff", "value": "Срез данных статьи", "event_date": iso_date(obs.get("data_cutoff")), "publication_date": None}]
        else:
            result["identifiers"] = ["source:" + sid]
    else:
        return None
    if not result["identifiers"]:
        return None
    result["fields"] = {k: v for k, v in fields.items() if v is not None}
    result["record_id"] = digest([sid, result["identifiers"], raw])
    result["raw_hash"] = digest(raw)
    # Keep full record content for exact field inspection, including all denominators.
    result["raw"] = raw
    return result


class Radar:
    def __init__(self, engine):
        self.engine = engine
        self.path = engine.state / "radar.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.config = json.loads((ROOT / "data" / "radar-config.json").read_text("utf-8"))
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY, observed_at TEXT, mode TEXT, query TEXT, body TEXT);
                CREATE TABLE IF NOT EXISTS records(snapshot_id TEXT, record_id TEXT, body TEXT, PRIMARY KEY(snapshot_id,record_id));
                CREATE TABLE IF NOT EXISTS assessments(candidate_id TEXT PRIMARY KEY, body TEXT, updated_at TEXT);
                CREATE TABLE IF NOT EXISTS scenarios(candidate_id TEXT PRIMARY KEY, body TEXT, updated_at TEXT);
                CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at TEXT, action TEXT, body TEXT);
                CREATE TABLE IF NOT EXISTS candidates(id TEXT PRIMARY KEY, body TEXT);
            ''')

    @contextmanager
    def db(self):
        con = sqlite3.connect(self.path, timeout=30)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def audit(self, db, action, body):
        db.execute("INSERT INTO audit(at,action,body) VALUES(?,?,?)", (now(), action, json.dumps(body, ensure_ascii=False)))

    def bootstrap(self):
        with self.db() as db:
            exists = db.execute("SELECT 1 FROM snapshots WHERE id='archive-2026-11-26'").fetchone()
        if not exists:
            report = self.engine.run("snapshot")
            report["run_id"] = "archive-2026-11-26"
            report["label"] = "Архив пользователя · проверка 26.11.2026"
            self.ingest(report)

        from .clinical import import_clinical
        import_clinical(self)

    def candidate_configs(self):
        with self.db() as db:
            extra = [json.loads(row[0]) for row in db.execute("SELECT body FROM candidates ORDER BY id")]
        return self.config["candidates"] + extra

    def candidate_for(self, record, candidates=None):
        if record.get('raw', {}).get('_clinical_schema') == 'clinical-v1':
            cid = record['raw']['study']['candidate_id']
            return [cid] if any(c['id'] == cid for c in (candidates if candidates is not None else self.candidate_configs())) else []
        ids = set(record["identifiers"])
        search_text = json.dumps({"title": record.get("title"), "fields": record["fields"]}, ensure_ascii=False).casefold()
        matched = []
        for candidate in candidates if candidates is not None else self.candidate_configs():
            if candidate.get('match_interventions_only'):
                names={' '.join(str(n).casefold().split()) for x in record['fields'].get('interventions') or []
                       for n in [x.get('name','')]+x.get('otherNames',[])}
                if any(' '.join(a.casefold().split()) in names for a in candidate['aliases']):matched.append(candidate['id'])
                continue
            if ids.intersection(candidate["identifiers"]):
                matched.append(candidate["id"])
                continue
            if any(re.search((r"(?<![A-Za-z0-9_])" + re.escape(alias.casefold()) + r"(?![A-Za-z0-9_])") if alias.isascii()
                             else re.escape(alias.casefold()), search_text) for alias in candidate["aliases"]):
                matched.append(candidate["id"])
        return matched

    def ingest(self, report):
        if not isinstance(report, dict) or not isinstance(report.get("run_id"), str) or not isinstance(report.get("results"), list) or not report.get("finished_at") or not report.get("mode"):
            raise ValueError("Expected an orchestrator report with run_id, mode, finished_at and results")
        sid = report["run_id"]
        normalized = []
        for result in report["results"]:
            source = result["source_id"]
            if result["status"] in {"error", "manual_required", "access_required"}:
                continue
            evidence = result.get("evidence", [])
            per_record_evidence = {digest(x["raw"]): x.get("evidence", evidence) for x in result.get("records", [])}
            payload = result.get("data", {})
            raws = []
            if report["mode"] == "manual":
                raws = [payload]
            elif "records" in result:
                raws = [x["raw"] for x in result["records"]]
            elif "studies" in payload:
                raws = payload["studies"]
            elif source == "openfda":
                raws = payload.get("results", [])
            elif source == "europe-pmc":
                raws = payload.get("resultList", {}).get("result", [])
            elif source == "pubmed":
                raws = [payload["result"][key] for key in payload.get("result", {}).get("uids", [])]
            else:
                raws = [payload]
            for raw in raws:
                record = normalize(source, raw, per_record_evidence.get(digest(raw), evidence), self.engine.sources[source])
                if record:
                    record["molecules"] = self.candidate_for(record)
                    record["snapshot_id"] = sid
                    record["observed_at"] = report["finished_at"]
                    record["origin"] = report["mode"]
                    normalized.append(record)
        with self.db() as db:
            if db.execute("SELECT 1 FROM snapshots WHERE id=?", (sid,)).fetchone():
                return {"snapshot_id": sid, "already_imported": True, "normalized": len(normalized)}
            db.execute("INSERT INTO snapshots VALUES(?,?,?,?,?)", (sid, report["finished_at"], report["mode"], report.get("query"), json.dumps(report, ensure_ascii=False)))
            for record in normalized:
                db.execute("INSERT OR IGNORE INTO records VALUES(?,?,?)", (sid, record["record_id"], json.dumps(record, ensure_ascii=False)))
            self.audit(db, "snapshot_imported", {"snapshot_id": sid, "normalized": len(normalized), "mode": report["mode"]})
        return {"snapshot_id": sid, "normalized": len(normalized)}

    def records(self):
        with self.db() as db:
            records = [json.loads(row[0]) for row in db.execute("SELECT body FROM records ORDER BY rowid")]
        configs = self.candidate_configs()
        for record in records:
            record["molecules"] = self.candidate_for(record, configs)
        for entity in self.entities(records):
            for record in entity["records"]:
                record["molecules"] = entity["molecules"]
        return records

    def create_candidate(self, name, alias, record_id, rationale):
        if not isinstance(name, str) or not 2 <= len(name.strip()) <= 200 or not isinstance(rationale, str) or not rationale.strip():
            raise ValueError("Candidate name (2..200 chars) and identity verification rationale are required")
        if not isinstance(alias, str) or len(alias) > 200:
            raise ValueError("Alias must be a string of at most 200 characters")
        record = next((r for r in self.records() if r["record_id"] == record_id), None)
        if record is None or record["kind"] != "trial":
            raise ValueError("Select an existing trial record as identity evidence")
        if record["fields"].get("include_in_prostate_radar") is False or record["fields"].get("include_in_therapeutic_issue") is False:
            raise ValueError("The selected record is explicitly outside the therapeutic scope")
        cid = "candidate-" + digest(name.strip().casefold())[:12]
        if any(c["id"] == cid or c["name"].casefold() == name.strip().casefold() for c in self.candidate_configs()):
            raise ValueError("Candidate already exists")
        config = {"id": cid, "name": name.strip(), "aliases": list(dict.fromkeys([name.strip()] + ([alias.strip()] if alias.strip() else []))),
                  "identifiers": record["identifiers"], "alias_basis": rationale, "identity_evidence_id": record_id,
                  "cohort": {"population": None, "line": None, "biomarker": None, "comparator": None, "endpoint": None, "followup": None,
                             "note": "Новый кандидат создан экспертом по записи реестра; клиническая когорта требует уточнения."},
                  "claims": [], "gaps": ["Верификация идентичности и когорты", "Клинические результаты и безопасность", "Альтернативы в РФ", "Права и технология", "Спрос и экономика"],
                  "recommendation": {"action": "Наблюдать", "reason": "Кандидат выделен из полученной записи реестра после ручной проверки.",
                                     "risk": "Недостаточно данных для продуктового решения", "trigger": "Верификация когорты, клинических результатов и продуктовой осуществимости"}}
        with self.db() as db:
            db.execute("INSERT INTO candidates VALUES(?,?)", (cid, json.dumps(config, ensure_ascii=False)))
            self.audit(db, "candidate_created", {"candidate_id": cid, "record_id": record_id, "rationale": rationale})
        return {"candidate_id": cid}

    @staticmethod
    def entities(records):
        # Explicit stable identifiers only. Shared molecule names never merge trials.
        parent = {}
        def find(value):
            parent.setdefault(value, value)
            if parent[value] != value:
                parent[value] = find(parent[value])
            return parent[value]
        for r in records:
            root = find(r["identifiers"][0])
            for key in r["identifiers"][1:]:
                a, b = find(root), find(key)
                parent[max(a, b)] = min(a, b)
        groups = {}
        for r in records:
            key = find(r["identifiers"][0])
            groups.setdefault(key, []).append(r)
        output = []
        for key, items in groups.items():
            fields, conflicts = {}, {}
            for r in items:
                for name, value in r["fields"].items():
                    fields.setdefault(name, []).append({"value": value, "record_id": r["record_id"], "snapshot_id": r["snapshot_id"], "source_id": r["source_id"]})
            for name, values in fields.items():
                different = {digest(x["value"]) for x in values}
                if len(different) > 1:
                    conflicts[name] = {"status": "needs_review", "values": values}
            output.append({"id": key, "kind": items[0]["kind"], "title": next((r["title"] for r in reversed(items) if r.get("title")), key),
                           "scope_excluded": any(r["fields"].get("include_in_prostate_radar") is False or r["fields"].get("include_in_therapeutic_issue") is False for r in items),
                           "identifiers": sorted({v for r in items for v in r["identifiers"]}),
                           "molecules": sorted({v for r in items for v in r["molecules"]}),
                           "sources": sorted({r["source_id"] for r in items}), "fields": fields, "conflicts": conflicts,
                           "records": items})
        return output

    def snapshots(self):
        with self.db() as db:
            rows = db.execute("SELECT * FROM snapshots ORDER BY observed_at DESC").fetchall()
        result = []
        for row in rows:
            report = json.loads(row["body"])
            result.append({"id": row["id"], "observed_at": row["observed_at"], "mode": row["mode"], "query": row["query"],
                           "label": report.get("label", report.get("query") or report["mode"]), "since": report.get("since"), "until": report.get("until"),
                           "coverage": [{"source_id": r["source_id"], "status": r["status"], "returned": r.get("returned"),
                                         "total": r.get("total"), "has_more": r.get("has_more"), "error": r.get("error")} for r in report["results"]]})
        return result

    def events(self, since=None, until=None, snapshot_id=None, candidate_id=None, records=None):
        for value in (since, until):
            if value:
                date.fromisoformat(value)
        if since and until and date.fromisoformat(since) > date.fromisoformat(until):
            raise ValueError("Invalid period")
        entities = self.entities(self.records() if records is None else records)
        grouped, unknown = {}, 0
        for entity in entities:
            if entity.get("scope_excluded") or (not entity["molecules"] and re.search(r"diagnos|imaging|pet scan", entity["title"] or "", re.I)):
                continue
            for r in entity["records"]:
                if snapshot_id and r["snapshot_id"] != snapshot_id:
                    continue
                if candidate_id and candidate_id not in r["molecules"]:
                    continue
                for event in r["events"]:
                    event_date = event.get("event_date") or event.get("publication_date") or event.get("event_month")
                    if not event_date:
                        unknown += 1
                        continue
                    lower, upper = event_date, event_date
                    if event.get("event_month") and not event.get("event_date") and not event.get("publication_date"):
                        year, month = map(int, event["event_month"].split("-"))
                        lower = event["event_month"] + "-01"
                        upper = event["event_month"] + f"-{calendar.monthrange(year, month)[1]:02d}"
                    if since and upper < since or until and lower > until:
                        continue
                    key = digest([entity["id"], event["type"], event_date, event.get("value")])
                    if key not in grouped:
                        grouped[key] = {**event, "id": key, "entity_id": entity["id"], "title": entity["title"],
                                        "date_basis": "event_date" if event.get("event_date") else "publication_date" if event.get("publication_date") else "event_month",
                                        "molecules": entity["molecules"], "sources": [], "evidence_ids": [], "observations": [],
                                        "effect_on_priority": "Требуется экспертная оценка"}
                    item = grouped[key]
                    item["sources"] = sorted(set(item["sources"] + [r["source_id"]]))
                    item["evidence_ids"] = sorted(set(item["evidence_ids"] + [r["record_id"]]))
                    item["observations"].append({"snapshot_id": r["snapshot_id"], "observed_at": r["observed_at"], "origin": r["origin"], "source_url": r["source_url"]})
                    if event.get("description"):
                        item["description"] = event["description"]
        return {"events": sorted(grouped.values(), key=lambda x: (x.get("event_date") or x.get("publication_date") or x.get("event_month")), reverse=True),
                "undated_observations_excluded": unknown,
                "note": "Дата обновления реестра не означает новый клинический результат. Неизвестная дата решения не заменяется датой публикации."}

    def compare(self, before, after):
        if before == after:
            raise ValueError("Select two different snapshots")
        records = self.records()
        snapshots = {s["id"]: s for s in self.snapshots()}
        if before not in snapshots or after not in snapshots:
            raise ValueError("Unknown snapshot")
        all_entities = self.entities(records)
        new, changed, absent = [], [], []
        for entity in all_entities:
            left = [r for r in entity["records"] if r["snapshot_id"] == before]
            right = [r for r in entity["records"] if r["snapshot_id"] == after]
            if right and not left:
                new.append({"id": entity["id"], "title": entity["title"], "interpretation": "Впервые в этой выборке; не обязательно новое исследование"})
            elif left and not right:
                absent.append({"id": entity["id"], "title": entity["title"], "interpretation": "Не наблюдалось в новой выборке; не означает остановку или отзыв"})
            elif left and right:
                # Compare only same sources present in both scans.
                for source in set(r["source_id"] for r in left) & set(r["source_id"] for r in right):
                    old = next(r for r in reversed(left) if r["source_id"] == source)
                    fresh = next(r for r in reversed(right) if r["source_id"] == source)
                    diffs = {k: {"before": old["fields"][k], "after": fresh["fields"][k]} for k in old["fields"].keys() & fresh["fields"].keys() if old["fields"][k] != fresh["fields"][k]}
                    if diffs:
                        changed.append({"id": entity["id"], "title": entity["title"], "source_id": source, "fields": diffs})
        return {"before": before, "after": after, "new_in_sample": new, "changed": changed, "not_observed": absent,
                "same_query": snapshots[before]["query"] == snapshots[after]["query"],
                "note": "Различия относятся к полученным выборкам. Неполная пагинация и разные запросы не позволяют оценить полноту национального реестра."}

    def candidate(self, cid, records=None, config=None):
        config = copy.deepcopy(config) if config is not None else next((copy.deepcopy(c) for c in self.candidate_configs() if c["id"] == cid), None)
        if config is None:
            raise ValueError("Unknown candidate")
        records = [r for r in (self.records() if records is None else records) if cid in r["molecules"]]
        ids = {r["record_id"] for r in records}
        with self.db() as db:
            row = db.execute("SELECT body FROM assessments WHERE candidate_id=?", (cid,)).fetchone()
            scenario = db.execute("SELECT body FROM scenarios WHERE candidate_id=?", (cid,)).fetchone()
        assessment = json.loads(row[0]) if row else {"action": "watch", "ratings": {}, "gates": {}}
        config.update(records=records, entities=self.entities(records), assessment=assessment,
                      score=score_assessment(assessment, ids), events=self.events(candidate_id=cid,records=records)["events"],
                      market=market_scenarios(json.loads(scenario[0]) if scenario else {}))
        config["negative_signals"] = [{"entity_id": entity["id"], "record_id": r["record_id"], "status": r["fields"]["status"],
                                        "interpretation": "Приостановка или остановка требует проверки причины; не является автоматическим выводом об эффективности."}
                                       for entity in config["entities"] for r in entity["records"]
                                       if r["fields"].get("status") in {"TERMINATED", "WITHDRAWN", "SUSPENDED"}]
        if config["negative_signals"] and config["score"]["effective_action"] in {"develop", "license", "manufacture"}:
            config["score"].update(effective_action="watch", action_label="Наблюдать")
            config["score"]["issues"].append("В данных есть сигнал остановки; продуктовая рекомендация требует повторной проверки")
        # Each curated claim names the archived source; resolve to actual records and JSON pointers.
        for claim in config.get("claims", []):
            claim["evidence_ids"] = sorted({r["record_id"] for r in records if r["source_id"] == claim["source_id"] and r["origin"] == "snapshot"})
            claim["status"] = "archive_supported" if claim["evidence_ids"] else "unsupported"
        return config

    def save_assessment(self, cid, assessment):
        candidate = self.candidate(cid)
        if not isinstance(assessment, dict):
            raise ValueError("assessment must be an object")
        score = score_assessment(assessment, {r["record_id"] for r in candidate["records"]})
        if not all(isinstance(assessment.get(k), str) and assessment[k].strip() for k in ("reason", "risk", "trigger")):
            raise ValueError("reason, risk and trigger are required")
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO assessments VALUES(?,?,?)", (cid, json.dumps(assessment, ensure_ascii=False), now()))
            self.audit(db, "assessment_saved", {"candidate_id": cid, "assessment": assessment, "score": score})
        return score

    def save_market(self, cid, inputs):
        self.candidate(cid)
        result = market_scenarios(inputs)
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO scenarios VALUES(?,?,?)", (cid, json.dumps(inputs, ensure_ascii=False), now()))
            self.audit(db, "scenario_saved", {"candidate_id": cid, "inputs": inputs, "totals": result["base"]["totals"]})
        return result

    def import_manual(self, candidate_id, source_id, url, observation, rationale):
        self.candidate(candidate_id)
        if source_id not in self.engine.sources:
            raise ValueError("Unknown source")
        if not isinstance(url, str) or not re.match(r"^https?://[^/]+", url):
            raise ValueError("An http(s) source URL is required")
        if not isinstance(observation, dict) or not observation or not isinstance(rationale, str) or not rationale.strip():
            raise ValueError("A nonempty observation object and verification rationale are required")
        candidate = next(c for c in self.candidate_configs() if c["id"] == candidate_id)
        raw = {"source": source_id, "evidence_url": url, "observation": {**observation, "product_name": candidate["name"]},
               "interpretation": rationale, "verification": "expert_supplied_not_independently_verified"}
        raw_digest = hashlib.sha256(json.dumps(raw, ensure_ascii=False, indent=2).encode("utf-8")).hexdigest()
        relative = "manual/" + raw_digest + ".json"
        manual_path = self.engine.state / relative
        manual_path.parent.mkdir(parents=True, exist_ok=True)
        manual_path.write_bytes(json.dumps(raw, ensure_ascii=False, indent=2).encode("utf-8"))
        report = {"run_id": "manual-" + raw_digest[:16], "mode": "manual", "query": candidate_id, "finished_at": now(),
                  "results": [{"source_id": source_id, "status": "manual_input", "data": raw,
                               "evidence": [{"raw_file": relative, "sha256": raw_digest, "url": url, "retrieved_at": now(),
                                             "verification": "expert_supplied_not_independently_verified"}]}]}
        result = self.ingest(report)
        with self.db() as db:
            self.audit(db, "manual_evidence_imported", {"candidate_id": candidate_id, "source_id": source_id, "url": url, "rationale": rationale})
        return result

    def import_browser_html(self, source_id, query, url, html):
        from .connectors import NationalConnectors, ConnectorFailure, Document
        domains = {"cde-trials": {"www.chinadrugtrials.org.cn"}, "chictr": {"www.chictr.org.cn"}}
        if source_id not in domains or not isinstance(url, str) or urlsplit(url).hostname not in domains[source_id] or not url.startswith("https://"):
            raise ValueError("A supported official registry HTTPS URL is required")
        if not isinstance(query, str) or not query.strip() or not isinstance(html, str) or not 0 < len(html.encode("utf-8")) <= 1500000:
            raise ValueError("A query and browser HTML of at most 1.5 MB are required")
        sha = hashlib.sha256(html.encode("utf-8")).hexdigest()
        relative = "browser/" + sha + ".html"
        path = self.engine.state / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        observed = now()
        evidence = {"url": url, "sha256": sha, "raw_file": relative, "captured_at": observed,
                    "retrieved_at": None, "capture_method": "browser_dom_supplied", "verification": "not_a_signed_http_response"}
        try:
            records = NationalConnectors(self.engine).parse_registry(source_id, html, url, query, [evidence])
        except ConnectorFailure as exc:
            raise ValueError("Browser HTML contains an access check: " + str(exc)) from None
        if not records:
            raise ValueError("No matching, verifiable trial rows found in browser HTML")
        path.write_bytes(html.encode("utf-8"))
        source_query = next((i.attrs.get("value") for i in Document(html).root.walk("input") if i.attrs.get("name") == "keywords" and i.attrs.get("value")), None)
        if source_query:
            for record in records:
                record["raw"]["fields"]["source_query"] = source_query
        snapshot_id = "browser-" + digest([sha, query, observed])[:24]
        result = {"source_id": source_id, "status": "browser_snapshot", "records": records, "evidence": [evidence],
                  "returned": len(records), "total": None, "has_more": True, "query": query,
                  "scope": "Imported browser DOM for the stated query; source pagination not fully captured",
                  "notes": ["Browser capture does not mean that unattended HTTP access is available"]}
        report = {"run_id": snapshot_id, "mode": "browser", "query": query, "finished_at": observed,
                  "label": source_id + " · браузерный срез", "results": [result], "summary": {"browser_snapshot": 1}}
        imported = self.ingest(report)
        from .core import write_json
        access_path = self.engine.state / "access" / (source_id + ".json")
        access = json.loads(access_path.read_text("utf-8")) if access_path.exists() else {"status": "not_checked"}
        trial_ids = sorted({identifier for r in records for identifier in r["raw"]["identifiers"]})
        previous_capture = access.get("browser_capture", {})
        if previous_capture.get("query") == query:
            trial_ids = sorted(set(trial_ids + previous_capture.get("trial_ids", [])))
        access["browser_capture"] = {"snapshot_id": snapshot_id, "captured_at": observed, "query": query, "source_query": source_query,
                                     "returned": len(trial_ids), "trial_ids": trial_ids}
        write_json(access_path, access)
        with self.db() as db:
            self.audit(db, "browser_evidence_imported", {"snapshot_id": snapshot_id, "source_id": source_id, "query": query, "rows": len(records), "sha256": sha})
        return imported

    def dashboard(self):
        records = self.records()
        entities = self.entities(records)
        candidates = []
        for c in self.candidate_configs():
            dossier = self.candidate(c["id"],records=records,config=c)
            candidates.append({k: dossier[k] for k in ("id", "name", "aliases", "cohort", "score", "gaps", "recommendation")})
        with self.db() as db:
            audit = [dict(r) for r in db.execute("SELECT * FROM audit ORDER BY id DESC LIMIT 100")]
        screening = []
        for entity in entities:
            if entity["kind"] != "trial" or entity["molecules"]:
                continue
            diagnostic = bool(re.search(r"diagnos|imaging|pet scan", entity["title"] or "", re.I))
            excluded = entity.get("scope_excluded")
            screening.append({"id": entity["id"], "title": entity["title"], "sources": entity["sources"],
                              "status": "out_of_scope" if excluded else "diagnostic_review" if diagnostic else "identity_review",
                              "note": "Исключено из терапевтического выпуска: показание или назначение исследования вне выбранного охвата" if excluded else "Возможное диагностическое исследование: исключено из числа терапевтических кандидатов до проверки" if diagnostic else "Нужна проверка вмешательства, показания и идентичности молекулы",
                              "records": entity["records"]})
        coverage = copy.deepcopy(self.config["coverage"])
        source_groups = {"США": ["ctgov-search", "openfda", "purple-book"], "Япония": ["jrct", "jprn", "pmda", "mhlw"], "Китай": ["cde-trials", "cde-review", "chictr", "nmpa"]}
        catalog = {s["id"]: s for s in self.engine.catalog()}
        for country in coverage:
            ids = source_groups.get(country["country"], [])
            checks = [{"source_id": sid, **(catalog[sid].get("last_check") or {"status": "not_checked"})} for sid in ids]
            country["checks"] = checks
            if country["country"] == "Япония":
                country.update(status="Подключены текущие источники", detail="jRCT: поиск и карточки; JPRN: реальные карточки через обнаружение в jRCT; PMDA: японские ежегодные XLSX и английские отчёты; MHLW: документы комитетов I и II. Каналы имеют разные ограничения покрытия.")
            elif country["country"] == "Китай":
                country.update(status="Частичный текущий доступ", detail="NMPA: официальный английский поисковый JSON-интерфейс. CDE Trials, CDE review и ChiCTR проверяются прямыми запросами; блокировка фиксируется отдельно от пустой выдачи. Английские публикации NMPA не заменяют полный китайский реестр.")
        return {"candidates": candidates, "snapshots": self.snapshots(), "entities": entities, "screening": screening,
                "stats": {"records": len(records), "entities": len(entities), "trials": sum(e["kind"] == "trial" and not e.get("scope_excluded") for e in entities),
                          "candidates": len(candidates), "snapshots": len(self.snapshots()),
                          "out_of_scope_entities": sum(bool(e.get("scope_excluded")) for e in entities),
                          "unassigned_entities": sum(not e["molecules"] for e in entities)},
                "audit": audit, "criteria": CRITERIA, "gates": GATES,
                "coverage": coverage, "methodology": self.config["methodology"],
                "note": "Архивные данные пользователя не являются подтверждением текущего состояния. Автоматическая оценка эффекта и юридический FTO не выполняются."}
