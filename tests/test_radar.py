import copy
import json
import tempfile
import unittest
from pathlib import Path

from molsearch import Orchestrator
from molsearch.radar import Radar, calculate_market, compare_cohorts, normalize, score_assessment


class MarketTests(unittest.TestCase):
    def test_case_numbers_exactly_reproduced(self):
        result = calculate_market({})
        self.assertEqual(result["totals"]["new_patients"], 120)
        self.assertEqual(result["totals"]["packs"], 720)
        self.assertEqual(result["totals"]["revenue"], 28800000)

    def test_uniform_first_year_does_not_charge_future_months(self):
        result = calculate_market({"distribution": "uniform"})
        self.assertEqual(result["totals"]["new_patients"], 120)
        self.assertEqual(result["totals"]["packs"], 570)
        self.assertEqual(result["totals"]["revenue"], 22800000)

    def test_launch_delay_and_partial_year(self):
        future = calculate_market({"launch_year": 2028})
        self.assertEqual(future["totals"]["revenue"], 0)
        july = calculate_market({"distribution": "uniform", "launch_month": 7})
        self.assertEqual(july["totals"]["new_patients"], 60)
        self.assertEqual(july["totals"]["packs"], 210)

    def test_continuing_patients_not_multiplied_by_access_again(self):
        result = calculate_market({"annual_patients": 0, "continuing_patients": 20, "continuing_months_remaining": 3})
        self.assertEqual(result["totals"]["packs"], 60)
        self.assertEqual(result["totals"]["unique_treated_patients"], 20)

    def test_invalid_inputs(self):
        for value in [{"access": 1.1}, {"net_price": float("nan")}, {"net_price": -1}, {"duration_months": 1.5},
                      {"launch_month": 0}, {"continuing_patients": 10, "launch_year": 2028}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                calculate_market(value)


class ScoringTests(unittest.TestCase):
    def test_unknown_is_an_interval_not_zero(self):
        result = score_assessment({}, set())
        self.assertIsNone(result["score"])
        self.assertEqual(result["score_interval"], [0, 100])
        self.assertEqual(result["effective_action"], "watch")

    def test_recommendation_cannot_bypass_gates(self):
        assessment = {"action": "license", "ratings": {key: {"value": 4, "rationale": "expert", "evidence_ids": ["a"]}
                                                         for key in ["clinical", "competition", "russian_practice", "feasibility", "economics"]}}
        score = score_assessment(assessment, {"a"})
        self.assertEqual(score["score"], 100)
        self.assertEqual(score["effective_action"], "watch")
        assessment["gates"] = {key: {"status": "pass", "rationale": "expert", "evidence_ids": ["a"]}
                               for key in ["cohort", "clinical", "rights", "technology", "russian_access"]}
        self.assertEqual(score_assessment(assessment, {"a"})["effective_action"], "license")

    def test_unreferenced_rating_rejected(self):
        with self.assertRaises(ValueError):
            score_assessment({"ratings": {"clinical": {"value": 4, "rationale": "none", "evidence_ids": ["missing"]}}}, {"known"})

    def test_cohorts_with_missing_fields_are_not_comparable(self):
        self.assertFalse(compare_cohorts({"population": "mCRPC"}, {"population": "mCRPC"})["quantitative_comparison_allowed"])
        self.assertFalse(compare_cohorts({"population": "mCRPC"}, {"population": "mHSPC"})["quantitative_comparison_allowed"])


class RadarTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.engine = Orchestrator(state=self.temp.name)
        self.radar = Radar(self.engine)
        self.radar.bootstrap()

    def test_three_dossiers_and_distinct_denominators(self):
        d = self.radar.dashboard()
        self.assertEqual(len(d["candidates"]), 3)
        pas = self.radar.candidate("pasritamig")
        obs = next(r["raw"]["observation"] for r in pas["records"] if r["source_id"] == "pmc")
        self.assertEqual((obs["treated_total"], obs["safety_rp2d_n"], obs["psa50"]["n"], obs["confirmed_psa50"]["n"]), (174, 45, 33, 33))
        self.assertTrue(all(c["status"] == "archive_supported" for c in pas["claims"]))
        trial_ids = [e["id"] for e in pas["entities"] if e["kind"] == "trial"]
        self.assertIn("trial:NCT04898634", trial_ids)
        self.assertIn("trial:JRCT2031250582", trial_ids)

    def test_bootstrap_is_idempotent(self):
        before = len(self.radar.records())
        self.radar.bootstrap()
        self.assertEqual(len(self.radar.records()), before)
        self.assertEqual(len(self.radar.snapshots()), 2)

    def test_identifier_deduplication_only(self):
        records = [
            {"identifiers": ["doi:abc", "pmid:123"], "kind": "publication", "fields": {}, "title": "A", "record_id": "1", "snapshot_id": "s", "molecules": [], "source_id": "pubmed"},
            {"identifiers": ["pmid:123"], "kind": "publication", "fields": {}, "title": "Different title", "record_id": "2", "snapshot_id": "s", "molecules": [], "source_id": "epmc"},
        ]
        self.assertEqual(len(Radar.entities(records)), 1)
        trial_a = {**records[0], "identifiers": ["trial:NCT00000001"], "kind": "trial", "molecules": ["same-drug"]}
        trial_b = {**records[1], "identifiers": ["trial:JRCT999"], "kind": "trial", "molecules": ["same-drug"]}
        self.assertEqual(len(Radar.entities([trial_a, trial_b])), 2)

    def test_fda_event_deduplicated_across_sources(self):
        events = self.radar.events("2025-03-28", "2025-03-28", candidate_id="pluvicto")["events"]
        regulatory = [e for e in events if e["type"] == "regulatory_event"]
        self.assertEqual(len(regulatory), 1)
        self.assertEqual(set(regulatory[0]["sources"]), {"openfda", "fda-oncology"})

    def test_nmpa_does_not_fabricate_decision_date(self):
        events = self.radar.events("2022-06-29", "2022-06-29", candidate_id="rezvilutamide")["events"]
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0]["event_date"])
        self.assertEqual(events[0]["date_basis"], "publication_date")

    def test_snapshot_diff_does_not_invent_withdrawals(self):
        report = self.engine.run("snapshot", ["ctgov-study"])
        report["run_id"] = "next"
        self.radar.ingest(report)
        diff = self.radar.compare("archive-2026-11-26", "next")
        self.assertGreater(len(diff["not_observed"]), 0)
        self.assertEqual(diff["changed"], [])
        self.assertIn("не означает", diff["not_observed"][0]["interpretation"])

    def test_market_and_assessment_persist_with_audit(self):
        self.radar.save_market("pasritamig", {"net_price": 100})
        self.radar.save_assessment("pasritamig", {"action": "watch", "reason": "Early data", "risk": "No rights", "trigger": "Phase 3"})
        other = Radar(self.engine)
        self.assertEqual(other.candidate("pasritamig")["market"]["base"]["inputs"]["net_price"], 100)
        self.assertEqual(other.candidate("pasritamig")["assessment"]["trigger"], "Phase 3")
        self.assertEqual(other.dashboard()["audit"][0]["action"], "assessment_saved")

    def test_out_of_scope_controls_excluded(self):
        dashboard = self.radar.dashboard()
        self.assertEqual(dashboard["stats"]["out_of_scope_entities"], 2)
        self.assertEqual(sum(r["status"] == "out_of_scope" for r in dashboard["screening"]), 2)
        self.assertFalse(any("Diagnosis and Treatment" in e["title"] for e in self.radar.events()["events"]))

    def test_new_candidate_from_screening_and_manual_evidence(self):
        record = next(r for r in self.radar.records() if r["kind"] == "trial" and r["source_id"] == "ctgov-search")
        created = self.radar.create_candidate("Test treatment", "Development-99", record["record_id"], "Identity checked against intervention module")
        cid = created["candidate_id"]
        self.assertEqual(self.radar.candidate(cid)["score"]["effective_action"], "watch")
        self.assertTrue(self.radar.candidate(cid)["records"])
        result = self.radar.import_manual(cid, "epo", "https://www.epo.org/example", {"rights_status": "unknown"}, "Manual review, rights not established")
        candidate = self.radar.candidate(cid)
        manual = [r for r in candidate["records"] if r["origin"] == "manual"]
        self.assertEqual(len(manual), 1)
        self.assertEqual(manual[0]["raw"]["verification"], "expert_supplied_not_independently_verified")
        self.assertEqual(candidate["score"]["gates"]["rights"], "unknown")
        evidence = manual[0]["evidence"][0]
        import hashlib
        self.assertEqual(hashlib.sha256((Path(self.temp.name)/evidence["raw_file"]).read_bytes()).hexdigest(), evidence["sha256"])

    def test_wrong_indication_cannot_be_promoted(self):
        record = next(r for r in self.radar.records() if r["source_id"] == "cde-trials")
        with self.assertRaises(ValueError):
            self.radar.create_candidate("Wrong indication", "", record["record_id"], "test")


if __name__ == "__main__":
    unittest.main()
