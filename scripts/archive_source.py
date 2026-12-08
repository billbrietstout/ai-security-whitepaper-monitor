#!/usr/bin/env python3
"""Fetch a paper's source, record its SHA-256, and store a matching Wayback capture.

  python3 scripts/archive_source.py WP-0025
  python3 scripts/archive_source.py WP-0025 WP-0154 WP-0582
  python3 scripts/archive_source.py --batch work/archive-ids.txt

The command reads the paper URL from data/whitepapers.json. It downloads the
bytes, hashes them, and writes data/source-archive.json. The export copies
source_sha256, source_archived_at, and source_archive onto that paper. The
source file is not stored in this repo. Many sources are PDFs, and keeping
each copy would grow the repo by the whole file.

source_archive is a Wayback Machine URL of the form
https://web.archive.org/web/<timestamp>id_/<original url>. The id_ form
returns the original bytes. The command stores that URL only when those
bytes hash to the same SHA-256 as the download. It tries a capture that
already exists, then asks the Internet Archive to save the URL.

Run the same command again after a record exists. When the hash matches, the
stored hash and the stored time stay as they are. When the hash differs, the
command prints the stored hash and the new hash and does not replace the
stored hash. A capture URL is filled in later only when the stored record
has none and a capture matches the stored hash.

Exit codes:

- 0 every named paper was recorded, filled in, or unchanged
- 1 a WP- id is unknown, the URL differs from the stored URL, or the fetch failed
- 3 at least one hash changed, and nothing in the list failed

A hash change is reported even when other papers in the same run are recorded.
The command does not edit GitHub issues.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import inventory  # noqa: E402

USER_AGENT = (
    "whitepaper-inventory/1.0 "
    "(source archive; +https://github.com/billbrietstout/ai-security-whitepaper-monitor)"
)
MAX_BYTES = 80 * 1024 * 1024
CAPTURE_RE = re.compile(
    r"^https?://web\.archive\.org/web/([0-9]{14})(?:[a-z]{2}_)?/(https?://\S+)$",
    re.IGNORECASE,
)
CAPTURE_IN_TEXT = re.compile(
    r"https?://web\.archive\.org/web/[0-9]{14}(?:[a-z]{2}_)?/https?://\S+"
)


class FetchError(Exception):
    """The source URL could not be downloaded as a usable body."""


class FetchResult:
    def __init__(self, sha256: str, size: int, content_type: str, final_url: str, prefix: bytes):
        self.sha256 = sha256
        self.size = size
        self.content_type = content_type
        self.final_url = final_url
        self.prefix = prefix


def reject_body(url: str, content_type: str, prefix: bytes, size: int) -> str:
    """Return an error string when the body is empty or is not the PDF the URL names.

    A github.com page can end in ``.pdf`` and still be HTML for the file view.
    That HTML is the inventory URL, so it is archived. Any other HTML body for
    a PDF URL is refused, because it is usually an error page.
    """
    if size <= 0:
        return "response was empty"
    path = urlsplit(url).path.lower()
    host = urlsplit(url).netloc.lower()
    ctype = (content_type or "").lower()
    if "pdf" in ctype:
        expects_pdf = True
    elif path.endswith(".pdf") and "html" in ctype and host.endswith("github.com"):
        expects_pdf = False
    else:
        expects_pdf = path.endswith(".pdf")
    if expects_pdf and not prefix.startswith(b"%PDF"):
        return "response is not a PDF"
    return ""


def fetch_source(url: str, timeout: float = 60.0, limit: int = MAX_BYTES) -> FetchResult:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise FetchError("source URL must be http or https")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
    )
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise FetchError(f"HTTP {exc.code}") from None
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", "")
        detail = str(reason).strip() or "request failed"
        raise FetchError(detail) from None
    except TimeoutError:
        raise FetchError("timed out") from None
    except OSError as exc:
        raise FetchError(exc.__class__.__name__) from None
    digest = hashlib.sha256()
    size = 0
    prefix = b""
    try:
        content_type = response.headers.get("Content-Type", "") or ""
        final_url = response.geturl()
        while True:
            chunk = response.read(65536)
            if not chunk:
                break
            size += len(chunk)
            if size > limit:
                raise FetchError(f"response is larger than {limit} bytes")
            if len(prefix) < 16:
                prefix += chunk[: 16 - len(prefix)]
            digest.update(chunk)
    finally:
        response.close()
    problem = reject_body(url, content_type, prefix, size)
    if problem:
        raise FetchError(problem)
    return FetchResult(digest.hexdigest(), size, content_type.split(";")[0].strip(), final_url, prefix)


def canonical_capture_url(url: str) -> str:
    """Return the id_ capture URL, or an empty string when url is not a capture."""
    match = CAPTURE_RE.fullmatch((url or "").strip())
    if not match:
        return ""
    timestamp, original = match.group(1), match.group(2)
    return f"https://web.archive.org/web/{timestamp}id_/{original}"


def capture_from_availability(payload: dict) -> str:
    snapshots = payload.get("archived_snapshots") if isinstance(payload, dict) else None
    closest = snapshots.get("closest") if isinstance(snapshots, dict) else None
    if not isinstance(closest, dict) or not closest.get("available"):
        return ""
    status = str(closest.get("status") or "")
    if status and not status.startswith("2"):
        return ""
    return canonical_capture_url(str(closest.get("url") or ""))


def _first_capture(text: str) -> str:
    match = CAPTURE_IN_TEXT.search(text or "")
    if not match:
        return ""
    raw = match.group(0).rstrip(").,>\"'")
    return canonical_capture_url(raw)


def lookup_available(url: str, timeout: float = 30.0) -> str:
    api = "https://archive.org/wayback/available?url=" + quote(url, safe="")
    request = urllib.request.Request(api, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read(1_000_000).decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, ValueError):
        return ""
    if not isinstance(payload, dict):
        return ""
    return capture_from_availability(payload)


def save_capture(url: str, timeout: float = 90.0) -> str:
    """Ask the Internet Archive to capture url. Return a capture URL, or empty."""
    request = urllib.request.Request(
        "https://web.archive.org/save/" + url,
        headers={"User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final = response.geturl()
            header = response.headers.get("Content-Location") or ""
            body = response.read(262144).decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return ""
    if header.startswith("/web/"):
        header = "https://web.archive.org" + header
    for candidate in (canonical_capture_url(final), canonical_capture_url(header), _first_capture(body)):
        if candidate:
            return candidate
    return ""


def find_matching_capture(url: str, origin_hash: str, *, lookup, save, fetch_hash) -> str:
    """Return a capture URL whose bytes hash to origin_hash, or an empty string.

    ``lookup(url)`` and ``save(url)`` return a capture URL or "".
    ``fetch_hash(capture_url)`` returns a SHA-256 hex string or raises FetchError.
    An existing capture is checked before a new save is requested.
    """
    existing = lookup(url) or ""
    if existing:
        try:
            if fetch_hash(existing) == origin_hash:
                return existing
        except FetchError:
            pass
    saved = save(url) or ""
    if saved and saved != existing:
        try:
            if fetch_hash(saved) == origin_hash:
                return saved
        except FetchError:
            pass
    return ""


def _needs_capture(existing: dict | None, url: str, fetched_hash: str) -> bool:
    if not isinstance(existing, dict):
        return True
    if inventory.normalize_url(str(existing.get("url") or "")) != inventory.normalize_url(url):
        return False
    if existing.get("source_sha256") != fetched_hash:
        return False
    return not existing.get("source_archive")


def plan_update(existing: dict | None, *, url: str, fetched_hash: str, now: str, capture: str) -> tuple[str, dict | None]:
    """Decide what to store. None means the stored record stays as it is.

    Status is recorded, unchanged, changed, locator_filled, or url_differs.
    """
    if isinstance(existing, dict):
        if inventory.normalize_url(str(existing.get("url") or "")) != inventory.normalize_url(url):
            return "url_differs", None
        if existing.get("source_sha256") != fetched_hash:
            return "changed", None
        if capture and not existing.get("source_archive"):
            updated = dict(existing)
            updated["source_archive"] = capture
            return "locator_filled", updated
        return "unchanged", None
    record = {
        "url": url,
        "source_sha256": fetched_hash,
        "source_archived_at": now,
    }
    if capture:
        record["source_archive"] = capture
    return "recorded", record


def archive_papers(wp_ids, inventory_doc: dict, archive_doc: dict, *, fetch, find_capture, now: str) -> list[dict]:
    """Record the named papers. Mutates archive_doc when a record is new or a locator is filled in."""
    by_id = {}
    for paper in inventory_doc.get("papers") or []:
        if isinstance(paper, dict) and paper.get("wp_id"):
            by_id[paper["wp_id"]] = paper
    papers = archive_doc.setdefault("papers", {})
    results = []
    for wp_id in wp_ids:
        paper = by_id.get(wp_id)
        if paper is None:
            results.append({"wp_id": wp_id, "status": "unknown"})
            continue
        url = str(paper.get("url") or "")
        try:
            fetched = fetch(url)
        except FetchError as exc:
            results.append({"wp_id": wp_id, "status": "fetch_error", "url": url, "detail": str(exc)})
            continue
        existing = papers.get(wp_id)
        capture = ""
        if _needs_capture(existing if isinstance(existing, dict) else None, url, fetched.sha256):
            capture = find_capture(url, fetched.sha256) or ""
        stamp = now() if callable(now) else now
        status, record = plan_update(
            existing if isinstance(existing, dict) else None,
            url=url,
            fetched_hash=fetched.sha256,
            now=stamp,
            capture=capture,
        )
        if record is not None:
            papers[wp_id] = record
        stored = record if record is not None else (existing if isinstance(existing, dict) else {})
        results.append(
            {
                "wp_id": wp_id,
                "status": status,
                "url": url,
                "size": fetched.size,
                "content_type": fetched.content_type,
                "fetched_sha256": fetched.sha256,
                "recorded_sha256": (existing or {}).get("source_sha256", "") if isinstance(existing, dict) else "",
                "recorded_at": (existing or {}).get("source_archived_at", "") if isinstance(existing, dict) else "",
                "source_archive": stored.get("source_archive", "") if isinstance(stored, dict) else "",
                "detail": "",
            }
        )
    archive_doc["papers"] = {wp_id: papers[wp_id] for wp_id in sorted(papers)}
    archive_doc["version"] = 1
    return results


def exit_code(results: list[dict]) -> int:
    bad = {"unknown", "fetch_error", "url_differs"}
    if any(item.get("status") in bad for item in results):
        return 1
    if any(item.get("status") == "changed" for item in results):
        return 3
    return 0


def attach_archive(document: dict, archive_doc: dict) -> bool:
    """Rebuild archive fields on papers from archive_doc. Return True when a paper changed."""
    changed = False
    for paper in document.get("papers") or []:
        if not isinstance(paper, dict):
            continue
        before = tuple(paper.get(key) for key in inventory.ARCHIVE_FIELDS)
        for key in inventory.ARCHIVE_FIELDS:
            paper.pop(key, None)
        inventory.apply_source_archive({"papers": [paper]}, archive_doc)
        after = tuple(paper.get(key) for key in inventory.ARCHIVE_FIELDS)
        if before != after:
            changed = True
    return changed


def dump_archive(archive_doc: dict) -> str:
    papers = archive_doc.get("papers") if isinstance(archive_doc.get("papers"), dict) else {}
    body = {"version": 1, "papers": {wp_id: papers[wp_id] for wp_id in sorted(papers)}}
    return json.dumps(body, indent=2, ensure_ascii=False) + "\n"


def read_ids(path: Path) -> list[str]:
    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.split("#", 1)[0].strip()
        if text:
            found.append(text)
    return found


def normalize_ids(raw: list[str]) -> list[str]:
    bad = [wp_id for wp_id in raw if not inventory.WP_ID_RE.fullmatch(wp_id)]
    if bad:
        raise SystemExit("WP- id must look like WP-0001: " + ", ".join(bad))
    seen = []
    for wp_id in raw:
        if wp_id not in seen:
            seen.append(wp_id)
    if not seen:
        raise SystemExit("Name at least one WP- id.")
    return seen


def utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def default_find_capture(url: str, origin_hash: str) -> str:
    def fetch_hash(capture_url: str) -> str:
        return fetch_source(capture_url).sha256

    return find_matching_capture(
        url,
        origin_hash,
        lookup=lookup_available,
        save=save_capture,
        fetch_hash=fetch_hash,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("wp_ids", nargs="*", help="WP- ids to archive")
    parser.add_argument("--batch", type=Path, help="Text file with one WP- id per line. A # comment is ignored.")
    parser.add_argument("--timeout", type=float, default=60.0, help="Seconds to wait for the source download")
    args = parser.parse_args()
    raw = list(args.wp_ids)
    if args.batch:
        if not args.batch.exists():
            raise SystemExit(f"Missing {args.batch}.")
        raw.extend(read_ids(args.batch))
    wp_ids = normalize_ids(raw)
    document = inventory.load_inventory()
    if document is None:
        raise SystemExit(f"Missing {inventory.JSON_PATH.relative_to(inventory.ROOT)}.")
    archive_doc = inventory.load_source_archive()
    before = dump_archive(archive_doc)

    def fetch(url: str) -> FetchResult:
        print(f"fetching {url}", flush=True)
        return fetch_source(url, timeout=args.timeout)

    def find_capture(url: str, origin_hash: str) -> str:
        print(f"looking for a Wayback capture of {url}", flush=True)
        found = default_find_capture(url, origin_hash)
        if found:
            print(f"capture matches {found}", flush=True)
        else:
            print("no capture matched this hash", flush=True)
        return found

    results = archive_papers(
        wp_ids,
        document,
        archive_doc,
        fetch=fetch,
        find_capture=find_capture,
        now=utc_now,
    )
    # The result lines need the stored time for a new record. Read it back.
    for item in results:
        record = archive_doc.get("papers", {}).get(item["wp_id"])
        if isinstance(record, dict) and item.get("status") in ("recorded", "locator_filled", "unchanged"):
            item["archived_at"] = record.get("source_archived_at", "")
    text = format_results(results)
    print(text)
    code = exit_code(results)
    after = dump_archive(archive_doc)
    if after != before:
        inventory.SOURCE_ARCHIVE_PATH.write_text(after, encoding="utf-8")
        print(f"Wrote {inventory.SOURCE_ARCHIVE_PATH.relative_to(inventory.ROOT)}")
    if attach_archive(document, archive_doc):
        inventory.write_inventory(document)
        print(f"Wrote {inventory.JSON_PATH.relative_to(inventory.ROOT)}")
        print(f"Wrote {inventory.CSV_PATH.relative_to(inventory.ROOT)}")
    raise SystemExit(code)


def format_results(results: list[dict]) -> str:
    lines = []
    for item in results:
        status = item.get("status")
        wp_id = item.get("wp_id")
        if status == "unknown":
            lines.append(f"{wp_id} is not in the inventory")
            continue
        if status == "fetch_error":
            lines.append(f"{wp_id} fetch failed: {item.get('detail') or 'request failed'}")
            lines.append(f"  url: {item.get('url')}")
            continue
        if status == "url_differs":
            lines.append(f"{wp_id} archive record is for a different URL. Recorded hash kept.")
            lines.append(f"  url: {item.get('url')}")
            continue
        if status == "changed":
            lines.append(f"{wp_id} hash changed. Recorded hash kept.")
            lines.append(f"  url: {item.get('url')}")
            lines.append(f"  recorded: {item.get('recorded_sha256')} at {item.get('recorded_at')}")
            lines.append(f"  fetched:  {item.get('fetched_sha256')} ({item.get('size')} bytes)")
            continue
        if status == "unchanged":
            lines.append(f"{wp_id} unchanged")
            lines.append(f"  sha256: {item.get('fetched_sha256')}")
            if item.get("source_archive"):
                lines.append(f"  source_archive: {item.get('source_archive')}")
            continue
        archive = item.get("source_archive") or "(no Wayback capture matched this hash)"
        verb = "recorded" if status == "recorded" else "capture added"
        lines.append(f"{wp_id} {verb}")
        lines.append(f"  url: {item.get('url')}")
        lines.append(f"  sha256: {item.get('fetched_sha256')}")
        lines.append(f"  bytes: {item.get('size')}")
        if item.get("content_type"):
            lines.append(f"  content_type: {item.get('content_type')}")
        if item.get("archived_at"):
            lines.append(f"  archived_at: {item.get('archived_at')}")
        lines.append(f"  source_archive: {archive}")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
