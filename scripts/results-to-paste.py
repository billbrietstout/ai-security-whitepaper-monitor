#!/usr/bin/env python3
"""Turn old extraction results into local paste files.

The Google Sheet was retired on 2026-10-31. This script does not call the
sheet. The live inventory is GitHub issues. See README.md.

The tracked locators live in data/extraction-evidence.json. This command
still writes data/extraction-evidence-<date>.json from a local refresh
folder. It does not update the tracked file.

Turn refresh-run extraction results into Google Sheets paste files.

  python3 scripts/results-to-paste.py work/refresh-2026-10-03 --date 2026-10-03 --mosaic-start 107

Reads every results-*.json in the folder (format: work/refresh-*/EXTRACTION-BRIEF.md),
keeps include=true items, and writes one TSV per tab and action under data/:
refresh-<date>-<tab>-<action>.tsv. MOSAIC rows get a leading # starting at
--mosaic-start; other tabs have no # column. Bullet refs go to
data/extraction-evidence-<date>.json.
"""

import argparse
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

_spec = importlib.util.spec_from_file_location("build_paste_files", ROOT / "scripts" / "build-paste-files.py")
_bpf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_bpf)

TAB_ORDER = ["MOSAIC", "Peer SDOs", "Coalitions", "Government", "Vendor labs"]


def bullets(items: list) -> str:
    return " · ".join(f"- {(b['text'] if isinstance(b, dict) else b).strip()}" for b in items)


def invariants_of(r: dict) -> list:
    """Prefer a filled invariants list. An empty one must not hide invariables."""
    current = r.get("invariants")
    previous = r.get("invariables")
    if isinstance(current, list) and current:
        return current
    if isinstance(previous, list):
        return previous
    if isinstance(current, list):
        return current
    return []


def to_row(r: dict) -> list[str]:
    return [
        r["issuer"],
        r["publication"],
        r["date_published"],
        r["category"],
        r["file_type"],
        r["link"],
        bullets(r["axioms"]),
        bullets(invariants_of(r)),
        bullets(r["principles"]),
        bullets(r["opencre_topics"]),
        r.get("blog", ""),
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", type=Path)
    ap.add_argument("--date", required=True)
    ap.add_argument("--mosaic-start", type=int, required=True)
    args = ap.parse_args()

    results = []
    for f in sorted(args.folder.glob("results-*.json")):
        results.extend(json.loads(f.read_text(encoding="utf-8")))
    kept = [r for r in results if r.get("include") is True]
    skipped = [r for r in results if r.get("include") is not True]

    groups: dict[tuple[str, str], list[dict]] = {}
    for r in sorted(kept, key=lambda r: TAB_ORDER.index(r["tab"])):
        groups.setdefault((r["tab"], r.get("action", "add")), []).append(r)

    n = args.mosaic_start
    for (tab, action), items in groups.items():
        rows = []
        for r in items:
            row = to_row(r)
            if tab == "MOSAIC":
                row = [str(n)] + row
                n += 1
            rows.append(row)
        slug = tab.lower().replace(" ", "-")
        path = DATA / f"refresh-{args.date}-{slug}-{action}.tsv"
        _bpf.write_paste_tsv(path, rows)
        print(f"{path.name}: {len(rows)} row(s)")

    evidence = [
        {
            "tab": r["tab"],
            "issuer": r["issuer"],
            "publication": r["publication"],
            "link": r["link"],
            "axioms": r["axioms"],
            "invariants": invariants_of(r),
            "principles": r["principles"],
            "opencre_topics": r["opencre_topics"],
        }
        for r in kept
    ]
    (DATA / f"extraction-evidence-{args.date}.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    for r in skipped:
        print(f"skipped: {r['issuer']}: {r['publication']}: {r.get('fetch_error') or r['include_reason'][:80]}")


if __name__ == "__main__":
    main()
