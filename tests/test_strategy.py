import copy
import tempfile
import unittest
from molsearch import Orchestrator
from molsearch.radar import Radar
from molsearch.comparison import build_comparison, comparison_html
from molsearch.strategy import strategy_analysis


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.radar = Radar(Orchestrator(state=self.temp.name))
        self.radar.bootstrap()

    def test_business_actions_differ_without_overwriting_gates(self):
        report = build_comparison(self.radar)
        rows = {r['id']:r for r in report['rows']}
        self.assertEqual(rows['rezvilutamide']['business']['priority'],1)
        self.assertEqual(rows['pluvicto']['business']['priority'],2)
        self.assertEqual(rows['pasritamig']['business']['priority'],3)
        self.assertEqual(len({r['business']['action'] for r in rows.values()}),3)
        self.assertTrue(all(r['action']=='Наблюдать' for r in rows.values()))
        for r in rows.values():
            self.assertEqual(self.radar.candidate(r['id'])['score']['gates']['rights'],'unknown')
            self.assertGreaterEqual(len(r['business']['economic_risks']),3)

    def test_source_refs_resolve_and_competition_is_qualified(self):
        report = build_comparison(self.radar)
        a=report['strategy']
        for row in report['rows']:
            ids=row['business']['sources'] + [sid for c in row['competitors'] for sid in c['sources']]
            self.assertTrue(all(sid in a['sources'] for sid in ids))
            self.assertTrue(all(a['sources'][sid]['url'].startswith('https://') for sid in ids))
        generic=next(c for c in a['competitors'] if c['id']=='abiraterone')
        self.assertIn('mCRPC',generic['evidence'])
        self.assertIn('не подтверждает автоматически',generic['evidence'])
        pipeline=next(c for c in a['competitors'] if c['id']=='tce')
        self.assertIn('не подтверждённый рыночный продукт',pipeline['evidence'])

    def test_missing_clinical_extraction_cannot_keep_product_priority(self):
        row=copy.deepcopy(build_comparison(self.radar)['rows'][0])
        row['studies']=[]
        strategy_analysis([row])
        self.assertIsNone(row['business']['priority'])
        self.assertEqual(row['business']['action'],'Проверить доказательства')

    def test_standalone_report_contains_economics_and_competition(self):
        report=build_comparison(self.radar)
        html=comparison_html(report)
        for value in ['Проверить лицензию и экономику','Оценить PSMA-партнёрство','Отслеживать III фазу','Безубыточное','Стресс-сценарии','Канонфарма','Xaluritamig','Условие продолжения']:
            self.assertIn(value,html)
        self.assertIn('не прогноз',html)
        self.assertIn('NPV',html)
