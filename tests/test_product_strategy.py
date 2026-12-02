import copy,unittest
from molsearch.product_strategy import evaluate_project,apply_product_strategy

def row(name='A',fit='Пероральная форма',clinical=True,rct=True):
 return {'name':name,'canonical_id':name,'category':'candidate','decision':'Проработка при условиях','industrial_fit':fit,'clinical_available':clinical,'safety_available':clinical,'randomized_results':rct,
  'programs':[{'mechanism':'AR inhibitor','indication':'Prostate cancer'}],'economic_assessment':{'price_floors_30_days':[{'scenario':'assumed','npv_min_month_price_gross':100}]},'total_score':75}

class ProductStrategyTests(unittest.TestCase):
 def test_strong_clinical_data_do_not_verify_profit_or_manufacturing(self):
  p=evaluate_project(row())
  self.assertFalse(p['launch_ready']);self.assertFalse(p['profitability_verified']);self.assertEqual(p['readiness_score'],40)
  self.assertEqual([x['maximum'] for x in p['score_components']],[40,35,25]);self.assertTrue(p['unknowns'])
 def test_both_manufacturing_options_exist_for_every_platform(self):
  for name,fit in [('A','Пероральная форма'),('B','Биопрепарат'),('C','Радиофармпроект'),('rapcabtagene autoleucel','Биопрепарат'),('D','Неизвестно')]:
   p=evaluate_project(row(name,fit));self.assertEqual(len(p['manufacturing_options']),2)
   self.assertIn('Собственное',p['manufacturing_options'][0]['option']);self.assertIn('партнёрство',p['manufacturing_options'][1]['option'])
   self.assertEqual(len(p['manufacturing_pipeline']),6)
 def test_biologic_does_not_inherit_tablet_cost_unit_or_scenarios(self):
  p=evaluate_project(row('B','Биопрепарат'))
  self.assertEqual(p['economics']['assumed_oral_scenarios'],[]);self.assertEqual(p['score_components'][0]['earned'],0)
  self.assertIn('не приравнивать',p['economics']['commercial_unit'])
 def test_weak_biology_blocks_commercial_queue_even_for_oral_product(self):
  a=row('Early','Пероральная форма',False,False);a['decision']='Сначала клиническая проверка'
  b=row('Biologic','Биопрепарат')
  self.assertGreater(evaluate_project(a)['queue'],evaluate_project(b)['queue'])
 def test_clinical_ranking_preserved_and_recalculation_is_idempotent(self):
  a=row('A');b=row('B','Биопрепарат');r={'rows':[b,a],'top10':[{**b,'rank':1},{**a,'rank':2}],'scope_label':'Онкология'}
  apply_product_strategy(r);first=[x['name'] for x in r['top10']]
  self.assertEqual(r['clinical_top10'][0]['name'],'B');self.assertEqual(r['top10'][0]['name'],'A')
  self.assertEqual(r['rows'][0]['clinical_decision'],'Проработка при условиях')
  apply_product_strategy(r);self.assertEqual([x['name'] for x in r['top10']],first);self.assertEqual(r['clinical_top10'][0]['name'],'B')
 def test_supportive_therapy_is_not_silently_ranked_as_antitumor_candidate(self):
  a=row('Support');a['category']='supportive';r={'rows':[a],'top10':[]}
  apply_product_strategy(r);self.assertEqual(r['top10'],[])

if __name__=='__main__':unittest.main()
