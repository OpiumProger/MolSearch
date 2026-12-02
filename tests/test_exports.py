import io,json,tempfile,unittest,zipfile
from pathlib import Path
from molsearch.exports import build_exports,bundle,csv_bytes

class ExportTests(unittest.TestCase):
 def test_unfinished_report_does_not_offer_a_fake_pdf(self):
  with tempfile.TemporaryDirectory() as tmp:
   manifest,files=build_exports(tmp)
   self.assertFalse(manifest['items'][0]['available']);self.assertEqual(files,{})
 def test_bundle_is_explicit_and_preserves_data_date(self):
  with tempfile.TemporaryDirectory() as tmp:
   state=Path(tmp);(state/'corporate').mkdir();job='a'*32
   row={'name':'A','canonical_id':'a','decision':'Review','efficacy_summary':'Result','safety_summary':'Risk','economic_risk':'Assumed','trials':[{'nct_id':'NCT12345678'}],'product_project':{'manufacturing_pipeline':[{'stage':'1','deliverable':'CMC','status':'Unknown'}],'manufacturing_options':[],'profitability_verified':False}}
   report={'job_id':job,'status':'completed','finished_at':'2026-11-29T12:00:00Z','rows':[row],'audit':[{'canonical_id':'a','included':True}],'source_status':[]}
   (state/'corporate/latest.json').write_text(json.dumps(report));(state/'corporate'/(job+'.pdf')).write_bytes(b'%PDF-test')
   (state/'credentials.env').write_text('SECRET_SENTINEL');(state/'raw').mkdir();(state/'raw/private.bin').write_text('SECRET_SENTINEL')
   manifest,files=build_exports(state);data=bundle(manifest,files)
   with zipfile.ZipFile(io.BytesIO(data)) as z:
    self.assertIn('manifest.json',z.namelist());self.assertIn('05-manufacturing-stages.csv',z.namelist())
    self.assertFalse(any('credentials' in n or 'raw/' in n for n in z.namelist()))
    self.assertFalse(any(b'SECRET_SENTINEL' in z.read(n) for n in z.namelist()))
    self.assertEqual(json.loads(z.read('manifest.json'))['data_date'],report['finished_at'])
 def test_csv_formula_prefix_is_escaped(self):
  self.assertIn("'=SUM",csv_bytes([{'name':'=SUM(1,2)'}],['name']).decode('utf-8-sig'))

if __name__=='__main__':unittest.main()
