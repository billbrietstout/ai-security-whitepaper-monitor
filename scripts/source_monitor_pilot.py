"""Bounded, read-only AI-security discovery triage. No GitHub writes or network.

An operator collects source results using the source-pilot plan and records them in
a batch. This runner validates the bounds, reconciles against the issue-derived
export, and emits review candidates and auditable counts. It never files papers.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ROOT = Path(__file__).resolve().parents[1]
TRACKING = {"hl", "trk", "fbclid", "gclid"}
EVIDENCE = {"benchmark_and_formal", "benchmark", "deployed_system_test_claimed",
            "observational_study_claimed", "guidance", "unreviewed", "proposal",
            "observed_incidents_claimed", "confirmed_disclosure", "not_applicable"}
KINDS = {"paper", "draft", "incident_report", "advisory", "catalog"}
MAX_SOURCES = 5
MAX_RECORDS = 35
MAX_PER_SOURCE = 10
MAX_QUERIES = 6


def normalized_title(title):
    # Venue titles sometimes differ only by capitalization, TeX braces or arXiv suffix.
    title = re.sub(r"\s*\(arxiv\s+[^)]+\)\s*$", "", title, flags=re.I)
    title = unicodedata.normalize("NFKC", title).casefold()
    return " ".join(re.findall(r"[^\W_]+", title, re.UNICODE))


def url_key(value):
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("expected public HTTP(S) URL")
    host = parts.netloc.lower()
    path = parts.path.rstrip("/")
    if parts.hostname.lower() in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
        match = re.fullmatch(r"/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?", path)
        if match:
            return "arxiv:" + match.group(1)
    if parts.hostname.lower() == "datatracker.ietf.org":
        match = re.fullmatch(r"/doc/(?:html/)?(draft-[a-z0-9-]+?)(?:-\d{2})?", path)
        if match:
            return "ietf:" + match.group(1)
    if parts.hostname.lower() == "github.com":
        match = re.search(r"/(?:advisories|security/advisories)/(GHSA-[a-z0-9-]+)$", path, re.I)
        if match:
            return "ghsa:" + match.group(1).lower()
    # Do not remove identity-bearing query parameters.
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                              if not k.lower().startswith("utm_") and k.lower() not in TRACKING))
    return urlunsplit(("https", host, path, query, ""))


def indexes(inventory):
    by_url, by_title = defaultdict(set), defaultdict(set)
    for row in inventory.get("id_registry", []) + inventory.get("papers", []):
        wp = row.get("wp_id")
        if not wp:
            continue
        for field in ("url", "legacy_sheet_url"):
            if row.get(field):
                try:
                    by_url[url_key(row[field])].add(wp)
                except ValueError:
                    pass
        if row.get("title"):
            by_title[normalized_title(row["title"])].add(wp)
    return by_url, by_title


def validate(batch, registry, plan):
    if batch.get("version") != 1 or plan.get("version") != 1:
        raise ValueError("unsupported batch or plan version")
    run, start = date.fromisoformat(batch["run_date"]), date.fromisoformat(batch["window_start"])
    if (run - start).days != 90:
        raise ValueError("expected exactly 90-day window")
    ids = batch["source_ids"]
    registered = {r["id"] for r in registry["sources"] if r["status"] not in {"paused", "retired"}}
    allowed = {r["id"] for r in plan["sources"] if r["phase"] == "pilot"}
    if not ids or len(ids) > MAX_SOURCES or len(ids) != len(set(ids)) or not set(ids) <= registered & allowed:
        raise ValueError("source cap, registration or pilot eligibility violation")
    rows, queries = batch["records"], batch["queries"]
    if len(rows) > MAX_RECORDS or len(queries) > MAX_QUERIES:
        raise ValueError("record or query cap exceeded")
    counts = Counter(r["source_id"] for r in rows)
    if set(counts) - set(ids) or any(n > MAX_PER_SOURCE for n in counts.values()):
        raise ValueError("per-source cap exceeded or unexpected source")
    registered_queries = {q["id"]: q["source_id"] for q in queries}
    if len(registered_queries) != len(queries) or not set(registered_queries.values()) <= set(ids):
        raise ValueError("invalid query registry")
    for r in rows:
        if registered_queries.get(r["query_id"]) != r["source_id"]:
            raise ValueError("query/source mismatch")
        if r["kind"] not in KINDS or r["evidence"] not in EVIDENCE:
            raise ValueError("unrecognized candidate kind or evidence")
        if r["cohort"] not in {"recent", "retrospective"}:
            raise ValueError("invalid cohort")
        if r["cohort"] == "retrospective" and r["source_id"] != "usenix-security":
            raise ValueError("retrospective scope is restricted to the USENIX recall probe")
        if not r["title"].strip() or not r["assessment"].strip():
            raise ValueError("missing title or assessment")
        url_key(r["url"])
        if r["kind"] == "catalog":
            continue
        if r["cohort"] == "recent":
            date.fromisoformat(r["published"])
        elif not re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", r["published"]):
            raise ValueError("retrospective date must have month or day precision")
        if r["kind"] == "draft" and (not isinstance(r.get("revision"), int)
                                     or not r.get("family", "").startswith("draft-")
                                     or url_key(r["url"]) != "ietf:" + r["family"]):
            raise ValueError("draft family or revision is missing/inconsistent")


def triage(batch, registry, plan, inventory):
    validate(batch, registry, plan)
    rows = batch["records"]
    urls, titles = indexes(inventory)
    max_revision = {}
    for r in rows:
        if r["kind"] == "draft":
            family = r["family"]
            max_revision[family] = max(max_revision.get(family, -1), r["revision"])
    output, seen = [], set()
    start, end = date.fromisoformat(batch["window_start"]), date.fromisoformat(batch["run_date"])
    for r in rows:
        key = url_key(r["url"])
        matches = sorted(urls.get(key, set()))
        title_matches = sorted(titles.get(normalized_title(r["title"]), set()))
        if r["kind"] == "catalog":
            status = "excluded_catalog"
        elif r["cohort"] == "recent" and not start <= date.fromisoformat(r["published"]) <= end:
            status = "out_of_window"
        elif r["kind"] == "draft" and r["revision"] < max_revision[r["family"]]:
            status = "superseded_revision"
        elif key in seen:
            status = "duplicate_in_batch"
        elif matches:
            status = "existing_inventory"
        elif title_matches:
            status = "possible_inventory_duplicate"
        elif r["kind"] == "paper":
            status = "paper_review_candidate"
        else:
            status = "nonpaper_evidence_candidate"
        if status not in {"excluded_catalog", "out_of_window", "superseded_revision"}:
            seen.add(key)
        output.append({**r, "canonical_key": key, "disposition": status,
                       "matching_wp_ids": matches or title_matches})
    dispositions = Counter(r["disposition"] for r in output)
    candidates = [r for r in output if r["disposition"] in
                  {"paper_review_candidate", "nonpaper_evidence_candidate"}]
    per_source = {s: dict(Counter(r["disposition"] for r in output if r["source_id"] == s))
                  for s in batch["source_ids"]}
    compact_chars = len(json.dumps(batch, ensure_ascii=False, separators=(",", ":")))
    raw_chars = sum(q["response_characters"] for q in batch["queries"])
    return {"version": 1, "run_date": batch["run_date"], "inventory_updated": inventory.get("updated"),
            "inventory_records": len(inventory["papers"]), "mode": batch["mode"],
            "coverage": batch["coverage"], "records_screened": len(rows),
            "dispositions": dict(dispositions), "per_source": per_source,
            "candidate_evidence": dict(Counter(r["evidence"] for r in candidates)),
            "candidate_cohorts": dict(Counter(r["cohort"] for r in candidates)),
            "budget": {"query_response_characters": raw_chars, "compact_batch_characters": compact_chars,
                       "approx_raw_tokens_chars_div_4": round(raw_chars / 4),
                       "approx_compact_tokens_chars_div_4": round(compact_chars / 4),
                       "full_text_reviews": 0, "actual_model_tokens": None},
            "records": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, type=Path)
    parser.add_argument("--inventory", type=Path, default=ROOT / "data/whitepapers.json")
    parser.add_argument("--registry", type=Path, default=ROOT / "data/sources.json")
    parser.add_argument("--plan", type=Path, default=ROOT / "data/source-pilot-plan.json")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    read = lambda p: json.loads(p.read_text(encoding="utf-8"))
    report = triage(read(args.batch), read(args.registry), read(args.plan), read(args.inventory))
    result = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        # No defaults under tracked inventory paths; force operator to specify destination.
        if args.out.resolve() in {p.resolve() for p in (args.batch, args.inventory, args.registry, args.plan)}:
            parser.error("output cannot overwrite inputs")
        args.out.write_text(result, encoding="utf-8")
    else:
        print(result, end="")


if __name__ == "__main__":
    main()
