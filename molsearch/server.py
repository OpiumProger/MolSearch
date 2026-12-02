"""Loopback-only local UI and JSON API. No third-party dependencies."""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from pathlib import Path

from .core import Orchestrator, write_json, Transport
from .radar import Radar, compare_cohorts
from .comparison import build_comparison, comparison_html
from .economics import economics_report, load_economics, economics_document
from .procurement import Monitor
from .portfolio import portfolio_report, save_inputs, portfolio_html
from .universe import Discovery, registry_universe, add_dossier
from .research import Research, report_html
from .assistant import Assistant, ModelError
from .corporate import Corporate


class LocalHTTPServer(ThreadingHTTPServer):
    # The dashboard opens several independent local API requests at once.
    request_queue_size = 64


def make_server(port=8765, state=None, auto_refresh=False):
    engine = Orchestrator(state=state)
    radar = Radar(engine)
    radar.bootstrap()
    gate = threading.BoundedSemaphore(2)
    monitor = Monitor(engine.state)
    discovery = Discovery(radar)
    research = Research(radar,Transport(engine.state,timeout=12,retries=0))
    assistant = Assistant(engine.state,research)
    corporate = Corporate(radar)

    class Handler(BaseHTTPRequestHandler):
        def send(self, status, data, content_type="application/json; charset=utf-8", filename=None):
            raw = data if isinstance(data, bytes) else data.encode("utf-8") if isinstance(data, str) else json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            if filename:self.send_header('Content-Disposition','attachment; filename="'+filename+'"')
            elif 'download=1' in self.path:self.send_header('Content-Disposition','attachment; filename="MolSearch-'+('report.pdf' if content_type=='application/pdf' else 'export.csv' if 'text/csv' in content_type else 'export.json')+'"')
            elif content_type=='application/pdf':self.send_header('Content-Disposition','inline; filename="MolSearch-report.pdf"')
            self.end_headers()
            self.wfile.write(raw)

        def local_request(self):
            return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

        def do_GET(self):
            if not self.local_request():
                return self.send(403, {"error": "Local host required"})
            path = urlsplit(self.path).path
            if path in {'/api/exports','/api/exports/file','/api/exports/bundle'}:
                from .exports import build_exports,bundle
                manifest,files=build_exports(engine.state)
                if path=='/api/exports':return self.send(200,manifest)
                if path.endswith('/bundle'):
                    if manifest['status']!='completed':return self.send(409,{'error':'Текущий отчёт ещё не готов'})
                    return self.send(200,bundle(manifest,files),'application/zip','MolSearch-current-report.zip')
                key=parse_qs(urlsplit(self.path).query).get('id',[''])[0]
                if key not in files:return self.send(404,{'error':'Выгрузка не найдена или ещё не готова'})
                name,mime,data=files[key];return self.send(200,data,mime,'MolSearch-'+Path(name).name)
            if path == "/":
                return self.send(200, (Path(__file__).parent / "web" / "index.html").read_text("utf-8"), "text/html; charset=utf-8")
            if path in {"/app.js", "/app.css", "/report.css"}:
                return self.send(200, (Path(__file__).parent / "web" / path[1:]).read_text("utf-8"),
                                 "text/javascript; charset=utf-8" if path.endswith(".js") else "text/css; charset=utf-8")
            if path == "/health":
                return self.send(200, {"status": "ok", "sources": len(engine.sources), "version": "3.6", "snapshots": len(radar.snapshots())})
            if path.startswith('/api/corporate'):
                report=corporate.read()
                if path=='/api/corporate/status':return self.send(200,{k:report.get(k) for k in ('job_id','status','progress','created_at','finished_at','coverage','source_status','error')})
                if path=='/api/corporate':return self.send(200,report)
                if path not in {'/api/corporate/pdf','/api/corporate/audit.csv'}:return self.send(404,{'error':'Not found'})
                if report.get('status')!='completed':return self.send(409,{'error':'Общий отчёт ещё не готов'})
                if path.endswith('/pdf'):return self.send(200,(engine.state/'corporate'/(report['job_id']+'.pdf')).read_bytes(),'application/pdf')
                import csv,io
                output=io.StringIO();fields=['company','molecule','indication','stage','included','reason','decision','product_decision','manufacturing_platform','dossier_readiness','profitability_verified','source_url','source_page','source_channel']
                writer=csv.DictWriter(output,fieldnames=fields,delimiter=';');writer.writeheader();decisions={r['canonical_id']:r['decision'] for r in report['rows']};projects={r['canonical_id']:r.get('product_project',{}) for r in report['rows']}
                for row in report['audit']:
                    values={f:row.get(f,'') for f in fields};values['decision']=decisions.get(row['canonical_id'],'') if row['included'] else 'Исключено из текущего фокуса'
                    project=projects.get(row['canonical_id'],{}) if row['included'] else {}
                    values.update(product_decision=project.get('decision',''),manufacturing_platform=project.get('platform',''),dossier_readiness=project.get('readiness_score',''),profitability_verified=project.get('profitability_verified',''))
                    writer.writerow({k:("'"+str(v) if str(v).lstrip().startswith(('=','+','-','@')) else v) for k,v in values.items()})
                return self.send(200,('\ufeff'+output.getvalue()).encode('utf-8'),'text/csv; charset=utf-8')
            if path=='/api/assistant/status':return self.send(200,{'configured':assistant.configured(),'key_storage':'server_memory','account_check':assistant.account_check,'last_error':assistant.last_error})
            if path in {'/api/pipeline/history','/api/assistant/history'}:return self.send(200,assistant.history('pipelines' if path.startswith('/api/pipeline') else 'summaries'))
            if path in {'/api/pipeline','/api/assistant/summary'}:
                try:return self.send(200,assistant.artifact('pipelines' if path=='/api/pipeline' else 'summaries',parse_qs(urlsplit(self.path).query).get('id',[None])[0]))
                except ValueError as exc:return self.send(400,{'error':str(exc)})
            if path=='/api/assistant/models':
                try:return self.send(200,assistant.models())
                except ValueError as exc:return self.send(502,{'error':str(exc)})
            if path == "/api/sources":
                return self.send(200, engine.catalog())
            if path == "/api/radar":
                return self.send(200, radar.dashboard())
            if path == "/api/comparison":
                return self.send(200, build_comparison(radar))
            if path == '/api/economics':
                return self.send(200, load_economics(engine.state))
            if path == '/api/portfolio-economics':
                return self.send(200, portfolio_report(engine.state))
            if path == '/api/universe':
                return self.send(200,registry_universe(radar))
            if path in {'/api/research','/api/research/pdf','/api/research/html','/api/research/coverage','/api/research/changes'}:
                try:
                    job=research.read(parse_qs(urlsplit(self.path).query).get('job_id',[None])[0])
                    if path=='/api/research':return self.send(200,job)
                    if job.get('status')!='completed':return self.send(409,{'error':'Отчёт ещё не готов'})
                    if path.endswith('/changes'):
                        from .changes import compare_previous
                        changes=job.get('changes') or compare_previous(engine.state,job)
                        return self.send(200,changes)
                    if path.endswith('/coverage'):
                        file=engine.state/'research'/(job['job_id']+'-coverage.json')
                        if not file.exists():return self.send(404,{'error':'Для этого отчёта реестр покрытия не создавался'})
                        return self.send(200,file.read_bytes(),'application/json; charset=utf-8')
                    if path.endswith('/html'):return self.send(200,report_html(job),'text/html; charset=utf-8')
                    return self.send(200,(engine.state/'research'/(job['job_id']+'.pdf')).read_bytes(),'application/pdf')
                except ValueError as exc:return self.send(400,{'error':str(exc)})
            if path=='/api/research/jobs':return self.send(200,research.history())
            if path == '/api/procurement/status':
                return self.send(200, monitor.status())
            if path == '/economics-report':
                doc=economics_document(load_economics(engine.state))
                doc=doc.replace('<title>Экономика резвилутамида · Изварино Фарма</title>','<title>Экономика молекул · Изварино Фарма</title>')
                doc=doc.replace('<body>','<body><h1>Экономика всех молекул</h1>'+portfolio_html(portfolio_report(engine.state)))
                return self.send(200, doc, 'text/html; charset=utf-8')
            if path == "/report":
                trial = parse_qs(urlsplit(self.path).query).get('pluvicto_trial', ['psmafore'])[0]
                try:
                    report = build_comparison(radar, trial)
                except ValueError as exc:
                    return self.send(400, {'error': str(exc)})
                selected = parse_qs(urlsplit(self.path).query).get("ids")
                if selected:
                    ids = selected[0].split(",")
                    if not set(ids) <= {r["id"] for r in report["rows"]}:
                        return self.send(400, {"error": "Unknown candidate in report selection"})
                    report["rows"] = [r for r in report["rows"] if r["id"] in ids]
                return self.send(200, comparison_html(report), "text/html; charset=utf-8")
            if path.startswith("/api/candidate/"):
                try:
                    return self.send(200, radar.candidate(path.rsplit("/", 1)[1]))
                except ValueError as exc:
                    return self.send(404, {"error": str(exc)})
            self.send(404, {"error": "Not found"})

        def do_POST(self):
            if not self.local_request():
                return self.send(403, {"error": "Local host required"})
            origin = self.headers.get("Origin")
            allowed = {f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"}
            if origin and origin not in allowed:
                return self.send(403, {"error": "Local origin required"})
            if self.path not in {"/api/corporate/refresh","/api/assistant/diagnose","/api/assistant/config","/api/assistant/summary","/api/pipeline/parse","/api/research", "/api/discover", "/api/universe/add", "/api/portfolio-economics", "/api/procurement/refresh", "/api/run", "/api/events", "/api/compare", "/api/assessment", "/api/market", "/api/economics", "/api/comparability", "/api/manual-evidence", "/api/candidates", "/api/browser-import"}:
                return self.send(404, {"error": "Not found"})
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.send(415, {"error": "application/json required"})
            if not gate.acquire(blocking=False):
                return self.send(429, {"error": "Two runs already in progress"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2000000:
                    raise ValueError("Body must be 1..2000000 bytes")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("Expected JSON object")
                if self.path=='/api/corporate/refresh':return self.send(202,corporate.trigger())
                if self.path=='/api/assistant/config':return self.send(200,assistant.configure(data))
                if self.path=='/api/assistant/diagnose':return self.send(200,assistant.diagnose(data))
                if self.path=='/api/assistant/summary':return self.send(200,assistant.summarize(data))
                if self.path=='/api/pipeline/parse':return self.send(200,assistant.pipeline(data))
                if self.path == '/api/research':
                    return self.send(202,research.trigger(data.get('mode','radar'),data.get('molecule',''),data.get('condition','prostate cancer'),data.get('maximum',6),data.get('refresh',False)))
                if self.path == '/api/discover':
                    discovery.trigger(data.get('pages',3))
                    return self.send(202,{'status':'scheduled'})
                if self.path == '/api/universe/add':
                    return self.send(200,add_dossier(radar,data.get('intervention_id')))
                if self.path == '/api/procurement/refresh':
                    monitor.trigger()
                    return self.send(202, {'status':'scheduled'})
                if self.path == '/api/portfolio-economics':
                    save_inputs(engine.state,data.get('candidate_id'),data.get('inputs'))
                    with radar.db() as db:
                        radar.audit(db,'portfolio_economics_saved',{'candidate_id':data.get('candidate_id'),'inputs':data.get('inputs')})
                    return self.send(200,portfolio_report(engine.state))
                if self.path == '/api/economics':
                    report=economics_report(data.get('inputs'),engine.state)
                    write_json(engine.state/'rez-economics.json',report['result']['inputs'])
                    with radar.db() as db:
                        radar.audit(db,'economics_scenario_saved',{'candidate_id':'rezvilutamide','inputs':report['result']['inputs']})
                    return self.send(200,report)
                if self.path == "/api/events":
                    return self.send(200, radar.events(data.get("since"), data.get("until"), data.get("snapshot_id"), data.get("candidate_id")))
                if self.path == "/api/manual-evidence":
                    return self.send(200, radar.import_manual(data.get("candidate_id"), data.get("source_id"), data.get("url"), data.get("observation"), data.get("rationale")))
                if self.path == "/api/browser-import":
                    return self.send(200, radar.import_browser_html(data.get("source_id"), data.get("query"), data.get("url"), data.get("html")))
                if self.path == "/api/candidates":
                    return self.send(200, radar.create_candidate(data.get("name"), data.get("alias", ""), data.get("record_id"), data.get("rationale")))
                if self.path == "/api/compare":
                    return self.send(200, radar.compare(data.get("before"), data.get("after")))
                if self.path == "/api/assessment":
                    return self.send(200, radar.save_assessment(data.get("candidate_id"), data.get("assessment")))
                if self.path == "/api/market":
                    inputs = data.get("inputs", {})
                    if not isinstance(inputs, dict):
                        raise ValueError("inputs must be an object")
                    return self.send(200, radar.save_market(data.get("candidate_id"), inputs))
                if self.path == "/api/comparability":
                    if not isinstance(data.get("left"), dict) or not isinstance(data.get("right"), dict):
                        raise ValueError("left and right must be cohort objects")
                    return self.send(200, compare_cohorts(data["left"], data["right"]))
                mode = data.get("mode", "search")
                if mode not in {"search", "snapshot", "plan", "replay"}:
                    raise ValueError("Unknown mode")
                ids = data.get("sources")
                if ids is not None and (not isinstance(ids, list) or not all(isinstance(s, str) for s in ids)):
                    raise ValueError("sources must be a list of source IDs")
                query = data.get("query")
                if query is not None and (not isinstance(query, str) or len(query) > 4000):
                    raise ValueError("query must be a string of at most 4000 characters")
                limit, pages = data.get("limit", 10), data.get("pages", 1)
                if type(limit) is not int or type(pages) is not int:
                    raise ValueError("limit and pages must be integers")
                report = engine.run(mode, ids=ids, query=query, limit=limit, pages=pages,
                                    since=data.get("since"), until=data.get("until"))
                if mode != "plan":
                    report["radar"] = radar.ingest(report)
                self.send(200, report)
            except ModelError as exc:
                self.send(429 if exc.details['upstream_status']==429 else 502,{'error':str(exc),'details':exc.details})
            except (ValueError, TypeError) as exc:
                self.send(400, {"error": str(exc)})
            except Exception:
                self.send(500, {"error": "Internal error; check local service log"})
            finally:
                gate.release()

    server = LocalHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    original_close=server.server_close
    def close():
        monitor.stop.set()
        discovery.stop.set()
        research.stop.set()
        corporate.stop.set()
        original_close()
    server.server_close=close
    if auto_refresh:
        monitor.start()
        discovery.start()
        research.start()
        corporate.start()
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--state")
    args = parser.parse_args()
    server = make_server(args.port, args.state, auto_refresh=True)
    print(f"MolSearch: http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
