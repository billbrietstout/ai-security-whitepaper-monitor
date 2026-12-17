import copy
from datetime import date
from email.message import Message
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import discover_arxiv as d


def entry(aid, title="Agent security", abstract="We evaluate prompt injection.", version=1,
          published="2026-09-01T12:00:00Z"):
    return f"""<entry><id>http://arxiv.org/abs/{aid}v{version}</id>
    <title>{escape(title)}</title><summary>{escape(abstract)}</summary>
    <published>{published}</published><updated>{published}</updated>
    <author><name>Example Author</name></author><category term="cs.CR"/>
    <arxiv:doi>10.1234/example-{aid}</arxiv:doi><arxiv:journal_ref>Example venue</arxiv:journal_ref>
    </entry>"""


def feed(total, offset, entries):
    return (f'<feed xmlns="http://www.w3.org/2005/Atom" '
            f'xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/" '
            f'xmlns:arxiv="http://arxiv.org/schemas/atom">'
            f'<opensearch:totalResults>{total}</opensearch:totalResults>'
            f'<opensearch:startIndex>{offset}</opensearch:startIndex>'
            + "".join(entries) + '</feed>').encode()


class Clock:
    def __init__(self):
        self.now = 1000.0
        self.waits = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.waits.append(seconds)
        self.now += seconds


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.config = {"version": 1, "source_id": "arxiv-direct", "initial_days": 1,
                       "overlap_days": 1, "slice_days": 1, "categories": ["cs.CR"],
                       "queries": [{"id": "agent-security", "terms": 'ti:"prompt injection"'}]}
        self.state = d.new_state(self.config)
        d.start_window(self.state, self.config, date(2026, 9, 1))
        self.clock = Clock()
        self.saved = []
        self.calls = []

    def runner(self, responses, **kwargs):
        def fetch(url, email, timeout):
            self.calls.append(parse_qs(urlsplit(url).query))
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return d.Runner(self.state, lambda: self.saved.append(copy.deepcopy(self.state)),
                        self.config, "test@example.invalid", fetch=fetch,
                        clock=self.clock.time, sleep=self.clock.sleep, **kwargs)

    def test_config_and_window(self):
        d.validate_config(self.config)
        self.assertEqual(self.state["active"]["start"], "2026-09-01")
        self.assertIsNone(self.state["checkpoint"])
        self.assertIn("submittedDate:[202609010000 TO 202609012359]",
                      d.search_query(self.config, self.state["active"]["tasks"][0]))
        with self.assertRaises(d.DiscoveryError):
            d.start_window(self.state, self.config, date(2026, 9, 2))
        with self.assertRaises(d.DiscoveryError):
            d.check_state(self.state, {**self.config, "slice_days": 2})

    def test_partial_then_resume_and_metadata(self):
        first = self.runner([feed(2, 0, [entry("2609.00001")])],
                            page_size=1, max_requests=1)
        self.assertEqual(first.run(), "partial")
        self.assertEqual(self.state["active"]["tasks"][0]["offset"], 1)
        self.assertIsNone(self.state["checkpoint"])
        # Simulate process restart from persisted checkpoint.
        self.state = json.loads(json.dumps(self.saved[-1]))
        second = self.runner([feed(2, 1, [entry("2609.00002")])], page_size=1)
        self.assertEqual(second.run(), "complete")
        self.assertEqual(self.state["checkpoint"], "2026-09-01")
        self.assertEqual(self.calls[-1]["start"], ["1"])
        self.assertGreaterEqual(self.clock.waits[-1], 3.09)
        paper = self.state["papers"]["2609.00001"]
        self.assertEqual(paper["authors"], ["Example Author"])
        self.assertEqual(paper["categories"], ["cs.CR"])
        self.assertTrue(paper["doi"])
        self.assertIn("prompt injection", paper["abstract"])
        d.start_window(self.state, self.config, date(2026, 9, 2))
        self.assertEqual(self.state["active"]["start"], "2026-09-01")

    def test_retry_and_request_budget(self):
        r = self.runner([URLError("network"), feed(0, 0, [])], max_requests=2)
        self.assertEqual(r.run(), "complete")
        self.assertEqual(self.clock.waits, [5.0])
        self.assertEqual(self.state["last_completed"]["requests"], 2)

    def test_retry_after_persists_across_processes(self):
        headers = Message()
        headers["Retry-After"] = "120"
        error = HTTPError("https://export.arxiv.org", 429, "rate limited", headers, None)
        r = self.runner([error], max_requests=3)
        self.assertEqual(r.run(), "partial")
        self.assertEqual(self.state["retry_not_before_epoch"], 1120)
        self.assertIsNone(self.state["checkpoint"])
        self.state = json.loads(json.dumps(self.saved[-1]))
        self.clock.now += 120
        self.assertEqual(self.runner([feed(0, 0, [])]).run(), "complete")

    def test_retry_exhaustion_and_successful_zero_are_distinct(self):
        r = self.runner([TimeoutError(), TimeoutError()], retries=1)
        self.assertEqual(r.run(), "error")
        self.assertEqual(self.state["active"]["status"], "error")
        self.assertIsNone(self.state["checkpoint"])
        self.assertEqual(self.runner([feed(0, 0, [])]).run(), "complete")
        self.assertEqual(self.state["checkpoint"], "2026-09-01")

    def test_nonretryable_error(self):
        error = HTTPError("https://export.arxiv.org", 400, "bad", Message(), None)
        self.assertEqual(self.runner([error]).run(), "error")
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(self.state["checkpoint"])

    def test_drift_resets_slice_but_retains_metadata(self):
        r = self.runner([feed(2, 0, [entry("2609.00001")]),
                         feed(3, 1, [entry("2609.00002")])], page_size=1)
        self.assertEqual(r.run(), "partial")
        task = self.state["active"]["tasks"][0]
        self.assertEqual(task["offset"], 0)
        self.assertEqual(task["restarts"], 1)
        self.assertIsNone(self.state["checkpoint"])
        self.assertIn("2609.00001", self.state["papers"])

    def test_duplicate_page_detected(self):
        r = self.runner([feed(2, 0, [entry("2609.00001")]),
                         feed(2, 1, [entry("2609.00001")])], page_size=1)
        self.assertEqual(r.run(), "partial")
        self.assertEqual(self.state["active"]["tasks"][0]["offset"], 0)

    def test_short_page_and_wrong_dates_detected(self):
        task = self.state["active"]["tasks"][0]
        with self.assertRaises(d.Drift):
            d.parse_page(feed(2, 0, [entry("2609.00001")]), task, 2)
        with self.assertRaises(d.Drift):
            d.parse_page(feed(1, 0, [entry("2609.00001", published="2026-09-02T12:00:00Z")]), task, 1)

    def test_malformed_response_and_dtd_rejected(self):
        task = self.state["active"]["tasks"][0]
        for raw in (b"<html/>", b"<!DOCTYPE feed><feed/>", b"x" * (d.MAX_BYTES + 1)):
            with self.assertRaises(d.DiscoveryError):
                d.parse_page(raw, task, 1)

    def test_cross_query_dedup_and_latest_revision(self):
        self.config["queries"].append({"id": "second", "terms": 'abs:"security"'})
        self.state = d.new_state(self.config)
        d.start_window(self.state, self.config, date(2026, 9, 1))
        r = self.runner([feed(1, 0, [entry("2609.00001")]),
                         feed(1, 0, [entry("2609.00001", version=2)])])
        self.assertEqual(r.run(), "complete")
        paper = self.state["papers"]["2609.00001"]
        self.assertEqual(paper["version"], 2)
        self.assertEqual(paper["query_ids"], ["agent-security", "second"])
        self.assertEqual(len(self.state["papers"]), 1)

    def test_report_closed_inventory_and_title_collision(self):
        r = self.runner([feed(3, 0, [entry("2609.00001", title="Agent security"),
                   entry("2609.00002", title="Unrelated rendering", abstract="Video output."),
                   entry("2609.00003", title="Already catalogued")])])
        self.assertEqual(r.run(), "complete")
        inventory = {"papers": [
            {"wp_id": "WP-1", "url": "https://arxiv.org/abs/2609.00001v2", "state": "closed"},
            {"wp_id": "WP-3", "title": "Already catalogued", "url": "https://example.org/another"}],
            "id_registry": []}
        report = d.make_report(self.state, inventory)
        self.assertEqual(report["dispositions"], {"possible_inventory_duplicate": 1,
                         "paper_review_candidate": 1, "existing_inventory": 1})
        self.assertEqual(report["candidate_priorities"], {"manual_review": 1})
        self.assertIsNone(report["actual_model_tokens"])
        self.assertEqual(len(report["records"]), 3)

    def test_bounded_review_queue(self):
        r = self.runner([feed(3, 0, [entry("2609.00001", title="Agent security"),
                   entry("2609.00002", title="Rendering", abstract="Video output."),
                   entry("2609.00003", title="Security evaluation")])])
        self.assertEqual(r.run(), "complete")
        report = d.make_report(self.state, {"papers": [], "id_registry": []})
        first = d.review_queue(report, 1, 0)
        second = d.review_queue(report, 2, first["next_offset"])
        self.assertEqual(first["records"][0]["priority"], "priority_security_review")
        self.assertEqual(second["records"][-1]["priority"], "manual_review")
        self.assertEqual(first["candidate_count"], 3)
        self.assertIsNone(second["next_offset"])
        self.assertEqual(len(report["records"]), 3)
        self.assertEqual(len(report["completed_windows"]), 1)
        self.assertIsNone(first["actual_model_tokens"])

    def test_atomic_state_and_exclusive_lock(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            with d.locked(directory):
                d.atomic_json(directory / "state.json", self.state)
                self.assertEqual(d.read_json(directory / "state.json"), self.state)
                with self.assertRaises(d.DiscoveryError):
                    with d.locked(directory):
                        pass

    def test_page_and_record_caps(self):
        r = self.runner([feed(3, 0, [entry("2609.00001")])], page_size=25, max_records=1)
        self.assertEqual(r.run(), "partial")
        self.assertEqual(self.calls[0]["max_results"], ["1"])
        self.assertEqual(self.state["active"]["tasks"][0]["offset"], 1)


if __name__ == "__main__":
    unittest.main()
