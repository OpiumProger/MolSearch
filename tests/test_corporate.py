import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from molsearch.corporate import identity,build_groups
from molsearch.corporate_sources import parse_hengrui,parse_novartis,parse_az_text,fetch_company,CATALOG
from molsearch.all_radar import evaluate

class CorporateTests(unittest.TestCase):
 def test_scope_handles_superscript_notes_and_excludes_removed(self):
  rows=[{'company':'Hengrui','molecule':n,'indication':i,'stage':'Phase 3','development_status':s,'source_url':'https://example.org'} for n,i,s in [('A','mCRPC⁴','listed'),('B','mPC³','listed'),('C','Breast cancer','listed'),('D','Prostate cancer','removed')]]
  groups,audit=build_groups([{'rows':rows,'source_channel':'direct_https'}],[])
  self.assertEqual({g['name'] for g in groups},{'A','B'});self.assertEqual(len(audit),4)
  self.assertEqual(sum(a['included'] for a in audit),2)
 def test_isotopes_are_not_merged_by_psma_alias(self):
  config=[{'id':'pluvicto','name':'Pluvicto','aliases':['PSMA-617','177Lu-PSMA-617']}]
  a=identity({'molecule':'225Ac-PSMA-617'},config)
  b=identity({'molecule':'177Lu-PSMA-617'},config)
  self.assertNotEqual(a[0],b[0]);self.assertEqual(b[2],'pluvicto')
 def test_compound_codes_have_search_variants(self):
  self.assertTrue({'BAY3563254','BAY-3563254','BAY 3563254'}<=identity({'molecule':'Actinium agent','compound_code':'BAY 3563254'},[])[3])
 def test_hengrui_reads_data_without_executing_javascript(self):
  arrays=''.join('const '+k+' = [[{name:"X",type:"tumor",indications:["mCRPC", "Breast"]}]];' for k in ['dataIII','dataNDA','dataII','dataI'])
  rows=parse_hengrui(('<script>'+arrays+'throw new Error("never execute");</script>').encode(),'https://example.org')
  self.assertEqual(len(rows),8);self.assertEqual({r['stage'] for r in rows},{'Phase 1','Phase 2','Phase 3','NDA/BLA'})
 def test_novartis_incomplete_pagination_is_rejected(self):
  item={'@graph':[{'mainEntity':{'@type':'ItemList','numberOfItems':112,'itemListElement':[{'position':1,'item':{'name':'X','additionalProperty':[{'name':'Compound code','value':'XXX'}]}}]}}]}
  raw=('<script type="application/ld+json">'+json.dumps(item)+'</script>').encode()
  with tempfile.TemporaryDirectory() as tmp,patch('molsearch.corporate_sources.read_public_url',return_value=(raw,'text/html',CATALOG['Novartis']['url'])):
   with self.assertRaisesRegex(ValueError,'1 из 112'):fetch_company('Novartis',Path(tmp))
 def test_az_removed_is_not_relabelled_failed(self):
  rows=parse_az_text('## Oncology\n### Phase III\n* 【108†saruparib mCRPC】\n## Removed since last quarter\n* 【108†AZD9750 prostate cancer】','https://example.org')
  self.assertEqual(len(rows),2);self.assertEqual(rows[1]['development_status'],'removed')
  self.assertIn('одобрением',rows[1]['removal_note'])
 def test_published_phase1_is_not_randomized_phase3(self):
  g={'name':'Novel','id':'g','aliases':{'Novel'},'candidate_ids':set(),'trials':set(),'types':{'DRUG'},'category':'candidate','phases':{'PHASE3'},'roles':{'EXPERIMENTAL'}}
  result=evaluate(g,{},[],[],[],[{'aliases':['Novel'],'published_early':True,'route':'oral','efficacy_summary':'Phase 1, n=39','safety_summary':'Grade 3, 51%'}])
  self.assertTrue(result['clinical_available']);self.assertFalse(result['randomized_results'])
  self.assertNotEqual(result['decision'],'В приоритетную проработку')

if __name__=='__main__':unittest.main()
