"""Resumable, read-only arXiv discovery. Review candidates, never file issues.

State and reports live under ignored work/arxiv-discovery by default. A single
writer holds a local advisory lock. Persist every successful page and retry
deadline atomically; only a completely traversed window advances its watermark.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import xml.etree.ElementTree as ET

from source_monitor_pilot import indexes, normalized_title, url_key

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://export.arxiv.org/api/query"
ATOM = "{http://www.w3.org/2005/Atom}"
OS = "{http://a9.com/-/spec/opensearch/1.1/}"
ARXIV = "{http://arxiv.org/schemas/atom}"
INTERVAL = 3.1
MAX_BYTES = 2_000_000
MAX_ABSTRACT_CHARS = 20_000
ID_RE = re.compile(r"(\d{4}\.\d{4,5}|[a-z][a-z.\-]+/\d{7})v([1-9]\d*)", re.I)
CONTACT_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")

# Screening is prioritization, not a decision to include/exclude.
RULES = {
    "agent_security": r"prompt injection|agent security|agent authorization|agent guardrail|agentic security|agent hijack|agent red.team|intent drift|corrupted experience",
    "identity_and_delegation": r"delegation|authorization|workload identity|credential|access control|user intent",
    "security_validation": r"security (?:evaluation|review|test|fix|benchmark|warning)|vulnerabilit|red.team|guardrail evaluation",
    "model_data_integrity": r"model poisoning|data poisoning|backdoor|model provenance|watermark|supply.chain|adversarial",
}
ADJACENT = r"risk governance|legal conformity|compliance|accountability|oversight|robust.*learning"
STRONG = r"prompt injection|agent security|agentic security|agent authorization|agent guardrail|security (?:evaluation|review|fix|benchmark)|model poisoning|data poisoning|backdoor|model provenance|corrupted experience|vulnerabilit"


class DiscoveryError(Exception):
    pass


class Drift(DiscoveryError):
    """Result-set inconsistency; reset only the affected query slice."""


class Paused(DiscoveryError):
    """Budget or Retry-After requires another invocation."""


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def atomic_json(path, value):
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(value, out, ensure_ascii=False, indent=2)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
        dirfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextmanager
def locked(directory):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (directory / "collector.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise DiscoveryError("another collector owns this state directory") from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_config(c):
    if c.get("version") != 1 or c.get("source_id") != "arxiv-direct":
        raise DiscoveryError("unsupported configuration")
    for key, lo, hi in (("initial_days", 1, 365), ("overlap_days", 1, 30), ("slice_days", 1, 31)):
        if type(c.get(key)) is not int or not lo <= c[key] <= hi:
            raise DiscoveryError("invalid configuration: " + key)
    cats = c.get("categories", [])
    if not cats or len(set(cats)) != len(cats) or not all(re.fullmatch(r"[a-z]+\.[A-Z]+", x) for x in cats):
        raise DiscoveryError("invalid category list")
    queries = c.get("queries", [])
    if not 1 <= len(queries) <= 12:
        raise DiscoveryError("expected 1 to 12 queries")
    ids = [q.get("id") for q in queries]
    if len(set(ids)) != len(ids) or not all(isinstance(x, str) and re.fullmatch(r"[a-z0-9-]+", x) for x in ids):
        raise DiscoveryError("query IDs must be unique and stable")
    if not all(isinstance(q.get("terms"), str) and 0 < len(q["terms"]) <= 2000 for q in queries):
        raise DiscoveryError("invalid query terms")


def new_state(config):
    return {"version": 1, "config_sha256": digest(config), "checkpoint": None,
            "active": None, "last_completed": None, "last_attempt_epoch": None,
            "retry_not_before_epoch": None, "papers": {}, "history": []}


def check_state(state, config):
    if state.get("version") != 1 or state.get("config_sha256") != digest(config):
        raise DiscoveryError("state/config mismatch; use a new state directory for changed query scope")
    if not isinstance(state.get("papers"), dict):
        raise DiscoveryError("invalid state")


def start_window(state, config, through, initial_start=None):
    if state["active"]:
        if through and through.isoformat() != state["active"]["through"]:
            raise DiscoveryError("active window must be resumed at its original through date")
        if initial_start:
            raise DiscoveryError("--start is only available for a fresh state")
        return
    yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
    end = through or yesterday
    if end > yesterday:
        raise DiscoveryError("through date must be a closed UTC day (yesterday or earlier)")
    checkpoint = date.fromisoformat(state["checkpoint"]) if state["checkpoint"] else None
    if checkpoint:
        if initial_start:
            raise DiscoveryError("--start is only available for a fresh state")
        if end <= checkpoint:
            return
        start = checkpoint - timedelta(days=config["overlap_days"] - 1)
    else:
        start = initial_start or (end - timedelta(days=config["initial_days"] - 1))
    if start > end:
        raise DiscoveryError("start must not follow through date")
    if (end - start).days > 3650:
        raise DiscoveryError("window exceeds ten years; use bounded historical runs")
    tasks = []
    cursor = start
    while cursor <= end:
        stop = min(cursor + timedelta(days=config["slice_days"] - 1), end)
        for query in config["queries"]:
            tasks.append({"query_id": query["id"], "start": cursor.isoformat(),
                          "end": stop.isoformat(), "offset": 0, "total": None,
                          "seen": [], "complete": False, "restarts": 0})
        cursor = stop + timedelta(days=1)
    state["active"] = {"start": start.isoformat(), "through": end.isoformat(),
                       "tasks": tasks, "pages": 0, "raw_characters": 0,
                       "records_returned": 0, "requests": 0, "status": "partial",
                       "last_error": None}


def search_query(config, task):
    categories = "(" + " OR ".join("cat:" + c for c in config["categories"]) + ")"
    terms = next(q["terms"] for q in config["queries"] if q["id"] == task["query_id"])
    start, end = date.fromisoformat(task["start"]), date.fromisoformat(task["end"])
    return f"{categories} AND {terms} AND submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359]"


def clean(value):
    return " ".join((value or "").split())


def parse_page(raw, task, limit):
    if len(raw) > MAX_BYTES:
        raise DiscoveryError("arXiv metadata response exceeded byte cap")
    try:
        text = raw.decode("utf-8")
        if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
            raise DiscoveryError("unexpected DTD/entity declaration")
        feed = ET.fromstring(text)
        if feed.tag != ATOM + "feed":
            raise DiscoveryError("not an Atom feed")
        total = int(feed.findtext(OS + "totalResults", ""))
        offset = int(feed.findtext(OS + "startIndex", ""))
    except (UnicodeError, ET.ParseError, ValueError) as exc:
        raise DiscoveryError("invalid arXiv Atom response") from exc
    if total < 0 or offset > total or offset != task["offset"]:
        raise Drift("unexpected result total or start index")
    if task["total"] is not None and total != task["total"]:
        raise Drift("result total changed during pagination")
    entries = feed.findall(ATOM + "entry")
    if len(entries) != min(limit, max(0, total - offset)):
        raise Drift("short, oversized or inconsistent page")
    rows, page_ids = [], set()
    past = set(task["seen"])
    for entry in entries:
        parsed = urlsplit(entry.findtext(ATOM + "id", ""))
        match = ID_RE.fullmatch(parsed.path.removeprefix("/abs/"))
        if parsed.hostname not in {"arxiv.org", "www.arxiv.org"} or not parsed.path.startswith("/abs/") or not match:
            raise DiscoveryError("invalid arXiv identifier or API error entry")
        aid, version = match.group(1).lower(), int(match.group(2))
        if aid in past or aid in page_ids:
            raise Drift("duplicate work across pages of one query slice")
        page_ids.add(aid)
        title = clean(entry.findtext(ATOM + "title"))
        abstract = clean(entry.findtext(ATOM + "summary"))
        published = entry.findtext(ATOM + "published", "")
        updated = entry.findtext(ATOM + "updated", "")
        try:
            pdate = datetime.fromisoformat(published.replace("Z", "+00:00"))
            udate = datetime.fromisoformat(updated.replace("Z", "+00:00"))
            if pdate.tzinfo is None or udate.tzinfo is None or udate < pdate:
                raise ValueError("invalid time")
            day = pdate.astimezone(timezone.utc).date().isoformat()
        except ValueError:
            raise DiscoveryError("invalid publication or revision timestamp") from None
        if not task["start"] <= day <= task["end"]:
            raise Drift("result outside the requested date slice")
        if not title or not abstract:
            raise DiscoveryError("missing title or abstract")
        rows.append({"arxiv_id": aid, "version": version,
                     "url": f"https://arxiv.org/abs/{aid}v{version}",
                     "title": title, "abstract": abstract[:MAX_ABSTRACT_CHARS],
                     "abstract_truncated": len(abstract) > MAX_ABSTRACT_CHARS,
                     "authors": [clean(a.findtext(ATOM + "name")) for a in entry.findall(ATOM + "author")],
                     "categories": sorted({c.get("term") for c in entry.findall(ATOM + "category") if c.get("term")}),
                     "doi": clean(entry.findtext(ARXIV + "doi")),
                     "journal_ref": clean(entry.findtext(ARXIV + "journal_ref")),
                     "published": published, "updated": updated,
                     "evidence": "unreviewed"})
    return total, rows, len(text)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise DiscoveryError("unexpected API redirect")


def fetch_api(url, email, timeout):
    request = Request(url, headers={"User-Agent": f"AI-Security-Whitepaper-Monitor/1.0 ({email})"})
    with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
        # Do not accept an unexpected cross-origin redirect.
        if urlsplit(response.geturl()).hostname != "export.arxiv.org":
            raise DiscoveryError("unexpected API response host")
        return response.read(MAX_BYTES + 1)


def retry_after(error, now):
    value = error.headers.get("Retry-After") if error.headers else None
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            return max(0, parsedate_to_datetime(value).timestamp() - now)
        except (ValueError, TypeError, OverflowError):
            return 0


class Runner:
    def __init__(self, state, save, config, email, *, page_size=25, max_requests=20,
                 max_records=500, timeout=30, retries=2, fetch=fetch_api,
                 clock=time.time, sleep=time.sleep):
        self.state, self.save, self.config, self.email = state, save, config, email
        self.page_size, self.max_requests, self.max_records = page_size, max_requests, max_records
        self.timeout, self.retries, self.fetch = timeout, retries, fetch
        self.clock, self.sleep = clock, sleep
        self.requests = self.records = 0

    def request(self, url):
        for attempt in range(self.retries + 1):
            if self.requests >= self.max_requests:
                raise Paused("request budget reached")
            now = self.clock()
            delay = max(0, (self.state["last_attempt_epoch"] or 0) + INTERVAL - now,
                        (self.state["retry_not_before_epoch"] or 0) - now)
            if delay > 60:
                raise Paused("retry deadline not yet due")
            if delay:
                self.sleep(delay)
            self.state["last_attempt_epoch"] = self.clock()
            self.state["active"]["requests"] += 1
            self.requests += 1
            self.save()
            try:
                raw = self.fetch(url, self.email, self.timeout)
                self.state["retry_not_before_epoch"] = None
                return raw
            except HTTPError as exc:
                status = exc.code
                wait = retry_after(exc, self.clock())
                exc.close()
                if status not in {408, 429} and not 500 <= status <= 599:
                    raise DiscoveryError(f"non-retryable arXiv HTTP {status}") from None
                reason = f"arXiv HTTP {status}"
            except (URLError, TimeoutError, OSError) as exc:
                if isinstance(exc, ssl.SSLError) or isinstance(getattr(exc, "reason", None), ssl.SSLError):
                    raise DiscoveryError("TLS verification/connection failed; not retried") from None
                reason, wait = "arXiv network timeout or connection error", 0
            delay = max(INTERVAL, 5 * 2 ** attempt, wait)
            self.state["retry_not_before_epoch"] = self.clock() + delay
            self.save()
            if attempt == self.retries:
                raise DiscoveryError(reason + "; retries exhausted") from None
        raise AssertionError("unreachable")

    def run(self):
        run = self.state["active"]
        if run is None:
            return "idle"
        run["last_error"] = None
        for task in run["tasks"]:
            if task["complete"]:
                continue
            try:
                while not task["complete"]:
                    remaining = self.max_records - self.records
                    if remaining <= 0:
                        raise Paused("record budget reached")
                    limit = min(self.page_size, remaining)
                    url = ENDPOINT + "?" + urlencode({"search_query": search_query(self.config, task),
                        "start": task["offset"], "max_results": limit,
                        "sortBy": "submittedDate", "sortOrder": "ascending"})
                    raw = self.request(url)
                    total, rows, chars = parse_page(raw, task, limit)
                    # Commit page and cursor together in a single atomic state write.
                    for row in rows:
                        old = self.state["papers"].get(row["arxiv_id"])
                        query_ids = sorted(set((old or {}).get("query_ids", [])) | {task["query_id"]})
                        if old is None or row["version"] >= old["version"]:
                            self.state["papers"][row["arxiv_id"]] = {
                                **row, "query_ids": query_ids,
                                "first_discovered": (old or {}).get("first_discovered", self.clock()),
                                "last_seen": self.clock(),
                            }
                        else:
                            old["query_ids"] = query_ids
                            old["last_seen"] = self.clock()
                    task["seen"].extend(r["arxiv_id"] for r in rows)
                    task["total"] = total
                    task["offset"] += len(rows)
                    task["complete"] = task["offset"] == total
                    run["pages"] += 1
                    run["raw_characters"] += chars
                    run["records_returned"] += len(rows)
                    self.records += len(rows)
                    self.save()
            except Drift as exc:
                task.update(offset=0, total=None, seen=[], complete=False, restarts=task["restarts"] + 1)
                run.update(status="partial", last_error=str(exc))
                self.save()
                return "partial"
            except Paused as exc:
                run.update(status="partial", last_error=str(exc))
                self.save()
                return "partial"
            except DiscoveryError as exc:
                run.update(status="error", last_error=str(exc))
                self.save()
                return "error"
        if not all(t["complete"] and t["total"] == len(t["seen"]) for t in run["tasks"]):
            raise DiscoveryError("incomplete result accounting")
        run.update(status="complete", last_error=None)
        self.state["checkpoint"] = run["through"]
        self.state["last_completed"] = run
        self.state.setdefault("history", []).append({k: v for k, v in run.items() if k != "tasks"})
        self.state["active"] = None
        self.save()
        return "complete"


def screen(row):
    text = (row["title"] + " " + row["abstract"]).lower()
    tags = [tag for tag, pattern in RULES.items() if re.search(pattern, text, re.I)]
    if re.search(STRONG, text, re.I):
        priority, reason = "priority_security_review", "explicit security-related terms in title or abstract"
    elif tags or re.search(ADJACENT, text, re.I):
        priority, reason = "adjacent_review", "broader security or governance signals"
    else:
        priority, reason = "manual_review", "query match alone; relevance not established"
    return {"priority": priority, "topic_hints": tags, "reason": reason}


def make_report(state, inventory):
    by_url, by_title = indexes(inventory)
    # Index DOI links or explicit DOI fields where present; do not infer DOI from a title.
    doi_index = {}
    for item in inventory.get("papers", []) + inventory.get("id_registry", []):
        doi = item.get("doi") or ""
        link = item.get("url") or ""
        if not doi and urlsplit(link).hostname in {"doi.org", "dx.doi.org"}:
            doi = urlsplit(link).path.lstrip("/")
        if doi and item.get("wp_id"):
            doi_index.setdefault(doi.casefold().removeprefix("https://doi.org/"), set()).add(item["wp_id"])
    records = []
    for row in state["papers"].values():
        matches = set(by_url.get(url_key(row["url"]), set()))
        if row["doi"]:
            matches.update(doi_index.get(row["doi"].casefold().removeprefix("https://doi.org/"), set()))
        title_matches = by_title.get(normalized_title(row["title"]), set())
        disposition = ("existing_inventory" if matches else
                       "possible_inventory_duplicate" if title_matches else
                       "paper_review_candidate")
        records.append({**row, **screen(row), "disposition": disposition,
                        "matching_wp_ids": sorted(matches or title_matches)})
    records.sort(key=lambda r: (r["published"], r["arxiv_id"]), reverse=True)
    candidates = [r for r in records if r["disposition"] == "paper_review_candidate"]
    current = state["active"] or state["last_completed"]
    counts = dict(Counter(r["disposition"] for r in records))
    return {"version": 1, "source_id": "arxiv-direct",
            "checkpoint_through_utc": state["checkpoint"],
            "window": {k: v for k, v in current.items() if k != "tasks"} if current else None,
            "task_progress": [{k: v for k, v in task.items() if k != "seen"} for task in current["tasks"]] if current else [],
            "inventory_updated": inventory.get("updated"), "inventory_records": len(inventory["papers"]),
            "dispositions": counts, "candidate_priorities": dict(Counter(r["priority"] for r in candidates)),
            "candidate_metadata_characters": len(json.dumps(candidates, ensure_ascii=False, separators=(",", ":"))),
            "actual_model_tokens": None, "completed_windows": state.get("history", []), "records": records,
            "qualification": "Keyword prioritization is provisional; no automated filing, evidence validation, or claim of exhaustive arXiv recall."}


def review_queue(report, limit, offset):
    order = {"priority_security_review": 0, "adjacent_review": 1, "manual_review": 2}
    candidates = [r for r in report["records"] if r["disposition"] == "paper_review_candidate"]
    candidates.sort(key=lambda r: order[r["priority"]])  # stable within newest-first order
    batch = candidates[offset:offset + limit]
    characters = len(json.dumps(batch, ensure_ascii=False, separators=(",", ":")))
    return {"version": 1, "source_id": report["source_id"],
            "checkpoint_through_utc": report["checkpoint_through_utc"],
            "candidate_count": len(candidates), "offset": offset, "limit": limit,
            "next_offset": offset + len(batch) if offset + len(batch) < len(candidates) else None,
            "batch_characters": characters, "approx_batch_tokens_chars_div_4": (characters + 3) // 4,
            "actual_model_tokens": None, "full_text_reviews": 0, "records": batch,
            "qualification": "Provisional title/abstract screening only; evidence is unreviewed."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=ROOT / "work/arxiv-discovery")
    parser.add_argument("--config", type=Path, default=ROOT / "data/arxiv-discovery.json")
    parser.add_argument("--inventory", type=Path, default=ROOT / "data/whitepapers.json")
    parser.add_argument("--contact-email", default=os.environ.get("ARXIV_CONTACT_EMAIL", ""))
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--page-size", type=int, default=25)
    parser.add_argument("--max-requests", type=int, default=20)
    parser.add_argument("--max-records", type=int, default=500)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--review-limit", type=int, default=25)
    parser.add_argument("--review-offset", type=int, default=0)
    parser.add_argument("--status", action="store_true", help="refresh report from existing state; no network")
    args = parser.parse_args()
    if not (1 <= args.page_size <= 100 and 1 <= args.max_requests <= 100 and
            1 <= args.max_records <= 5000 and 1 <= args.timeout <= 120 and 0 <= args.retries <= 4 and
            1 <= args.review_limit <= 100 and args.review_offset >= 0):
        parser.error("limits outside permitted ranges")
    if not args.status and not CONTACT_RE.fullmatch(args.contact_email):
        parser.error("provide --contact-email or ARXIV_CONTACT_EMAIL")
    try:
        config, inventory = read_json(args.config), read_json(args.inventory)
        validate_config(config)
        directory = args.state_dir.resolve()
        # Prevent accidental state writes under raw, tracked data, or other repo directories.
        if directory.is_relative_to(ROOT) and not directory.is_relative_to(ROOT / "work"):
            raise DiscoveryError("state directory inside repository must be under work/")
        if any((directory / name).resolve() in {args.config.resolve(), args.inventory.resolve()}
               for name in ("state.json", "report.json", "review-queue.json", "collector.lock")):
            raise DiscoveryError("state/report path overlaps an input")
        with locked(directory):
            path = directory / "state.json"
            if args.status and not path.exists():
                raise DiscoveryError("no discovery state; run collector first")
            state = read_json(path) if path.exists() else new_state(config)
            check_state(state, config)
            save = lambda: atomic_json(path, state)
            if args.status:
                result = "status"
            else:
                start_window(state, config, args.through, args.start)
                save()
                result = Runner(state, save, config, args.contact_email,
                    page_size=args.page_size, max_requests=args.max_requests,
                    max_records=args.max_records, timeout=args.timeout, retries=args.retries).run()
            report = make_report(state, inventory)
            atomic_json(directory / "report.json", report)
            queue = review_queue(report, args.review_limit, args.review_offset)
            atomic_json(directory / "review-queue.json", queue)
            print(json.dumps({"result": result, "checkpoint": state["checkpoint"],
                              "dispositions": report["dispositions"], "report": str(directory / "report.json"),
                              "review_queue": str(directory / "review-queue.json"),
                              "last_error": (state["active"] or {}).get("last_error")}, indent=2))
            return 2 if result == "partial" else 1 if result == "error" else 0
    except (DiscoveryError, OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"arXiv discovery: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
