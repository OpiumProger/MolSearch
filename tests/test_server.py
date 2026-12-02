import json
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from molsearch.server import make_server


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.server = make_server(0, cls.temp.name)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def test_health_catalog_and_page(self):
        with urlopen(self.url + '/health') as r:
            self.assertEqual(json.load(r)['sources'], 50)
        with urlopen(self.url + '/api/sources') as r:
            self.assertEqual(len(json.load(r)), 50)
        with urlopen(self.url) as r:
            self.assertIn('MolSearch', r.read().decode('utf-8'))

    def test_research_status_validation_and_binary_pdf_download(self):
        from pathlib import Path
        from pypdf import PdfWriter
        with urlopen(self.url+'/api/research') as response:self.assertEqual(json.load(response)['status'],'not_started')
        request=Request(self.url+'/api/research',data=json.dumps({'mode':'custom','molecule':'x'}).encode(),headers={'Content-Type':'application/json'})
        with self.assertRaises(HTTPError) as context:urlopen(request)
        self.assertEqual(context.exception.code,400)
        job='b'*32;folder=Path(self.temp.name)/'research';folder.mkdir(exist_ok=True)
        (folder/(job+'.json')).write_text(json.dumps({'job_id':job,'status':'completed','mode':'custom','molecule':'Fixture','created_at':'2026-11-26T12:00:00+00:00','rows':[]}),encoding='utf-8')
        writer=PdfWriter();writer.add_blank_page(width=595,height=842)
        with (folder/(job+'.pdf')).open('wb') as stream:writer.write(stream)
        with urlopen(self.url+'/api/research/pdf?job_id='+job) as response:
            self.assertEqual(response.headers['Content-Type'],'application/pdf')
            self.assertEqual(response.read()[:5],b'%PDF-')
        with self.assertRaises(HTTPError) as context:urlopen(self.url+'/api/research/pdf?job_id=../../private')
        self.assertEqual(context.exception.code,400)

    def test_portfolio_api_persistence_and_export(self):
        with urlopen(self.url+'/api/portfolio-economics') as response:
            data=json.load(response)
        self.assertEqual({x['id'] for x in data['rows']},{'rezvilutamide','pluvicto','pasritamig'})
        request=Request(self.url+'/api/portfolio-economics',data=json.dumps({'candidate_id':'pluvicto','inputs':{'price_unit_gross':900000}}).encode(),headers={'Content-Type':'application/json'})
        with urlopen(request) as response:
            data=json.load(response)
        self.assertEqual(next(x for x in data['rows'] if x['id']=='pluvicto')['result']['price_course'],5400000)
        with urlopen(self.url+'/economics-report') as response:
            html=response.read().decode('utf-8')
        self.assertIn('<h3>Pluvicto</h3>',html)
        self.assertIn('<h3>Pasritamig</h3>',html)
        self.assertIn('5 400 000',html)
        request=Request(self.url+'/api/portfolio-economics',data=json.dumps({'candidate_id':'bad','inputs':{}}).encode(),headers={'Content-Type':'application/json'})
        with self.assertRaises(HTTPError) as context:urlopen(request)
        self.assertEqual(context.exception.code,400)

    def test_comparison_preserves_different_cohorts_and_missing_results(self):
        with urlopen(self.url + '/api/comparison') as response:
            report = json.load(response)
        rows = {r['id']: r for r in report['rows']}
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows['pasritamig']['clinical']['numerator'], 14)
        self.assertEqual(rows['pasritamig']['clinical']['denominator'], 33)
        self.assertEqual(rows['pasritamig']['clinical']['value'], 42.4)
        self.assertEqual(rows['pasritamig']['clinical']['cutoff'], '2025-03-07')
        self.assertEqual(rows['pluvicto']['clinical']['value'], 11.6)
        self.assertEqual(rows['rezvilutamide']['clinical']['value'], 78.8)
        self.assertEqual(rows['pluvicto']['cohort_group'], 'mCRPC')
        self.assertEqual(rows['rezvilutamide']['cohort_group'], 'mHSPC')

    def test_filtered_standalone_report_and_invalid_id(self):
        with urlopen(self.url + '/report?ids=pasritamig') as response:
            html = response.read().decode('utf-8')
        self.assertIn('42,4%', html)
        self.assertIn('07.03.2025', html)
        self.assertIn('Источники:', html)
        self.assertNotIn('<h2>Pluvicto</h2>', html)
        self.assertNotIn('rezvilutamide', html)
        self.assertNotIn('<script src=', html)
        with self.assertRaises(HTTPError) as ctx:
            urlopen(self.url + '/report?ids=unknown')
        self.assertEqual(ctx.exception.code, 400)

    def test_report_escapes_candidate_text(self):
        from molsearch.comparison import comparison_html
        with urlopen(self.url + '/api/comparison') as response:
            report = json.load(response)
        report['rows'][0]['name'] = '<script>alert(1)</script>'
        html = comparison_html(report)
        self.assertNotIn('<script>alert(1)</script>', html)
        self.assertIn('&lt;script&gt;', html)

    def test_report_trial_selection_is_validated(self):
        with urlopen(self.url + '/report?ids=pluvicto&pluvicto_trial=vision') as response:
            html = response.read().decode('utf-8')
        self.assertIn('OS · 15,3 vs 11,3 мес', html)
        with self.assertRaises(HTTPError) as ctx:
            urlopen(self.url + '/report?pluvicto_trial=unknown')
        self.assertEqual(ctx.exception.code, 400)

    def test_economics_endpoints_validate_and_persist(self):
        with urlopen(self.url+'/api/economics') as response:
            r=json.load(response)
        self.assertEqual(len(r['procurement']['records']),4)
        request=Request(self.url+'/api/economics',data=json.dumps({'inputs':{'monthly_price_gross':60000,'annual_courses':500}}).encode(),headers={'Content-Type':'application/json'})
        with urlopen(request) as response:
            result=json.load(response)
        with urlopen(self.url+'/api/economics') as response:
            self.assertEqual(json.load(response)['result']['inputs'],result['result']['inputs'])
        request=Request(self.url+'/api/economics',data=json.dumps({'inputs':{'royalty_rate':1}}).encode(),headers={'Content-Type':'application/json'})
        with self.assertRaises(HTTPError) as ctx:urlopen(request)
        self.assertEqual(ctx.exception.code,400)

    def test_economics_export_is_self_contained_and_labels_tax(self):
        with urlopen(self.url+'/economics-report') as response:
            html=response.read().decode('utf-8')
        self.assertIn('ЕИС',html)
        self.assertIn('Денежные потоки после упрощённого налога',html)
        self.assertIn('25%',html)
        self.assertNotIn('<script src=',html)

    def post(self, data, headers=None):
        return urlopen(Request(self.url + '/api/run', data=json.dumps(data).encode(),
                       headers={'Content-Type': 'application/json', **(headers or {})}))

    def test_snapshot_and_plan(self):
        with self.post({'mode': 'snapshot'}) as r:
            self.assertEqual(json.load(r)['summary'], {'snapshot': 50})
        with self.post({'mode': 'plan', 'query': 'pasritamig', 'sources': ['epo']}) as r:
            self.assertEqual(json.load(r)['summary'], {'access_required': 1})

    def test_invalid_request(self):
        with self.assertRaises(HTTPError) as ctx:
            self.post({'query': 'drug', 'sources': 'pubmed'})
        self.assertEqual(ctx.exception.code, 400)

    def test_cross_origin_blocked(self):
        with self.assertRaises(HTTPError) as ctx:
            self.post({'mode': 'snapshot'}, {'Origin': 'https://example.org'})
        self.assertEqual(ctx.exception.code, 403)

    def test_foreign_host_blocked(self):
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(self.url + '/health', headers={'Host': 'example.org'}))
        self.assertEqual(ctx.exception.code, 403)

    def test_radar_and_candidate_endpoints(self):
        with urlopen(self.url + '/api/radar') as response:
            dashboard = json.load(response)
        self.assertEqual(len(dashboard['candidates']), 3)
        with urlopen(self.url + '/api/candidate/pasritamig') as response:
            candidate = json.load(response)
        self.assertEqual(candidate['score']['effective_action'], 'watch')
        self.assertEqual(len(candidate['claims']), 5)

    def test_market_endpoint_recalculates_and_persists(self):
        request = Request(self.url + '/api/market', data=json.dumps({'candidate_id':'pluvicto','inputs':{'net_price':20000}}).encode(), headers={'Content-Type':'application/json'})
        with urlopen(request) as response:
            self.assertEqual(json.load(response)['base']['totals']['revenue'], 14400000)
        with urlopen(self.url + '/api/candidate/pluvicto') as response:
            self.assertEqual(json.load(response)['market']['base']['inputs']['net_price'], 20000)

    def test_browser_import_endpoint(self):
        html='<table><tr><th>序号</th><th>登记号</th><th>试验状态</th><th>药物名称</th><th>适应症</th><th>试验通俗题目</th></tr><tr><td>1</td><td>CTR20255206</td><td>进行中</td><td>Pasritamig注射液</td><td>前列腺癌</td><td>Pasritamig trial</td></tr></table>'
        request=Request(self.url+'/api/browser-import',data=json.dumps({'source_id':'cde-trials','query':'pasritamig','url':'https://www.chinadrugtrials.org.cn/clinicaltrials.searchlist.dhtml','html':html}).encode(),headers={'Content-Type':'application/json'})
        with urlopen(request) as response:
            self.assertEqual(json.load(response)['normalized'],1)
