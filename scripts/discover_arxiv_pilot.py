"""Optional native arXiv metadata collection for the bounded read-only pilot.

No model calls, credentials, paper downloads or issue writes. At most two
requests, five results per request, with a minimum three-second interval.
Network errors are surfaced without writing a replacement batch.
"""
import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ENDPOINT = "https://export.arxiv.org/api/query"
ATOM = "{http://www.w3.org/2005/Atom}"
OS = "{http://a9.com/-/spec/opensearch/1.1/}"
SEARCHES = (
    '(ti:"prompt injection" OR abs:"agent authorization" OR abs:"agent security" OR abs:"intent preservation")',
    '(ti:"model supply chain" OR abs:"model provenance" OR abs:"model poisoning" OR abs:"AI supply chain")',
)
CATEGORIES = "(cat:cs.CR OR cat:cs.AI OR cat:cs.LG OR cat:cs.SE)"
LIMIT = 5
MAX_BYTES = 500_000


def query_for(terms, start, end):
    return f'{CATEGORIES} AND {terms} AND submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359]'


def parse_atom(text, query_id):
    if "<!DOCTYPE" in text.upper():
        raise ValueError("unexpected DTD in Atom response")
    feed = ET.fromstring(text)
    if feed.tag != ATOM + "feed":
        raise ValueError("not an Atom feed")
    total = feed.findtext(OS + "totalResults")
    if total is None:
        raise ValueError("missing result count")
    entries = feed.findall(ATOM + "entry")
    if len(entries) > LIMIT:
        raise ValueError("server exceeded requested record cap")
    rows = []
    for entry in entries:
        url = entry.findtext(ATOM + "id", "")
        title = " ".join(entry.findtext(ATOM + "title", "").split())
        published = entry.findtext(ATOM + "published", "")[:10]
        parsed = urlsplit(url)
        if parsed.hostname not in {"arxiv.org", "www.arxiv.org"} or not parsed.path.startswith("/abs/"):
            raise ValueError("invalid arXiv identifier or API error entry")
        date.fromisoformat(published)
        if not title:
            raise ValueError("missing paper title")
        rows.append({"query_id": query_id, "source_id": "arxiv-direct",
                     "title": title, "url": "https://arxiv.org" + parsed.path,
                     "published": published, "kind": "paper", "evidence": "unreviewed",
                     "assessment": "Native API metadata hit; relevance and claims require review.",
                     "cohort": "recent"})
    return int(total), rows


def collect(run, email, fetch=None, sleep=time.sleep):
    start = run - timedelta(days=90)
    queries, records = [], []
    for i, terms in enumerate(SEARCHES, 1):
        if i > 1:
            sleep(3.1)
        query = query_for(terms, start, run)
        url = ENDPOINT + "?" + urlencode({"search_query": query, "start": 0,
                                        "max_results": LIMIT, "sortBy": "submittedDate",
                                        "sortOrder": "descending"})
        if fetch is None:
            request = Request(url, headers={"User-Agent": "AI-Security-Whitepaper-Pilot/1.0 (" + email + ")"})
            with urlopen(request, timeout=20) as response:
                raw = response.read(MAX_BYTES + 1)
        else:
            raw = fetch(url)
        if len(raw) > MAX_BYTES:
            raise ValueError("metadata response exceeded byte cap")
        text = raw.decode("utf-8")
        qid = "q" + str(i)
        total, rows = parse_atom(text, qid)
        queries.append({"id": qid, "source_id": "arxiv-direct", "query": query,
                        "returned_results": len(rows), "available_results": total,
                        "response_characters": len(text)})
        records.extend(rows)
    return {"version": 1, "run_date": run.isoformat(), "window_start": start.isoformat(),
            "source_ids": ["arxiv-direct"], "mode": "native_arxiv_metadata_sample",
            "limits": {"max_sources": 1, "max_records": 10, "max_records_per_source": 10,
                       "max_queries": 2, "max_full_text_reviews": 0},
            "coverage": "Bounded metadata sample; no pagination, relevance review or success checkpoint. Submitted-date filter only; older revised works are not covered.",
            "queries": queries, "records": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--contact-email", required=True, help="arXiv API contact (not logged)")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if not args.contact_email or any(c in args.contact_email for c in "\r\n"):
        parser.error("invalid contact email")
    if args.out.exists():
        parser.error("output already exists; use a new run file")
    if args.date > date.today():
        parser.error("date cannot be in the future")
    batch = collect(args.date, args.contact_email)
    # Exclusive creation avoids overwriting the source registry or a run.
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(batch, out, indent=2, ensure_ascii=False)
        out.write("\n")


if __name__ == "__main__":
    main()
