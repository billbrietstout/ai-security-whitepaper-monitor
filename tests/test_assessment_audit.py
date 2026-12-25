#!/usr/bin/env python3
"""Wave 0 baseline audit, G10, monthly sample, empty assessments directory."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import assessment_audit as audit  # noqa: E402
import gap_promotion  # noqa: E402
import s59_schema  # noqa: E402


class EmptyAssessmentsBaselineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = Path(tempfile.mkdtemp())
        cls.report = audit.run("baseline", cls.out, network=False, month=None)

    def test_empty_assessments_passes(self):
        self.assertEqual(self.report["papers_assessed"], 0)
        self.assertEqual(self.report["errors"], [])
        self.assertEqual(self.report["g10_hits"], [])
        self.assertEqual(self.report["completeness"]["pending_without_record"],
                         self.report["counts"]["included"])
        self.assertEqual(self.report["completeness"]["completeness_state"], "not_started")
        self.assertEqual(self.report["completeness"]["assessment_record_count"], 0)

    def test_wave0_counts(self):
        counts = self.report["counts"]
        wave0 = audit.EXPECTED_COUNTS
        self.assertEqual(wave0["papers"], 634)
        self.assertEqual(wave0["included"], 552)
        self.assertEqual(wave0["extracted"], 202)
        self.assertEqual(wave0["metadata_only"], 350)
        # WP-0635 (PR #683) is post-Wave-0 intake: +1 paper, included, metadata.
        self.assertEqual(counts["papers"], 635)
        self.assertEqual(counts["included"], 553)
        self.assertEqual(counts["extracted"], 202)
        self.assertEqual(counts["metadata_only"], 351)
        self.assertEqual(counts["delete_candidate"], 61)
        self.assertEqual(counts["duplicate"], 21)
        self.assertEqual(counts["org"], 161)
        self.assertEqual(counts["research"], 392)
        self.assertEqual(
            self.report["count_diffs_vs_wave0"],
            {"papers": 1, "included": 1, "metadata_only": 1},
        )

    def test_identity_digest_records_wave0_pin(self):
        self.assertEqual(
            audit.PINNED_IDENTITY_DIGEST,
            "a411cee7db32adf6a44c5facf79873180c8c0bfa23807f5ceab10061365008aa",
        )
        self.assertNotEqual(
            self.report["inventory_identity_digest"],
            audit.PINNED_IDENTITY_DIGEST,
        )
        self.assertFalse(self.report["inventory_identity_match_wave0"])
        self.assertEqual(
            self.report["inventory_identity_digest"],
            "827958ce5e56d5bc59fe2c4a7f94ba4521609ace25f2d8e95a35872220afa6f2",
        )

    def test_ev_and_untagged(self):
        self.assertEqual(self.report["ev"]["tested"], 231)
        self.assertEqual(self.report["ev"]["theoretical"], 192)
        self.assertEqual(self.report["ev"]["possibly_deployed"], 110)
        self.assertEqual(self.report["ev"]["deployed"], 1)
        self.assertEqual(self.report["ev"]["untagged"], 19)
        self.assertEqual(len(self.report["untagged"]), 19)
        self.assertNotIn("WP-0627", self.report["untagged"])
        self.assertIn("WP-0635", self.report["untagged"])

    def test_urls_https_only(self):
        urls = self.report["urls"]
        self.assertEqual(urls["missing"], 0)
        self.assertEqual(urls["malformed"], 0)
        self.assertEqual(urls["non_https"], 0)
        self.assertEqual(urls["exact_duplicates"], 0)
        self.assertEqual(urls["normalized_duplicates"], 0)
        self.assertEqual(urls["https"], 553)
        self.assertEqual(urls["arxiv"], 410)

    def test_wp0627_lineage(self):
        lineage = self.report["wp0627_lineage"]
        self.assertEqual(lineage["problems"], [])
        self.assertEqual(lineage["source_kind"], "secondary-web-summary")
        self.assertEqual(lineage["origin_id"], "url:https://aboutartex.ai/report/")

    def test_locators_and_hashes(self):
        loc = self.report["locators"]
        self.assertEqual(loc["entries"], 71)
        self.assertEqual(loc["in_extracted"], 69)
        self.assertEqual(loc["outside_included_extracted"], ["WP-0153", "WP-0155"])
        self.assertEqual(self.report["source_sha256"]["included"], 22)

    def test_partitions(self):
        row = self.report["completeness"]
        self.assertEqual(gap_promotion.completeness_problems(row), [])
        self.assertEqual(row["extracted"] + row["metadata_only"], row["total_included"])
        self.assertEqual(
            row["full_read"] + row["limited_read"] + row["backfilled"]
            + row["pending"] + row["unverifiable"],
            row["total_included"],
        )

    def test_cli_baseline_exit_zero(self):
        code = audit.main(["baseline", "--out-dir", str(self.out), "--no-network"])
        self.assertEqual(code, 0)


class G10Tests(unittest.TestCase):
    def test_planted_held_field_is_rejected(self):
        needle = s59_schema.held_only_field_names()[0]
        with tempfile.TemporaryDirectory() as tmp:
            planted = Path(tmp) / "WP-0001.json"
            planted.write_text(json.dumps({needle: "open", "wp_id": "WP-0001"}), encoding="utf-8")
            hits = audit.g10_hits([planted], needle)
            self.assertEqual(hits, [str(planted)])

    def test_repo_assessment_dir_has_no_g10_hits(self):
        needle = s59_schema.held_only_field_names()[0]
        hits = audit.g10_hits(audit.files_for_g10(), needle)
        self.assertEqual(hits, [])


class SampleTests(unittest.TestCase):
    def test_allocation_totals_28_for_spec_table(self):
        sizes = {
            ("deployed", "research", "extracted"): 1,
            ("possibly_deployed", "org", "extracted"): 12,
            ("possibly_deployed", "research", "extracted"): 5,
            ("possibly_deployed", "research", "metadata"): 93,
            ("tested", "org", "extracted"): 8,
            ("tested", "org", "metadata"): 2,
            ("tested", "research", "extracted"): 50,
            ("tested", "research", "metadata"): 171,
            ("theoretical", "org", "extracted"): 116,
            ("theoretical", "org", "metadata"): 4,
            ("theoretical", "research", "extracted"): 10,
            ("theoretical", "research", "metadata"): 62,
            ("untagged", "org", "metadata"): 18,
        }
        allocation = audit.allocate_sample(sizes, 28)
        self.assertEqual(sum(allocation.values()), 28)
        self.assertEqual(allocation[("deployed", "research", "extracted")], 1)
        expected = {
            ("deployed", "research", "extracted"): 1,
            ("possibly_deployed", "org", "extracted"): 1,
            ("possibly_deployed", "research", "extracted"): 1,
            ("possibly_deployed", "research", "metadata"): 4,
            ("tested", "org", "extracted"): 1,
            ("tested", "org", "metadata"): 1,
            ("tested", "research", "extracted"): 2,
            ("tested", "research", "metadata"): 6,
            ("theoretical", "org", "extracted"): 4,
            ("theoretical", "org", "metadata"): 1,
            ("theoretical", "research", "extracted"): 1,
            ("theoretical", "research", "metadata"): 3,
            ("untagged", "org", "metadata"): 2,
        }
        self.assertEqual(allocation, expected)

    def test_sample_reproducible(self):
        eligible = []
        n = 0
        for ev, k, x, size in (
            ("deployed", "research", "extracted", 1),
            ("tested", "research", "metadata", 20),
            ("theoretical", "org", "extracted", 20),
        ):
            for _ in range(size):
                n += 1
                eligible.append({
                    "wp_id": f"WP-{n:04d}",
                    "ev": ev,
                    "k": k,
                    "x": x,
                    "assessment_sha256": "a" * 64,
                })
        manifest = {
            "schema_version": "s59-evidence/1.0.0",
            "record_type": "sample_input_manifest",
            "month": "2026-12",
            "monitor_commit": "0" * 40,
            "inventory_identity_digest": "b" * 64,
            "eligible": eligible,
        }
        first = audit.select_sample(manifest, sample_size=10)
        second = audit.select_sample(manifest, sample_size=10)
        self.assertEqual(first, second)
        self.assertEqual(first["seed"], gap_promotion.sample_seed(manifest))
        self.assertIn("WP-0001", first["ids"])  # deployed census of one

    def test_empty_population_sample_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = audit.run("sample", Path(tmp), network=False, month="2026-12")
            self.assertEqual(report["sample"]["population"], 0)
            self.assertEqual(report["sample"]["size"], 0)
            self.assertEqual(report["sample"]["ids"], [])
            self.assertEqual(report["errors"], [])


if __name__ == "__main__":
    unittest.main()
