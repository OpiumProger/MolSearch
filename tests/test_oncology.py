import copy,unittest
from molsearch.corporate import build_groups,identity
from molsearch.oncology import in_oncology,oncology_trial,assess,add_economics
from molsearch.research import extract_trial
from molsearch.all_radar import publications_for_all,best_outcome
from test_research import clinical_fixture

class OncologyTests(unittest.TestCase):
 def group(self,condition='Breast Cancer'):return {'name':'Drug Q1','id':'q1','aliases':{'Drug Q1'},'candidate_ids':set(),'trials':{'NCT12345678'},'types':{'DRUG'},'category':'candidate','phases':{'PHASE3'},'roles':{'EXPERIMENTAL'},'programs':[{'indication':condition}]}
 def test_solid_and_hematologic_scope_excludes_non_cancer(self):
  for indication in ['NSCLC','DLBCL','Acute myeloid leukemia','Metastatic breast cancer','GEP-NET','Myelofibrosis']:
   self.assertTrue(in_oncology({'indication':indication}),indication)
  for indication in ['Heart Failure','All ages with asthma','Alzheimer Disease']:
   self.assertFalse(in_oncology({'indication':indication}),indication)
 def test_oncology_audit_includes_breast_and_lymphoma_not_only_prostate(self):
  rows=[{'company':'X','molecule':str(i),'indication':d,'stage':'Phase 3','development_status':'listed','source_url':'https://example.org'} for i,d in enumerate(['Prostate cancer','Breast Cancer','DLBCL','Heart Failure'])]
  groups,audit=build_groups([{'rows':rows,'source_channel':'direct_https'}],[],scope='oncology')
  self.assertEqual(len(groups),3);self.assertEqual(len(audit),4);self.assertFalse(audit[-1]['included'])
 def test_non_prostate_numbers_are_preserved_with_cohort(self):
  raw=clinical_fixture();raw['protocolSection']['conditionsModule']['conditions']=['Breast Cancer']
  t=extract_trial(raw,{})
  r=assess(self.group(),{t['nct_id']:t},[],[],[],[])
  self.assertTrue(r['clinical_available']);self.assertTrue(r['safety_available'])
  self.assertIn('Breast Cancer',r['efficacy_summary']);self.assertIn('0/10',r['safety_summary'])
  self.assertEqual(r['decision'],'Проработка при условиях')
 def test_background_numbers_do_not_become_asset_efficacy(self):
  raw=clinical_fixture();raw['protocolSection']['conditionsModule']['conditions']=['Lung Cancer']
  raw['protocolSection']['armsInterventionsModule']['armGroups'].append({'label':'Control','type':'PLACEBO_COMPARATOR'})
  raw['protocolSection']['armsInterventionsModule']['interventions'][0]['armGroupLabels'].append('Control')
  t=extract_trial(raw,{})
  r=assess(self.group(),{t['nct_id']:t},[],[],[],[])
  self.assertFalse(r['clinical_available']);self.assertFalse(r['randomized_results'])
 def test_unknown_analysis_does_not_become_investment_priority(self):
  raw=clinical_fixture();raw['protocolSection']['conditionsModule']['conditions']=['Lung Cancer']
  raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][0]['analyses']=[]
  t=extract_trial(raw,{})
  self.assertEqual(assess(self.group('Lung Cancer'),{t['nct_id']:t},[],[],[],[])['decision'],'Сначала клиническая проверка')
 def test_partner_code_is_not_an_asset_alias(self):
  _,_,_,aliases=identity({'molecule':'AZD1111 + AZD2222'},[])
  self.assertNotIn('AZD2222',aliases)
 def test_benign_hematology_does_not_become_cancer_from_company_heading(self):
  for condition in ['PNH, pediatrics','1L Immune Thrombocytopenia','Lymphatic malformations','Atypical Hemolytic Uremic Syndrome (aHUS)']:
   self.assertFalse(in_oncology({'source_area':'Oncology: Hematology','indication':condition}))
  self.assertTrue(in_oncology({'source_area':'Oncology: Hematology','indication':'Acute myeloid leukemia'}))
 def test_brand_alias_keeps_both_names_and_merges_trial_title_suffix(self):
  a=identity({'molecule':'Enhertu'},[]);b=identity({'molecule':'EnhertuDESTINY-PanTumor02'},[])
  self.assertEqual(a[0],b[0]);self.assertIn('Enhertu',a[3]);self.assertIn('Trastuzumab deruxtecan',a[3])
 def test_single_arm_is_experimental_without_inventing_randomized_comparison(self):
  raw=clinical_fixture();raw['protocolSection']['conditionsModule']['conditions']=['Lung Cancer']
  raw['protocolSection']['designModule']['designInfo']['allocation']='NON_RANDOMIZED'
  t=extract_trial(raw,{})
  r=assess(self.group('Lung Cancer'),{t['nct_id']:t},[],[],[],[])
  self.assertTrue(r['clinical_available']);self.assertFalse(r['randomized_results'])
 def test_results_of_another_tumor_do_not_supply_priority(self):
  raw=clinical_fixture();t=extract_trial(raw,{})
  context=[{'aliases':['Drug Q1'],'published_early':True,'efficacy_summary':'Prostate result'}]
  r=assess(self.group('Ovarian Cancer'),{t['nct_id']:t},[],[],[],context)
  self.assertFalse(r['clinical_available']);self.assertFalse(r['reviewed_context']);self.assertNotIn('Prostate result',r['efficacy_summary'])
 def test_publication_queries_are_not_restricted_to_prostate(self):
  from types import SimpleNamespace
  captured=[]
  class Transport:
   def get(self,url,params):captured.append(params['term']);return {'esearchresult':{'idlist':[]}},{}
  publications_for_all(SimpleNamespace(transport=Transport(),persist=lambda r:None),[self.group()],{}, {},scope='oncology')
  self.assertEqual(len(captured),1);self.assertNotIn('prostate cancer',captured[0]);self.assertIn('lymphoma',captured[0])
 def test_response_endpoint_statistics_are_not_ignored_for_lack_of_hr(self):
  raw=clinical_fixture();raw['protocolSection']['conditionsModule']['conditions']=['Breast Cancer']
  outcome=raw['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][0]
  outcome['title']='Objective Response Rate';outcome['analyses']=[{'pValue':'<0.001','paramType':'Difference'}]
  t=extract_trial(raw,{})
  r=assess(self.group(),{t['nct_id']:t},[],[],[],[])
  self.assertEqual(r['decision'],'Проработка при условиях');self.assertIn('Objective Response Rate',r['efficacy_summary'])
  outcome['analyses'][0]['pValue']='>0.001';t=extract_trial(raw,{})
  self.assertEqual(assess(self.group(),{t['nct_id']:t},[],[],[],[])['decision'],'Сначала клиническая проверка')
 def test_not_available_survival_does_not_hide_numeric_response(self):
  t=extract_trial(clinical_fixture(),{});unavailable=copy.deepcopy(t['outcomes'][0])
  unavailable['analyses']=[]
  for v in unavailable['values']:v['value']='NA'
  response=copy.deepcopy(t['outcomes'][0]);response['title']='Major Molecular Response Rate';response['analyses']=[]
  t['outcomes']=[unavailable,response]
  self.assertEqual(best_outcome([t])[1]['title'],'Major Molecular Response Rate')
 def test_non_oral_models_are_not_assigned_oral_price_floors(self):
  common={'indications':['Breast Cancer'],'randomized_results':True,'total_score':70,'economic_risk':'Rights unknown'}
  rows=[{**common,'name':'Oral','industrial_fit':'Пероральная форма'},{**common,'name':'ADC','industrial_fit':'Биопрепарат'}]
  add_economics(rows)
  self.assertEqual(len(rows[0]['economic_assessment']['price_floors_30_days']),3)
  self.assertEqual(rows[1]['economic_assessment']['price_floors_30_days'],[])
  self.assertEqual(rows[1]['competitor_screening'],['Oral'])

if __name__=='__main__':unittest.main()
