import io,json,unittest
from unittest.mock import patch
from reportlab.pdfgen import canvas
from molsearch.assistant import ModelError,Assistant,summary_review
from molsearch.pipeline_pdf import extract_pdf_pipeline

class RouterAndPipelineTests(unittest.TestCase):
 def test_data_policy_is_not_reported_as_bad_key(self):
  e=ModelError(404,{'error':{'message':'No endpoints found matching your data policy','metadata':{'failed_routing_step':'Filter by Data Policy'}}})
  self.assertEqual(e.details['reason'],'data_policy');self.assertNotIn('Проверьте ключ',str(e))
 def test_upstream_pool_is_not_user_quota(self):
  e=ModelError(429,{'error':{'message':'Provider returned error','metadata':{'limit_source':'upstream_provider_shared_pool'}}})
  self.assertEqual(e.details['reason'],'upstream_rate_limit');self.assertIn('не означает исчерпание',str(e))
 def test_error_redacts_key(self):
  secret='sk-or-v1-123456789012345678901234'
  e=ModelError(401,{'error':{'message':secret,'metadata':{'raw':secret}}},secret)
  self.assertNotIn(secret,json.dumps(e.details))
 def test_account_limit_not_balance(self):
  import tempfile
  from pathlib import Path
  with tempfile.TemporaryDirectory() as tmp:
   s=Assistant(Path(tmp),None);s.api_key='test-secret'
   class Response:
    def __init__(self,d):self.d=d
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def read(self,*a):return json.dumps({'data':self.d}).encode()
   with patch('molsearch.assistant.urlopen',side_effect=[Response({'limit':50,'limit_remaining':49,'is_free_tier':True}),Response({'total_credits':0,'total_usage':1})]):r=s.diagnose({})
   self.assertEqual(r['key_spend_remaining'],49);self.assertEqual(r['account_total_credits'],0)
   self.assertNotIn('test-secret',json.dumps(r))
 def test_default_policy_uses_account_and_strict_is_explicit(self):
  import tempfile
  from pathlib import Path
  class Response:
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def read(self,*a):return json.dumps({'choices':[{'message':{'content':'OK'},'finish_reason':'stop'}]}).encode()
  with tempfile.TemporaryDirectory() as tmp:
   assistant=Assistant(Path(tmp),None);assistant.api_key='secret'
   for policy in ('account','deny'):
    with patch('molsearch.assistant.urlopen',return_value=Response()) as request:
     assistant.complete('org/model','Reply OK',data_policy=policy)
     body=json.loads(request.call_args.args[0].data)
     self.assertEqual(body['provider'].get('data_collection'),'deny' if policy=='deny' else None)
 def test_reasoning_only_length_error_is_explicit(self):
  import tempfile
  from pathlib import Path
  class Response:
   def __enter__(self):return self
   def __exit__(self,*a):pass
   def read(self,*a):return json.dumps({'choices':[{'message':{'content':None,'reasoning':'internal'},'finish_reason':'length'}]}).encode()
  with tempfile.TemporaryDirectory() as tmp:
   assistant=Assistant(Path(tmp),None);assistant.api_key='secret'
   with patch('molsearch.assistant.urlopen',return_value=Response()):
    with self.assertRaisesRegex(ValueError,'max_tokens'):assistant.complete('org/model','Reply OK')
 def test_summary_cannot_silently_lose_priority_or_invent_nct(self):
  report={'rows':[{'name':'Резвилутамид','decision':'В приоритетную проработку'}]}
  result=summary_review(report,'Other drug NCT99999999','Приоритеты',{'source':'NCT12345678'})
  self.assertTrue(result['review_required']);self.assertEqual(len(result['review_notes']),2)
  self.assertEqual(result['source_priorities'],['Резвилутамид'])
 def test_short_reasoning_probe_confirms_route_without_claiming_text(self):
  import tempfile
  from pathlib import Path
  with tempfile.TemporaryDirectory() as tmp:
   assistant=Assistant(Path(tmp),None);assistant.api_key='secret'
   class Response:
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,*args):return b'{"data":{}}'
   with patch('molsearch.assistant.urlopen',return_value=Response()),patch.object(assistant,'complete',side_effect=ValueError('reasoning max_tokens')):
    result=assistant.diagnose({'probe':True,'model':'org/model:free'})
   self.assertTrue(result['probe']['route_connected']);self.assertFalse(result['probe']['text_ready'])
 def test_pdf_columns_join_combination_and_exclude_discontinued(self):
  output=io.BytesIO();c=canvas.Canvas(output,pagesize=(1400,800))
  def page(title,name,stage):
   text=c.beginText(20,770);text.setFont('Courier',8);text.setLeading(12)
   lines=[title,'Compound Name'.ljust(45)+'Mechanism of Action'.ljust(35)+'Indication'.ljust(60)+'Phase of'.ljust(25)+'Submission Type',
    name.ljust(45)+'EZH2 inhibitor'.ljust(35)+'Prostate cancer'.ljust(60)+stage.ljust(25)+'New Molecular Entity',
    '+ Drug B'.ljust(45)+'androgen receptor inhibitor'.ljust(35)+'post-abiraterone',
    'Regulatory Designations','1. Notes for this table']
   for line in lines:text.textLine(line)
   c.drawText(text);c.showPage()
  page('Oncology','Drug A (PF-12345678)','Phase 3');page('Programs Discontinued from Development','Drug C','Phase 2');c.save()
  r=extract_pdf_pipeline(output.getvalue(),'https://example.org/pipeline.pdf','ACME')
  self.assertEqual(len(r),2);self.assertIn('+ Drug B',r[0]['molecule']);self.assertIn('post-abiraterone',r[0]['indication'])
  self.assertEqual(r[0]['development_status'],'listed');self.assertEqual(r[1]['development_status'],'discontinued');self.assertEqual(r[0]['source_page'],1)

if __name__=='__main__':unittest.main()
