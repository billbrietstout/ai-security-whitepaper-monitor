"""Controlled tests; no network, model or GitHub side effects."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import arxiv_review as r
import discover_arxiv as d


def paper(aid="2612.17987", version=1, title="Whole-turn authorization", abstract="Tool calls bypass authorization."):
    return {"arxiv_id": aid, "version": version, "url": f"https://arxiv.org/abs/{aid}v{version}",
            "title": title, "abstract": abstract, "doi": "", "published": "2026-12-11T00:00:00Z",
            "updated": "2026-12-11T00:00:00Z", "evidence": "unreviewed"}


def screen_event(p, decision="accepted", supersedes=None, **kwargs):
    e = {"arxiv_id": p["arxiv_id"], "version": p["version"], "stage": "screen", "reviewer": "Test reviewer",
         "reason": "Reviewed abstract", "reviewed_on": "2026-09-01", "supersedes": supersedes, "decision": decision}
    if decision == "accepted":
        e.update(review_priority="priority_security_review", topics=["S02", "S03"])
    return {**e, **kwargs}


def evidence_event(p, screen_id, **kwargs):
    return {"arxiv_id": p["arxiv_id"], "version": p["version"], "stage": "evidence", "reviewer": "Test reviewer",
            "reason": "Read full text", "reviewed_on": "2026-09-01", "supersedes": None,
            "screen_event_id": screen_id, "evidence_status": "reviewed", "evidence_level": "tested",
            "findings": [{"claim": "Observed experimental result", "locator": "Section 4, Table 2"}],
            "limitations": "Lab only", **kwargs}


def batch(*events):
    return {"version": 1, "events": list(events)}


def report(papers, ledger=None, inventory=None):
    return d.make_report({"papers": {p["arxiv_id"]: p for p in papers}, "active": None,
                          "last_completed": None, "checkpoint": None},
                         inventory or {"papers": [], "id_registry": []}, ledger)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.p = paper()
        self.empty = r.empty_ledger()
        self.accept = screen_event(self.p)

    def apply(self, ledger, *events, papers=None):
        return r.apply_batch(ledger, batch(*events), papers or [self.p])

    def test_classifier_corrections_and_topic_coverage(self):
        self.assertEqual(len(r.TOPICS), 23)
        self.assertEqual(r.screen(self.p)["priority"], "priority_security_review")
        self.assertIn("S02", r.screen(self.p)["synthesis_topic_hints"])
        self.assertIn("authorization-context", r.screen(self.p)["gap_hints"])
        thesis = paper(title="Subset selection techniques", abstract="Federated learning vulnerabilities and model poisoning. In-context learning with LLMs.")
        self.assertEqual(r.screen(thesis)["priority"], "adjacent_review")
        watermark = paper(title="Federated watermarking", abstract="Model provenance and robust aggregation.")
        self.assertEqual(r.screen(watermark)["priority"], "adjacent_review")
        irrelevant = paper(title="World generation", abstract="Video rendering.")
        self.assertEqual(r.screen(irrelevant)["priority"], "manual_review")

    def test_acceptance_and_idempotent_replay(self):
        ledger, count = self.apply(self.empty, self.accept)
        self.assertEqual(count, 1)
        again, count = self.apply(ledger, self.accept)
        self.assertEqual(count, 0)
        self.assertEqual(again, ledger)
        view = report([self.p], ledger)
        self.assertEqual(d.review_queue(view, 25, 0)["candidate_count"], 0)
        self.assertEqual(r.make_queue(view, 10, 0, "evidence")["candidate_count"], 1)
        self.assertEqual(view["review_metrics"]["priority_accepted_count"], 1)
        self.assertEqual(view["records"][0]["evidence"], "unreviewed")

    def test_conflicting_batch_is_atomic(self):
        another = paper(aid="2612.17988")
        bad = screen_event(another, version=2)
        with self.assertRaises(r.ReviewError):
            self.apply(self.empty, self.accept, bad, papers=[self.p, another])
        self.assertEqual(self.empty["events"], [])
        ledger, _ = self.apply(self.empty, self.accept)
        with self.assertRaises(r.ReviewError):
            self.apply(ledger, screen_event(self.p, "rejected"))

    def test_supersession_and_stale_evidence(self):
        ledger, _ = self.apply(self.empty, self.accept)
        eid = ledger["events"][0]["event_id"]
        evidence = evidence_event(self.p, eid, model_tokens=1200)
        ledger, _ = self.apply(ledger, evidence)
        view = report([self.p], ledger)
        self.assertEqual(view["records"][0]["evidence_review_status"], "reviewed")
        self.assertEqual(view["review_metrics"]["current_reviewed_with_locators"], 1)
        self.assertEqual(view["review_metrics"]["recorded_model_tokens_sum"], 1200)
        self.assertIsNone(view["review_metrics"]["actual_model_tokens"])
        self.assertEqual(r.make_queue(view, 10, 0, "evidence")["candidate_count"], 0)
        new = screen_event(self.p, supersedes=eid, reason="Reconsidered")
        ledger, _ = self.apply(ledger, new)
        self.assertEqual(report([self.p], ledger)["records"][0]["evidence_review_status"], "pending")
        with self.assertRaises(r.ReviewError):
            self.apply(ledger, evidence_event(self.p, eid, reason="Stale link",
                        supersedes=ledger["events"][1]["event_id"]))

    def test_revision_is_never_silently_inherited_even_if_in_inventory(self):
        ledger, _ = self.apply(self.empty, screen_event(self.p, "rejected"))
        new = paper(version=2)
        view = report([new], ledger, {"papers": [{"wp_id": "WP-1", "url": self.p["url"]}], "id_registry": []})
        row = view["records"][0]
        self.assertEqual(row["disposition"], "existing_inventory")
        self.assertEqual(row["review_status"], "revision_review")
        self.assertEqual(row["prior_revision_decision"]["version"], 1)
        self.assertEqual(d.review_queue(view, 25, 0)["candidate_count"], 1)
        with self.assertRaises(r.ReviewError):
            self.apply(ledger, screen_event(self.p, "accepted"), papers=[new])
        ledger, _ = self.apply(ledger, screen_event(new), papers=[new])
        self.assertEqual(report([new], ledger)["records"][0]["review_status"], "accepted")

    def test_duplicate_and_deferral(self):
        e = screen_event(self.p, "deferred", defer_until="2026-10-01")
        ledger, _ = self.apply(self.empty, e)
        row = report([self.p])["records"][0]
        self.assertFalse(r.needs_screen(r.annotate([row], ledger, today="2026-09-30")[0]))
        self.assertTrue(r.needs_screen(r.annotate([row], ledger, today="2026-10-01")[0]))
        with self.assertRaises(r.ReviewError):
            self.apply(self.empty, screen_event(self.p, "duplicate"))
        ledger, _ = self.apply(self.empty, screen_event(self.p, "duplicate", duplicate_of="WP-0010"))
        self.assertEqual(d.review_queue(report([self.p], ledger), 25, 0)["candidate_count"], 0)

    def test_possible_duplicate_visible(self):
        view = report([self.p], inventory={"papers": [{"wp_id": "WP-1", "url": "https://example.org",
                           "title": self.p["title"]}], "id_registry": []})
        self.assertEqual(view["records"][0]["disposition"], "possible_inventory_duplicate")
        self.assertEqual(d.review_queue(view, 25, 0)["candidate_count"], 1)

    def test_validated_evidence_and_token_counts(self):
        with self.assertRaises(r.ReviewError):
            self.apply(self.empty, evidence_event(self.p, "f" * 64))
        ledger, _ = self.apply(self.empty, {**self.accept, "model_tokens": 0})
        eid = ledger["events"][0]["event_id"]
        for changes in ({"findings": []}, {"limitations": ""}, {"evidence_level": "deployed-ish"},
                        {"model_tokens": True}, {"findings": [{"claim": "test", "locator": ""}]}):
            with self.assertRaises(r.ReviewError):
                self.apply(ledger, evidence_event(self.p, eid, **changes))
        ledger, _ = self.apply(ledger, evidence_event(self.p, eid, model_tokens=200))
        self.assertEqual(report([self.p], ledger)["review_metrics"]["actual_model_tokens"], 200)

    def test_incomplete_evidence_remains_in_queue(self):
        ledger, _ = self.apply(self.empty, self.accept)
        e = evidence_event(self.p, ledger["events"][0]["event_id"], evidence_status="needs_more_review")
        for key in ("findings", "limitations", "evidence_level"):
            del e[key]
        ledger, _ = self.apply(ledger, e)
        self.assertEqual(r.make_queue(report([self.p], ledger), 10, 0, "evidence")["candidate_count"], 1)

    def test_tampered_ledger_rejected(self):
        ledger, _ = self.apply(self.empty, self.accept)
        changed = copy.deepcopy(ledger)
        changed["events"][0]["reason"] = "mutated"
        with self.assertRaises(r.ReviewError):
            r.latest(changed)

    def test_status_import_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            state = d.new_state(d.read_json(ROOT / "data/arxiv-discovery.json"))
            state["papers"][self.p["arxiv_id"]] = self.p
            d.atomic_json(directory / "state.json", state)
            inventory = directory / "inventory.json"
            d.atomic_json(inventory, {"papers": [], "id_registry": []})
            incoming = directory / "batch.json"
            d.atomic_json(incoming, batch(self.accept))
            cmd = [sys.executable, str(ROOT / "scripts/discover_arxiv.py"), "--state-dir", tmp,
                   "--inventory", str(inventory), "--status", "--apply-review", str(incoming)]
            before = (directory / "state.json").read_bytes()
            first = subprocess.run(cmd, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(first.stdout)["review_events_added"], 1)
            second = subprocess.run(cmd, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(second.stdout)["review_events_added"], 0)
            self.assertEqual((directory / "state.json").read_bytes(), before)
            self.assertEqual(d.read_json(directory / "review-queue.json")["candidate_count"], 0)
            self.assertEqual(d.read_json(directory / "evidence-queue.json")["candidate_count"], 1)


if __name__ == "__main__":
    unittest.main()
