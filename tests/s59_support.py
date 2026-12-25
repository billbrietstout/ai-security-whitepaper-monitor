"""Helpers for S59 Phase 1 tests. No live assessments. No model calls."""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "tests" / "fixtures" / "s59" / "examples"

DIGEST = "a" * 64
VERSION = "v1"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dump(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def digest(value) -> str:
    return sha256_bytes(dump(value))


def actor(name="EXAMPLE-RECORDER", version="illustrative-1", kind="model"):
    return {"type": kind, "name": name, "version": version}


def paper_row(wp_id: str, *, extracted=False, url=None, k="org"):
    mark = "as a reference cited by a monitored paper" if k == "research" else ""
    return {
        "wp_id": wp_id,
        "url": url or f"https://example.invalid/{wp_id}.pdf",
        "decision": "include",
        "state": "open",
        "axioms": ["a claim"] if extracted else [],
        "invariants": [],
        "principles": [],
        "legacy_sheet_row": mark,
        "legacy_notes": "Evidence\n- Evidence level: theoretical",
        "extracted": extracted,
        "x": "extracted" if extracted else "metadata",
        "title": wp_id,
        "source_org": "Example Lab",
    }


def assessment_record(wp_id: str, *, basis="metadata", kind="paper", digest_hex=DIGEST, version=VERSION):
    return {
        "wp_id": wp_id,
        "assessment_basis": basis,
        "source_kind": kind,
        "source_version": version,
        "source_digest": digest_hex,
    }


def screen(subject_id, *, kind="paper", outcome="no_coverage", method="full_read",
           ev_basis="full-text-reviewed", run_type="initial_assessment",
           trigger_reason=None, reviewer=None, version=VERSION, digest_hex=DIGEST,
           evidence_id="SE-20261224-0001", claim_id="GC-agent-identity-001",
           recorded_on="2026-12-24", primary=False, locator=None):
    return {
        "schema_version": "s59-evidence/1.0.0",
        "record_type": "claim_screen",
        "evidence_id": evidence_id,
        "claim_id": claim_id,
        "claim_version": 1,
        "subject_type": kind,
        "subject_id": subject_id,
        "source_version": version,
        "source_digest": digest_hex,
        "outcome": outcome,
        "method": method,
        "ev_basis": ev_basis,
        "primary_for_claim": primary,
        "locator": locator,
        "run_type": run_type,
        "trigger_reason": trigger_reason,
        "reviewer": reviewer or actor(),
        "recorded_on": recorded_on,
    }


def search(*, scope="in_corpus", source_name="monitor_metadata", hits=None,
           evidence_id="CS-20261224-001", claim_id="GC-agent-identity-001",
           query="authenticator AND agent identity"):
    hits = list(hits or [])
    return {
        "schema_version": "s59-evidence/1.0.0",
        "record_type": "claim_search",
        "evidence_id": evidence_id,
        "claim_id": claim_id,
        "claim_version": 1,
        "scope_class": scope,
        "source_name": source_name,
        "searched_on": "2026-12-24",
        "searched_by": actor(),
        "queries": [{"query": query, "results_count": len(hits), "hits": hits}],
    }


def claim():
    return {
        "schema_version": "s59-evidence/1.0.0",
        "record_type": "gap_claim",
        "claim_id": "GC-agent-identity-001",
        "claim_version": 1,
        "gap_index_key": "agent-identity",
        "claim_text": "ILLUSTRATIVE: no monitored source requires recording approver authenticator strength with the agent identity.",
        "terms": ["authenticator", "agent identity"],
        "outside_sources": ["arxiv_api"],
        "supersedes_version": None,
    }


def git_repo(path: Path, files: dict[str, bytes], *, on_master=True) -> str:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", "master"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "s59-tests@example.invalid"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "S59 Tests"], cwd=path, check=True, capture_output=True)
    for rel, data in files.items():
        dest = path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    subprocess.run(["git", "add", "-A"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "s59 test corpus"], cwd=path, check=True, capture_output=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()
    subprocess.run(["git", "remote", "add", "origin", str(path)], cwd=path, check=True, capture_output=True)
    if on_master:
        subprocess.run(
            ["git", "update-ref", "refs/remotes/origin/master", sha],
            cwd=path, check=True, capture_output=True,
        )
    return sha


def required_talks():
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import gap_promotion
    return list(gap_promotion.REQUIRED_TALKS)
