#!/usr/bin/env python3
"""Check data/whitepapers.json against the schema, the WP- id rules, and GitHub.

  python3 scripts/validate_whitepapers.py

The check fails when:

- the file does not match schemas/whitepapers.schema.json
- a WP- id is repeated, malformed, or tied to two URLs
- data/extraction-evidence.json does not match its schema, names an unknown WP- id, or points a bullet index at the wrong claim
- data/source-archive.json does not match its schema, names an unknown WP- id, or disagrees with the paper fields
- data/assessments/ has an unexpected file or subfolder, a non-canonical name, malformed JSON, or a record that is not a full 32-field paper_assessment
- --check-quotes is set and a filled quote is not in the extracted text of its archived source
- an id in an earlier export on the base branch has moved to another URL
- a record points at an issue number that does not exist
- the file does not match a fresh read of the issues

Set GITHUB_TOKEN or GH_TOKEN. The token is not printed.
Set VALIDATION_BASE_REF to the branch that holds the last accepted export
(default: master). If that branch has no data/whitepapers.json yet, the
history check is skipped and this file becomes the first id registry.

  python3 scripts/validate_whitepapers.py --schema-only
  python3 scripts/validate_whitepapers.py --check-quotes

--schema-only checks the schema and the WP- id rules. It does not call
GitHub. --check-quotes downloads each archived source and checks that every
filled quote appears in its extracted text. That flag needs network access.
CI does not pass it. Install the checker with:

  python3 -m pip install -r scripts/requirements.txt
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import inventory  # noqa: E402
import s59_schema  # noqa: E402

ROOT = inventory.ROOT
SCHEMA_PATH = ROOT / "schemas" / "whitepapers.schema.json"
EVIDENCE_PATH = ROOT / "data" / "extraction-evidence.json"
EVIDENCE_SCHEMA_PATH = ROOT / "schemas" / "extraction-evidence.schema.json"
ARCHIVE_SCHEMA_PATH = ROOT / "schemas" / "source-archive.schema.json"
CLAIM_FIELDS = ("axioms", "invariants", "principles")
MISSING_JSONSCHEMA = (
    "jsonschema is not installed. "
    "Run: python3 -m pip install -r scripts/requirements.txt"
)


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def schema_problems(document: dict, schema: dict, label: str) -> list[str]:
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        raise SystemExit(MISSING_JSONSCHEMA) from None

    validator = Draft202012Validator(schema)
    problems = []
    for error in sorted(validator.iter_errors(document), key=lambda item: list(item.path)):
        location = "/".join(str(part) for part in error.path) or "(file)"
        problems.append(f"{label}: {location}: {error.message}")
    return problems


def check_schema(document: dict) -> list[str]:
    return schema_problems(document, load_schema(), "schema")


def _load_object(path: Path, label: str) -> tuple[dict | None, list[str]]:
    rel = path.relative_to(ROOT)
    if not path.exists():
        return None, [f"{label}: missing {rel}"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None, [f"{label}: {rel} is not valid JSON"]
    if not isinstance(data, dict):
        return None, [f"{label}: {rel} must be a JSON object"]
    return data, []


def _same_text(left: str, right: str) -> bool:
    return re.sub(r"\s+", " ", left.strip()) == re.sub(r"\s+", " ", right.strip())


def check_extraction_evidence(document: dict, evidence: dict | None = None) -> list[str]:
    """Check locator structure, WP- ids, and bullet indexes.

    When bullet is an integer, that index must exist on the current paper and
    the stored claim text must match that bullet. A null bullet is allowed.
    A claim needs a locator or a quote.
    """
    if evidence is None:
        evidence, problems = _load_object(EVIDENCE_PATH, "extraction evidence")
        if evidence is None:
            return problems
    else:
        problems = []
    schema = json.loads(EVIDENCE_SCHEMA_PATH.read_text(encoding="utf-8"))
    problems.extend(schema_problems(evidence, schema, "extraction evidence"))
    entries = evidence.get("papers")
    if not isinstance(entries, dict):
        return problems
    papers = {
        paper["wp_id"]: paper
        for paper in document.get("papers", [])
        if isinstance(paper, dict) and isinstance(paper.get("wp_id"), str)
    }
    registry = {
        entry["wp_id"]
        for entry in document.get("id_registry", [])
        if isinstance(entry, dict) and isinstance(entry.get("wp_id"), str)
    }
    for wp_id, entry in entries.items():
        if wp_id not in registry:
            problems.append(f"extraction evidence: {wp_id} is not in the inventory")
            continue
        if not isinstance(entry, dict):
            continue
        paper = papers.get(wp_id)
        claim_count = 0
        for field in CLAIM_FIELDS:
            claims = entry.get(field)
            if not isinstance(claims, list):
                continue
            claim_count += len(claims)
            bullets = list(paper.get(field) or []) if paper is not None else []
            for index, claim in enumerate(claims):
                if not isinstance(claim, dict):
                    continue
                locator = claim.get("locator")
                quote = claim.get("quote")
                if isinstance(locator, str) and isinstance(quote, str) and not locator.strip() and not quote.strip():
                    problems.append(f"extraction evidence: {wp_id} {field}[{index}] needs a locator or a quote")
                status = claim.get("quote_status")
                note = claim.get("quote_note")
                if isinstance(quote, str) and quote.strip() and status:
                    problems.append(
                        f"extraction evidence: {wp_id} {field}[{index}] sets quote_status on a filled quote"
                    )
                if status == "proposed_page" and (not isinstance(note, str) or "proposed page:" not in note):
                    problems.append(
                        f"extraction evidence: {wp_id} {field}[{index}] proposed page needs a note"
                    )
                bullet = claim.get("bullet")
                if not isinstance(bullet, int):
                    continue
                if paper is None:
                    problems.append(f"extraction evidence: {wp_id} sets a bullet index and has no current paper")
                    continue
                if bullet >= len(bullets):
                    problems.append(
                        f"extraction evidence: {wp_id} {field}[{index}] bullet {bullet} is outside the current list"
                    )
                    continue
                text = claim.get("text")
                if isinstance(text, str) and not _same_text(text, str(bullets[bullet])):
                    problems.append(
                        f"extraction evidence: {wp_id} {field} bullet {bullet} does not match the current inventory bullet"
                    )
        if claim_count == 0:
            problems.append(f"extraction evidence: {wp_id} has no locators")
    return problems


def check_source_archive(document: dict, archive: dict | None = None) -> list[str]:
    """Check archive structure, WP- ids, and that the paper fields match the record."""
    if archive is None:
        archive, problems = _load_object(inventory.SOURCE_ARCHIVE_PATH, "source archive")
        if archive is None:
            return problems
    else:
        problems = []
    schema = json.loads(ARCHIVE_SCHEMA_PATH.read_text(encoding="utf-8"))
    problems.extend(schema_problems(archive, schema, "source archive"))
    records = archive.get("papers")
    if not isinstance(records, dict):
        return problems
    registry = {
        entry["wp_id"]: entry
        for entry in document.get("id_registry", [])
        if isinstance(entry, dict) and isinstance(entry.get("wp_id"), str)
    }
    papers = {
        paper["wp_id"]: paper
        for paper in document.get("papers", [])
        if isinstance(paper, dict) and isinstance(paper.get("wp_id"), str)
    }
    for wp_id, record in records.items():
        entry = registry.get(wp_id)
        if entry is None:
            problems.append(f"source archive: {wp_id} is not in the inventory")
            continue
        if not isinstance(record, dict):
            continue
        url = record.get("url")
        if isinstance(url, str) and inventory.normalize_url(url) != entry.get("url"):
            problems.append(f"source archive: {wp_id} URL does not match the inventory")
        paper = papers.get(wp_id)
        if paper is None:
            continue
        for key in inventory.ARCHIVE_FIELDS:
            recorded = record.get(key) or ""
            exported = paper.get(key) or ""
            if recorded != exported:
                problems.append(f"source archive: {wp_id} {key} does not match the inventory")
    for paper in document.get("papers", []):
        if not isinstance(paper, dict):
            continue
        wp_id = paper.get("wp_id")
        sha = paper.get("source_sha256") or ""
        when = paper.get("source_archived_at") or ""
        if bool(sha) != bool(when):
            problems.append(f"source archive: {wp_id} needs both source_sha256 and source_archived_at")
        if any(paper.get(key) for key in inventory.ARCHIVE_FIELDS) and wp_id not in records:
            problems.append(f"source archive: {wp_id} has archive fields and no archive record")
    return problems


def check_assessments(document: dict, assessments_dir: Path | None = None) -> list[str]:
    """Check data/assessments against the 32-field paper_assessment schema.

    Top-level .gitkeep and README.md are allowed. Subfolders, uppercase
    .JSON names, stray files, thin records, and malformed JSON fail.
    """
    directory = (
        assessments_dir if assessments_dir is not None else s59_schema.ASSESSMENTS_DIR
    )
    paths, problems = s59_schema.scan_assessment_directory(directory)
    included = {
        paper["wp_id"]
        for paper in document.get("papers") or []
        if isinstance(paper, dict)
        and paper.get("decision") == "include"
        and paper.get("state") == "open"
        and isinstance(paper.get("wp_id"), str)
    }
    seen: set[str] = set()
    schema = s59_schema.load_assessment_schema()
    for path in paths:
        wp_id = path.stem
        try:
            data = s59_schema.load_public_json(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            problems.append(f"assessment {wp_id}: not valid public JSON: {exc}")
            continue
        if not isinstance(data, dict):
            problems.append(f"assessment {wp_id}: must be a JSON object")
            continue
        if wp_id in seen:
            problems.append(f"assessment {wp_id}: duplicate file")
        seen.add(wp_id)
        if wp_id not in included:
            problems.append(
                f"assessment {wp_id}: wp_id is not an included open paper"
            )
        problems.extend(
            s59_schema.paper_assessment_record_problems(data, wp_id, schema)
        )
    return problems


def check_ids(document: dict) -> list[str]:
    problems = []
    seen_ids: dict[str, tuple[str, int]] = {}
    seen_issues: dict[int, str] = {}
    registry = document.get("id_registry")
    papers = document.get("papers")
    if not isinstance(registry, list) or not isinstance(papers, list):
        return ["id check: papers and id_registry must be arrays"]

    for entry in registry:
        if not isinstance(entry, dict):
            problems.append("id check: a registry entry is not an object")
            continue
        wp_id = entry.get("wp_id")
        url_key = entry.get("url")
        issue_number = entry.get("issue_number")
        if not isinstance(wp_id, str) or not inventory.WP_ID_RE.fullmatch(wp_id):
            problems.append(f"id check: registry id {wp_id!r} is not WP- and four digits")
            continue
        if not isinstance(issue_number, int):
            problems.append(f"id check: {wp_id} is missing issue_number")
            continue
        if not isinstance(url_key, str) or not url_key:
            problems.append(f"id check: {wp_id} has an empty URL")
            continue
        normalized = inventory.normalize_url(url_key)
        if normalized != url_key:
            problems.append(f"id check: registry URL for {wp_id} is not normalized")
        if wp_id in seen_ids and seen_ids[wp_id] != (normalized, issue_number):
            problems.append(f"id check: {wp_id} is tied to two issues")
        if issue_number in seen_issues and seen_issues[issue_number] != wp_id:
            problems.append(f"id check: issue {issue_number} has both {seen_issues[issue_number]} and {wp_id}")
        seen_ids[wp_id] = (normalized, issue_number)
        seen_issues[issue_number] = wp_id

    paper_ids: set[str] = set()
    paper_issues: set[int] = set()
    for paper in papers:
        if not isinstance(paper, dict):
            problems.append("id check: a paper is not an object")
            continue
        wp_id = paper.get("wp_id")
        url = paper.get("url")
        issue_number = paper.get("issue_number")
        if not isinstance(wp_id, str) or not isinstance(url, str) or not isinstance(issue_number, int):
            problems.append("id check: a paper is missing wp_id, url, or issue_number")
            continue
        if wp_id in paper_ids:
            problems.append(f"id check: {wp_id} is used by more than one paper")
        paper_ids.add(wp_id)
        if issue_number in paper_issues:
            problems.append(f"id check: issue {issue_number} is used by more than one paper")
        paper_issues.add(issue_number)
        url_key = inventory.normalize_url(url)
        if seen_ids.get(wp_id) != (url_key, issue_number):
            problems.append(
                f"id check: {wp_id} does not match the registry for issue {issue_number}"
            )
        for duplicate in paper.get("duplicate_issue_numbers", []):
            if duplicate in paper_issues or duplicate in seen_issues:
                problems.append(f"id check: folded issue {duplicate} also has its own WP- id")
    return problems


def check_history(current: dict, previous: dict | None) -> list[str]:
    """Ids already published on the base branch must stay on the same URL."""
    if previous is None:
        return []
    problems = []
    current_by_id = {
        entry["wp_id"]: entry
        for entry in current.get("id_registry", [])
        if isinstance(entry, dict) and "wp_id" in entry
    }
    for entry in previous.get("id_registry", []):
        if not isinstance(entry, dict):
            continue
        wp_id = entry.get("wp_id")
        url = entry.get("url")
        issue_number = entry.get("issue_number")
        if not isinstance(wp_id, str) or not isinstance(url, str):
            continue
        if wp_id not in current_by_id:
            problems.append(f"stable id: {wp_id} was removed from the registry")
            continue
        current_entry = current_by_id[wp_id]
        if current_entry.get("url") != url:
            problems.append(f"stable id: {wp_id} moved from {url} to {current_entry.get('url')}")
        if issue_number is not None and current_entry.get("issue_number") != issue_number:
            problems.append(
                f"stable id: {wp_id} moved from issue {issue_number} to issue {current_entry.get('issue_number')}"
            )
    return problems


def load_base_document(ref: str) -> dict | None:
    try:
        raw = subprocess.check_output(
            ["git", "show", f"origin/{ref}:data/whitepapers.json"],
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.CalledProcessError:
        return None
    try:
        return json.loads(raw.decode())
    except json.JSONDecodeError:
        raise SystemExit(f"origin/{ref}:data/whitepapers.json is not valid JSON.") from None


def issue_numbers(document: dict) -> set[int]:
    numbers: set[int] = set()
    for paper in document.get("papers", []):
        numbers.add(int(paper["issue_number"]))
        for duplicate in paper.get("duplicate_issue_numbers", []):
            numbers.add(int(duplicate))
    return numbers


def compare_documents(rebuilt: dict, committed: dict) -> list[str]:
    problems = []
    rebuilt_papers = {paper["wp_id"]: paper for paper in rebuilt["papers"]}
    committed_papers = {paper["wp_id"]: paper for paper in committed["papers"]}
    missing = sorted(set(rebuilt_papers) - set(committed_papers))
    extra = sorted(set(committed_papers) - set(rebuilt_papers))
    for wp_id in missing:
        paper = rebuilt_papers[wp_id]
        problems.append(f"export is missing {wp_id} for issue #{paper['issue_number']}")
    for wp_id in extra:
        paper = committed_papers[wp_id]
        problems.append(f"export has {wp_id} for issue #{paper['issue_number']} and the issues do not")
    for wp_id in sorted(set(rebuilt_papers) & set(committed_papers)):
        if rebuilt_papers[wp_id] != committed_papers[wp_id]:
            changed = [
                key for key in rebuilt_papers[wp_id]
                if rebuilt_papers[wp_id].get(key) != committed_papers[wp_id].get(key)
            ]
            shown = ", ".join(changed[:8])
            problems.append(f"export {wp_id} differs from issue #{committed_papers[wp_id]['issue_number']}: {shown}")
    rebuilt_registry = [(entry["wp_id"], entry["url"]) for entry in rebuilt["id_registry"]]
    committed_registry = [(entry["wp_id"], entry["url"]) for entry in committed["id_registry"]]
    if rebuilt_registry != committed_registry:
        problems.append("id registry does not match the issues plus the ids already reserved in this file")
    for key in ("version", "source", "repository", "sheet"):
        if rebuilt.get(key) != committed.get(key):
            problems.append(f"{key} in the file does not match this export")
    return problems


def check_issue_links(document: dict, issues: list[dict], repository: str) -> list[str]:
    live = {int(issue["number"]): issue for issue in issues if "pull_request" not in issue}
    problems = []
    for paper in document["papers"]:
        number = int(paper["issue_number"])
        issue = live.get(number)
        if issue is None:
            problems.append(f"{paper['wp_id']} links to issue #{number}, and that issue does not exist")
            continue
        expected_url = f"https://github.com/{repository}/issues/{number}"
        if paper.get("issue_url") != expected_url or issue.get("html_url") != expected_url:
            problems.append(f"{paper['wp_id']} issue URL does not match issue #{number}")
        for duplicate in paper.get("duplicate_issue_numbers", []):
            if int(duplicate) not in live:
                problems.append(
                    f"{paper['wp_id']} lists duplicate issue #{duplicate}, and that issue does not exist"
                )
    live_numbers = set(live)
    exported = issue_numbers(document)
    for number in sorted(live_numbers - exported):
        title = str(live[number].get("title") or "")
        problems.append(f"issue #{number} is not in the export ({title})")
    for number in sorted(exported - live_numbers):
        problems.append(f"the export lists issue #{number}, and that issue does not exist")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--schema-only",
        action="store_true",
        help="check the schema and the WP- id rules, and do not call GitHub",
    )
    parser.add_argument(
        "--check-quotes",
        action="store_true",
        help="download archived sources and confirm each filled quote is in the extracted text. Needs network. CI does not pass this flag.",
    )
    args = parser.parse_args()
    if not inventory.JSON_PATH.exists():
        raise SystemExit(f"Missing {inventory.JSON_PATH}.")
    g10 = s59_schema.repository_g10_problems(ROOT, s59_schema.ASSESSMENTS_DIR)
    if g10:
        print("\n".join(g10))
        raise SystemExit(1)
    document = json.loads(inventory.JSON_PATH.read_text(encoding="utf-8"))
    problems = check_schema(document) + check_ids(document)
    problems.extend(check_extraction_evidence(document))
    problems.extend(check_source_archive(document))
    problems.extend(check_assessments(document))
    if args.check_quotes and not problems:
        import check_quotes

        problems.extend(check_quotes.quote_problems())
    if args.schema_only:
        if problems:
            print("\n".join(problems))
            raise SystemExit(1)
        evidence, _ = _load_object(EVIDENCE_PATH, "extraction evidence")
        archive, _ = _load_object(inventory.SOURCE_ARCHIVE_PATH, "source archive")
        locator_count = len(evidence.get("papers", {})) if isinstance(evidence, dict) else 0
        archive_count = len(archive.get("papers", {})) if isinstance(archive, dict) else 0
        record_paths, _ = s59_schema.scan_assessment_directory(s59_schema.ASSESSMENTS_DIR)
        print(
            "validate-whitepapers: schema ok "
            f"({len(document['papers'])} papers, {locator_count} with locators, "
            f"{archive_count} archived sources, {len(record_paths)} assessment records)"
        )
        return
    if problems:
        print("\n".join(problems))
        raise SystemExit(1)

    ref = os.environ.get("VALIDATION_BASE_REF", "master").strip() or "master"
    if not re_fullmatch_ref(ref):
        raise SystemExit("VALIDATION_BASE_REF must be a branch name.")
    previous = load_base_document(ref)
    if previous is None:
        print(f"No data/whitepapers.json on origin/{ref} yet. This file is the first WP- id registry.")
    else:
        problems.extend(check_history(document, previous))
    if problems:
        print("\n".join(problems))
        raise SystemExit(1)

    repository = document["repository"]
    issues = inventory.fetch_issues(repository)
    problems.extend(check_issue_links(document, issues, repository))
    rebuilt = inventory.build_inventory(
        issues,
        registry=list(document["id_registry"]),
        updated=document.get("updated", ""),
        repository=repository,
    )
    problems.extend(compare_documents(rebuilt, document))
    if problems:
        print("\n".join(problems))
        raise SystemExit(1)
    evidence, _ = _load_object(EVIDENCE_PATH, "extraction evidence")
    archive, _ = _load_object(inventory.SOURCE_ARCHIVE_PATH, "source archive")
    locator_count = len(evidence.get("papers", {})) if isinstance(evidence, dict) else 0
    archive_count = len(archive.get("papers", {})) if isinstance(archive, dict) else 0
    record_paths, _ = s59_schema.scan_assessment_directory(s59_schema.ASSESSMENTS_DIR)
    print(
        "validate-whitepapers: ok "
        f"({len(document['papers'])} papers, {len(issues)} issues, "
        f"{locator_count} with locators, {archive_count} archived sources, "
        f"{len(record_paths)} assessment records)"
    )


def re_fullmatch_ref(ref: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9._/-]+", ref)) and ".." not in ref and not ref.startswith("-")


if __name__ == "__main__":
    main()
