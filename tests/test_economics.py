import hashlib
import math
import unittest
from molsearch.core import ROOT
from molsearch.economics import calculate, procurement_prices, economics_report, economics_html


class EconomicsTests(unittest.TestCase):
    def test_prices_use_contract_units_and_full_daily_dose(self):
        rows={r['inn']:r for r in procurement_prices()['records']}
        expected={'Абиратерон':60000,'Апалутамид':72494.4,'Даролутамид':126865.2,'Энзалутамид':180795.6}
        for name,amount in expected.items():
            r=rows[name]
            self.assertEqual(r['cost_30_days'],amount)
            self.assertAlmostEqual(r['cost_180_days'],amount*6)
            self.assertEqual(r['verification'],'eis_primary_specification')
            raw=(ROOT/r['raw_file']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),r['sha256'])
            self.assertIn('Цена за единицу',raw.decode('utf-8'))
        self.assertEqual(rows['Энзалутамид']['unit_price_rub'],1506.63)
        self.assertNotEqual(rows['Энзалутамид']['unit_price_rub'],rows['Энзалутамид']['notice_unit_price_rub'])

    def test_base_case_cashflows_and_channel_royalty_are_separate(self):
        r=calculate()
        net=50000/1.1*.85
        c=(net*.9-15000)*6
        annual=c*1000-40000000
        expected=-150000000+annual*.75*sum(1/1.2**y for y in range(1,6))
        self.assertAlmostEqual(r['unit']['contribution_course'],c)
        self.assertAlmostEqual(r['project']['npv'],expected)
        self.assertAlmostEqual(sum(x['pv'] for x in r['project']['cashflows']),expected)
        self.assertEqual(r['project']['operating_break_even_courses'],338)
        self.assertEqual(r['project']['npv_break_even_courses'],901)

    def test_price_and_volume_thresholds_are_true_break_even(self):
        r=calculate()
        threshold=r['project']['npv_min_month_price_gross']
        self.assertAlmostEqual(calculate({'monthly_price_gross':threshold})['project']['npv'],0,places=5)
        q=r['project']['npv_break_even_courses']
        self.assertGreaterEqual(calculate({'annual_courses':q})['project']['npv'],0)
        self.assertLess(calculate({'annual_courses':q-1})['project']['npv'],0)

    def test_zero_volume_no_fake_price_and_negative_margin_no_volume_solution(self):
        r=calculate({'annual_courses':0})
        self.assertIsNone(r['project']['npv_min_month_price_gross'])
        r=calculate({'monthly_price_gross':1000})
        self.assertLess(r['unit']['contribution_course'],0)
        self.assertIsNone(r['project']['npv_break_even_courses'])
        self.assertIsNone(r['project']['simple_payback_years'])

    def test_launch_delay_keeps_fixed_costs_and_reduces_npv(self):
        r=calculate({'launch_delay_years':1})
        self.assertEqual(r['project']['cashflows'][1]['cashflow'],-40000000)
        self.assertLess(r['project']['npv'],calculate()['project']['npv'])

    def test_separate_cost_and_investment_caps_match_zero_npv(self):
        r=calculate()['project']
        self.assertAlmostEqual(calculate({'variable_cost_month':r['max_variable_cost_month']})['project']['npv'],0,places=5)
        self.assertAlmostEqual(calculate({'initial_investment':r['max_initial_investment']})['project']['npv'],0,places=5)

    def test_invalid_inputs_rejected_and_zero_discount_supported(self):
        for changes in [{'annual_courses':-1},{'royalty_rate':1},{'channel_discount':1},{'course_months':1.5},{'horizon_years':0},{'launch_delay_years':5},{'variable_cost_month':True},{'fixed_cost_year':float('nan')},{'wat':1}]:
            with self.subTest(changes=changes),self.assertRaises(ValueError):calculate(changes)
        r=calculate({'discount_rate':0})
        self.assertAlmostEqual(r['project']['npv'],-150000000+5*r['annual']['operating_result']*.75)

    def test_printed_report_contains_inputs_prices_and_stresses(self):
        html=economics_html(economics_report())
        for value in ['1 506,63','Прадетро','901','Стартовые','Переменные','NPV','SHA-256','Цена −20%','налог упрощённо']:
            self.assertIn(value,html)
