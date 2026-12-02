import copy
import json
import tempfile
import unittest
from pathlib import Path
from molsearch.core import ROOT
from molsearch.procurement import dataset, parse_specification, Monitor
from molsearch.economics import economics_report, calculate


class ProcurementTests(unittest.TestCase):
    def test_all_primary_specifications_are_parsed(self):
        for row in dataset()['records']:
            values=parse_specification((ROOT/row['raw_file']).read_bytes(),row)
            self.assertEqual(values['unit_price_rub'],row['unit_price_rub'])
            self.assertEqual(values['quantity_units'],row['quantity_units'])

    def test_wrong_strength_and_ambiguous_rows_rejected(self):
        row=copy.deepcopy(dataset()['records'][0]);raw=(ROOT/row['raw_file']).read_bytes()
        row['strength_mg']=999
        with self.assertRaises(ValueError):parse_specification(raw,row)
        row=dataset()['records'][0]
        with self.assertRaises(ValueError):parse_specification(raw+raw,row)
        with self.assertRaises(ValueError):parse_specification(b'<html>captcha</html>',row)

    def test_refresh_keeps_previous_prices_on_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)
            raw_by_url={r['source_url']:(ROOT/r['raw_file']).read_bytes() for r in dataset()['records']}
            monitor=Monitor(state,lambda url:raw_by_url[url])
            self.assertEqual(monitor.refresh()['status'],'ok')
            prior=(state/'procurement-live.json').read_bytes()
            def fail(url):raise TimeoutError('timeout')
            monitor.fetcher=fail
            self.assertEqual(monitor.refresh()['status'],'error')
            self.assertEqual((state/'procurement-live.json').read_bytes(),prior)
            self.assertEqual(economics_report(state=state)['procurement']['records'][0]['cost_30_days'],60000)

    def test_automatic_scenarios_really_use_price_and_cost_ranges(self):
        report=economics_report();self.assertEqual(len(report['automatic_scenarios']),48)
        row=next(x for x in report['automatic_scenarios'] if x['competitor']=='Апалутамид' and x['discount']==.2 and x['cost_scenario']=='Базовые затраты')
        expected=calculate({'monthly_price_gross':72494.4*.8})
        self.assertEqual(row['npv_break_even_courses'],expected['project']['npv_break_even_courses'])
        self.assertAlmostEqual(row['npv'],expected['project']['npv'],places=5)
