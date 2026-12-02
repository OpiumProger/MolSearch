import copy,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from molsearch.assistant import Assistant,extract_text,parse_pipeline_text,read_public_url
from molsearch.changes import compare_reports

class FeaturesTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.state=Path(self.temp.name);self.assistant=Assistant(self.state,None)
 def test_html_parser_retains_source_and_ignores_scripts(self):
  text=extract_text(b'<table><tr><td>ABC-123</td><td>Phase 2</td></tr></table><script>XYZ-789 Phase 3</script>','text/html')
  rows=parse_pipeline_text(text,'https://example.org','ACME')
  self.assertEqual(len(rows),1);self.assertEqual(rows[0]['molecule'],'ABC-123')
  self.assertIn(rows[0]['evidence_quote'],text);self.assertNotIn('XYZ',text)
 def test_pipeline_target_is_not_an_asset(self):
  rows=parse_pipeline_text('tilrekimig (PF-07275315) anti-IL-4 / IL-13 / TSLP Atopic Dermatitis Phase 3')
  self.assertEqual([r['molecule'] for r in rows],['tilrekimig'])
  self.assertEqual(parse_pipeline_text('Pfizer Inc. announced FDA approved TUKYSA (tucatinib) in combination with trastuzumab'),[])
 def test_empty_scanned_document_not_success(self):
  with self.assertRaises(ValueError):extract_text(b'','text/plain')
 def test_ssrf_private_ip_rejected_before_connection(self):
  with patch('molsearch.assistant.socket.getaddrinfo',return_value=[(None,None,None,None,('127.0.0.1',443))]):
   with self.assertRaises(ValueError):read_public_url('https://example.org/pipeline')
 def test_http_and_credentials_rejected(self):
  for url in ('http://example.org','https://user:pass@example.org','https://example.org:8443'):
   with self.assertRaises(ValueError):read_public_url(url)
 def test_openrouter_key_not_written_to_disk(self):
  self.assistant.configure({'api_key':'secret-test'})
  self.assertTrue(self.assistant.configured());self.assertEqual(list(self.state.rglob('*')),[])
 def test_missing_key_does_not_send_network_request(self):
  with patch.dict('os.environ',{},clear=True),patch('molsearch.assistant.urlopen') as network:
   with self.assertRaises(ValueError):self.assistant.complete('org/model','data')
   network.assert_not_called()
 def test_model_pipeline_requires_verbatim_name_stage_and_quote(self):
  response={'text':json.dumps({'assets':[{'molecule':'ABC-123','stage':'Phase 2','evidence_quote':'ABC-123 Phase 2'}, {'molecule':'Invented','stage':'Phase 3','evidence_quote':'not in source'}]}),'model':'mock'}
  with patch.object(self.assistant,'complete',return_value=response):
   r=self.assistant.pipeline({'text':'Company pipeline: ABC-123 Phase 2','use_model':True,'model':'mock'})
  self.assertEqual(len(r['rows']),1);self.assertEqual(r['rows'][0]['molecule'],'ABC-123')
  self.assertEqual(self.assistant.artifact('pipelines',r['id'])['source_sha256'],r['source_sha256'])
 def test_artifact_path_traversal_rejected(self):
  with self.assertRaises(ValueError):self.assistant.artifact('pipelines','../../private')
 def test_source_pointer_change_does_not_count_as_clinical_change(self):
  row={'canonical_id':'a','name':'A','rank':1,'decision':'reserve','total_score':50,'trials':[{'nct_id':'NCT12345678','outcomes':[{'value':20,'pointer':'/studies/0'}]}]}
  before={'rows':[row]};after=copy.deepcopy(before);after['rows'][0]['trials'][0]['outcomes'][0]['pointer']='/studies/9'
  changes=compare_reports(before,after)
  self.assertFalse(changes['clinical_changes']);self.assertFalse(changes['priorities_changed'])
  after['rows'][0]['trials'][0]['outcomes'][0]['value']=21
  self.assertEqual(len(compare_reports(before,after)['clinical_changes']),1)
 def test_publication_order_is_not_a_screening_change(self):
  b={'rows':[]};o={'rows':[{'input_id':'a','input_name':'A','publication_pmids':['1','2']}]};n=copy.deepcopy(o);n['rows'][0]['publication_pmids'].reverse()
  self.assertFalse(compare_reports(b,b,o,n)['screening_changes'])
 def test_rank_change_explained(self):
  b={'rows':[{'name':'A','rank':1,'decision':'priority'}]};a=copy.deepcopy(b);a['rows'][0]['rank']=2
  c=compare_reports(b,a);self.assertTrue(c['priorities_changed']);self.assertEqual(c['priority_changes'][0]['before_rank'],1)

if __name__=='__main__':unittest.main()
