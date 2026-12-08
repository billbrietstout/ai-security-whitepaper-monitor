#!/usr/bin/env python3
"""Fill empty quotes in data/extraction-evidence.json from archived sources.

  python3 scripts/fill_quotes.py
  python3 scripts/fill_quotes.py --write

The command reads data/source-archive.json and downloads each source. A quote
is copied only when the recorded page or section contains a sentence that
supports the claim. Otherwise quote stays empty and quote_note says why. A
different page is named in the note and the locator is left as recorded.

PDF bytes must hash to source_sha256. HTML pages from some sites add a
per-request token, so a later download can hash differently. The visible text
is what this command reads in that case. The command does not edit issues.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import archive_source  # noqa: E402
import inventory  # noqa: E402
import quote_text  # noqa: E402

EVIDENCE_PATH = inventory.ROOT / "data" / "extraction-evidence.json"
FIELDS = ("axioms", "invariants", "principles")
DESCRIPTION = (
    "Locators for extracted axioms, invariants, and principles, keyed by WP- id. "
    "locator is the page or section. quote is a short exact quotation from that place, "
    "or empty when that place has no sentence that can be copied. An empty quote has "
    "quote_status and quote_note. bullet is the index of the inventory bullet this locator "
    "supports, or null when the stored claim is not the whole current bullet. "
    "Papers with no locator are omitted."
)


def apply_decisions(evidence: dict, archive: dict, fetch=quote_text.download) -> tuple[dict, Counter]:
    counts: Counter = Counter()
    papers = evidence.get("papers")
    records = archive.get("papers") if isinstance(archive.get("papers"), dict) else {}
    if not isinstance(papers, dict):
        return evidence, counts
    bodies: dict[str, tuple[bytes, str]] = {}
    docs: dict[str, quote_text.SourceDoc] = {}
    for wp_id in sorted(papers):
        entry = papers[wp_id]
        record = records.get(wp_id) if isinstance(records, dict) else None
        if not isinstance(entry, dict) or not isinstance(record, dict):
            counts["missing_archive"] += 1
            continue
        url = str(record.get("url") or "")
        if url not in bodies:
            try:
                bodies[url] = quote_text.load_body(record, fetch)
            except (archive_source.FetchError, OSError, TimeoutError) as exc:
                bodies[url] = (b"", f"error:{exc}")
        body, tag = bodies[url]
        if url not in docs and body and not tag.startswith("error"):
            docs[url] = quote_text.document_from_bytes(body)
        doc = docs.get(url)
        for field in FIELDS:
            claims = entry.get(field)
            if not isinstance(claims, list):
                continue
            for claim in claims:
                if not isinstance(claim, dict):
                    continue
                if tag.startswith("error") or doc is None:
                    decision = quote_text.Decision(
                        status="not_found_at_locator",
                        note="source could not be downloaded",
                        detail=tag,
                    )
                else:
                    decision = quote_text.decide(str(claim.get("text") or ""), str(claim.get("locator") or ""), doc, tag)
                _store(claim, decision)
                if decision.quote:
                    counts["filled"] += 1
                else:
                    counts["empty"] += 1
                    counts[f"empty:{decision.status}"] += 1
                    note = decision.note
                    if note.startswith("proposed page:"):
                        counts["proposed_pages"] += 1
                    elif note.startswith("proposed section:"):
                        counts["proposed_sections"] += 1
                    elif note.startswith("proposed paragraph:"):
                        counts["proposed_paragraphs"] += 1
                    else:
                        counts[f"note:{note}"] += 1
                counts["claims"] += 1
        counts["papers"] += 1
        digest = hashlib.sha256(body).hexdigest() if body else ""
        print(
            f"{wp_id} {tag if not tag.startswith('error') else 'download_error'} "
            f"sha256={digest[:12]}",
            flush=True,
        )
    evidence["description"] = DESCRIPTION
    return evidence, counts


def _store(claim: dict, decision: quote_text.Decision) -> None:
    claim["quote"] = decision.quote
    if decision.quote:
        claim.pop("quote_status", None)
        claim.pop("quote_note", None)
        return
    claim["quote_status"] = decision.status or "not_found_at_locator"
    claim["quote_note"] = decision.note or "no supporting sentence at the recorded locator"


def format_counts(counts: Counter) -> str:
    lines = [
        f"quotes filled: {counts['filled']}",
        f"quotes left empty: {counts['empty']}",
        f"proposed page corrections: {counts['proposed_pages']}",
        f"proposed section corrections: {counts['proposed_sections']}",
        f"proposed paragraph corrections: {counts['proposed_paragraphs']}",
    ]
    for key in sorted(counts):
        if key.startswith("note:"):
            lines.append(f"  {counts[key]} {key[5:]}")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="write data/extraction-evidence.json")
    args = parser.parse_args()
    evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    archive = json.loads(inventory.SOURCE_ARCHIVE_PATH.read_text(encoding="utf-8"))
    evidence, counts = apply_decisions(evidence, archive)
    print(format_counts(counts))
    if args.write:
        EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote {EVIDENCE_PATH}")


if __name__ == "__main__":
    main()
