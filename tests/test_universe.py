import tempfile
import unittest
from pathlib import Path
from molsearch.core import Orchestrator
from molsearch.radar import Radar
from molsearch.universe import Discovery, registry_universe, add_dossier
from molsearch.portfolio import portfolio_report, save_inputs


def study(nct,interventions,purpose='TREATMENT',condition='Prostate Cancer'):
    return {'protocolSection':{'identificationModule':{'nctId':nct,'briefTitle':'Registry fixture'},
      'conditionsModule':{'conditions':[condition]},
      'designModule':{'studyType':'INTERVENTIONAL','phases':['PHASE3'],'designInfo':{'primaryPurpose':purpose}},
      'statusModule':{'overallStatus':'RECRUITING','lastUpdatePostDateStruct':{'date':'2026-11-26'}},
      'armsInterventionsModule':{'armGroups':[{'label':'A','type':'EXPERIMENTAL'}],
        'interventions':[{'name':name,'type':kind,'armGroupLabels':['A']} for name,kind in interventions]}}}


class UniverseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.state=Path(self.temp.name)
        self.radar=Radar(Orchestrator(state=self.state));self.radar.bootstrap()
        studies=[study('NCT12345678',[('Drug Q12','DRUG'),('Placebo','DRUG'),('Radiotherapy','RADIATION'),('68Ga-PSMA-11','DRUG'),('PSMA-177','RADIATION'),('Drug Q12 + Drug B','DRUG')]),
                 study('NCT12345679',[('Drug Q123','DRUG')]),
                 study('NCT12345680',[('Diagnostic drug','DRUG')],purpose='DIAGNOSTIC'),
                 study('NCT12345681',[('Other disease drug','DRUG')],condition='Diabetes')]
        self.radar.engine.transport.get=lambda *args:({'studies':studies,'totalCount':4},{'sha256':'fixture'})
        self.discovery=Discovery(self.radar);self.discovery.refresh(1)
    def tearDown(self):self.temp.cleanup()
    def test_scope_and_combination_are_not_molecules(self):
        u=registry_universe(self.radar);rows={x['name']:x for x in u['rows']}
        self.assertIn('Drug Q12',rows);self.assertIn('PSMA-177',rows)
        for name in ['Placebo','Radiotherapy','68Ga-PSMA-11','Diagnostic drug','Other disease drug']:self.assertNotIn(name,rows)
        self.assertEqual(rows['Drug Q12 + Drug B']['review_status'],'combination_review')
        with self.assertRaises(ValueError):add_dossier(self.radar,rows['Drug Q12 + Drug B']['id'])
        self.assertEqual(u['status']['loaded'],4)
        self.assertFalse(u['status']['has_more'])
    def test_new_dossier_flows_into_economics_and_matches_exact_intervention(self):
        row=next(x for x in registry_universe(self.radar)['rows'] if x['name']=='Drug Q12')
        created=add_dossier(self.radar,row['id']);cid=created['candidate_id']
        records=self.radar.candidate(cid)['records']
        self.assertEqual({x['identifiers'][0] for x in records},{'trial:NCT12345678'})
        self.assertEqual(add_dossier(self.radar,row['id'])['candidate_id'],cid)
        portfolio=portfolio_report(self.state)
        self.assertEqual(len(portfolio['rows']),4)
        save_inputs(self.state,cid,{'price_unit_gross':123000,'units_per_course':2})
        economic=next(x for x in portfolio_report(self.state)['rows'] if x['id']==cid)
        self.assertEqual(economic['result']['price_course'],246000)
        self.assertIn('стартовый шаблон',economic['basis'])
        self.assertIsNone(self.radar.candidate(cid)['score']['score'])
        from molsearch.comparison import build_comparison, comparison_html
        comparison=build_comparison(self.radar)
        self.assertIn(cid,{r['id'] for r in comparison['rows']})
        self.assertIn('Drug Q12',comparison_html(comparison))
    def test_bounded_refresh_and_failure_preserves_registry(self):
        for invalid in [0,11,True,'3']:
            with self.assertRaises(ValueError):self.discovery.refresh(invalid)
        old={x['name'] for x in registry_universe(self.radar)['rows']}
        def fail(*args):raise TimeoutError('fixture timeout')
        self.radar.engine.transport.get=fail;self.discovery.refresh(1)
        u=registry_universe(self.radar)
        self.assertEqual(u['status']['status'],'error')
        self.assertEqual({x['name'] for x in u['rows']},old)
