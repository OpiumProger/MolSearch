import copy
import json
import tempfile
import unittest
from pathlib import Path
from pypdf import PdfReader
from molsearch.core import Orchestrator, now
from molsearch.radar import Radar
from molsearch.universe import Discovery
from molsearch.research import Research, extract_trial, shortlist, primary_hr_signal, validate_request, intervention_match


def clinical_fixture():
    return {'protocolSection':{'identificationModule':{'nctId':'NCT12345678','briefTitle':'Drug Q1 versus placebo'},
      'conditionsModule':{'conditions':['Prostate Cancer']},
      'designModule':{'studyType':'INTERVENTIONAL','phases':['PHASE3'],'designInfo':{'allocation':'RANDOMIZED','primaryPurpose':'TREATMENT'}},
      'statusModule':{'overallStatus':'COMPLETED','resultsFirstPostDateStruct':{'date':'2026-11-01'}},
      'armsInterventionsModule':{'armGroups':[{'label':'Treatment','type':'EXPERIMENTAL'}],
          'interventions':[{'name':'Drug Q1','type':'DRUG','armGroupLabels':['Treatment'],'description':'Oral tablet'}]}},
      'resultsSection':{'outcomeMeasuresModule':{'outcomeMeasures':[{'type':'PRIMARY','title':'Overall Survival','reportingStatus':'POSTED','paramType':'MEDIAN','unitOfMeasure':'Months','timeFrame':'24 months',
          'groups':[{'id':'OG1','title':'Drug Q1'},{'id':'OG2','title':'Placebo'}],
          'denoms':[{'units':'Participants','counts':[{'groupId':'OG1','value':'10'},{'groupId':'OG2','value':'10'}]}],
          'classes':[{'categories':[{'measurements':[{'groupId':'OG1','value':'20'},{'groupId':'OG2','value':'15'}]}]}],
          'analyses':[{'paramType':'Hazard Ratio (HR)','paramValue':'0.7','ciLowerLimit':'0.4','ciUpperLimit':'0.9','nonInferiorityType':'SUPERIORITY'}]}]},
        'adverseEventsModule':{'timeFrame':'24 months','eventGroups':[{'id':'EG1','title':'Drug Q1','seriousNumAffected':0,'seriousNumAtRisk':10,'deathsNumAffected':0,'deathsNumAtRisk':10}]}}}


class ResearchTests(unittest.TestCase):
    def test_structured_names_allow_brand_annotations_not_partial_drug_codes(self):
        self.assertTrue(intervention_match([{'name':'Darolutamide (Nubeqa, BAY1841788)'}],['darolutamide']))
        self.assertTrue(intervention_match([{'name':'BAY1841788 / darolutamide (ODM-201)'}],['darolutamide']))
        self.assertFalse(intervention_match([{'name':'Drug Q123'}],['Drug Q12']))
        self.assertFalse(intervention_match([{'name':'Different drug','description':'Compare to Drug Q12'}],['Drug Q12']))
    def test_preserves_denominators_zero_safety_and_provenance(self):
        trial=extract_trial(clinical_fixture(),{'sha256':'fixture','study_pointer':'/studies/2'})
        self.assertEqual(trial['safety'][0]['seriousNumAffected'],0)
        self.assertEqual(trial['outcomes'][0]['values'][0]['denominators'][0]['value'],'10')
        self.assertEqual(trial['outcomes'][0]['pointer'],'/studies/2/resultsSection/outcomeMeasuresModule/outcomeMeasures/0')
        self.assertIn('не НЯ ≥3',trial['safety_note'])

    def test_does_not_count_unavailable_numbers_as_efficacy(self):
        study=clinical_fixture();o=study['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][0]
        o['analyses']=[]
        for m in o['classes'][0]['categories'][0]['measurements']:m['value']='NA'
        self.assertEqual(extract_trial(study,{})['efficacy_count'],0)

    def test_primary_os_abbreviation_is_not_hidden_below_secondary_pain(self):
        study=clinical_fixture();o=study['resultsSection']['outcomeMeasuresModule']['outcomeMeasures'][0]
        o['title']='OS From Randomization Until Death - Month'
        secondary=copy.deepcopy(o);secondary.update(type='SECONDARY',title='Time to Pain Progression')
        study['resultsSection']['outcomeMeasuresModule']['outcomeMeasures']=[secondary,o]
        trial=extract_trial(study,{})
        self.assertEqual(trial['outcomes'][0]['title'],'OS From Randomization Until Death - Month')
        self.assertEqual(trial['efficacy_count'],2)

    def test_null_hr_interval_is_flagged_but_not_noninferiority(self):
        trial=extract_trial(clinical_fixture(),{})
        self.assertEqual(primary_hr_signal([trial])['status'],'direction_review')
        a=trial['outcomes'][0]['analyses'][0];a['ciUpperLimit']='1.2'
        self.assertEqual(primary_hr_signal([trial])['status'],'not_demonstrated')
        a['nonInferiorityType']='NON_INFERIORITY'
        self.assertEqual(primary_hr_signal([trial])['status'],'unknown')

    def test_shortlist_filters_background_combinations_and_reference_only(self):
        row={'name':'Drug Q1','id':'one','candidate_ids':[],'roles':['EXPERIMENTAL'],'phases':['PHASE3'],'statuses':['RECRUITING'],'trial_count':3,'combination':False}
        rows=[row,{**row,'id':'two','name':'Leuprolide Acetate'}, {**row,'id':'three','combination':True},
              {**row,'id':'four','name':'Reference','roles':['ACTIVE_COMPARATOR']},{**row,'id':'five','name':'Phase1','phases':['PHASE1']}]
        self.assertEqual([x['name'] for x in shortlist({'rows':rows})],['Drug Q1'])

    def test_automatic_pipeline_adds_dossier_and_builds_readable_pdf(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory);radar=Radar(Orchestrator(state=state));radar.bootstrap()
            def source(url,params=None):
                if 'europepmc' in url:return {'resultList':{'result':[]}}, {'sha256':'publication-fixture'}
                return {'studies':[clinical_fixture()],'totalCount':1},{'sha256':'trial-fixture','retrieved_at':now()}
            radar.engine.transport.get=source;Discovery(radar).refresh(1)
            service=Research(radar);report={'job_id':'a'*32,'mode':'radar','molecule':'','condition':'prostate cancer','maximum':1,'created_at':now(),'rows':[]}
            service.run(report)
            self.assertEqual(report['status'],'completed',report.get('error'))
            self.assertTrue(report['rows'][0]['candidate_id'])
            self.assertTrue(report['rows'][0]['clinical_available']);self.assertTrue(report['rows'][0]['safety_available'])
            pdf=state/'research'/('a'*32+'.pdf');self.assertEqual(pdf.read_bytes()[:5],b'%PDF-')
            reader=PdfReader(pdf);text='\n'.join(p.extract_text() for p in reader.pages)
            self.assertIn('Изварино',text);self.assertIn('0/10',text);self.assertIn('NCT12345678',text)
            self.assertIn('ДИ',text)
            from molsearch.comparison import build_comparison
            row=next(r for r in build_comparison(radar)['rows'] if r['id']==report['rows'][0]['candidate_id'])
            self.assertIn('Overall Survival',row['clinical']['headline'])
            self.assertEqual(row['clinical']['value'],20)

    def test_custom_query_validation_and_job_paths(self):
        for args in [('custom','x','',6),('radar','','',True),('bad','','',6),('custom','Drug Q1',None,6),('radar','','',13)]:
            with self.assertRaises(ValueError):validate_request(*args)
        validate_request('custom','Drug Q1','',6)
        with tempfile.TemporaryDirectory() as directory:
            service=Research(Radar(Orchestrator(state=Path(directory))))
            with self.assertRaises(ValueError):service.read('../../etc/passwd')
