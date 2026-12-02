import tempfile
import unittest
from pathlib import Path
from molsearch.economics import calculate, load_economics
from molsearch.portfolio import compute, portfolio_report, save_inputs


class PortfolioTests(unittest.TestCase):
    def test_rezvilutamide_matches_existing_engine(self):
        r=compute('rezvilutamide');base=calculate()
        self.assertEqual(r['project']['npv'],base['project']['npv'])
        self.assertEqual(r['price_course'],300000)
        self.assertNotIn('course_days',r)

    def test_pluvicto_includes_logistics_per_administration(self):
        r=compute('pluvicto',{'launch_delay_years':0,'horizon_years':5})
        self.assertEqual(r['price_course'],6000000)
        expected=(1000000/1.1*.85*.9-400000-100000)*6
        self.assertAlmostEqual(r['contribution_course'],expected)
        without=compute('pluvicto',{'logistics_cost_unit':0,'launch_delay_years':0,'horizon_years':5})
        self.assertAlmostEqual(without['contribution_course']-r['contribution_course'],600000)

    def test_independent_scenarios_and_rez_legacy_sync(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)
            save_inputs(state,'pluvicto',{'price_unit_gross':900000})
            save_inputs(state,'pasritamig',{'price_unit_gross':170000})
            save_inputs(state,'rezvilutamide',{'price_unit_gross':60000})
            rows={r['id']:r for r in portfolio_report(state)['rows']}
            self.assertEqual(rows['pluvicto']['result']['inputs']['price_unit_gross'],900000)
            self.assertEqual(rows['pasritamig']['result']['inputs']['price_unit_gross'],170000)
            self.assertEqual(load_economics(state)['result']['inputs']['monthly_price_gross'],60000)
            self.assertEqual(len(rows['pasritamig']['scenarios']),3)
            self.assertIn('не клиническая',rows['pasritamig']['course'])

    def test_invalid_inputs_and_negative_logistics_rejected(self):
        for candidate,inputs in [('unknown',{}),('pluvicto',{'logistics_cost_unit':-1}),('pasritamig',{'units_per_course':1.5}),('pluvicto',{'price_unit_gross':float('nan')}),('pasritamig',{'unexpected':1}),('pluvicto',[]),('pluvicto',{'logistics_cost_unit':True})]:
            with self.assertRaises(ValueError):compute(candidate,inputs)
