import json
import tempfile
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from molsearch import Orchestrator
from molsearch.core import Transport


class FakeTransport:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, params=None, json_expected=True):
        self.calls.append((url, params))
        value = next(self.responses)
        if isinstance(value, Exception):
            raise value
        return value, {"url": url, "sha256": "test", "cached": False}


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.engine = Orchestrator(state=self.temp.name)

    def test_archive_all_checksums_and_manual_statuses(self):
        report = self.engine.run("snapshot")
        self.assertEqual(report["summary"], {"snapshot": 50})
        self.assertEqual(len(self.engine.catalog()), 50)

    def test_manual_access_does_not_execute_template(self):
        self.engine.transport = FakeTransport([])
        report = self.engine.run("search", ["epo", "ctis", "grls"], "pasritamig")
        self.assertEqual(report["results"][0]["status"], "access_required")
        self.assertEqual(report["results"][1]["query"], "pasritamig")
        self.assertEqual(self.engine.transport.calls, [])

    def test_paging_and_limit_metadata(self):
        self.engine.transport = FakeTransport([
            {"studies": [{"protocolSection": {"identificationModule": {"nctId": "NCT1"}}}],
             "totalCount": 3, "nextPageToken": "next"},
            {"studies": [{"protocolSection": {"identificationModule": {"nctId": "NCT2"}}}],
             "totalCount": 3, "nextPageToken": "third"}])
        result = self.engine.run("search", ["ctgov-search"], "drug", limit=1, pages=2)["results"][0]
        self.assertEqual(result["returned"], 2)
        self.assertTrue(result["has_more"])
        self.assertEqual(self.engine.transport.calls[1][1]["pageToken"], "next")

    def test_one_source_failure_does_not_cancel_batch(self):
        def search(sid, *args):
            if sid == "pubmed":
                raise RuntimeError("unavailable")
            return {"source_id": sid, "status": "ok"}
        with patch.object(self.engine, "search", side_effect=search):
            result = self.engine.run("search", ["pubmed", "europe-pmc"], "drug")
        self.assertEqual(result["summary"], {"error": 1, "ok": 1})

    def test_pubmed_summary(self):
        self.engine.transport = FakeTransport([
            {"esearchresult": {"idlist": ["123"], "count": "1"}},
            {"result": {"123": {"title": "Paper", "uid": "123"}}}])
        result = self.engine.run("search", ["pubmed"], "drug")["results"][0]
        self.assertEqual(result["records"][0]["title"], "Paper")
        self.assertEqual(len(result["evidence"]), 2)

    def test_unknown_source_and_empty_query_rejected(self):
        with self.assertRaises(ValueError):
            self.engine.run("snapshot", ["typo"])
        with self.assertRaises(ValueError):
            self.engine.run("search", query=" ")

    def test_unexpected_schema_is_an_error(self):
        self.engine.transport = FakeTransport([{"message": "not a results response"}])
        report = self.engine.run("search", ["openalex"], "drug")
        self.assertEqual(report["summary"], {"error": 1})

    def test_windows_cli_utf8_redirect(self):
        import os
        result = subprocess.run([sys.executable, "-m", "molsearch", "sources"],
                                capture_output=True, env={**os.environ, "PYTHONIOENCODING": "cp1251"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(json.loads(result.stdout.decode("utf-8"))), 50)

    def test_no_matches_openfda(self):
        self.engine.transport = FakeTransport([RuntimeError("HTTP 404 from api.fda.gov")])
        result = self.engine.run("search", ["openfda"], "xyz")["results"][0]
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["records"], [])

    def test_date_filters_are_sent_to_source(self):
        self.engine.transport = FakeTransport([{"studies": []}])
        self.engine.run("search", ["ctgov-search"], "drug", since="2025-01-01", until="2025-12-31")
        self.assertEqual(self.engine.transport.calls[0][1]["filter.advanced"], "AREA[LastUpdatePostDate]RANGE[2025-01-01, 2025-12-31]")
        with self.assertRaises(ValueError):
            self.engine.run("search", ["pubmed"], "drug", since="2025-01-01")

    def test_cache_raw_integrity_and_secret_redaction(self):
        class Response:
            headers = {"Content-Type": "application/json"}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, size):
                return b'{"results": []}'
        transport = Transport(self.temp.name)
        with patch.dict("os.environ", {"OPENALEX_API_KEY": "private-token"}), patch(
                "molsearch.core.urlopen", return_value=Response()) as opener:
            _, evidence = transport.get("https://api.openalex.org/works", {"search": "test"})
            _, cached = transport.get("https://api.openalex.org/works", {"search": "test"})
        self.assertEqual(opener.call_count, 1)
        self.assertTrue(cached["cached"])
        self.assertNotIn("private-token", json.dumps(evidence))
        raw_path = Path(self.temp.name) / evidence["raw_file"]
        raw_path.write_bytes(b'corrupted')
        with patch("molsearch.core.urlopen", return_value=Response()) as opener:
            transport.get("https://api.openalex.org/works", {"search": "test"})
        self.assertEqual(opener.call_count, 1)

    def test_retries_only_transient_http(self):
        from urllib.error import HTTPError
        transport = Transport(self.temp.name, retries=1)
        with patch("molsearch.core.urlopen", side_effect=HTTPError("url", 503, "err", {}, None)) as call, patch("molsearch.core.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
                transport.get("https://example.org/")
        self.assertEqual(call.call_count, 2)


if __name__ == "__main__":
    unittest.main()
