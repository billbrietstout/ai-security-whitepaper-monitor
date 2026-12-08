#!/usr/bin/env python3
"""Confirm each filled quote appears in the extracted text of its archived source.

  python3 scripts/check_quotes.py

Whitespace and line-break hyphenation are ignored. Other differences fail the
check. A PDF must hash to source_sha256. An HTML page can hash differently on
a later download because some sites add a per-request token. The check then
uses the extracted text. The command needs network access. CI does not run it.
Pass --check-quotes to scripts/validate_whitepapers.py to run it there.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import archive_source  # noqa: E402
import inventory  # noqa: E402
import quote_text  # noqa: E402

EVIDENCE_PATH = inventory.ROOT / "data" / "extraction-evidence.json"
FIELDS = ("axioms", "invariants", "principles")


def quote_problems(evidence: dict | None = None, archive: dict | None = None, fetch=quote_text.download) -> list[str]:
    if evidence is None:
        evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    if archive is None:
        archive = json.loads(inventory.SOURCE_ARCHIVE_PATH.read_text(encoding="utf-8"))
    problems = []
    papers = evidence.get("papers") if isinstance(evidence, dict) else None
    records = archive.get("papers") if isinstance(archive, dict) else None
    if not isinstance(papers, dict) or not isinstance(records, dict):
        return ["quote check: evidence or archive file is missing"]
    loaded: dict[str, tuple[str, quote_text.SourceDoc | None]] = {}
    for wp_id in sorted(papers):
        entry = papers[wp_id]
        if not isinstance(entry, dict):
            continue
        quotes = []
        for field in FIELDS:
            for index, claim in enumerate(entry.get(field) or []):
                if isinstance(claim, dict) and str(claim.get("quote") or "").strip():
                    quotes.append((field, index, claim))
        if not quotes:
            continue
        record = records.get(wp_id)
        if not isinstance(record, dict) or not record.get("source_sha256"):
            problems.append(f"quote check: {wp_id} has a quote and no archived source")
            continue
        url = str(record.get("url") or "")
        if url not in loaded:
            try:
                body, tag = quote_text.load_body(record, fetch)
            except (archive_source.FetchError, OSError, TimeoutError) as exc:
                loaded[url] = (f"error:{exc}", None)
            else:
                if tag == "unmatched":
                    loaded[url] = ("unmatched", None)
                else:
                    try:
                        loaded[url] = (tag, quote_text.document_from_bytes(body))
                    except RuntimeError as exc:
                        loaded[url] = (f"error:{exc}", None)
        tag, doc = loaded[url]
        if tag == "unmatched":
            problems.append(f"quote check: {wp_id} PDF hash does not match the archived source")
            continue
        if doc is None:
            problems.append(f"quote check: {wp_id} source could not be read")
            continue
        full = doc.text
        for field, index, claim in quotes:
            quote = str(claim.get("quote") or "")
            locator = str(claim.get("locator") or "")
            if not quote_text.quote_in_text(quote, full):
                problems.append(f"quote check: {wp_id} {field}[{index}] quote is not in the archived text")
                continue
            if doc.kind == "pdf":
                numbers = []
                for part in quote_text.locator_parts(locator):
                    numbers.extend(quote_text.page_numbers(part))
                if numbers:
                    page_text = "\n".join(
                        doc.pages[number - 1] for number in numbers if 1 <= number <= len(doc.pages)
                    )
                    if not quote_text.quote_in_text(quote, page_text):
                        problems.append(
                            f"quote check: {wp_id} {field}[{index}] quote is not on the recorded page"
                        )
    return problems


def main() -> None:
    problems = quote_problems()
    if problems:
        print("\n".join(problems))
        raise SystemExit(1)
    print("quote check: ok")


if __name__ == "__main__":
    main()
