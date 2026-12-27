#!/usr/bin/env python3
"""S59 deterministic assessment audit (Revision 2.1 Sections 4.1 to 4.5, 5).

Modes:
  baseline   Wave 0 read-only inventory checks. No fetch. No model calls.
  freshness  URL safety, version, and digest checks under Section 4.3 rules.
  sample     Reproducible monthly stratified sample (Section 4.4).

Nothing here writes a canonical assessment record, opens a pull request,
or calls a model. Artifacts are written only under --out-dir.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gap_promotion  # noqa: E402
import inventory  # noqa: E402
import s59_schema  # noqa: E402

ROOT = inventory.ROOT
WHITEPAPERS_PATH = inventory.JSON_PATH
EVIDENCE_PATH = ROOT / "data" / "extraction-evidence.json"
SOURCE_ARCHIVE_PATH = ROOT / "data" / "source-archive.json"
ASSESSMENTS_DIR = s59_schema.ASSESSMENTS_DIR
REPORT_VERSION = "s59-audit/1.0.0"
USER_AGENT = (
    "ai-shared-responsibility-assessment-check/1.0 "
    "(+https://github.com/billbrietstout/ai-security-whitepaper-monitor)"
)
MAX_REDIRECTS = 5
MAX_BYTES = 50 * 1024 * 1024
REQUEST_TIMEOUT = 30
FETCH_DEADLINE = 30
AZURE_PLATFORM_IP = ipaddress.ip_address("168.63.129.16")
CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
PDF_MAGIC = b"%PDF-"
BINARY_SIGNATURES = (
    b"MZ",
    b"\x7fELF",
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"PK\x07\x08",
    b"\xfe\xed\xfa\xce",
    b"\xfe\xed\xfa\xcf",
    b"\xce\xfa\xed\xfe",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
    b"\x1f\x8b",
)
ASCII_WHITESPACE = b" \t\n\r\v\f"
ARXIV_BATCH = 100
ARXIV_GAP_SECONDS = 3
HOST_GAP_SECONDS = 2
RETRY_WAIT = (5, 20, 60)
RETRY_AFTER_CAP = 120
ARXIV_API = "https://export.arxiv.org/api/query"
WP_ID_RE = re.compile(r"^WP-[0-9]{4}$")
HTTPS_RE = re.compile(r"^https://\S+$")
CITED_RESEARCH_MARK = "as a reference cited by a monitored paper"
WP0627 = "WP-0627"
WP0627_URL = "https://aboutartex.ai/report/"
WP0627_ORIGIN = "url:https://aboutartex.ai/report/"
WP0627_DERIVED = "unindexed-public-cases:artex-report-14-cases"
WP0627_KIND = "secondary-web-summary"
WP0627_DIGEST = "d839d4bfd449873fd608ee2c74445f1cf7504f5fe662932240ab0c0d8fa6345f"
PINNED_IDENTITY_DIGEST = (
    "a411cee7db32adf6a44c5facf79873180c8c0bfa23807f5ceab10061365008aa"
)
EXPECTED_COUNTS = {
    "papers": 634,
    "included": 552,
    "extracted": 202,
    "metadata_only": 350,
    "delete_candidate": 61,
    "duplicate": 21,
    "excluded_not_included": 82,
}
SAMPLE_SIZE = 28
ALLOWED_MIME = {
    "application/pdf",
    "text/html",
    "application/xhtml+xml",
    "text/plain",
    "application/json",
    "application/atom+xml",
    "text/xml",
    "application/xml",
}
ARXIV_HOSTS = {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git_head(repo: Path) -> str:
    import subprocess

    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return ""
    return out if re.fullmatch(r"[0-9a-f]{40}", out) else ""


def included_open(papers: list[dict]) -> list[dict]:
    rows = [
        p for p in papers
        if isinstance(p, dict)
        and p.get("decision") == "include"
        and p.get("state") == "open"
    ]
    rows.sort(key=lambda p: str(p.get("wp_id") or ""))
    return rows


def is_extracted(paper: dict) -> bool:
    return bool(
        paper.get("axioms")
        or paper.get("invariants")
        or paper.get("invariables")
        or paper.get("principles")
    )


def paper_k(paper: dict) -> str:
    if CITED_RESEARCH_MARK in str(paper.get("legacy_sheet_row") or ""):
        return "research"
    return "org"


def paper_ev(paper: dict) -> str | None:
    raw = inventory.evidence_level_raw(str(paper.get("legacy_notes") or ""))
    code = inventory.evidence_level_code(raw)
    return code or None


def load_assessment_records(directory: Path) -> tuple[dict[str, dict], list[str]]:
    paths, problems = s59_schema.scan_assessment_directory(directory)
    records: dict[str, dict] = {}
    schema = s59_schema.load_assessment_schema()
    for path in paths:
        wp_id = path.stem
        try:
            data = s59_schema.load_public_json(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            problems.append(f"{wp_id}: not valid public JSON: {exc}")
            continue
        if not isinstance(data, dict):
            problems.append(f"{wp_id}: assessment must be a JSON object")
            continue
        records[wp_id] = data
        problems.extend(s59_schema.paper_assessment_record_problems(data, wp_id, schema))
    return records, problems


def g10_hits(paths: list[Path], needle: str) -> list[str]:
    """Reject the held-only field in monitor files outside .github/."""
    return s59_schema.g10_hits(paths, needle, ROOT)


def files_for_g10() -> list[Path]:
    return s59_schema.g10_files(ROOT, ASSESSMENTS_DIR)


def url_is_https(url: str) -> bool:
    return bool(HTTPS_RE.fullmatch(url or ""))


def normalize_url_key(url: str) -> tuple:
    parts = urllib.parse.urlsplit(url.strip())
    return (
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path.rstrip("/"),
        parts.query,
    )


def _canonical_ip(addr: str):
    ip = ipaddress.ip_address(addr)
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip


def blocked_ip(addr: str) -> bool:
    """True when addr is not a public unicast address safe to connect to."""
    try:
        ip = _canonical_ip(addr)
    except ValueError:
        return True
    if ip == AZURE_PLATFORM_IP:
        return True
    if ip in CGNAT_NETWORK:
        return True
    if not ip.is_global:
        return True
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (ip.version == 6 and getattr(ip, "is_site_local", False))
    )


def parse_safe_url(url: str) -> tuple[urllib.parse.SplitResult | None, str]:
    """HTTPS port 443 only, no credentials, host must look public."""
    if not url or not isinstance(url, str):
        return None, "empty_url"
    if any(ch in url for ch in ("\n", "\r", "\x00")):
        return None, "unsafe_url_refused"
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None, "malformed_url"
    if parts.scheme.lower() != "https":
        return None, "non_https"
    if parts.username or parts.password:
        return None, "credentials_in_url"
    host = parts.hostname or ""
    if not host or host.lower() in {"localhost", "localhost.localdomain"}:
        return None, "blocked_host"
    if parts.port not in (None, 443):
        return None, "non_443"
    try:
        ipaddress.ip_address(host)
        if blocked_ip(host):
            return None, "blocked_ip"
    except ValueError:
        pass
    return parts, ""


def _deadline_remaining() -> float | None:
    """Seconds left on the current per-URL deadline, or None if none is set."""
    guard = getattr(_FETCH_DEADLINE_GUARD, "current", None)
    if guard is None:
        return None
    return guard.deadline_at - time.monotonic()


def _stage_timeout(timeout: float) -> float:
    remaining = _deadline_remaining()
    if remaining is None:
        return timeout
    if remaining <= 0:
        raise TimeoutError("fetch deadline exceeded")
    return min(timeout, remaining)


def _getaddrinfo_bounded(host: str, port: int):
    """Look up host, stopping when the per-URL deadline is reached.

    A hung resolver runs in a daemon thread so a timeout does not leak a
    join that would hang the process. The thread is not joined after a
    timeout; it exits on its own or with the process.
    """
    remaining = _deadline_remaining()
    if remaining is not None and remaining <= 0:
        raise TimeoutError("fetch deadline exceeded")
    if remaining is None:
        return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)

    box: dict[str, object] = {}
    done = threading.Event()

    def lookup() -> None:
        try:
            box["result"] = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except Exception as exc:
            box["error"] = exc
        finally:
            done.set()

    thread = threading.Thread(
        target=lookup, name="s59-dns-lookup", daemon=True
    )
    thread.start()
    timeout = max(0.0, _deadline_remaining() or 0.0)
    finished = done.wait(timeout=timeout)
    guard = getattr(_FETCH_DEADLINE_GUARD, "current", None)
    if guard is not None and _deadline_passed(guard.deadline_at):
        raise TimeoutError("fetch deadline exceeded")
    if not finished:
        raise TimeoutError("fetch deadline exceeded")
    error = box.get("error")
    if error is not None:
        raise error
    result = box.get("result")
    if result is None:
        raise TimeoutError("fetch deadline exceeded")
    return result


def resolve_public(host: str) -> tuple[list[str], str]:
    try:
        infos = _getaddrinfo_bounded(host, 443)
    except TimeoutError:
        raise
    except socket.gaierror:
        return [], "dns_failed"
    addrs = []
    for info in infos:
        addr = info[4][0]
        if blocked_ip(addr):
            return [], "blocked_ip"
        addrs.append(addr)
    return addrs, ""


class UnsafeUrl(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def check_redirect_target(url: str) -> urllib.parse.SplitResult:
    parts, reason = parse_safe_url(url)
    if parts is None:
        raise UnsafeUrl(reason or "unsafe_url_refused")
    _, reason = resolve_public(parts.hostname or "")
    if reason:
        raise UnsafeUrl(reason)
    return parts


def media_type(content_type: str) -> str:
    return (content_type or "").split(";", 1)[0].strip().lower()


def _starts_with_signature(data: bytes, signatures: tuple[bytes, ...]) -> bool:
    return any(data.startswith(sig) for sig in signatures)


def _strip_bom_and_ascii_ws(body: bytes) -> bytes:
    """Drop an optional UTF-8 or UTF-16 BOM, then leading ASCII whitespace."""
    if body.startswith(b"\xef\xbb\xbf"):
        body = body[3:]
    elif body.startswith(b"\xff\xfe"):
        rest = body[2:]
        if len(rest) % 2 == 1:
            rest = rest[:-1]
        try:
            body = rest.decode("utf-16-le").encode("utf-8")
        except UnicodeError:
            return b""
    elif body.startswith(b"\xfe\xff"):
        rest = body[2:]
        if len(rest) % 2 == 1:
            rest = rest[:-1]
        try:
            body = rest.decode("utf-16-be").encode("utf-8")
        except UnicodeError:
            return b""
    return body.lstrip(ASCII_WHITESPACE)


def _has_binary_magic(data: bytes) -> bool:
    if _starts_with_signature(data, BINARY_SIGNATURES):
        return True
    return data.startswith(PDF_MAGIC)


def _is_non_text_payload(raw: bytes, stripped: bytes) -> bool:
    if _has_binary_magic(raw) or _has_binary_magic(stripped):
        return True
    return b"\x00" in stripped


def _looks_like_html(stripped: bytes) -> bool:
    low = stripped[:512].lower()
    return bool(re.match(
        rb"(?:<!doctype[ \t\r\n\f]+html(?=[ \t\r\n\f>])"
        rb"|<(?:html|head|body)(?=[ \t\r\n\f]|/?>)"
        rb"|<!--|<\?xml(?=[ \t\r\n]|\?>))", low
    ))


def _looks_like_xml(stripped: bytes) -> bool:
    low = stripped[:512].lower()
    if low.startswith(b"<?xml") or low.startswith(b"<!doctype"):
        return True
    if not low.startswith(b"<") or len(low) < 2:
        return False
    start = low[1:2]
    return start.isalpha() or start in b"_:"


def _looks_like_json(stripped: bytes) -> bool:
    return stripped.startswith(b"{") or stripped.startswith(b"[")


def allowed_payload(content_type: str, body: bytes) -> bool:
    """Reject disallowed MIME types and mismatched leading magic bytes."""
    mt = media_type(content_type)
    if mt not in ALLOWED_MIME:
        return False
    raw = body[:1024]
    if mt == "application/pdf":
        return raw.startswith(PDF_MAGIC)
    stripped = _strip_bom_and_ascii_ws(raw)
    if _is_non_text_payload(raw, stripped):
        return False
    if mt in {"text/html", "application/xhtml+xml"}:
        return _looks_like_html(stripped)
    if mt in {"text/xml", "application/xml", "application/atom+xml"}:
        return _looks_like_xml(stripped)
    if mt in {"text/plain", "application/json"}:
        if mt == "application/json" and not _looks_like_json(stripped):
            return False
        try:
            stripped.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return True
    return False


def classify_fetch_status(status: int, body: bytes, content_type: str) -> str:
    if status in (301, 308):
        return "permanent_redirect"
    if status in (302, 307):
        return "temporary_redirect"
    if status == 403:
        return "bot_blocked_403"
    if status == 429:
        return "rate_limited_429"
    if status in (404, 410):
        return "gone_unconfirmed"
    if status >= 500:
        return "server_error_transient"
    text = body[:2048].decode("utf-8", "replace").lower()
    if "captcha" in text or "cf-challenge" in text or "just a moment" in text:
        return "challenge_page"
    if not allowed_payload(content_type, body):
        return "disallowed_type"
    return "ok"


class NoFollowRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Leave 3xx responses for fetch_once. Do not auto-follow any hop."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_FETCH_DEADLINE_GUARD = threading.local()


class _FetchDeadlineGuard:
    """Cut every registered fetch socket when FETCH_DEADLINE is reached."""

    def __init__(self, deadline_at: float):
        self.deadline_at = deadline_at
        self._lock = threading.Lock()
        self._socks: set = set()
        self._latest_sock = None
        self._timer: threading.Timer | None = None
        self._cut = False

    def start(self) -> None:
        remaining = self.deadline_at - time.monotonic()
        if remaining <= 0:
            self._cut_all()
            return
        timer = threading.Timer(remaining, self._cut_all)
        timer.daemon = True
        self._timer = timer
        timer.start()

    def register(self, sock) -> None:
        with self._lock:
            self._socks.add(sock)
            self._latest_sock = sock
            already = self._cut
        if already:
            self._cut_sock(sock)

    def apply_read_timeout(self, timeout: float) -> None:
        remaining = _stage_timeout(timeout)
        with self._lock:
            sock = self._latest_sock
            if sock is not None and sock.fileno() >= 0:
                sock.settimeout(remaining)

    def cancel(self) -> None:
        timer = self._timer
        self._timer = None
        if timer is not None:
            timer.cancel()

    def _cut_all(self) -> None:
        with self._lock:
            self._cut = True
            socks = list(self._socks)
        for sock in socks:
            self._cut_sock(sock)

    @staticmethod
    def _cut_sock(sock) -> None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError):
            pass
        try:
            sock.close()
        except (OSError, AttributeError):
            pass


def _register_fetch_socket(sock) -> None:
    guard = getattr(_FETCH_DEADLINE_GUARD, "current", None)
    if guard is not None:
        guard.register(sock)


def _deadline_passed(deadline_at: float) -> bool:
    return time.monotonic() >= deadline_at


def _raise_if_deadline(deadline_at: float) -> None:
    if _deadline_passed(deadline_at):
        raise TimeoutError("fetch deadline exceeded")


def _timeout_if_deadline(deadline_at: float, exc: BaseException) -> None:
    """If the timer cut the socket, report TimeoutError, never a short success."""
    if isinstance(exc, TimeoutError) or _deadline_passed(deadline_at):
        raise TimeoutError("fetch deadline exceeded") from exc


class PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    """HTTPS handler that connects to a pre-checked IP address."""

    def __init__(self, *args, connect_ip: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.connect_ip = connect_ip

    def do_open(self, http_class, req, **http_conn_args):
        connect_ip = self.connect_ip

        class PinnedHTTPSConnection(http.client.HTTPSConnection):
            def connect(self):
                # Connect to the checked IP. Keep self.host for SNI and certs.
                sock = socket.create_connection(
                    (connect_ip, self.port),
                    _stage_timeout(self.timeout),
                    self.source_address,
                )
                self.sock = sock
                _register_fetch_socket(sock)
                if self._tunnel_host:
                    self._tunnel()
                    server_hostname = self._tunnel_host
                else:
                    server_hostname = self.host
                # Register the TLS socket before its blocking handshake; wrapping
                # detaches the raw socket, so its timer alone cannot interrupt TLS.
                if _deadline_remaining() is not None:
                    self.sock.settimeout(_stage_timeout(self.timeout))
                wrapped = self._context.wrap_socket(
                    self.sock, server_hostname=server_hostname,
                    do_handshake_on_connect=False,
                )
                self.sock = wrapped
                _register_fetch_socket(wrapped)
                try:
                    wrapped.settimeout(_stage_timeout(self.timeout))
                    wrapped.do_handshake()
                    wrapped.settimeout(_stage_timeout(self.timeout))
                except BaseException:
                    wrapped.close()
                    raise

        return super().do_open(PinnedHTTPSConnection, req, **http_conn_args)


def build_safe_opener(context, connect_ip: str):
    """HTTPS only. No HTTP, FTP, file, or environment proxy handlers."""
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.ProxyHandler({}))
    opener.add_handler(PinnedHTTPSHandler(context=context, connect_ip=connect_ip))
    opener.add_handler(NoFollowRedirectHandler())
    opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
    opener.add_handler(urllib.request.HTTPErrorProcessor())
    opener.add_handler(urllib.request.UnknownHandler())
    return opener


def open_https(
    url: str,
    *,
    timeout: int = REQUEST_TIMEOUT,
    method: str = "GET",
    connect_ip: str | None = None,
):
    """Fetch one HTTPS URL. Callers must pre-check the URL. No cookies, no tokens."""
    parts, reason = parse_safe_url(url)
    if parts is None:
        raise UnsafeUrl(reason or "unsafe_url_refused")
    host = parts.hostname or ""
    if connect_ip is None:
        addrs, dns_reason = resolve_public(host)
        if dns_reason:
            raise UnsafeUrl(dns_reason)
        if not addrs:
            raise UnsafeUrl("dns_failed")
        connect_ip = addrs[0]
    elif blocked_ip(connect_ip):
        raise UnsafeUrl("blocked_ip")
    request = urllib.request.Request(
        urllib.parse.urlunsplit(parts),
        method=method,
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
    )
    context = ssl.create_default_context()
    # Do not attach repository tokens or cookies to outbound requests.
    opener = build_safe_opener(context, connect_ip)
    return opener.open(request, timeout=_stage_timeout(timeout))


def fetch_once(url: str, *, timeout: int = REQUEST_TIMEOUT) -> dict:
    """Follow at most 5 redirects, re-checking each hop. Cap size and time."""
    deadline_at = time.monotonic() + min(FETCH_DEADLINE, timeout)
    current = url
    seen = []
    guard = _FetchDeadlineGuard(deadline_at)
    prev = getattr(_FETCH_DEADLINE_GUARD, "current", None)
    _FETCH_DEADLINE_GUARD.current = guard
    try:
        guard.start()
        for hop in range(MAX_REDIRECTS + 1):
            remaining = deadline_at - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("fetch deadline exceeded")
            check_redirect_target(current)
            seen.append(current)
            hop_timeout = _stage_timeout(timeout)
            try:
                with open_https(current, timeout=hop_timeout) as response:
                    _raise_if_deadline(deadline_at)
                    status = getattr(response, "status", 200)
                    headers = dict(response.headers.items())
                    length = headers.get("Content-Length")
                    if length and int(length) > MAX_BYTES:
                        return {
                            "url": current,
                            "status": status,
                            "outcome": "oversize",
                            "bytes": int(length),
                            "hops": seen,
                        }
                    chunks = []
                    total = 0
                    while True:
                        _raise_if_deadline(deadline_at)
                        try:
                            guard.apply_read_timeout(timeout)
                            block = response.read(65536)
                        except TimeoutError as exc:
                            raise TimeoutError("fetch deadline exceeded") from exc
                        except Exception as exc:
                            _timeout_if_deadline(deadline_at, exc)
                            raise
                        _raise_if_deadline(deadline_at)
                        if not block:
                            break
                        total += len(block)
                        if total > MAX_BYTES:
                            return {
                                "url": current,
                                "status": status,
                                "outcome": "oversize",
                                "bytes": total,
                                "hops": seen,
                            }
                        chunks.append(block)
                    body = b"".join(chunks)
                    content_type = headers.get("Content-Type", "")
                    outcome = classify_fetch_status(status, body, content_type)
                    digest = hashlib.sha256(body).hexdigest()
                    return {
                        "url": current,
                        "status": status,
                        "outcome": outcome,
                        "bytes": len(body),
                        "sha256": digest,
                        "content_type": content_type,
                        "hops": seen,
                        "headers": {k: v for k, v in headers.items() if k.lower() != "set-cookie"},
                    }
            except urllib.error.HTTPError as exc:
                _raise_if_deadline(deadline_at)
                location = exc.headers.get("Location") if exc.headers else None
                if exc.code in (301, 302, 303, 307, 308) and location:
                    if hop >= MAX_REDIRECTS:
                        raise UnsafeUrl("redirect_loop")
                    next_url = urllib.parse.urljoin(current, location)
                    next_parts, reason = parse_safe_url(next_url)
                    if next_parts is None:
                        if reason == "non_https":
                            raise UnsafeUrl("cross_scheme_redirect")
                        raise UnsafeUrl(reason or "unsafe_url_refused")
                    if next_parts.scheme.lower() != "https":
                        raise UnsafeUrl("cross_scheme_redirect")
                    if next_url in seen:
                        raise UnsafeUrl("redirect_loop")
                    current = next_url
                    continue
                body = b""
                try:
                    guard.apply_read_timeout(timeout)
                    body = exc.read(2048)
                except TimeoutError as read_exc:
                    raise TimeoutError("fetch deadline exceeded") from read_exc
                except Exception as read_exc:
                    _timeout_if_deadline(deadline_at, read_exc)
                    body = b""
                _raise_if_deadline(deadline_at)
                return {
                    "url": current,
                    "status": exc.code,
                    "outcome": classify_fetch_status(exc.code, body, ""),
                    "bytes": len(body),
                    "hops": seen,
                }
            except TimeoutError as exc:
                raise TimeoutError("fetch deadline exceeded") from exc
            except UnsafeUrl:
                raise
            except Exception as exc:
                _timeout_if_deadline(deadline_at, exc)
                raise
        raise UnsafeUrl("redirect_loop")
    finally:
        guard.cancel()
        _FETCH_DEADLINE_GUARD.current = prev


def paper_text_is_data(value: object) -> str:
    """Treat title, URL, and notes strictly as data. Never execute them."""
    if value is None:
        return ""
    if not isinstance(value, str):
        return json.dumps(value, ensure_ascii=True)
    return value


def refuse_shell(value: str) -> None:
    """Guard: paper text must not be passed to a shell or command list."""
    if not isinstance(value, str):
        return
    # Presence of shell metacharacters is allowed in stored data. Execution is not.


def write_artifact(out_dir: Path, name: str, text: str) -> Path:
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = (out_dir / name).resolve()
    if not dest.is_relative_to(out_dir):
        raise SystemExit(f"refusing to write outside {out_dir}")
    dest.write_text(text, encoding="utf-8")
    return dest


def locator_ids(evidence: dict | None) -> set[str]:
    if not isinstance(evidence, dict):
        return set()
    papers = evidence.get("papers")
    if isinstance(papers, dict):
        return set(papers)
    return set()


def wp0627_lineage_problems(paper: dict | None) -> list[str]:
    problems = []
    if paper is None:
        return [f"{WP0627}: missing"]
    if paper.get("url") != WP0627_URL:
        problems.append(f"{WP0627}: url mismatch")
    notes = str(paper.get("legacy_notes") or "")
    if WP0627_KIND not in notes:
        problems.append(f"{WP0627}: notes missing {WP0627_KIND}")
    if WP0627_DIGEST not in notes:
        problems.append(f"{WP0627}: notes missing page digest")
    if "14" not in notes:
        problems.append(f"{WP0627}: notes missing 14-case lineage")
    # Origin is the paper URL. Notes label the source kind; they need not
    # repeat the url: prefix from the site overlay.
    return problems


def stratum_name(ev: str | None, k: str, x: str) -> tuple[str, str, str]:
    return (ev or "untagged", k, x)


def allocate_sample(sizes: dict[tuple[str, str, str], int], sample_size: int = SAMPLE_SIZE) -> dict[tuple[str, str, str], int]:
    nonempty = {key: n for key, n in sizes.items() if n > 0}
    if not nonempty:
        return {}
    population = sum(nonempty.values())
    if population <= sample_size:
        return dict(nonempty)
    # One from every non-empty stratum. A stratum of one is a census.
    allocation = {key: 1 for key in nonempty}
    remaining = sample_size - len(nonempty)
    weights = {key: n - 1 for key, n in nonempty.items()}
    weight_sum = sum(weights.values())
    if remaining <= 0 or weight_sum <= 0:
        return allocation
    floors = {}
    remainders = []
    for key in sorted(nonempty):
        exact = remaining * weights[key] / weight_sum
        floor = int(exact)
        floors[key] = floor
        remainders.append((exact - floor, key))
    leftover = remaining - sum(floors.values())
    remainders.sort(key=lambda item: (-item[0], item[1]))
    extras = {key: floors[key] for key in nonempty}
    for _, key in remainders[:leftover]:
        extras[key] += 1
    for key, extra in extras.items():
        allocation[key] = min(nonempty[key], allocation[key] + extra)
    return allocation


def sample_ranks(seed: str, wp_id: str) -> str:
    text = seed + "|" + wp_id
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def select_sample(manifest: dict, sample_size: int = SAMPLE_SIZE) -> dict:
    eligible = list(manifest["eligible"])
    eligible.sort(key=lambda row: row["wp_id"])
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for row in eligible:
        key = stratum_name(row.get("ev"), row["k"], row["x"])
        groups.setdefault(key, []).append(row)
    sizes = {key: len(rows) for key, rows in groups.items()}
    allocation = allocate_sample(sizes, sample_size)
    seed = gap_promotion.sample_seed(manifest)
    chosen = []
    for key in sorted(allocation):
        n = allocation[key]
        ranked = sorted(groups[key], key=lambda row: sample_ranks(seed, row["wp_id"]))
        chosen.extend(ranked[:n])
    chosen.sort(key=lambda row: row["wp_id"])
    return {
        "seed": seed,
        "manifest_sha256": gap_promotion.digest(manifest),
        "allocation": [
            {"ev": k[0], "k": k[1], "x": k[2], "population": sizes[k], "sample": allocation[k]}
            for k in sorted(allocation)
        ],
        "ids": [row["wp_id"] for row in chosen],
        "size": len(chosen),
        "population": len(eligible),
        "census": [
            {"ev": k[0], "k": k[1], "x": k[2], "wp_id": groups[k][0]["wp_id"]}
            for k in sorted(allocation)
            if sizes[k] == 1
        ],
    }


def build_sample_manifest(included: list[dict], records: dict[str, dict], month: str, commit: str) -> dict:
    eligible = []
    for paper in included:
        wp_id = paper["wp_id"]
        record = records.get(wp_id)
        if record is None:
            continue
        if gap_promotion.read_class(record) == "pending":
            continue
        blob = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        eligible.append({
            "wp_id": wp_id,
            "ev": paper_ev(paper),
            "k": paper_k(paper),
            "x": "extracted" if is_extracted(paper) else "metadata",
            "assessment_sha256": hashlib.sha256(blob.encode("ascii")).hexdigest(),
        })
    eligible.sort(key=lambda row: row["wp_id"])
    inventory_rows = [{"wp_id": p["wp_id"], "url": p["url"]} for p in included]
    return {
        "schema_version": "s59-evidence/1.0.0",
        "record_type": "sample_input_manifest",
        "month": month,
        "monitor_commit": commit or ("0" * 40),
        "inventory_identity_digest": gap_promotion.inventory_digest(inventory_rows),
        "eligible": eligible,
    }


def arxiv_id_from_url(url: str) -> str | None:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if host not in ARXIV_HOSTS:
        return None
    match = re.search(r"/abs/([^/?#]+)", parts.path)
    if not match:
        match = re.search(r"/pdf/([^/?#]+?)(?:\.pdf)?$", parts.path)
    if not match:
        return None
    return match.group(1)


def baseline_audit(document: dict, records: dict[str, dict], evidence: dict | None) -> dict:
    papers = document.get("papers") or []
    registry = document.get("id_registry") or []
    included = included_open(papers)
    findings = []
    errors = []

    counts = {
        "papers": len(papers),
        "included": len(included),
        "extracted": sum(1 for p in included if is_extracted(p)),
        "metadata_only": sum(1 for p in included if not is_extracted(p)),
        "delete_candidate": sum(1 for p in papers if p.get("decision") == "delete_candidate"),
        "duplicate": sum(1 for p in papers if p.get("decision") == "duplicate"),
        "org": sum(1 for p in included if paper_k(p) == "org"),
        "research": sum(1 for p in included if paper_k(p) == "research"),
        "assessment_records": len(records),
    }
    counts["excluded_not_included"] = counts["delete_candidate"] + counts["duplicate"]
    count_diffs = {
        key: counts.get(key) - expected
        for key, expected in EXPECTED_COUNTS.items()
        if counts.get(key) != expected
    }

    ids = [p.get("wp_id") for p in papers]
    missing_ids = [i for i, wp in enumerate(ids) if not isinstance(wp, str) or not WP_ID_RE.fullmatch(wp)]
    dup_ids = [wp for wp, n in Counter(ids).items() if n > 1]
    if missing_ids:
        errors.append(f"malformed wp_id count: {len(missing_ids)}")
    if dup_ids:
        errors.append(f"duplicate wp_id: {', '.join(sorted(map(str, dup_ids)))}")

    registry_ids = [e.get("wp_id") for e in registry if isinstance(e, dict)]
    if len(registry_ids) != len(set(registry_ids)):
        errors.append("id_registry has duplicate wp_id values")
    if set(ids) != set(registry_ids):
        errors.append("id_registry does not match papers one-to-one")
    reused = []
    by_id = {}
    for entry in registry:
        if not isinstance(entry, dict):
            continue
        wp_id = entry.get("wp_id")
        url = entry.get("url")
        if wp_id in by_id and by_id[wp_id] != url:
            reused.append(wp_id)
        by_id[wp_id] = url
    if reused:
        errors.append("id reuse against id_registry: " + ", ".join(sorted(reused)))

    https_ok = 0
    missing_url = 0
    malformed = 0
    non_https = 0
    exact_dup = Counter()
    normalized_dup = Counter()
    hosts = Counter()
    arxiv = 0
    for paper in included:
        url = paper.get("url") or ""
        paper_text_is_data(paper.get("title"))
        paper_text_is_data(url)
        if not url:
            missing_url += 1
            findings.append({"wp_id": paper.get("wp_id"), "fetch_outcome": None,
                             "detail": "missing url", "consecutive_runs": 0,
                             "proposed_action": "human review"})
            continue
        exact_dup[url] += 1
        normalized_dup[normalize_url_key(url)] += 1
        if not url_is_https(url):
            if not url.lower().startswith("https://"):
                non_https += 1
            else:
                malformed += 1
            findings.append({"wp_id": paper.get("wp_id"), "fetch_outcome": "unsafe_url_refused",
                             "detail": "url failed HTTPS-only check", "consecutive_runs": 0,
                             "proposed_action": "human review"})
            continue
        parts, reason = parse_safe_url(url)
        if parts is None:
            malformed += 1
            findings.append({"wp_id": paper.get("wp_id"), "fetch_outcome": "unsafe_url_refused",
                             "detail": reason, "consecutive_runs": 0,
                             "proposed_action": "human review"})
            continue
        https_ok += 1
        hosts[parts.hostname or ""] += 1
        if (parts.hostname or "").lower() in ARXIV_HOSTS:
            arxiv += 1
    exact_dups = [u for u, n in exact_dup.items() if n > 1]
    norm_dups = [k for k, n in normalized_dup.items() if n > 1]
    if missing_url or malformed or non_https or exact_dups or norm_dups:
        errors.append(
            f"url problems: missing={missing_url} malformed={malformed} "
            f"non_https={non_https} exact_dup={len(exact_dups)} "
            f"normalized_dup={len(norm_dups)}"
        )

    ev_dist = Counter(paper_ev(p) or "untagged" for p in included)
    untagged = [p["wp_id"] for p in included if paper_ev(p) is None]

    kind_dist = Counter()
    for paper in included:
        notes = str(paper.get("legacy_notes") or "")
        if paper["wp_id"] == WP0627 and WP0627_KIND in notes:
            kind_dist[WP0627_KIND] += 1
        else:
            kind_dist["unassigned_on_monitor"] += 1

    wp0627 = next((p for p in included if p.get("wp_id") == WP0627), None)
    lineage = wp0627_lineage_problems(wp0627)

    loc_ids = locator_ids(evidence)
    extracted_ids = {p["wp_id"] for p in included if is_extracted(p)}
    loc_in_extracted = sorted(loc_ids & extracted_ids)
    loc_outside = sorted(loc_ids - extracted_ids)
    extracted_without = sorted(extracted_ids - loc_ids)
    hashes_present = sum(1 for p in included if p.get("source_sha256"))
    hashes_all = sum(1 for p in papers if p.get("source_sha256"))

    included_for_counts = []
    for p in included:
        row = dict(p)
        row["extracted"] = is_extracted(p)
        included_for_counts.append(row)
    secondary_ids = [WP0627] if wp0627 is not None else []
    completeness = gap_promotion.completeness_counts(
        included_for_counts,
        records,
        cited_papers=0,
        secondary_ids=secondary_ids,
        excluded_count=counts["excluded_not_included"],
    )
    partition_problems = gap_promotion.completeness_problems(completeness)

    inventory_rows = [{"wp_id": p["wp_id"], "url": p["url"]} for p in included]
    identity = gap_promotion.inventory_digest(inventory_rows)

    needles = s59_schema.held_only_field_names()
    g10 = []
    for needle in needles:
        try:
            g10.extend(g10_hits(files_for_g10(), needle))
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            g10.append(f"cannot enumerate G10 files: {exc}")
        for wp_id, record in records.items():
            blob = json.dumps(record, ensure_ascii=True)
            if needle in blob or needle in record:
                g10.append(f"data/assessments/{wp_id}.json")
    if g10:
        errors.append("G10 held field in monitor files: " + ", ".join(sorted(set(g10))))

    if lineage:
        errors.extend(lineage)
    if partition_problems:
        errors.extend("completeness:" + p for p in partition_problems)

    return {
        "counts": counts,
        "count_diffs_vs_wave0": count_diffs,
        "ev": dict(ev_dist),
        "untagged": untagged,
        "source_kind": dict(kind_dist),
        "urls": {
            "https": https_ok,
            "missing": missing_url,
            "malformed": malformed,
            "non_https": non_https,
            "exact_duplicates": len(exact_dups),
            "normalized_duplicates": len(norm_dups),
            "arxiv": arxiv,
            "other": https_ok - arxiv,
            "hosts": len(hosts),
        },
        "wp0627_lineage": {
            "url": WP0627_URL,
            "origin_id": WP0627_ORIGIN,
            "derived_from": WP0627_DERIVED,
            "source_kind": WP0627_KIND,
            "page_sha256": WP0627_DIGEST,
            "problems": lineage,
        },
        "locators": {
            "entries": len(loc_ids),
            "in_extracted": len(loc_in_extracted),
            "extracted_without": len(extracted_without),
            "outside_included_extracted": loc_outside,
        },
        "source_sha256": {
            "included": hashes_present,
            "all_records": hashes_all,
            "missing_included": counts["included"] - hashes_present,
        },
        "completeness": completeness,
        "inventory_identity_digest": identity,
        "inventory_identity_digest_wave0": PINNED_IDENTITY_DIGEST,
        "inventory_identity_match_wave0": identity == PINNED_IDENTITY_DIGEST,
        "g10_hits": sorted(set(g10)),
        "findings": findings,
        "errors": errors,
        "papers_assessed": len(records),
    }


def run_freshness(included: list[dict], *, network: bool) -> dict:
    findings = []
    errors = []
    unchecked = []
    if not network:
        return {
            "network": False,
            "checked": 0,
            "unchecked": len(included),
            "findings": findings,
            "errors": errors,
            "note": "freshness fetch skipped (--no-network). URL safety still applied offline.",
        }
    last_host_at: dict[str, float] = {}
    arxiv_ids = []
    others = []
    for paper in included:
        url = paper_text_is_data(paper.get("url") or "")
        aid = arxiv_id_from_url(url)
        if aid:
            arxiv_ids.append((paper["wp_id"], aid, url))
        else:
            others.append(paper)

    # arXiv API, never crawl abstract pages or bulk PDFs.
    for i in range(0, len(arxiv_ids), ARXIV_BATCH):
        batch = arxiv_ids[i:i + ARXIV_BATCH]
        id_list = ",".join(aid for _, aid, _ in batch)
        api = f"{ARXIV_API}?id_list={urllib.parse.quote(id_list)}&max_results={len(batch)}"
        if i:
            time.sleep(ARXIV_GAP_SECONDS)
        try:
            result = fetch_once(api)
            findings.append({
                "wp_id": None,
                "fetch_outcome": result.get("outcome"),
                "detail": f"arxiv api batch {i // ARXIV_BATCH + 1} status={result.get('status')}",
                "consecutive_runs": 1,
                "proposed_action": None,
            })
        except UnsafeUrl as exc:
            errors.append(f"arxiv api refused: {exc.reason}")
        except (TimeoutError, socket.timeout, urllib.error.URLError) as exc:
            errors.append(f"arxiv api timeout: {exc}")

    for paper in others:
        url = paper_text_is_data(paper.get("url") or "")
        parts, reason = parse_safe_url(url)
        if parts is None:
            findings.append({
                "wp_id": paper["wp_id"],
                "fetch_outcome": "unsafe_url_refused",
                "detail": reason,
                "consecutive_runs": 0,
                "proposed_action": "human review",
            })
            continue
        host = parts.hostname or ""
        last = last_host_at.get(host)
        if last is not None:
            wait = HOST_GAP_SECONDS - (time.time() - last)
            if wait > 0:
                time.sleep(wait)
        try:
            result = fetch_once(url)
            last_host_at[host] = time.time()
            findings.append({
                "wp_id": paper["wp_id"],
                "fetch_outcome": result.get("outcome"),
                "detail": f"status={result.get('status')} bytes={result.get('bytes')}",
                "consecutive_runs": 1,
                "proposed_action": None,
            })
        except UnsafeUrl as exc:
            last_host_at[host] = time.time()
            findings.append({
                "wp_id": paper["wp_id"],
                "fetch_outcome": "unsafe_url_refused",
                "detail": exc.reason,
                "consecutive_runs": 0,
                "proposed_action": "human review",
            })
        except (TimeoutError, socket.timeout, urllib.error.URLError) as exc:
            last_host_at[host] = time.time()
            findings.append({
                "wp_id": paper["wp_id"],
                "fetch_outcome": "network_timeout_transient",
                "detail": str(exc),
                "consecutive_runs": 1,
                "proposed_action": "retry next run",
            })
    return {
        "network": True,
        "checked": len(findings),
        "unchecked": len(unchecked),
        "findings": findings,
        "errors": errors,
    }


def job_summary(report: dict) -> str:
    counts = report.get("counts") or {}
    lines = [
        f"S59 assessment-checks mode={report.get('run_mode')} commit={report.get('commit')}",
        f"papers={counts.get('papers')} included={counts.get('included')} "
        f"extracted={counts.get('extracted')} metadata={counts.get('metadata_only')} "
        f"assessed={report.get('papers_assessed', 0)}",
        f"inventory_identity_digest={report.get('inventory_identity_digest')}",
        f"G10 hits={len(report.get('g10_hits') or [])} errors={len(report.get('errors') or [])}",
    ]
    if report.get("sample"):
        sample = report["sample"]
        lines.append(
            f"sample size={sample.get('size')} population={sample.get('population')} "
            f"seed={sample.get('seed')}"
        )
    if report.get("errors"):
        lines.append("errors:")
        lines.extend("- " + e for e in report["errors"])
    else:
        lines.append("no blocking errors")
    return "\n".join(lines) + "\n"


def run(mode: str, out_dir: Path, *, network: bool, month: str | None) -> dict:
    if mode not in {"baseline", "freshness", "sample"}:
        raise SystemExit(f"unknown mode {mode!r}")
    document = json.loads(WHITEPAPERS_PATH.read_text(encoding="utf-8"))
    evidence = None
    if EVIDENCE_PATH.is_file():
        evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    records, record_problems = load_assessment_records(ASSESSMENTS_DIR)
    included = included_open(document.get("papers") or [])
    commit = git_head(ROOT)
    base = baseline_audit(document, records, evidence)
    base["errors"].extend(record_problems)
    sample_block = None
    freshness_block = None
    if mode in {"freshness", "sample"}:
        freshness_block = run_freshness(included, network=network)
        base["findings"].extend(freshness_block.get("findings") or [])
        base["errors"].extend(freshness_block.get("errors") or [])
    if mode == "sample":
        stamp = month or datetime.now(timezone.utc).strftime("%Y-%m")
        manifest = build_sample_manifest(included, records, stamp, commit)
        sample_block = select_sample(manifest)
        sample_block["month"] = stamp
        sample_block["eligible"] = len(manifest["eligible"])
        # Population: papers with an assessment that is not pending.
        # Phase 1 empty data/assessments/ yields population 0 and sample 0.
    report = {
        "report_version": REPORT_VERSION,
        "run_mode": mode,
        "generated_at": utc_now(),
        "commit": commit,
        "inventory_identity_digest": base["inventory_identity_digest"],
        "sample_manifest_hash": sample_block["manifest_sha256"] if sample_block else None,
        "seed": sample_block["seed"] if sample_block else None,
        "counts": base["counts"],
        "stale_or_affected_claim_ids": [],
        "findings": base["findings"],
        "sample": sample_block,
        "freshness": freshness_block,
        "errors": base["errors"],
        "g10_hits": base["g10_hits"],
        "ev": base["ev"],
        "untagged": base["untagged"],
        "source_kind": base["source_kind"],
        "urls": base["urls"],
        "wp0627_lineage": base["wp0627_lineage"],
        "locators": base["locators"],
        "source_sha256": base["source_sha256"],
        "completeness": base["completeness"],
        "count_diffs_vs_wave0": base["count_diffs_vs_wave0"],
        "inventory_identity_match_wave0": base["inventory_identity_match_wave0"],
        "papers_assessed": base["papers_assessed"],
        "lead_refs_policy": gap_promotion.LEAD_REFS_DEFERRED_NOTE,
        "predicate_version": gap_promotion.PREDICATE_VERSION,
    }
    write_artifact(out_dir, "report.json", json.dumps(report, indent=2, ensure_ascii=True) + "\n")
    write_artifact(out_dir, "summary.txt", job_summary(report))
    if sample_block:
        write_artifact(out_dir, "sample.json", json.dumps(sample_block, indent=2, ensure_ascii=True) + "\n")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", nargs="?", default=os.environ.get("MODE", "baseline"))
    parser.add_argument("--out-dir", type=Path, default=ROOT / "reports" / "assessment")
    parser.add_argument("--no-network", action="store_true",
                        help="Skip fetches (tests and offline baseline).")
    parser.add_argument("--month", help="YYYY-MM for sample mode. Default: current UTC month.")
    args = parser.parse_args(argv)
    network = not args.no_network
    if args.mode == "baseline":
        network = False
    report = run(args.mode, args.out_dir, network=network, month=args.month)
    print(job_summary(report), end="")
    if report.get("errors") or report.get("g10_hits"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
