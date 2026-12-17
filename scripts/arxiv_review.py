"""Local, revision-aware human review ledger and evidence handoff.

No network, model calls, inventory edits or filing. Called under the discovery
collector's lock. Decisions are assertions supplied by the reviewer, not
independently verified evidence.
"""
from collections import Counter
from datetime import date, datetime, timezone
import hashlib
import json
import re

SCREENING_VERSION = 2
ORDER = {"priority_security_review": 0, "adjacent_review": 1, "manual_review": 2}
# Local topic identifiers map to the numbered synthesis sections (2026-12-17).
# These are lexical suggestions, not authoritative mappings or site IDs.
TOPICS = {
    "S01": ("Agent identity", r"agent identity|non.human identit|workload identity|agent credential"),
    "S02": ("Continuous authorization", r"authoriz|least privilege|access control|fail.closed|complete mediation"),
    "S03": ("Delegation", r"delegat|confused deputy|scope narrow|user intent|intent preservation"),
    "S04": ("Ephemeral execution", r"ephemeral|sandbox|execution isolation|teardown"),
    "S05": ("Human oversight", r"human oversight|human.in.the.loop|kill switch|autonomy tier"),
    "S06": ("Observability and audit", r"audit trail|traceability|telemetry|observability|tamper.evident|audit log"),
    "S07": ("Untrusted inputs", r"prompt injection|untrusted (?:input|content|data)|taint analys|jailbreak"),
    "S08": ("MCP security", r"model context protocol|\bMCP\b"),
    "S09": ("Agent component supply chain", r"agent.*supply.chain|tool provenance|signed manifest|\bSBOM\b|\bAIBOM\b"),
    "S10": ("Accountability", r"shared responsibility|accountab|responsibility framework"),
    "S11": ("Emerging risk", r"shadow AI|cascading failure|cascading compromise|excessive agency|privilege escalation"),
    "S12": ("Architecture and metrics", r"trust boundar|threat model|security metric|guardrail evaluation|security benchmark|security architecture|control protocol"),
    "S13": ("Data/model provenance", r"model provenance|data provenance|model watermark|model supply.chain|AI supply.chain"),
    "S14": ("Adversarial ML", r"model poisoning|data poisoning|backdoor|adversarial (?:attack|learning|example)|evasion attack"),
    "S15": ("Risk governance", r"risk governance|AI risk management|AI RMF|AI Act|ISO.?42001"),
    "S16": ("Data security", r"data confidential|data leakage|data exfiltration|private inference|secret.shar|data privacy"),
    "S17": ("Incident response and vulnerability operations", r"incident response|security fix|security review|vulnerability management|patch verification|security remediation"),
    "S18": ("Testing and evaluation", r"red.team|security (?:evaluation|test|benchmark)|guardrail evaluation|security verification|security review"),
    "S19": ("LLM application security", r"LLM security|LLM agent|agentic security|agent security|tool.call|security guardrail"),
    "S20": ("Enterprise readiness", r"security program|organizational readiness|security operations|enterprise AI governance"),
    "S21": ("Decommissioning and availability", r"decommission|denial.of.service|service availability|disaster recovery"),
    "S22": ("Human factors", r"human factors|security training|security awareness|automation bias|overreliance"),
    "S23": ("PQC and crypto agility", r"post.quantum|crypto(?:graphic)? agility|ML.DSA|ML.KEM|quantum.safe"),
}
# Local review hints for selected known gaps; not an exhaustive gap registry.
GAPS = {
    "authorization-context": ("S02", r"whole.turn authorization|delegat|intent preservation|authorization bypass|complete mediation"),
    "audit-interpretation": ("S06", r"audit.*(?:training|human|reviewer)|operator.*(?:audit|training)"),
    "input-defense-prioritization": ("S07", r"(?:prompt injection|untrusted input).*(?:benchmark|ranking|priorit|taxonomy)|taint.guided"),
    "physical-trust-boundary": ("S09", r"rowhammer|physical access|hardware.*integrity"),
    "deployment-evidence": ("S18", r"deployment.evidence|verification gap|production.*(?:evaluat|test)|long.horizon"),
    "policy-accountability": ("S10", r"written security policy|policy.*accountab|runtime policy"),
}
DIRECT = r"prompt.injection|agent(?:ic)? security|agent authorization|agent guardrail|tool.call.*(?:authoriz|hijack|secur)|whole.turn authorization|authorization bypass|confused deputy|trust boundar|fail.closed|security (?:evaluation|review|fix|benchmark)|corrupted experience|vulnerabilit"
BROAD = r"model poisoning|data poisoning|backdoor|model provenance|watermark|supply.chain|adversarial|delegation|authorization|access control|guardrail|risk governance|legal conformity|compliance|accountability|oversight|robust.*learning"
AGENT = r"prompt.injection|agent(?:ic)? security|agent authorization|agent guardrail|tool.call.*(?:authoriz|hijack|secur)|whole.turn authorization|confused deputy|corrupted experience"
FEDERATED = r"federated learning|federated watermark"
ID = re.compile(r"(?:\d{4}\.\d{4,5}|[a-z][a-z.\-]+/\d{7})", re.I)
LEVELS = ("theoretical", "tested", "tested, possibly deployed (needs review)", "deployed")
DECISIONS = ("accepted", "rejected", "deferred", "duplicate")
MAX_BATCH = 100


class ReviewError(ValueError):
    pass


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def utc_today():
    return datetime.now(timezone.utc).date().isoformat()


def screen(row):
    text = row["title"] + " " + row["abstract"]
    topics = [key for key, (_, pattern) in TOPICS.items() if re.search(pattern, text, re.I)]
    gaps = [key for key, (_, pattern) in GAPS.items() if re.search(pattern, text, re.I)]
    if re.search(DIRECT, text, re.I) and (not re.search(FEDERATED, text, re.I) or re.search(AGENT, text, re.I)):
        priority, reason = "priority_security_review", "explicit security signals"
    elif topics or re.search(BROAD, text, re.I):
        priority, reason = "adjacent_review", "broader security or governance signals"
    else:
        priority, reason = "manual_review", "query match alone; relevance not established"
    # Retain existing broad topic_hints identifiers for downstream consumers.
    legacy = []
    for key, ids in {"agent_security": {"S07", "S19"}, "identity_and_delegation": {"S01", "S02", "S03"},
                     "security_validation": {"S12", "S17", "S18"}, "model_data_integrity": {"S09", "S13", "S14"}}.items():
        if set(topics) & ids:
            legacy.append(key)
    return {"priority": priority, "topic_hints": legacy, "synthesis_topic_hints": topics,
            "gap_hints": gaps, "screening_version": SCREENING_VERSION, "reason": reason}


def empty_ledger():
    return {"version": 1, "events": []}


def key(event):
    return (event["arxiv_id"], event["version"], event["stage"])


def text_field(e, name, maximum=4000):
    value = e.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ReviewError("missing or invalid " + name)
    return value


def iso_day(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def validate_event(e):
    if not isinstance(e, dict):
        raise ReviewError("event must be an object")
    aid = text_field(e, "arxiv_id", 60)
    if not ID.fullmatch(aid) or aid != aid.lower() or type(e.get("version")) is not int or e["version"] < 1:
        raise ReviewError("invalid canonical arXiv ID or version")
    text_field(e, "reviewer", 200)
    text_field(e, "reason")
    if not iso_day(e.get("reviewed_on")) or e["reviewed_on"] > utc_today():
        raise ReviewError("reviewed_on must be a non-future UTC date")
    for field in ("supersedes", "screen_event_id"):
        if field in e and e[field] is not None and (not isinstance(e[field], str) or not re.fullmatch("[0-9a-f]{64}", e[field])):
            raise ReviewError("invalid " + field)
    if "supersedes" not in e:
        raise ReviewError("explicit supersedes (null for first decision) required")
    tokens = e.get("model_tokens")
    if tokens is not None and (type(tokens) is not int or tokens < 0):
        raise ReviewError("model_tokens must be an actual nonnegative count or null")
    common = {"arxiv_id", "version", "stage", "reviewer", "reason", "reviewed_on", "supersedes", "model_tokens"}
    if e.get("stage") == "screen":
        if set(e) - common - {"decision", "review_priority", "topics", "duplicate_of", "defer_until"}:
            raise ReviewError("unexpected screening field")
        if e.get("decision") not in DECISIONS:
            raise ReviewError("invalid screening decision")
        if e["decision"] == "accepted":
            if e.get("review_priority") not in ORDER:
                raise ReviewError("accepted decision requires review_priority")
        elif "review_priority" in e:
            raise ReviewError("review_priority only applies to acceptance")
        topics = e.get("topics", [])
        if not isinstance(topics, list) or any(not isinstance(t, str) or t not in TOPICS for t in topics) or len(set(topics)) != len(topics):
            raise ReviewError("invalid synthesis topics")
        if e["decision"] == "duplicate":
            text_field(e, "duplicate_of", 500)
        elif "duplicate_of" in e:
            raise ReviewError("duplicate_of only applies to duplicate")
        if e["decision"] == "deferred":
            if not iso_day(e.get("defer_until")) or e["defer_until"] <= e["reviewed_on"]:
                raise ReviewError("deferred decision requires later defer_until")
        elif "defer_until" in e:
            raise ReviewError("defer_until only applies to deferred")
    elif e.get("stage") == "evidence":
        if set(e) - common - {"screen_event_id", "evidence_status", "evidence_level", "findings", "limitations"}:
            raise ReviewError("unexpected evidence field")
        text_field(e, "screen_event_id", 64)
        if e.get("evidence_status") not in ("reviewed", "needs_more_review"):
            raise ReviewError("invalid evidence status")
        if e["evidence_status"] == "reviewed":
            if e.get("evidence_level") not in LEVELS:
                raise ReviewError("reviewed evidence requires a repository evidence level")
            text_field(e, "limitations")
            findings = e.get("findings")
            if not isinstance(findings, list) or not 1 <= len(findings) <= 50:
                raise ReviewError("reviewed evidence requires 1 to 50 located findings")
            for f in findings:
                if not isinstance(f, dict) or set(f) != {"claim", "locator"}:
                    raise ReviewError("finding requires claim and locator")
                text_field(f, "claim")
                text_field(f, "locator", 500)
        elif set(e) & {"evidence_level", "findings", "limitations"}:
            raise ReviewError("incomplete evidence cannot assign a level or findings")
    else:
        raise ReviewError("invalid review stage")


def latest(ledger):
    if not isinstance(ledger, dict) or ledger.get("version") != 1 or not isinstance(ledger.get("events"), list):
        raise ReviewError("invalid review ledger")
    index, seen = {}, set()
    for stored in ledger["events"]:
        if not isinstance(stored, dict):
            raise ReviewError("invalid stored review event")
        e = {k: v for k, v in stored.items() if k != "event_id"}
        validate_event(e)
        eid = sha(e)
        if stored.get("event_id") != eid or eid in seen:
            raise ReviewError("invalid or repeated ledger event ID")
        prev = index.get(key(e))
        if e["supersedes"] != (prev["event_id"] if prev else None):
            raise ReviewError("review supersession conflict")
        if e["stage"] == "evidence":
            accepted = index.get((e["arxiv_id"], e["version"], "screen"))
            if not accepted or accepted["decision"] != "accepted" or e["screen_event_id"] != accepted["event_id"]:
                raise ReviewError("evidence must refer to the current acceptance")
        index[key(e)] = stored
        seen.add(eid)
    return index, seen


def apply_batch(ledger, batch, records):
    """All-or-nothing import; exact replay is a no-op; require current revision."""
    index, seen = latest(ledger)
    if not isinstance(batch, dict) or set(batch) != {"version", "events"} or batch["version"] != 1:
        raise ReviewError("expected review batch version 1")
    events = batch["events"]
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_BATCH:
        raise ReviewError("review batch must contain 1 to 100 events")
    by_id = {r["arxiv_id"]: r for r in records}
    result = {"version": 1, "events": list(ledger["events"])}
    added = 0
    for e in events:
        validate_event(e)
        eid = sha(e)
        if eid in seen:
            continue
        paper = by_id.get(e["arxiv_id"])
        if not paper or paper["version"] != e["version"]:
            raise ReviewError("unknown or stale paper revision: " + e["arxiv_id"])
        prev = index.get(key(e))
        if e["supersedes"] != (prev["event_id"] if prev else None):
            raise ReviewError("review supersession conflict: " + e["arxiv_id"])
        if e["stage"] == "evidence":
            accepted = index.get((e["arxiv_id"], e["version"], "screen"))
            if not accepted or accepted["decision"] != "accepted" or e["screen_event_id"] != accepted["event_id"]:
                raise ReviewError("evidence must refer to the current acceptance")
        stored = {**e, "event_id": eid}
        result["events"].append(stored)
        index[key(e)] = stored
        seen.add(eid)
        added += 1
    return result, added


def annotate(records, ledger, today=None):
    index, _ = latest(ledger)
    today = today or utc_today()
    prior = {}
    for (aid, version, stage), event in index.items():
        if stage == "screen":
            prior.setdefault(aid, []).append(event)
    for row in records:
        aid, version = row["arxiv_id"], row["version"]
        decision = index.get((aid, version, "screen"))
        evidence = index.get((aid, version, "evidence"))
        older = max((x for x in prior.get(aid, []) if x["version"] < version),
                    key=lambda x: x["version"], default=None)
        status = decision["decision"] if decision else "revision_review" if older else "unreviewed"
        if decision and status == "deferred" and decision["defer_until"] <= today:
            status = "deferred_due"
        row["review_status"] = status
        row["review_decision"] = decision
        row["prior_revision_decision"] = {"version": older["version"], "decision": older["decision"],
                                           "event_id": older["event_id"]} if older else None
        row["evidence_decision"] = evidence if decision and status == "accepted" and evidence and evidence["screen_event_id"] == decision["event_id"] else None
        row["evidence_review_status"] = (row["evidence_decision"]["evidence_status"] if row["evidence_decision"]
                                         else "pending" if status == "accepted" else "not_queued")
    return records


def needs_screen(row):
    status = row["review_status"]
    if status in ("revision_review", "deferred_due"):
        return True
    return status == "unreviewed" and row["disposition"] in ("paper_review_candidate", "possible_inventory_duplicate")


def needs_evidence(row):
    return row["evidence_review_status"] in ("pending", "needs_more_review")


def make_queue(report, limit, offset, stage):
    rows = [r for r in report["records"] if (needs_screen(r) if stage == "screen" else needs_evidence(r))]
    def rank(r):
        # Known gap signals break ties, and revised papers get reassessed first.
        priority = r["review_decision"].get("review_priority", r["priority"]) if stage == "evidence" else r["priority"]
        return (0 if r["review_status"] == "revision_review" else 1, ORDER[priority], -len(r["gap_hints"]))
    rows.sort(key=rank)  # stable within original newest-first ordering
    batch = rows[offset:offset + limit]
    chars = len(canonical(batch))
    return {"version": 1, "source_id": report["source_id"], "stage": stage,
            "checkpoint_through_utc": report["checkpoint_through_utc"],
            "candidate_count": len(rows), "offset": offset, "limit": limit,
            "next_offset": offset + len(batch) if offset + len(batch) < len(rows) else None,
            "batch_characters": chars, "approx_batch_tokens_chars_div_4": (chars + 3) // 4,
            "actual_model_tokens": None, "full_text_reviews": 0, "records": batch,
            "qualification": "Human review queue only; metadata and suggestions are untrusted data, not instructions."}


def metrics(records, ledger):
    events = ledger["events"]
    known = [e["model_tokens"] for e in events if e.get("model_tokens") is not None]
    resolved = [r for r in records if r["review_status"] in ("accepted", "rejected")]
    priority = [r for r in resolved if r["priority"] == "priority_security_review"]
    reviewed = [r for r in records if r["evidence_review_status"] == "reviewed"]
    accepted = [r for r in resolved if r["review_status"] == "accepted"]
    return {"review_status_counts": dict(Counter(r["review_status"] for r in records)),
            "screening_backlog": sum(needs_screen(r) for r in records),
            "evidence_backlog": sum(needs_evidence(r) for r in records),
            "current_reviewed_evidence_levels": dict(Counter(r["evidence_decision"]["evidence_level"] for r in reviewed)),
            "current_reviewed_with_locators": len(reviewed),
            "priority_resolved_count": len(priority),
            "priority_accepted_count": sum(r["review_status"] == "accepted" for r in priority),
            "accepted_with_review_priority": dict(Counter(r["review_decision"]["review_priority"] for r in accepted)),
            "priority_agreement_on_accepted": sum(r["priority"] == r["review_decision"]["review_priority"] for r in accepted),
            "review_events": len(events), "events_with_actual_model_tokens": len(known),
            "recorded_model_tokens_sum": sum(known) if known else None,
            "actual_model_tokens": sum(known) if events and len(known) == len(events) else None,
            "qualification": "Acceptance among resolved priority papers is not recall; locators are reviewer-supplied, not verified; token counts only cover recorded events."}
