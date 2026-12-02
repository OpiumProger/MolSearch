import copy
import json
import tempfile
import unittest
from pathlib import Path
from pypdf import PdfReader
from molsearch.core import Orchestrator, now
from molsearch.radar import Radar
from molsearch.universe import Discovery
from molsearch.research import Research
from molsearch.all_radar import clean_name, category, result_role, canonical_groups, prostate_scope
from molsearch.all_radar import evaluate,summarize_safety
from test_research import clinical_fixture


class AllRadarTests(unittest.TestCase):
    def test_dose_variants_are_names_not_distinct_molecules(self):
        self.assertEqual(clean_name('JNJ-101556143 Formulation 2'),'JNJ-101556143')
        self.assertEqual(clean_name('Tulmimetostat DL2 QD'),'Tulmimetostat')
        self.assertEqual(category('Enzalutamide capsule and Talazoparib capsule'),'combination')
        self.assertEqual(category('Fludrocortisone acetate'),'reference')
        self.assertEqual(category('Focal Cryoablation'),'procedure')

    def test_background_component_is_not_the_randomized_treatment_effect(self):
        from molsearch.research import extract_trial
        source=clinical_fixture();module=source['protocolSection']['armsInterventionsModule']
        module['armGroups'].append({'label':'Control','type':'PLACEBO_COMPARATOR'})
        trial=extract_trial(source,{})
        self.assertEqual(result_role(trial,{'Drug Q1'})[0],'experimental')
        module['interventions'][0]['armGroupLabels'].append('Control')
        self.assertEqual(result_role(extract_trial(source,{}),{'Drug Q1'})[0],'background')

    def test_other_cancers_and_basket_trials_are_not_prostate_rcts(self):
        self.assertEqual(prostate_scope({'conditions':['Breast Cancer']}),'other_indication')
        self.assertEqual(prostate_scope({'conditions':['Prostate Cancer','Solid Tumors']}),'mixed_cancer')
        self.assertEqual(prostate_scope({'conditions':['Metastatic Castration Resistant Prostate Cancer']}),'prostate')
        self.assertEqual(prostate_scope({'conditions':['mCRPC']}),'prostate')

    def test_history_does_not_treat_coverage_as_another_job(self):
        with tempfile.TemporaryDirectory() as folder:
            radar=Radar(Orchestrator(state=Path(folder)));service=Research(radar)
            report={'job_id':'a'*32,'status':'completed','mode':'all'};service.persist(report)
            (Path(folder)/'research'/('a'*32+'-coverage.json')).write_text('{"rows":[]}',encoding='utf-8')
            self.assertEqual(len(service.history()),1)

    def test_reviewed_randomized_phase1_does_not_become_phase3_evidence(self):
        from molsearch.research import extract_trial
        source=clinical_fixture();source.pop('resultsSection');t=extract_trial(source,{})
        g={'name':'Novel','id':'g','aliases':{'Novel'},'candidate_ids':set(),'trials':{'NCT12345678'},'types':{'DRUG'},'category':'candidate','phases':{'PHASE3'},'roles':{'EXPERIMENTAL'}}
        context={'aliases':['Novel'],'randomized_early':True,'route':'oral','sources':[{'label':'Primary poster','url':'https://example.org/poster'}]}
        result=evaluate(g,{'NCT12345678':t},[],[],[],[context])
        self.assertTrue(result['clinical_available'])
        self.assertFalse(result['randomized_results'])
        self.assertEqual(result['decision'],'Резерв с клиническим сигналом')

    def test_safety_prefers_main_cohort_and_control_over_dose_finding(self):
        from molsearch.research import extract_trial
        t=extract_trial(clinical_fixture(),{})
        t['safety']=[{'title':'Part 1 Dose escalation','seriousNumAffected':6,'seriousNumAtRisk':13},
                     {'title':'Part 2 Treatment','seriousNumAffected':100,'seriousNumAtRisk':400},
                     {'title':'Part 2 Placebo','seriousNumAffected':80,'seriousNumAtRisk':400}]
        text=summarize_safety([t],[])
        self.assertIn('100/400',text);self.assertIn('80/400',text);self.assertNotIn('6/13',text)

    def test_all_input_names_are_audited_before_top10_is_selected(self):
        with tempfile.TemporaryDirectory() as folder:
            state=Path(folder);radar=Radar(Orchestrator(state=state));radar.bootstrap();studies=[]
            for i in range(16):
                s=clinical_fixture();s['protocolSection']['identificationModule']['nctId']='NCT'+str(12340000+i)
                s['protocolSection']['armsInterventionsModule']['interventions'][0]['name']='Novel'+str(i)
                studies.append(s)
            def source(url,params=None,expected=True):
                if 'esearch.fcgi' in url:return {'esearchresult':{'idlist':[]}},{'sha256':'fixture'}
                if params and params.get('filter.ids'):
                    ids=set(params['filter.ids'].split(','));items=[s for s in studies if s['protocolSection']['identificationModule']['nctId'] in ids]
                else:items=studies
                return {'studies':items,'totalCount':len(items)},{'sha256':'fixture','retrieved_at':now()}
            radar.engine.transport.get=source;Discovery(radar).refresh(1)
            report={'job_id':'f'*32,'mode':'all','condition':'prostate cancer','molecule':'','maximum':10,'created_at':now(),'rows':[]}
            Research(radar).run(report)
            self.assertEqual(report['status'],'completed',report.get('error'))
            self.assertEqual(report['coverage']['input_names'],16)
            self.assertEqual(report['coverage']['audited_names'],16)
            self.assertEqual(len(report['rows']),10)
            audit=json.loads((state/'research'/('f'*32+'-coverage.json')).read_text('utf-8'))
            self.assertEqual({r['input_name'] for r in audit['rows']},{'Novel'+str(i) for i in range(16)})
            self.assertEqual(sum(r['top10_rank'] is not None for r in audit['rows']),len([r for r in report['rows'] if r['name'].startswith('Novel')]))
            reader=PdfReader(state/'research'/('f'*32+'.pdf'))
            self.assertIn('Топ-10',''.join(p.extract_text() for p in reader.pages))
