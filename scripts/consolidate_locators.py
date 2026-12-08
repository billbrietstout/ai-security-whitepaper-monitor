#!/usr/bin/env python3
"""Copy locators from the dated extraction files into data/extraction-evidence.json.

  python3 scripts/consolidate_locators.py
  python3 scripts/consolidate_locators.py --write

The dated files are data/extraction-evidence-2026-09-28.json and
data/extraction-evidence-2026-10-03.json. Each bullet there has a ref, which
is a page or a section. Those runs did not store a separate quotation.

A paper is copied when its normalized URL matches one inventory paper, or
when it matches several inventory papers that have the same axioms,
invariants, and principles. Each of those WP- ids gets the same locators.
A URL that matches papers whose bullets differ is reported and skipped.
A row with no bullets is skipped. Nothing is invented for a paper that is
not in the dated files.

--write refreshes the tracked file from those rules. A quote already stored
for the same claim is kept. A WP- id that was added by hand is kept. The
default prints the counts and does not write.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import inventory  # noqa: E402

ROOT = inventory.ROOT
EVIDENCE_PATH = ROOT / "data" / "extraction-evidence.json"
DATED_PATHS = (
    ROOT / "data" / "extraction-evidence-2026-09-28.json",
    ROOT / "data" / "extraction-evidence-2026-10-03.json",
)
FIELDS = ("axioms", "invariants", "principles")
DESCRIPTION = (
    "Locators for extracted axioms, invariants, and principles, keyed by WP- id. "
    "locator is the page or section. quote is a short exact quotation from that place. "
    "bullet is the index of the inventory bullet this locator supports, or null when "
    "the stored claim is not the whole current bullet. The 2026-09-28 and 2026-10-03 "
    "runs stored a page or section in ref and did not store a separate quotation, "
    "so quote is empty unless someone fills it in later. Papers with no locator in "
    "those files are omitted."
)


def norm_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def bullet_index(bullets: list, text: str):
    want = norm_text(text)
    for index, bullet in enumerate(bullets):
        if norm_text(str(bullet)) == want:
            return index
    return None


def _pairs(item: dict, field: str) -> list[tuple[str, str]]:
    rows = []
    value = item.get(field)
    if not isinstance(value, list):
        return rows
    for bullet in value:
        if isinstance(bullet, dict):
            text = str(bullet.get("text") or "").strip()
            ref = str(bullet.get("ref") or "").strip()
        elif isinstance(bullet, str):
            text = bullet.strip()
            ref = ""
        else:
            continue
        if text and ref:
            rows.append((text, ref))
    return rows


def item_claims(item: dict) -> dict[str, list[tuple[str, str]]]:
    """Return axiom, invariant, and principle pairs as (text, ref)."""
    invariants = _pairs(item, "invariants")
    if not invariants:
        invariants = _pairs(item, "invariables")
    return {
        "axioms": _pairs(item, "axioms"),
        "invariants": invariants,
        "principles": _pairs(item, "principles"),
    }


def _signature(paper: dict) -> tuple:
    return tuple(tuple(paper.get(field) or []) for field in FIELDS)


def _claims_for(paper: dict, claims: dict[str, list[tuple[str, str]]]) -> dict[str, list]:
    built = {}
    for field in FIELDS:
        built[field] = []
        bullets = list(paper.get(field) or [])
        for text, ref in claims[field]:
            built[field].append(
                {
                    "bullet": bullet_index(bullets, text),
                    "text": text,
                    "locator": ref,
                    "quote": "",
                }
            )
    return built


def consolidate(inventory_doc: dict, dated: list[tuple[str, list]]) -> tuple[dict, dict]:
    """Return (evidence document, counts). The document has no updated date."""
    by_url: dict[str, list[dict]] = {}
    for paper in inventory_doc.get("papers") or []:
        if isinstance(paper, dict) and paper.get("url") and paper.get("wp_id"):
            by_url.setdefault(inventory.normalize_url(str(paper["url"])), []).append(paper)

    papers: dict[str, dict] = {}
    skipped_no_claims = 0
    ambiguous: list[str] = []
    unmatched: list[str] = []
    for label, rows in dated:
        rel = label
        for item in rows:
            if not isinstance(item, dict):
                continue
            claims = item_claims(item)
            if not any(claims[field] for field in FIELDS):
                skipped_no_claims += 1
                continue
            url = inventory.normalize_url(str(item.get("link") or ""))
            hits = by_url.get(url) or []
            if not hits:
                unmatched.append(url or "(empty link)")
                continue
            signatures = {_signature(paper) for paper in hits}
            if len(signatures) != 1:
                ambiguous.append(url)
                continue
            for paper in hits:
                wp_id = paper["wp_id"]
                entry = _claims_for(paper, claims)
                entry["copied_from"] = rel
                papers[wp_id] = entry

    document = {
        "version": 1,
        "description": DESCRIPTION,
        "papers": {wp_id: papers[wp_id] for wp_id in sorted(papers)},
    }
    claim_rows = []
    null_papers = []
    for wp_id, entry in document["papers"].items():
        saw_null = False
        for field in FIELDS:
            for claim in entry[field]:
                claim_rows.append(claim)
                if claim["bullet"] is None:
                    saw_null = True
        if saw_null:
            null_papers.append(wp_id)
    inventory_papers = len(inventory_doc.get("papers") or [])
    counts = {
        "papers": len(document["papers"]),
        "inventory_papers": inventory_papers,
        "papers_without_locators": inventory_papers - len(document["papers"]),
        "claims": len(claim_rows),
        "claims_with_bullet": sum(1 for claim in claim_rows if claim["bullet"] is not None),
        "claims_without_bullet": sum(1 for claim in claim_rows if claim["bullet"] is None),
        "skipped_no_claims": skipped_no_claims,
        "ambiguous": ambiguous,
        "unmatched": unmatched,
        "null_bullet_papers": null_papers,
    }
    return document, counts


def merge_kept(generated: dict, existing: dict | None) -> dict:
    """Keep quotes and hand-added papers already stored in the tracked file."""
    if not isinstance(existing, dict):
        return generated
    old_papers = existing.get("papers") if isinstance(existing.get("papers"), dict) else {}
    for wp_id, entry in generated["papers"].items():
        previous = old_papers.get(wp_id)
        if not isinstance(previous, dict):
            continue
        for field in FIELDS:
            stored = {}
            for claim in previous.get(field) or []:
                if isinstance(claim, dict):
                    stored[(claim.get("text"), claim.get("locator"))] = claim
            for claim in entry[field]:
                previous_claim = stored.get((claim["text"], claim["locator"]))
                if not isinstance(previous_claim, dict):
                    continue
                quote = str(previous_claim.get("quote") or "")
                if quote:
                    claim["quote"] = quote
                    continue
                status = previous_claim.get("quote_status")
                note = previous_claim.get("quote_note")
                if isinstance(status, str) and status:
                    claim["quote_status"] = status
                if isinstance(note, str) and note:
                    claim["quote_note"] = note
    for wp_id, previous in old_papers.items():
        if wp_id not in generated["papers"] and isinstance(previous, dict):
            generated["papers"][wp_id] = previous
    generated["papers"] = {wp_id: generated["papers"][wp_id] for wp_id in sorted(generated["papers"])}
    if isinstance(existing.get("description"), str) and existing["description"].strip():
        generated["description"] = existing["description"]
    if isinstance(existing.get("updated"), str):
        generated["updated"] = existing["updated"]
    return generated


def locator_problems(generated: dict, committed: dict) -> list[str]:
    """Report a copied paper whose locators differ, or a copied paper that is missing.

    Extra WP- ids in the tracked file are allowed. Quotes are not compared.
    """
    problems = []
    got_papers = committed.get("papers") if isinstance(committed.get("papers"), dict) else {}
    for wp_id, entry in generated["papers"].items():
        got = got_papers.get(wp_id)
        if not isinstance(got, dict):
            problems.append(f"missing {wp_id}")
            continue
        if got.get("copied_from") != entry.get("copied_from"):
            problems.append(f"{wp_id} copied_from differs")
        for field in FIELDS:
            expected = [(claim["bullet"], claim["text"], claim["locator"]) for claim in entry[field]]
            actual = []
            for claim in got.get(field) or []:
                if isinstance(claim, dict):
                    actual.append((claim.get("bullet"), claim.get("text"), claim.get("locator")))
            if actual != expected:
                problems.append(f"{wp_id} {field} locators differ from the dated files")
    return problems


def load_dated(paths: tuple[Path, ...] = DATED_PATHS) -> list[tuple[str, list]]:
    loaded = []
    for path in paths:
        if not path.exists():
            raise SystemExit(f"Missing {path.relative_to(ROOT)}.")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise SystemExit(f"{path.name} must be a JSON array.")
        loaded.append((str(path.relative_to(ROOT)), data))
    return loaded


def format_counts(counts: dict) -> str:
    lines = [
        f"papers with locators: {counts['papers']}",
        f"papers with none: {counts['papers_without_locators']}",
        f"inventory papers: {counts['inventory_papers']}",
        f"claims: {counts['claims']}",
        f"claims with a bullet index: {counts['claims_with_bullet']}",
        f"claims with no bullet index: {counts['claims_without_bullet']}",
        f"dated rows with no bullets: {counts['skipped_no_claims']}",
        f"papers whose bullet index is empty: {', '.join(counts['null_bullet_papers']) or '(none)'}",
    ]
    if counts["unmatched"]:
        lines.append("unmatched URLs:")
        lines.extend(f"  {url}" for url in counts["unmatched"])
    if counts["ambiguous"]:
        lines.append("URLs whose papers do not share the same bullets:")
        lines.extend(f"  {url}" for url in counts["ambiguous"])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="write data/extraction-evidence.json")
    args = parser.parse_args()
    inventory_doc = inventory.load_inventory()
    if inventory_doc is None:
        raise SystemExit(f"Missing {inventory.JSON_PATH.relative_to(ROOT)}.")
    generated, counts = consolidate(inventory_doc, load_dated())
    print(format_counts(counts))
    if not args.write:
        if EVIDENCE_PATH.exists():
            committed = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
            problems = locator_problems(generated, committed)
            if problems:
                print("\n".join(problems))
                raise SystemExit(1)
            print(f"{EVIDENCE_PATH.relative_to(ROOT)} matches the dated files.")
        return
    existing = None
    if EVIDENCE_PATH.exists():
        existing = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    merged = merge_kept(generated, existing)
    if "updated" not in merged:
        from datetime import date

        merged["updated"] = date.today().isoformat()
    # Keep description, updated, then papers, in that order.
    body = {
        "version": 1,
        "updated": merged.get("updated"),
        "description": merged.get("description") or DESCRIPTION,
        "papers": merged["papers"],
    }
    EVIDENCE_PATH.write_text(json.dumps(body, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {EVIDENCE_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
