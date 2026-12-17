import importlib.util
from datetime import date
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("arxiv_pilot", ROOT / "scripts/discover_arxiv_pilot.py")
arxiv = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(arxiv)

ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
<opensearch:totalResults>12</opensearch:totalResults>
<entry><id>http://arxiv.org/abs/2611.32194v1</id><title>Agent authorization</title>
<published>2026-11-24T08:44:15Z</published></entry></feed>"""


class ArxivPilotTests(unittest.TestCase):
    def test_bounded_requests(self):
        calls, waits = [], []
        def fetch(url):
            calls.append(url)
            return ATOM
        batch = arxiv.collect(date(2026, 12, 17), "test@example.invalid", fetch, waits.append)
        self.assertEqual(len(calls), 2)
        self.assertEqual(waits, [3.1])
        self.assertTrue(all("max_results=5" in url for url in calls))
        self.assertEqual(len(batch["records"]), 2)
        self.assertEqual(batch["window_start"], "2026-09-18")
        self.assertEqual(batch["queries"][0]["available_results"], 12)
        self.assertEqual(batch["records"][0]["evidence"], "unreviewed")
        self.assertEqual(batch["records"][0]["url"], "https://arxiv.org/abs/2611.32194v1")

    def test_invalid_atom_rejected(self):
        with self.assertRaises(ValueError):
            arxiv.parse_atom("<html/>", "q1")
        with self.assertRaises(ValueError):
            arxiv.parse_atom("<!DOCTYPE feed><feed/>", "q1")

    def test_response_cap(self):
        with self.assertRaises(ValueError):
            arxiv.collect(date(2026, 12, 17), "x", lambda _: b"x" * (arxiv.MAX_BYTES + 1), lambda _: None)


if __name__ == "__main__":
    unittest.main()
