import copy
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("pilot", ROOT / "scripts/source_monitor_pilot.py")
pilot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pilot)


class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = json.loads((ROOT / "data/sources.json").read_text())
        cls.plan = json.loads((ROOT / "data/source-pilot-plan.json").read_text())
        cls.batch = json.loads((ROOT / "runs/2026-12-17-source-pilot-input.json").read_text())
        cls.inventory = {"updated": "fixture", "papers": [
            {"wp_id": "WP-0558", "title": "The Attacker Moves Second: Stronger Adaptive Attacks Bypass Defenses Against LLM Jailbreaks and Prompt Injections (arXiv 2510.09023)", "url": "https://arxiv.org/abs/2510.09023"}
        ], "id_registry": [{"wp_id": "WP-TEST", "url": "https://arxiv.org/abs/2611.32194v2"}]}

    def test_plan_covers_all_proposed_sources(self):
        proposed = {r["id"] for r in self.registry["sources"] if r["status"] == "proposed"}
        actual = [r["id"] for r in self.plan["sources"]]
        self.assertEqual(len(actual), len(set(actual)))
        self.assertTrue(proposed <= set(actual))
        self.assertEqual(sum(r["phase"] == "pilot" for r in self.plan["sources"]), 5)

    def test_url_canonicalization(self):
        self.assertEqual(pilot.url_key("https://arxiv.org/pdf/2611.32194v2.pdf"), "arxiv:2611.32194")
        self.assertEqual(pilot.url_key("https://datatracker.ietf.org/doc/html/draft-pandey-agent-identity-01"),
                         pilot.url_key("https://datatracker.ietf.org/doc/draft-pandey-agent-identity/"))
        self.assertEqual(pilot.url_key("https://example.org/p?hl=en&utm_source=x&item=1"),
                         "https://example.org/p?item=1")
        self.assertNotEqual(pilot.url_key("https://example.org/p?item=1"), pilot.url_key("https://example.org/p?item=2"))

    def test_dispositions_and_no_auto_filing(self):
        report = pilot.triage(self.batch, self.registry, self.plan, self.inventory)
        counts = report["dispositions"]
        self.assertEqual(sum(counts.values()), len(self.batch["records"]))
        self.assertEqual(counts["existing_inventory"], 1)
        self.assertEqual(counts["possible_inventory_duplicate"], 1)
        self.assertEqual(counts["superseded_revision"], 3)
        self.assertEqual(counts["duplicate_in_batch"], 2)
        self.assertTrue(all(r["kind"] != "paper" for r in report["records"]
                            if r["disposition"] == "nonpaper_evidence_candidate"))
        self.assertIsNone(report["budget"]["actual_model_tokens"])

    def test_bounds_reject_excess_records(self):
        batch = copy.deepcopy(self.batch)
        batch["records"] += batch["records"]
        with self.assertRaises(ValueError):
            pilot.triage(batch, self.registry, self.plan, self.inventory)

    def test_unapproved_source_rejected(self):
        batch = copy.deepcopy(self.batch)
        batch["source_ids"][0] = "usenix-sais"
        with self.assertRaises(ValueError):
            pilot.triage(batch, self.registry, self.plan, self.inventory)


if __name__ == "__main__":
    unittest.main()
