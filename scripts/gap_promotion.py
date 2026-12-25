#!/usr/bin/env python3
"""S59 promotion predicate s59-promotion/1.1.0 (Revision 2.1 Section 3.5).

Reference code from the specification, plus an explicit lead_refs check
against a canonical lead list when one is provided. When no list is
supplied, owner approval of the exact claim input manifest is the only
control on that list (challenged point 4).
"""
from __future__ import annotations

import datetime
import hashlib
import json
import re
import subprocess

PREDICATE_VERSION = "s59-promotion/1.1.0"
FN_MINIMUM = 10
CANONICAL_REF = "refs/remotes/origin/master"
EXTRACTION_KEYS = ("axioms", "invariants", "invariables", "principles")
OLD_PROMPT_SHA256 = "3e970c04c2d3875c102c718253d6c5939cb78623c67549a59a9540fb3eaa5de1"
H1_NOTE = ("These are coverage notes from the cited sources, not verified claims that a "
           "capability is absent. The monitored corpus is not yet fully assessed. Do not use "
           "these notes alone to identify a research gap.")
REQUIRED_TALKS = tuple("src-UNPROMPTED" + s for s in (
    "1-EPP", "1-ISAK-GILL", "1-MCCARTHY", "1-NABEEL", "1-POLLEY", "1-RITTINGHOUSE-HUANG",
    "1-RYCIAK", "2-BARANOVSKYI", "2-BROSSARD-AUMASSON", "2-CHENNABASAPPA-PUDERBAUGH",
    "2-EVRON", "2-NAJEEB", "2-NEJAD", "2-SEVERI-YANG"))
POSITIVE = ("covers", "partially_covers")
DECIDED = ("covers", "partially_covers", "no_coverage")
LEAD_REFS_DEFERRED_NOTE = (
    "No canonical lead list is pinned in this repository. When "
    "canonical_leads is omitted, owner approval of the exact claim input "
    "manifest is the only control on lead_refs. Supply canonical_leads to "
    "enforce lead_refs_canonical (for example the 14 underlying cases of "
    "WP-0627)."
)


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def actor_key(actor):
    return (actor["name"].strip().casefold(), (actor.get("version") or "").casefold())


def inventory_digest(inventory):
    rows = [{"wp_id": p["wp_id"], "url": p["url"]} for p in inventory]
    return digest(sorted(rows, key=lambda r: r["wp_id"]))


def is_full(screen):
    return screen["method"] == "full_read" and screen["ev_basis"] == "full-text-reviewed"


def is_covering(screen):
    return (is_full(screen) and screen["outcome"] in POSITIVE
            and screen["primary_for_claim"] and bool(screen["locator"]))


def lead_refs_problems(lead_refs, canonical_leads=None):
    """Return lead refs that are absent from a supplied canonical list.

    canonical_leads=None means the list is deferred to owner approval of
    the exact claim input manifest. That is not a silent pass of a dummy
    lead once a list is enforced.
    """
    if canonical_leads is None:
        return []
    allowed = set(canonical_leads)
    return [ref for ref in lead_refs if ref not in allowed]


def read_canonical(checkout, commit, wp_ids):
    """Read the pinned monitor files from git objects, never from the working tree."""
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("monitor commit")
    git = ["git", "--no-replace-objects", "-C", str(checkout)]
    subprocess.run(git + ["merge-base", "--is-ancestor", commit, CANONICAL_REF],
                   check=True, capture_output=True)
    paths = ["data/whitepapers.json"] + ["data/assessments/%s.json" % w for w in wp_ids]
    request = "".join("%s:%s\n" % (commit, p) for p in paths).encode("ascii")
    out = subprocess.run(git + ["cat-file", "--batch"], input=request,
                         check=True, capture_output=True).stdout
    blobs, at = [], 0
    for _ in paths:
        end = out.index(b"\n", at)
        header = re.findall(rb"\S+", out[at:end])
        at = end + 1
        if header[-1] == b"missing":
            blobs.append(None)
            continue
        if header[1] != b"blob":
            raise ValueError("not a file")
        size = int(header[2])
        blobs.append(out[at:at + size])
        at += size + 1
    return blobs[0], dict(zip(wp_ids, blobs[1:]))


def canonical_input_problems(manifest, inventory, checkout):
    """Check the manifest against the pinned canonical records. Returns (problems, basis)."""
    problems, basis = [], {}
    try:
        ids = [p["wp_id"] for p in manifest["papers"]]
        if not all(re.fullmatch("WP-[0-9]{4}", w) for w in ids):
            raise ValueError("wp_id")
        corpus, records = read_canonical(checkout, manifest["monitor_commit"], ids)
        included = {p["wp_id"]: p for p in json.loads(corpus)["papers"]
                    if p["decision"] == "include" and p["state"] == "open"}
        rows = {p["wp_id"]: p for p in inventory}
        if not set(ids) == set(included) == set(rows):
            problems.append("paper_set")
        for p in manifest["papers"]:
            wp, blob = p["wp_id"], records[p["wp_id"]]
            source = included.get(wp, {})
            signals = [any(source.get(k) for k in EXTRACTION_KEYS),
                       rows.get(wp, {}).get("x") == "extracted"]
            record = None if blob is None else json.loads(blob)
            if record is not None:
                signals.append(record["assessment_basis"] == "extracted")
            basis[wp] = "extracted" if any(signals) else "metadata"
            if record is None:
                problems.append(wp + ":no_canonical_record")
                continue
            if len(set(signals)) > 1:
                problems.append(wp + ":basis_disagreement")
            expected = {"assessment_sha256": hashlib.sha256(blob).hexdigest(),
                        "assessment_basis": basis[wp],
                        "source_kind": record["source_kind"],
                        "source_version": record["source_version"],
                        "source_digest": record["source_digest"]}
            problems += [wp + ":" + k for k, v in expected.items() if p[k] != v]
            if record["wp_id"] != wp:
                problems.append(wp + ":record_wp_id")
            if record["source_digest"] is None:
                problems.append(wp + ":no_source_digest")
            if source.get("source_kind", record["source_kind"]) != record["source_kind"]:
                problems.append(wp + ":corpus_source_kind")
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError,
            IndexError, AttributeError):
        problems.append("canonical_unreadable")
    return problems, basis


def evaluate(claim, manifest, store, inventory, approval, monitor_checkout,
             excluded_count=0, canonical_leads=None):
    """Return the public gap record fields. Every count comes from evidence records.

    canonical_leads, when provided, must contain every lead_ref listed on
    secondary-web-summary papers. Dummy or unverified refs then fail
    lead_refs_canonical. When omitted, see LEAD_REFS_DEFERRED_NOTE.
    """
    failed = []

    def gate(ok, name):
        if not ok and name not in failed:
            failed.append(name)

    key = (claim["claim_id"], claim["claim_version"])
    gate((manifest["claim_id"], manifest["claim_version"]) == key
         and manifest["claim_sha256"] == digest(claim), "claim_binding")
    gate(manifest["inventory_identity_digest"] == inventory_digest(inventory), "inventory_identity")
    ids = [p["wp_id"] for p in manifest["papers"]]
    gate(sorted(ids) == sorted(p["wp_id"] for p in inventory) and len(ids) == len(set(ids)),
         "paper_set")
    problems, basis = canonical_input_problems(manifest, inventory, monitor_checkout)
    gate(not problems, "canonical_inputs")

    listed = {e["evidence_id"]: e["sha256"] for e in manifest["evidence"]}
    for eid, sha in listed.items():
        gate(eid in store and digest(store[eid]) == sha, "evidence_integrity")
    mine = {eid: r for eid, r in store.items()
            if (r["claim_id"], r["claim_version"]) == key}
    gate(set(mine) <= set(listed), "evidence_omitted")
    screens = [r for r in mine.values() if r["record_type"] == "claim_screen"]
    searches = [r for r in mine.values() if r["record_type"] == "claim_search"]

    def for_subject(kind, entry_id, entry=None):
        rows = [s for s in screens if s["subject_type"] == kind and s["subject_id"] == entry_id]
        if entry is not None:
            rows = [s for s in rows if s["source_version"] == entry["source_version"]
                    and s["source_digest"] == entry["source_digest"]]
        return rows

    covering, unresolved, strong_subjects = set(), set(), set()

    def assess(subject, rows, pointer=False, older=()):
        """Classify one subject and record covering or unresolved evidence."""
        if pointer:
            rows = [dict(s, primary_for_claim=False) for s in rows]
        if any(s["outcome"] in POSITIVE for s in older) and not any(
                is_full(s) and s["outcome"] == "no_coverage" for s in rows):
            unresolved.add(subject)
        full = [s for s in rows if is_full(s)]
        if any(is_covering(s) for s in rows):
            covering.add(subject)
            strong_subjects.add(subject)
            return "full"
        cleared = any(s["outcome"] == "no_coverage" for s in full)
        for s in rows:
            if s["outcome"] in POSITIVE and (is_full(s) or not cleared):
                unresolved.add(subject)
            if s["outcome"] in ("inconclusive", "inaccessible") and not cleared:
                unresolved.add(subject)
        if any(s["outcome"] in DECIDED for s in full):
            strong_subjects.add(subject)
            return "full"
        if any(s["outcome"] == "inaccessible" for s in rows):
            return "unverifiable"
        if any(s["method"] == "extraction_only" for s in rows):
            return "extraction"
        if rows:
            return "abstract"
        return "none"

    counts = {"full": 0, "extraction": 0, "abstract": 0, "none": 0, "unverifiable": 0}
    secondary, metadata_unread, rereads_missing = 0, 0, 0
    lead_refs = []
    for p in manifest["papers"]:
        rows = for_subject("paper", p["wp_id"], p)
        pointer = p["source_kind"] == "secondary-web-summary"
        kind = assess(p["wp_id"], rows, pointer,
                      [s for s in for_subject("paper", p["wp_id"]) if s not in rows])
        if pointer:
            secondary += 1
            gate(kind == "full", "secondary_triage")
            gate(bool(p["lead_refs"]), "secondary_leads")
            lead_refs += p["lead_refs"]
        else:
            counts[kind] += 1
            if basis.get(p["wp_id"]) == "metadata" and kind == "none":
                metadata_unread += 1
        if basis.get(p["wp_id"], "extracted") == "extracted":
            if not any(is_full(s) and s["run_type"] == "triggered_reread"
                       and s["trigger_reason"] == "gap_promotion_check"
                       and s["outcome"] in DECIDED for s in rows):
                rereads_missing += 1
    gate(rereads_missing == 0, "d10_full_rereads")
    if canonical_leads is not None:
        gate(not lead_refs_problems(lead_refs, canonical_leads), "lead_refs_canonical")

    hits = {ref for s in searches for q in s["queries"] for ref in q["hits"]}
    entries = {p["wp_id"]: ("paper", p) for p in manifest["papers"]}
    entries.update({t["talk_id"]: ("talk", t) for t in manifest["talks"]})
    selected = {x["subject_id"]: x for x in manifest["lead_subjects"]}
    needed = (set(lead_refs) | hits) - set(entries)
    gate(sorted(x["subject_id"] for x in manifest["lead_subjects"]) == sorted(needed)
         and all(x["source_version"] and x["source_digest"] for x in selected.values()),
         "lead_identity")
    unknown = {"source_version": None, "source_digest": None}
    entries.update({ref: ("primary_lead", selected.get(ref, unknown)) for ref in needed})

    def assess_entry(ref):
        kind, entry = entries[ref]
        rows = for_subject(kind, ref, entry)
        return assess(ref, rows, False,
                      [s for s in for_subject(kind, ref) if s not in rows])

    for ref in lead_refs:
        gate(assess_entry(ref) == "full", "secondary_leads")
    for p in manifest["papers"]:
        # A summary is only a pointer: its positive reading clears once every lead is read
        # and none of them covers or stays open.
        if (p["source_kind"] == "secondary-web-summary" and p["lead_refs"]
                and all(r in strong_subjects and r not in covering and r not in unresolved
                        for r in p["lead_refs"])
                and not any(s["outcome"] in ("inconclusive", "inaccessible")
                            for s in for_subject("paper", p["wp_id"], p))):
            unresolved.discard(p["wp_id"])

    talk_ids = [t["talk_id"] for t in manifest["talks"]]
    gate(sorted(talk_ids) == sorted(REQUIRED_TALKS), "talk_set")
    talks_screened = 0
    for t in manifest["talks"]:
        rows = for_subject("talk", t["talk_id"], t)
        kind = assess(t["talk_id"], rows, False,
                      [s for s in for_subject("talk", t["talk_id"]) if s not in rows])
        talks_screened += kind == "full" and t["talk_id"] in REQUIRED_TALKS
    gate(talks_screened == len(REQUIRED_TALKS), "talks_checked")

    def complete_search(s):
        text = " ".join(q["query"] for q in s["queries"]).casefold()
        return (all(term.casefold() in text for term in claim["terms"])
                and all(q["results_count"] == len(q["hits"]) for q in s["queries"]))

    good = [s for s in searches if complete_search(s)]
    gate(any(s["scope_class"] == "in_corpus" for s in good), "in_corpus_search")
    outside = {s["source_name"] for s in good if s["scope_class"] == "outside"}
    gate(bool(claim["outside_sources"]) and set(claim["outside_sources"]) <= outside,
         "outside_search")
    gate(len(good) == len(searches), "incomplete_search")
    for ref in sorted(hits):
        if ref not in strong_subjects:
            assess_entry(ref)
            if ref not in strong_subjects:
                unresolved.add(ref)

    for s in screens:
        if s["outcome"] in POSITIVE and s["subject_id"] not in entries and s["subject_id"] not in hits:
            unresolved.add(s["subject_id"])
    weak = {s["subject_id"] for s in screens
            if not is_full(s) or s["outcome"] in ("inconclusive", "inaccessible")}
    for ref, (_, entry) in entries.items():
        identity = (entry["source_version"], entry["source_digest"])
        any_version = [s for s in screens if s["subject_id"] == ref]
        current = [s["recorded_on"] for s in any_version
                   if (s["source_version"], s["source_digest"]) == identity]
        for s in any_version:
            if (s["source_version"], s["source_digest"]) != identity and (
                    s["outcome"] in ("inconclusive", "inaccessible")
                    or not current or s["recorded_on"] >= min(current)):
                unresolved.add(ref)
                gate(False, "source_version_conflict")

    def independently_checked(ref):
        kind, entry = entries[ref]
        rows = for_subject(kind, ref, entry)
        first = {actor_key(s["reviewer"]) for s in rows if s["run_type"] != "false_negative_check"}
        return any(s["run_type"] == "false_negative_check" and is_full(s) and s["outcome"] in DECIDED
                   and first and actor_key(s["reviewer"]) not in first for s in rows)

    # Mandatory subjects and the distinct monitored paper minimum are separate requirements.
    mandatory = {ref for ref in (hits | weak | set(lead_refs)) if ref in entries}
    monitored = {p["wp_id"] for p in manifest["papers"]
                 if p["source_kind"] != "secondary-web-summary"}
    spare = sorted(monitored - mandatory,
                   key=lambda w: hashlib.sha256(
                       (digest(claim) + "|fn|" + w).encode("ascii")).hexdigest())
    fill = set(spare[:max(0, FN_MINIMUM - len(mandatory & monitored))])
    passed = {ref for ref in mandatory | fill if independently_checked(ref)}
    gate(passed == mandatory | fill, "false_negative_check")
    gate(len(passed & monitored) >= FN_MINIMUM, "false_negative_paper_minimum")

    gate(counts["none"] == 0 and counts["unverifiable"] == 0, "completeness")
    gate(counts["extraction"] == 0 and counts["abstract"] == 0 and metadata_unread == 0,
         "weak_screens")
    gate(not unresolved, "unresolved_candidates")
    gate(not covering, "coverage_found")
    approved = bool(approval) and (
        approval["claim_id"], approval["claim_version"], approval["manifest_sha256"]
    ) == key + (digest(manifest),) and approval["approver"] == "Bill Stout"
    gate(approved, "owner_approval")

    screened_any = counts["full"] + counts["extraction"] + counts["abstract"]
    completeness = ("complete" if counts["none"] == 0 and counts["unverifiable"] == 0
                    else "partial" if screened_any else "not_started")
    in_corpus = any(s["scope_class"] == "in_corpus" for s in good)
    broken = {"claim_binding", "inventory_identity", "paper_set", "evidence_integrity",
              "evidence_omitted", "canonical_inputs"} & set(failed)
    if broken:
        state = "unassessed_partial_corpus"
    elif covering:
        state = "coverage_found_in_assessed_corpus"
    elif unresolved or not in_corpus:
        state = "unassessed_partial_corpus"
    elif not failed:
        state = "verified_gap"
    else:
        state = "no_coverage_found_in_assessed_corpus"
    return {
        "coverage_state": state,
        "completeness_state": completeness,
        "denominators": {
            "total_included": len(ids), "screened_full_read": counts["full"],
            "screened_extraction_only": counts["extraction"],
            "screened_abstract_or_landing_only": counts["abstract"],
            "not_screened": counts["none"], "unverifiable": counts["unverifiable"],
            "secondary_summary": secondary, "metadata_only_unassessed": metadata_unread,
            "excluded_not_included": excluded_count},
        "unresolved_candidates": len(unresolved),
        "talks_screened": talks_screened,
        "outside_searches": sum(s["scope_class"] == "outside" for s in good),
        "false_negative_mandatory_subjects": len(mandatory),
        "false_negative_mandatory_passed": len(passed & mandatory),
        "false_negative_distinct_papers": len(passed & monitored),
        "failed_gates": sorted(failed),
        "owner_approval_ref": approval["decision_ref"] if approved else None,
    }


def published_matches(published, computed):
    """A submitted count or state that differs from the recomputation is rejected."""
    return all(published.get(k) == v for k, v in computed.items())


def display_status(published, today, current):
    """Between detection and an owner-merged change, fail closed. Nothing merges itself."""
    if current["owner_withdrawn"] or current["covering_found"]:
        return "withdrawn"
    if current["latest_claim_version"] > published["claim_version"]:
        return "superseded"
    last = current["last_successful_check"]
    day = datetime.date.fromisoformat
    if (last is None or (day(today) - day(last)).days > 7
            or day(today) > day(published["valid_through"])
            or current["inventory_identity_digest"] != published["inventory_identity_digest"]
            or current["input_manifest_sha256"] != published["input_manifest_sha256"]
            or current["flagged_subjects"]):
        return "stale"
    return "current"


def sample_seed(sample_manifest):
    text = "s59-sample/v2|" + sample_manifest["month"] + "|" + digest(sample_manifest)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def read_class(record):
    """One class per included paper. Judged by the read recorded, not the mode label."""
    if record is None or record["assessment_mode"] == "metadata_only_pending":
        return "pending"
    if record["validation_status"] == "unverifiable" or record["ev_basis"] == "not-opened":
        return "unverifiable"
    if record["ev_basis"] == "full-text-reviewed":
        return "full_read"
    if record["assessment_mode"] == "backfill_from_extraction":
        return "backfilled"
    return "limited_read"


def completeness_counts(included, records, cited_papers, secondary_ids, excluded_count):
    ids = [p["wp_id"] for p in included]
    if len(ids) != len(set(ids)) or set(records) - set(ids):
        raise ValueError("duplicate paper or orphan assessment record")
    out = dict.fromkeys(("full_read", "limited_read", "backfilled", "pending", "unverifiable"), 0)
    for wp_id in ids:
        out[read_class(records.get(wp_id))] += 1
    extracted = sum(1 for p in included if p["extracted"])
    read = out["full_read"] + out["limited_read"]
    done = not (out["pending"] or out["unverifiable"] or out["backfilled"])
    out.update(total_included=len(ids), extracted=extracted, metadata_only=len(ids) - extracted,
               cited_papers=cited_papers, excluded_not_included=excluded_count,
               pending_without_record=sum(1 for w in ids if w not in records),
               secondary_summary_overlap=len(set(secondary_ids) & set(ids)),
               assessment_record_count=len(records),
               completeness_state="complete" if ids and done else
               "partial" if read else "not_started")
    return out


def completeness_problems(row):
    problems = []
    if row["total_included"] != sum(row[k] for k in (
            "full_read", "limited_read", "backfilled", "pending", "unverifiable")):
        problems.append("read_partition")
    if row["total_included"] != row["extracted"] + row["metadata_only"]:
        problems.append("extraction_partition")
    if row["pending_without_record"] > row["pending"]:
        problems.append("pending_subset")
    return problems


def prompt_problems(prompt_text, prompt_sha256):
    problems = []
    if hashlib.sha256(prompt_text.encode("utf-8")).hexdigest() != prompt_sha256:
        problems.append("prompt_hash_mismatch")
    if H1_NOTE in prompt_text and prompt_sha256 == OLD_PROMPT_SHA256:
        problems.append("stale_prompt_hash")
    return problems
