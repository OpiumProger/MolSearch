import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from molsearch import Orchestrator
from molsearch.connectors import NationalConnectors, ConnectorFailure, Document, blocked_html, parsed_date, xlsx_rows
from molsearch.radar import Radar


JRCT = '''<html><title>Trial</title><table>
<tr><th>Date of registration</th><td>Dec. 18, 2025</td></tr>
<tr><th>Last modified on</th><td>Aug. 14, 2026</td></tr>
<tr><th>Trial ID</th><td>jRCT2031250582</td></tr>
<tr><th>Scientific Title</th><td>A Phase 3 Study of Pasritamig</td></tr>
<tr><th>Recruitment status</th><td>Recruiting</td></tr>
<tr><th>Primary Sponsor</th><td>Janssen</td></tr>
<tr><th>Date of approval</th><td>Dec. 17, 2025</td></tr>
<tr><th>Secondary ID(s)</th><td>2025-522713-29-00</td></tr>
<tr><th>Secondary ID(s)</th><td>NCT07225946</td></tr>
</table></html>'''
PMDA = '''<html><table><tr><th>Brand Name</th><th>Non-proprietary Name</th><th>Approved In</th><th>Review report</th></tr>
<tr><td>Pluvicto</td><td>Lutetium</td><td>September 2025</td><td><a href="/files/review.pdf">English</a></td></tr>
</table></html>'''
CDE = '''<html><table><tr><th>序号</th><th>登记号</th><th>试验状态</th><th>药物名称</th><th>适应症</th><th>试验通俗题目</th></tr>
<tr><td>1</td><td>CTR20255206</td><td>进行中 招募中</td><td>Pasritamig注射液</td><td>转移性去势抵抗性前列腺癌</td><td>比较Pasritamig联合多西他赛</td></tr>
</table></html>'''
CDE_DETAIL = '''<table><tr><th>登记号</th><td>CTR20255206</td><th>试验状态</th><td>进行中</td></tr>
<tr><th>申请人联系人</th><td>Example</td><th>首次公示信息日期</th><td>2026-01-09</td></tr></table>'''


class FixtureTransport:
    def __init__(self, state, routes):
        self.state, self.routes, self.calls = Path(state), routes, []

    def get(self, url, params=None, json_expected=True):
        self.calls.append((url, params))
        value = self.routes[url]
        if isinstance(value, Exception):
            raise value
        raw = json.dumps(value).encode() if isinstance(value, dict) else value.encode()
        sha = hashlib.sha256(raw).hexdigest()
        path = self.state / 'raw' / (sha + '.bin')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        evidence = {'url':url,'raw_file':'raw/'+path.name,'sha256':sha,'retrieved_at':'2026-11-26T00:00:00+00:00','cached':False}
        return (json.loads(raw) if json_expected else {'bytes':len(raw)}), evidence


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.engine = Orchestrator(state=self.temp.name)
        self.connectors = NationalConnectors(self.engine)

    def fake(self, routes):
        self.engine.transport = FixtureTransport(self.temp.name, routes)
        self.connectors = NationalConnectors(self.engine)

    def test_jrct_dates_ids_and_irb_approval(self):
        result = self.connectors.parse_jrct(JRCT,'https://jrct.mhlw.go.jp/en-latest-detail/jRCT2031250582',[])
        self.assertEqual(result['raw']['fields']['phases'],['PHASE3'])
        self.assertIn('trial:NCT07225946',result['raw']['identifiers'])
        self.assertIn('trial:2025-522713-29-00',result['raw']['identifiers'])
        self.assertEqual(result['raw']['fields']['irb_approval_date'],'2025-12-17')
        self.assertFalse(any(e['type']=='regulatory_event' for e in result['raw']['events']))

    def test_combined_phases_preserved(self):
        result=self.connectors.parse_jrct(JRCT.replace('Phase 3','Phase I/II'),'url',[])
        self.assertEqual(result['raw']['fields']['phases'],['PHASE1','PHASE2'])
        self.assertEqual(result['raw']['fields']['phase_source_text'],'I/II')

    def test_pmda_month_does_not_fabricate_day(self):
        self.fake({'https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html':PMDA})
        result=self.connectors.search('pmda','Pluvicto',10,1,'2025-09-15','2025-09-20')
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['returned'],1)
        event=result['records'][0]['raw']['events'][0]
        self.assertIsNone(event['event_date'])
        self.assertEqual(event['event_month'],'2025-09')

    def test_blocking_page_cannot_be_zero_matches(self):
        html='<html><script r="m">document.cookie="challenge";</script></html>'
        self.fake({'https://www.chinadrugtrials.org.cn/clinicaltrials.searchlist.dhtml':html})
        result=self.connectors.search('cde-trials','pasritamig',10,1)
        self.assertEqual(result['status'],'blocked')
        self.assertIsNone(result['total'])
        self.assertFalse(result['search_completed'])
        self.assertEqual(len(result['evidence']),1)

    def test_nmpa_publication_date_and_section(self):
        self.fake({'https://english.nmpa.gov.cn/dataservice/api/search':{'code':0,'count':2,'pages':1,'data':[
            {'id':1,'title':'Example <b>Approved</b> for Marketing','nodeName':'Drugs','pubTime':'2026-01-09 12:00:00','pubUrl':'https://subsites.chinadaily.com.cn/nmpa/2026-01/09/c_1.htm'},
            {'id':2,'title':'General news','nodeName':'News','pubTime':'2026-01-09 12:00:00'}]}})
        result=self.connectors.search('nmpa','Example',10,1,'2026-01-01','2026-12-31')
        self.assertEqual(result['returned'],1)
        event=result['records'][0]['raw']['events'][0]
        self.assertIsNone(event['event_date'])
        self.assertEqual(event['publication_date'],'2026-01-09')
        self.assertNotIn('<b>',result['records'][0]['title'])
        self.assertEqual(result['excluded_non_drug_records'],1)

    def test_cde_columns_and_chinese_alias_boundary(self):
        records=self.connectors.parse_registry('cde-trials',CDE,'https://www.chinadrugtrials.org.cn/clinicaltrials.searchlist.dhtml','pasritamig',[])
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]['raw']['fields']['conditions'],['转移性去势抵抗性前列腺癌'])
        radar=Radar(self.engine)
        radar.bootstrap()
        report={'run_id':'cde','mode':'browser','finished_at':'2026-11-26T00:00:00+00:00','results':[{'source_id':'cde-trials','status':'browser_snapshot','records':records}]}
        radar.ingest(report)
        self.assertTrue(any(r['source_id']=='cde-trials' for r in radar.candidate('pasritamig')['records']))

    def test_browser_html_import_with_provenance_and_matching_identifier(self):
        radar=Radar(self.engine);radar.bootstrap()
        result=radar.import_browser_html('cde-trials','pasritamig','https://www.chinadrugtrials.org.cn/clinicaltrials.searchlist.dhtml',CDE)
        radar.import_browser_html('cde-trials','pasritamig','https://www.chinadrugtrials.org.cn/clinicaltrials.searchlistdetail.dhtml',CDE_DETAIL)
        candidate=radar.candidate('pasritamig')
        self.assertTrue(any(r['source_id']=='cde-trials' and r['fields'].get('first_posted_at')=='2026-01-09' for r in candidate['records']))
        record=next(r for r in candidate['records'] if r['source_id']=='cde-trials' and r['origin']=='browser')
        ev=record['evidence'][0]
        self.assertEqual(ev['capture_method'],'browser_dom_supplied')
        self.assertIsNone(ev['retrieved_at'])
        self.assertEqual(hashlib.sha256((self.engine.state/ev['raw_file']).read_bytes()).hexdigest(),ev['sha256'])
        with self.assertRaises(ValueError):
            radar.import_browser_html('cde-trials','pasritamig','https://evil.example/',CDE)

    def test_month_events_survive_radar_filtering(self):
        self.fake({'https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html':PMDA})
        report=self.engine.run('search',['pmda'],'Pluvicto',since='2025-09-15',until='2025-09-20')
        radar=Radar(self.engine);radar.bootstrap();radar.ingest(report)
        events=radar.events('2025-09-15','2025-09-20')['events']
        event=next(e for e in events if e.get('event_month'))
        self.assertEqual(event['date_basis'],'event_month')
        self.assertIsNone(event['event_date'])

    def test_challenge_and_local_date_formats(self):
        self.assertEqual(parsed_date('2026年8月14日'),'2026-08-14')
        self.assertEqual(parsed_date('Sept. 14, 2026'),'2026-09-14')
        self.assertIsNone(parsed_date('September 2025'))
        self.assertTrue(blocked_html('<html>Sorry, your request has been blocked.</html>'))

    def test_xlsx_published_values_exclude_phonetic_annotations(self):
        import io,zipfile
        buffer=io.BytesIO()
        with zipfile.ZipFile(buffer,'w') as z:
            z.writestr('xl/sharedStrings.xml','''<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>承認日</t><rPh><t>SHONIN</t></rPh></si><si><t>2025.9.19</t></si><si><t>プルヴィクト静注</t></si></sst>''')
            z.writestr('xl/worksheets/sheet1.xml','''<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="3"><c r="B3" t="s"><v>0</v></c></row><row r="4"><c r="B4" t="s"><v>1</v></c><c r="D4" t="s"><v>2</v></c></row></sheetData></worksheet>''')
        rows=xlsx_rows(buffer.getvalue())
        self.assertEqual(rows[0][1]['B'],'承認日')
        self.assertEqual(parsed_date(rows[1][1]['B']),'2025-09-19')
        self.assertEqual(rows[1][1]['D'],'プルヴィクト静注')

    def test_browser_challenge_import_is_rejected(self):
        radar=Radar(self.engine);radar.bootstrap()
        with self.assertRaises(ValueError):
            radar.import_browser_html('chictr','prostate','https://www.chictr.org.cn/searchproj.html','<html>Sorry, your request has been blocked.</html>')


if __name__=='__main__':
    unittest.main()
