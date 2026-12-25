#!/usr/bin/env python3
"""Promotion predicate s59-promotion/1.1.0: happy path, R2-H1, R2-H2, R2-H3, lead_refs."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import gap_promotion  # noqa: E402
import s59_support as s  # noqa: E402


def _seq(n: int, width: int = 4) -> str:
    return f"{n:0{width}d}"


class Corpus:
    def __init__(self, tmp: Path, n=10, extracted=None, extra_papers=None, on_master=True):
        self.tmp = tmp
        extracted = set(extracted or [])
        papers = [s.paper_row(f"WP-{_seq(i)}", extracted=(f"WP-{_seq(i)}" in extracted))
                  for i in range(1, n + 1)]
        if extra_papers:
            papers.extend(extra_papers)
        self.papers = papers
        self.inventory = [{"wp_id": p["wp_id"], "url": p["url"], "x": p["x"]} for p in papers]
        records = {}
        files = {}
        whitepapers = {"papers": papers}
        files["data/whitepapers.json"] = json.dumps(whitepapers).encode("utf-8")
        self.manifest_papers = []
        for p in papers:
            rec = s.assessment_record(
                p["wp_id"],
                basis="extracted" if p["extracted"] else "metadata",
                kind=p.get("source_kind") or "paper",
            )
            raw = s.dump(rec)
            files[f"data/assessments/{p['wp_id']}.json"] = raw
            records[p["wp_id"]] = rec
            self.manifest_papers.append({
                "wp_id": p["wp_id"],
                "source_version": s.VERSION,
                "source_digest": s.DIGEST,
                "assessment_sha256": s.sha256_bytes(raw),
                "assessment_basis": rec["assessment_basis"],
                "source_kind": rec["source_kind"],
                "lead_refs": list(p.get("lead_refs") or []),
            })
        self.records = records
        self.commit = s.git_repo(tmp, files, on_master=on_master)
        self.talks = [{"talk_id": t, "source_version": s.VERSION, "source_digest": s.DIGEST}
                      for t in s.required_talks()]
        self.claim = s.claim()
        self.store = {}
        self._eid = 1
        self._sid = 1

    def next_e(self) -> str:
        eid = f"SE-20261224-{self._eid:04d}"
        self._eid += 1
        return eid

    def next_s(self) -> str:
        sid = f"CS-20261224-{self._sid:03d}"
        self._sid += 1
        return sid

    def add(self, record):
        self.store[record["evidence_id"]] = record
        return record

    def pair(self, subject_id, kind="paper", **kwargs):
        first = s.screen(subject_id, kind=kind, evidence_id=self.next_e(),
                         reviewer=s.actor("FIRST-REVIEWER", "1"), **kwargs)
        second = s.screen(subject_id, kind=kind, evidence_id=self.next_e(),
                          run_type="false_negative_check",
                          reviewer=s.actor("SECOND-REVIEWER", "1"), **kwargs)
        self.add(first)
        self.add(second)
        return first, second

    def fill_happy(self, *, paper_pairs=True, talk_pairs=True, searches=None,
                   reread_extracted=True):
        if paper_pairs:
            for p in self.papers:
                if p.get("source_kind") == "secondary-web-summary":
                    continue
                extra = {}
                if p.get("extracted") and reread_extracted:
                    extra = {"run_type": "triggered_reread", "trigger_reason": "gap_promotion_check"}
                    self.add(s.screen(
                        p["wp_id"], evidence_id=self.next_e(),
                        reviewer=s.actor("FIRST-REVIEWER", "1"), **extra,
                    ))
                    self.add(s.screen(
                        p["wp_id"], evidence_id=self.next_e(),
                        run_type="false_negative_check",
                        reviewer=s.actor("SECOND-REVIEWER", "1"), **extra,
                    ))
                else:
                    self.pair(p["wp_id"])
        if talk_pairs:
            for t in self.talks:
                self.pair(t["talk_id"], kind="talk")
        if searches is None:
            self.add(s.search(evidence_id=self.next_s(), scope="in_corpus",
                              source_name="monitor_metadata"))
            self.add(s.search(evidence_id=self.next_s(), scope="outside",
                              source_name="arxiv_api"))
        else:
            for rec in searches:
                self.add(rec)

    def manifest(self, *, lead_subjects=None):
        evidence = [{"evidence_id": eid, "sha256": s.digest(rec)} for eid, rec in self.store.items()]
        return {
            "schema_version": "s59-evidence/1.0.0",
            "record_type": "claim_input_manifest",
            "claim_id": self.claim["claim_id"],
            "claim_version": 1,
            "claim_sha256": s.digest(self.claim),
            "monitor_commit": self.commit,
            "inventory_identity_digest": gap_promotion.inventory_digest(self.inventory),
            "corpus_cutoff": "2026-12-23",
            "papers": self.manifest_papers,
            "talks": self.talks,
            "lead_subjects": list(lead_subjects or []),
            "evidence": evidence,
        }

    def approval(self, manifest):
        return {
            "schema_version": "s59-evidence/1.0.0",
            "record_type": "owner_approval",
            "claim_id": self.claim["claim_id"],
            "claim_version": 1,
            "manifest_sha256": s.digest(manifest),
            "approver": "Bill Stout",
            "decision_ref": "synthetic-not-a-real-bill-decision",
            "approved_on": "2026-12-24",
        }

    def evaluate(self, manifest=None, canonical_leads=None):
        man = manifest or self.manifest()
        return gap_promotion.evaluate(
            self.claim, man, self.store, self.inventory, self.approval(man),
            self.tmp, excluded_count=0, canonical_leads=canonical_leads,
        )


def happy(tmp: Path, n=10) -> Corpus:
    corpus = Corpus(tmp, n=n)
    corpus.fill_happy()
    return corpus


class HappyPathTests(unittest.TestCase):
    def test_verified_gap_on_ten_papers(self):
        with TemporaryDirectory() as tmp:
            corpus = happy(Path(tmp))
            result = corpus.evaluate()
            self.assertEqual(result["coverage_state"], "verified_gap")
            self.assertEqual(result["failed_gates"], [])
            self.assertGreaterEqual(result["false_negative_distinct_papers"], 10)
            public = {
                "schema_version": "s59-assessment/2.0.0",
                "record_type": "gap_coverage",
                "claim_id": corpus.claim["claim_id"],
                "claim_version": 1,
                "claim_sha256": s.digest(corpus.claim),
                "gap_index_key": "agent-identity",
                "statement_scope": "monitored_corpus_and_logged_searches",
                "predicate_version": "s59-promotion/1.1.0",
                "input_manifest_sha256": s.digest(corpus.manifest()),
                "inventory_identity_digest": result and gap_promotion.inventory_digest(corpus.inventory),
                "coverage_state": result["coverage_state"],
                "completeness_state": result["completeness_state"],
                "denominators": result["denominators"],
                "unresolved_candidates": result["unresolved_candidates"],
                "talks_screened": result["talks_screened"],
                "outside_searches": result["outside_searches"],
                "false_negative_mandatory_subjects": result["false_negative_mandatory_subjects"],
                "false_negative_mandatory_passed": result["false_negative_mandatory_passed"],
                "false_negative_distinct_papers": result["false_negative_distinct_papers"],
                "failed_gates": result["failed_gates"],
                "owner_approval_ref": result["owner_approval_ref"],
                "corpus_cutoff": "2026-12-23",
                "computed_on": "2026-12-24",
                "valid_through": "2026-12-31",
                "display_status": "current",
                "public_wording": "Verified gap within our search as of December 24, 2026.",
            }
            import s59_schema
            problems = s59_schema.schema_problems(
                public, s59_schema.load_assessment_schema(), "public"
            )
            self.assertEqual(problems, [])


class R2H1Tests(unittest.TestCase):
    def test_ce1_outside_hit_without_independent_check(self):
        with TemporaryDirectory() as tmp:
            corpus = Corpus(Path(tmp), n=10)
            hit = "https://example.invalid/outside-hit"
            corpus.fill_happy(searches=[
                s.search(evidence_id=corpus.next_s(), scope="in_corpus",
                         source_name="monitor_metadata"),
                s.search(evidence_id=corpus.next_s(), scope="outside",
                         source_name="arxiv_api", hits=[hit]),
            ])
            corpus.add(s.screen(
                hit, kind="primary_lead", evidence_id=corpus.next_e(),
                reviewer=s.actor("FIRST-REVIEWER", "1"),
            ))
            man = corpus.manifest(lead_subjects=[{
                "subject_id": hit, "source_version": s.VERSION, "source_digest": s.DIGEST,
            }])
            result = corpus.evaluate(man)
            self.assertEqual(result["coverage_state"], "no_coverage_found_in_assessed_corpus")
            self.assertIn("false_negative_check", result["failed_gates"])
            self.assertEqual(result["false_negative_mandatory_subjects"], 1)
            self.assertEqual(result["false_negative_mandatory_passed"], 0)
            self.assertEqual(result["false_negative_distinct_papers"], 10)

    def test_ce2_talk_checks_do_not_meet_paper_minimum(self):
        with TemporaryDirectory() as tmp:
            corpus = Corpus(Path(tmp), n=10)
            talk_ids = [t["talk_id"] for t in corpus.talks]
            corpus.fill_happy(
                paper_pairs=False,
                talk_pairs=True,
                searches=[
                    s.search(evidence_id=corpus.next_s(), scope="in_corpus",
                             source_name="monitor_metadata", hits=talk_ids,
                             query="authenticator AND agent identity"),
                    s.search(evidence_id=corpus.next_s(), scope="outside",
                             source_name="arxiv_api"),
                ],
            )
            for p in corpus.papers:
                corpus.add(s.screen(
                    p["wp_id"], evidence_id=corpus.next_e(),
                    reviewer=s.actor("FIRST-REVIEWER", "1"),
                ))
            man = corpus.manifest(lead_subjects=[
                {"subject_id": t, "source_version": s.VERSION, "source_digest": s.DIGEST}
                for t in talk_ids
            ])
            # Talks are already in entries as talks, so they should not be lead_subjects.
            # Hits that are talks are already in entries; needed = hits - entries = empty.
            man = corpus.manifest(lead_subjects=[])
            result = corpus.evaluate(man)
            self.assertEqual(result["coverage_state"], "no_coverage_found_in_assessed_corpus")
            self.assertIn("false_negative_check", result["failed_gates"])
            self.assertIn("false_negative_paper_minimum", result["failed_gates"])
            self.assertEqual(result["false_negative_mandatory_subjects"], 14)
            self.assertEqual(result["false_negative_mandatory_passed"], 14)
            self.assertEqual(result["false_negative_distinct_papers"], 0)


class R2H2Tests(unittest.TestCase):
    def test_ce3_relabeled_extracted_still_requires_reread(self):
        with TemporaryDirectory() as tmp:
            corpus = Corpus(Path(tmp), n=10, extracted={"WP-0001"})
            corpus.fill_happy(reread_extracted=False)
            for row in corpus.manifest_papers:
                if row["wp_id"] == "WP-0001":
                    row["assessment_basis"] = "metadata"
                    row["assessment_sha256"] = None
            result = corpus.evaluate()
            self.assertEqual(result["coverage_state"], "unassessed_partial_corpus")
            self.assertIn("canonical_inputs", result["failed_gates"])
            self.assertIn("d10_full_rereads", result["failed_gates"])

    def test_mismatch_assessment_sha256(self):
        with TemporaryDirectory() as tmp:
            corpus = happy(Path(tmp))
            corpus.manifest_papers[0]["assessment_sha256"] = "b" * 64
            result = corpus.evaluate()
            self.assertEqual(result["coverage_state"], "unassessed_partial_corpus")
            self.assertIn("canonical_inputs", result["failed_gates"])

    def test_mismatch_source_kind(self):
        with TemporaryDirectory() as tmp:
            corpus = happy(Path(tmp))
            corpus.manifest_papers[0]["source_kind"] = "standard"
            result = corpus.evaluate()
            self.assertEqual(result["coverage_state"], "unassessed_partial_corpus")
            self.assertIn("canonical_inputs", result["failed_gates"])

    def test_mismatch_source_version(self):
        with TemporaryDirectory() as tmp:
            corpus = happy(Path(tmp))
            corpus.manifest_papers[0]["source_version"] = "v-other"
            result = corpus.evaluate()
            self.assertIn("canonical_inputs", result["failed_gates"])

    def test_mismatch_source_digest(self):
        with TemporaryDirectory() as tmp:
            corpus = happy(Path(tmp))
            corpus.manifest_papers[0]["source_digest"] = "c" * 64
            result = corpus.evaluate()
            self.assertIn("canonical_inputs", result["failed_gates"])

    def test_commit_not_on_master(self):
        with TemporaryDirectory() as tmp:
            corpus = Corpus(Path(tmp), n=10, on_master=False)
            corpus.fill_happy()
            result = corpus.evaluate()
            self.assertEqual(result["coverage_state"], "unassessed_partial_corpus")
            self.assertIn("canonical_inputs", result["failed_gates"])


class R2H3Tests(unittest.TestCase):
    def _secondary(self, tmp: Path) -> Corpus:
        extra = s.paper_row("WP-0011")
        extra["source_kind"] = "secondary-web-summary"
        extra["lead_refs"] = ["lead-primary-1"]
        corpus = Corpus(tmp, n=10, extra_papers=[extra])
        for row in corpus.manifest_papers:
            if row["wp_id"] == "WP-0011":
                row["source_kind"] = "secondary-web-summary"
                row["lead_refs"] = ["lead-primary-1"]
        corpus.fill_happy()
        corpus.pair("WP-0011")
        corpus.pair("lead-primary-1", kind="primary_lead")
        return corpus

    def test_ce4a_selected_inaccessible_v2_after_v1_full_negative(self):
        with TemporaryDirectory() as tmp:
            corpus = self._secondary(Path(tmp))
            corpus.add(s.screen(
                "lead-primary-1", kind="primary_lead", evidence_id=corpus.next_e(),
                version="v2", digest_hex="d" * 64, outcome="inaccessible",
                method="landing_page_only", ev_basis="not-opened",
                reviewer=s.actor("FIRST-REVIEWER", "1"),
            ))
            man = corpus.manifest(lead_subjects=[{
                "subject_id": "lead-primary-1",
                "source_version": "v2",
                "source_digest": "d" * 64,
            }])
            result = corpus.evaluate(man)
            self.assertEqual(result["coverage_state"], "unassessed_partial_corpus")
            for gate in ("false_negative_check", "secondary_leads",
                         "source_version_conflict", "unresolved_candidates"):
                self.assertIn(gate, result["failed_gates"], gate)

    def test_ce4b_newer_inaccessible_v2_while_v1_selected(self):
        with TemporaryDirectory() as tmp:
            corpus = self._secondary(Path(tmp))
            corpus.add(s.screen(
                "lead-primary-1", kind="primary_lead", evidence_id=corpus.next_e(),
                version="v2", digest_hex="d" * 64, outcome="inaccessible",
                method="landing_page_only", ev_basis="not-opened",
                recorded_on="2026-12-25",
                reviewer=s.actor("FIRST-REVIEWER", "1"),
            ))
            man = corpus.manifest(lead_subjects=[{
                "subject_id": "lead-primary-1",
                "source_version": s.VERSION,
                "source_digest": s.DIGEST,
            }])
            result = corpus.evaluate(man)
            self.assertEqual(result["coverage_state"], "unassessed_partial_corpus")
            self.assertIn("source_version_conflict", result["failed_gates"])
            self.assertIn("unresolved_candidates", result["failed_gates"])

    def test_ce4c_independent_check_stays_on_v1(self):
        with TemporaryDirectory() as tmp:
            corpus = self._secondary(Path(tmp))
            # First full read on v2, independent check remains on v1 (already added).
            corpus.add(s.screen(
                "lead-primary-1", kind="primary_lead", evidence_id=corpus.next_e(),
                version="v2", digest_hex="d" * 64, outcome="no_coverage",
                reviewer=s.actor("FIRST-REVIEWER", "1"),
            ))
            man = corpus.manifest(lead_subjects=[{
                "subject_id": "lead-primary-1",
                "source_version": "v2",
                "source_digest": "d" * 64,
            }])
            result = corpus.evaluate(man)
            self.assertEqual(result["coverage_state"], "unassessed_partial_corpus")
            for gate in ("false_negative_check", "source_version_conflict",
                         "unresolved_candidates"):
                self.assertIn(gate, result["failed_gates"], gate)

    def test_outside_hit_omitted_from_lead_subjects(self):
        with TemporaryDirectory() as tmp:
            corpus = Corpus(Path(tmp), n=10)
            hit = "https://example.invalid/outside-hit"
            corpus.fill_happy(searches=[
                s.search(evidence_id=corpus.next_s(), scope="in_corpus",
                         source_name="monitor_metadata"),
                s.search(evidence_id=corpus.next_s(), scope="outside",
                         source_name="arxiv_api", hits=[hit]),
            ])
            corpus.pair(hit, kind="primary_lead")
            result = corpus.evaluate(corpus.manifest(lead_subjects=[]))
            self.assertIn("lead_identity", result["failed_gates"])

    def test_duplicate_lead_subjects(self):
        with TemporaryDirectory() as tmp:
            extra = s.paper_row("WP-0011")
            extra["source_kind"] = "secondary-web-summary"
            extra["lead_refs"] = ["lead-primary-1"]
            corpus = Corpus(Path(tmp), n=10, extra_papers=[extra])
            for row in corpus.manifest_papers:
                if row["wp_id"] == "WP-0011":
                    row["source_kind"] = "secondary-web-summary"
                    row["lead_refs"] = ["lead-primary-1"]
            corpus.fill_happy()
            corpus.pair("WP-0011")
            corpus.pair("lead-primary-1", kind="primary_lead")
            row = {"subject_id": "lead-primary-1", "source_version": s.VERSION,
                   "source_digest": s.DIGEST}
            result = corpus.evaluate(corpus.manifest(lead_subjects=[row, dict(row)]))
            self.assertIn("lead_identity", result["failed_gates"])


class LeadRefsCanonicalTests(unittest.TestCase):
    def test_dummy_lead_caught_when_canonical_list_enforced(self):
        with TemporaryDirectory() as tmp:
            extra = s.paper_row("WP-0011")
            extra["source_kind"] = "secondary-web-summary"
            extra["lead_refs"] = ["lead-dummy-only"]
            corpus = Corpus(Path(tmp), n=10, extra_papers=[extra])
            for row in corpus.manifest_papers:
                if row["wp_id"] == "WP-0011":
                    row["source_kind"] = "secondary-web-summary"
                    row["lead_refs"] = ["lead-dummy-only"]
            corpus.fill_happy()
            corpus.pair("WP-0011")
            corpus.pair("lead-dummy-only", kind="primary_lead")
            man = corpus.manifest(lead_subjects=[{
                "subject_id": "lead-dummy-only",
                "source_version": s.VERSION,
                "source_digest": s.DIGEST,
            }])
            # Without a list, dummy lead is not compared (deferred to manifest approval).
            open_result = corpus.evaluate(man, canonical_leads=None)
            self.assertNotIn("lead_refs_canonical", open_result["failed_gates"])
            # With a canonical list, the dummy ref is caught.
            closed = corpus.evaluate(man, canonical_leads=["lead-primary-1"])
            self.assertIn("lead_refs_canonical", closed["failed_gates"])
            self.assertEqual(
                gap_promotion.lead_refs_problems(["lead-dummy-only"], ["lead-primary-1"]),
                ["lead-dummy-only"],
            )

    def test_deferred_note_is_documented(self):
        self.assertIn("owner approval", gap_promotion.LEAD_REFS_DEFERRED_NOTE)
        self.assertIn("lead_refs", gap_promotion.LEAD_REFS_DEFERRED_NOTE)


if __name__ == "__main__":
    unittest.main()
