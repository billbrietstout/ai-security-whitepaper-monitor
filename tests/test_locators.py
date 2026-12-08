#!/usr/bin/env python3
"""Tests for locator consolidation and the extraction-evidence check."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import consolidate_locators  # noqa: E402
import inventory  # noqa: E402
import validate_whitepapers  # noqa: E402


def paper(wp_id: str, url: str, axioms: list[str]) -> dict:
    return {
        "wp_id": wp_id,
        "url": url,
        "axioms": axioms,
        "invariants": [],
        "principles": [],
    }


class ConsolidateTests(unittest.TestCase):
    def inventory_doc(self):
        return {
            "papers": [
                paper("WP-0001", "https://example.org/a", ["Alpha"]),
                paper("WP-0002", "https://example.org/b", ["Beta"]),
                paper("WP-0003", "https://example.org/b", ["Beta"]),
                paper("WP-0004", "https://example.org/c", ["One"]),
                paper("WP-0005", "https://example.org/c", ["Two"]),
            ]
        }

    def dated(self):
        rows = [
            {
                "link": "https://example.org/a",
                "axioms": [{"text": "Alpha", "ref": "p. 1"}],
                "invariables": [],
                "principles": [],
            },
            {
                "link": "https://example.org/b",
                "axioms": [{"text": "Beta", "ref": "section 2"}],
                "invariables": [],
                "principles": [],
            },
            {
                "link": "https://example.org/c",
                "axioms": [{"text": "Shared", "ref": "p. 3"}],
                "invariables": [],
                "principles": [],
            },
            {
                "link": "https://example.org/missing",
                "axioms": [{"text": "Gone", "ref": "p. 4"}],
                "invariables": [],
                "principles": [],
            },
            {
                "link": "https://example.org/screened-out",
                "include": False,
                "axioms": [],
                "invariables": [],
                "principles": [],
            },
        ]
        return [("data/sample.json", rows)]

    def test_clean_urls_are_copied_and_the_rest_are_reported(self):
        document, counts = consolidate_locators.consolidate(self.inventory_doc(), self.dated())
        self.assertEqual(set(document["papers"]), {"WP-0001", "WP-0002", "WP-0003"})
        self.assertEqual(document["papers"]["WP-0001"]["axioms"][0]["locator"], "p. 1")
        self.assertEqual(document["papers"]["WP-0001"]["axioms"][0]["bullet"], 0)
        self.assertEqual(document["papers"]["WP-0001"]["axioms"][0]["quote"], "")
        self.assertEqual(document["papers"]["WP-0002"]["copied_from"], "data/sample.json")
        self.assertEqual(document["papers"]["WP-0003"]["axioms"][0]["text"], "Beta")
        self.assertEqual(counts["skipped_no_claims"], 1)
        self.assertEqual(counts["unmatched"], ["https://example.org/missing"])
        self.assertEqual(counts["ambiguous"], ["https://example.org/c"])
        self.assertNotIn("WP-0004", document["papers"])

    def test_a_joined_bullet_keeps_the_claim_and_leaves_the_index_empty(self):
        inventory_doc = {
            "papers": [
                paper("WP-0109", "https://example.org/joined", ["Alpha. · - Beta."]),
            ]
        }
        dated = [
            (
                "data/extraction-evidence-2026-10-03.json",
                [
                    {
                        "link": "https://example.org/joined",
                        "axioms": [
                            {"text": "Alpha.", "ref": "p. 2"},
                            {"text": "Beta.", "ref": "p. 3"},
                        ],
                        "invariables": [],
                        "principles": [],
                    }
                ],
            )
        ]
        document, counts = consolidate_locators.consolidate(inventory_doc, dated)
        axioms = document["papers"]["WP-0109"]["axioms"]
        self.assertIsNone(axioms[0]["bullet"])
        self.assertEqual(axioms[0]["locator"], "p. 2")
        self.assertEqual(axioms[1]["text"], "Beta.")
        self.assertEqual(counts["null_bullet_papers"], ["WP-0109"])

    def test_write_keeps_a_quote_and_a_hand_added_paper(self):
        generated, _counts = consolidate_locators.consolidate(self.inventory_doc(), self.dated())
        existing = {
            "version": 1,
            "description": generated["description"],
            "papers": {
                "WP-0001": {
                    "copied_from": "data/sample.json",
                    "axioms": [
                        {
                            "bullet": 0,
                            "text": "Alpha",
                            "locator": "p. 1",
                            "quote": "Alpha on the page.",
                        }
                    ],
                    "invariants": [],
                    "principles": [],
                },
                "WP-0099": {
                    "axioms": [
                        {
                            "bullet": 0,
                            "text": "Later claim",
                            "locator": "p. 9",
                            "quote": "Later words.",
                        }
                    ],
                    "invariants": [],
                    "principles": [],
                },
            },
        }
        merged = consolidate_locators.merge_kept(generated, existing)
        self.assertEqual(merged["papers"]["WP-0001"]["axioms"][0]["quote"], "Alpha on the page.")
        self.assertEqual(merged["papers"]["WP-0099"]["axioms"][0]["locator"], "p. 9")

    def test_locator_check_flags_a_changed_page(self):
        generated, _counts = consolidate_locators.consolidate(self.inventory_doc(), self.dated())
        committed = json.loads(json.dumps(generated))
        committed["papers"]["WP-0001"]["axioms"][0]["locator"] = "p. 99"
        problems = consolidate_locators.locator_problems(generated, committed)
        self.assertTrue(any("WP-0001" in problem for problem in problems))


class CommittedLocatorTests(unittest.TestCase):
    def test_tracked_file_matches_the_dated_runs(self):
        inventory_doc = inventory.load_inventory()
        generated, counts = consolidate_locators.consolidate(inventory_doc, consolidate_locators.load_dated())
        committed = json.loads(consolidate_locators.EVIDENCE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(consolidate_locators.locator_problems(generated, committed), [])
        self.assertGreater(counts["papers"], 0)
        self.assertEqual(counts["papers_without_locators"], counts["inventory_papers"] - counts["papers"])
        self.assertEqual(counts["ambiguous"], [])
        self.assertEqual(counts["unmatched"], [])

    def test_known_pages_were_copied_and_papers_without_a_run_were_not(self):
        evidence = json.loads(consolidate_locators.EVIDENCE_PATH.read_text(encoding="utf-8"))
        papers = evidence["papers"]
        first = papers["WP-0050"]["axioms"][0]
        self.assertEqual(first["bullet"], 0)
        self.assertEqual(first["locator"], "p. 46")
        self.assertTrue(first["quote"].startswith("The absence of a control plane/data plane separation"))
        self.assertNotIn("quote_status", first)
        self.assertTrue(first["text"].startswith("LLMs have no syntactic"))
        self.assertIsNone(papers["WP-0109"]["axioms"][0]["bullet"])
        self.assertEqual(papers["WP-0109"]["axioms"][0]["quote"], "")
        self.assertEqual(papers["WP-0143"]["axioms"][0]["quote"], "")
        self.assertEqual(papers["WP-0143"]["axioms"][0]["quote_status"], "not_found_at_locator")
        self.assertIn("WP-0153", papers)
        self.assertIn("WP-0158", papers)
        self.assertEqual(papers["WP-0153"]["axioms"], papers["WP-0158"]["axioms"])
        self.assertNotIn("WP-0001", papers)

    def test_a_missing_bullet_match_fails_the_check(self):
        document = json.loads(inventory.JSON_PATH.read_text(encoding="utf-8"))
        evidence = {
            "version": 1,
            "description": "Test locators.",
            "papers": {
                "WP-9999": {
                    "axioms": [
                        {"bullet": 0, "text": "Not a real claim.", "locator": "p. 1", "quote": ""}
                    ],
                    "invariants": [],
                    "principles": [],
                }
            },
        }
        problems = validate_whitepapers.check_extraction_evidence(document, evidence)
        self.assertTrue(any("WP-9999" in problem and "not in the inventory" in problem for problem in problems))

    def test_an_empty_locator_and_quote_fails_the_check(self):
        document = json.loads(inventory.JSON_PATH.read_text(encoding="utf-8"))
        evidence = {
            "version": 1,
            "description": "Test locators.",
            "papers": {
                "WP-0001": {
                    "axioms": [{"bullet": None, "text": "A claim.", "locator": "", "quote": ""}],
                    "invariants": [],
                    "principles": [],
                }
            },
        }
        problems = validate_whitepapers.check_extraction_evidence(document, evidence)
        self.assertTrue(any("needs a locator or a quote" in problem for problem in problems))


if __name__ == "__main__":
    unittest.main()
