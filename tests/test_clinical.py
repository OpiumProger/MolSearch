import copy
import hashlib
import json
import tempfile
import unittest
from molsearch import Orchestrator
from molsearch.radar import Radar
from molsearch.comparison import build_comparison, comparison_html


class ClinicalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.radar = Radar(Orchestrator(state=self.temp.name))
        self.radar.bootstrap()

    def test_all_studies_bound_only_to_their_product(self):
        report = build_comparison(self.radar)
        products = {r['id']: {s['id'] for s in r['studies']} for r in report['rows']}
        self.assertEqual(products['pluvicto'], {'psmafore', 'vision', 'psmaddition'})
        self.assertEqual(products['rezvilutamide'], {'chart'})
        self.assertEqual(products['pasritamig'], {'pasritamig-phase1'})

    def test_extracts_are_hashed_and_import_is_idempotent(self):
        records = [r for r in self.radar.records() if r['origin']=='curated_clinical']
        self.assertEqual(len(records), 5)
        for record in records:
            evidence = record['evidence'][0]
            raw = (self.radar.engine.state / evidence['raw_file']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), evidence['sha256'])
        before = len(self.radar.records())
        self.radar.bootstrap()
        self.assertEqual(len(self.radar.records()), before)

    def test_pluvicto_trial_changes_population_and_results_together(self):
        row = next(r for r in build_comparison(self.radar, 'psmaddition')['rows'] if r['id']=='pluvicto')
        self.assertEqual(row['cohort_group'], 'mHSPC')
        self.assertEqual(row['cohort']['comparator'], 'ADT + ARPI')
        self.assertIn('0,72', row['clinical']['headline'])
        self.assertIsNone(row['safety']['grade']['n'])
        row = next(r for r in build_comparison(self.radar, 'vision')['rows'] if r['id']=='pluvicto')
        self.assertEqual(row['safety']['grade']['n'], [529,205])
        study = next(s for s in row['studies'] if s['id']=='vision')
        self.assertEqual(study['effects'][1]['ci_level'], 99.2)

    def test_no_mix_of_analysis_dates_or_adverse_event_definitions(self):
        rows = {r['id']:r for r in build_comparison(self.radar)['rows']}
        psma = rows['pluvicto']['studies'][0]
        self.assertEqual(psma['id'], 'psmafore')
        self.assertEqual([e['cutoff'] for e in psma['effects']], ['2022-10-02','2024-02-27','2025-01-01'])
        chart = rows['rezvilutamide']['studies'][0]
        self.assertEqual(chart['effects'][2]['median_months'], [78.8,44.8])
        self.assertIsNone(chart['safety']['grade'])
        self.assertEqual(chart['safety']['serious']['n'], [323,324])
        self.assertEqual(chart['safety']['cutoff'], '2022-02-28')

    def test_printed_report_has_safety_and_all_source_links(self):
        html = comparison_html(build_comparison(self.radar))
        for text in ['PSMAfore','VISION','PSMAddition','CHART','Безопасность','78,8','27,9%', 'Серьёзные']:
            self.assertIn(text,html)
        self.assertNotIn('Численный эффект не извлечён',html)
        self.assertNotIn('Клинические результаты не собраны',html)
