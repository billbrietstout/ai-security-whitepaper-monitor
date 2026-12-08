#!/usr/bin/env python3
"""Copy a short exact quote from an archived source, or leave it empty.

A quote is a contiguous span of the source after whitespace is collapsed and
line-break hyphenation is joined. The words are not rewritten. When the
recorded page or section has no such span, the quote stays empty and a note
says why. A match on a different page is recorded as a proposed page. The
locator is not changed.

The comparison used by the checker allows only that same whitespace and
hyphenation normalization.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import tempfile
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

import archive_source

QUOTE_LIMIT = 400
STOPWORDS = frozenset(
    """
    a an the of to and or in on for with from by that this these those is are was were be
    been being as at it its their his her our your they them not no so any can may will
    would should must than then into over under also only such when where which who what
    how each other more most some do does did if but about across after before between
    within without per via using used use off up down out we you he she there here than
    """.split()
)
CLASS_HINTS = (
    "markdown-body",
    "wp-block-post-content",
    "theme-post-content",
    "generic-content-block__rich-text",
    "o-rich-text",
    "entry-content",
)
SKIP_TAGS = {"script", "style", "noscript", "svg", "canvas", "iframe", "header", "footer", "nav"}
VOID_TAGS = {"br", "img", "meta", "link", "hr", "input", "source", "wbr", "area", "base", "col", "embed"}
STOP_HEADINGS = {
    "references",
    "about the author",
    "related articles",
    "related blogs",
    "share this",
    "latest articles",
    "additional resources",
    "related courses",
    "related resources",
    "latest from csa",
}


class Decision:
    def __init__(self, quote: str = "", status: str = "", note: str = "", detail: str = ""):
        self.quote = quote
        self.status = status
        self.note = note
        self.detail = detail


class SourceDoc:
    def __init__(self, kind: str, pages: list[str], text: str, paragraphs: list[str]):
        self.kind = kind
        self.pages = pages
        self.text = text
        self.paragraphs = paragraphs


def download(url: str, timeout: float = 90.0) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": archive_source.USER_AGENT, "Accept": "*/*"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(archive_source.MAX_BYTES + 1)
    if len(data) > archive_source.MAX_BYTES:
        raise archive_source.FetchError("response is too large")
    if not data:
        raise archive_source.FetchError("response was empty")
    return data


def load_body(record: dict, fetch=download) -> tuple[bytes, str]:
    """Return bytes and a tag: matched, html, or unmatched.

    matched means the bytes hash to source_sha256. A PDF that does not match
    is unmatched, and no quote is taken from it. HTML pages often carry a
    per-request token, so a later download can hash differently. Those bytes
    are tagged html and the quote check uses the extracted text.
    """
    wanted = str(record.get("source_sha256") or "")
    body = fetch(str(record.get("url") or ""))
    if hashlib.sha256(body).hexdigest() == wanted:
        return body, "matched"
    capture = str(record.get("source_archive") or "")
    captured = b""
    if capture:
        try:
            captured = fetch(capture)
        except (archive_source.FetchError, OSError, TimeoutError):
            captured = b""
        if captured and hashlib.sha256(captured).hexdigest() == wanted:
            return captured, "matched"
    if body.startswith(b"%PDF") or captured.startswith(b"%PDF"):
        return body, "unmatched"
    return body, "html"


def prepare(raw: str) -> str:
    """Join line-break hyphens and keep paragraph breaks."""
    raw = raw.replace("\u00ad", "").replace("\r\n", "\n").replace("\r", "\n")
    raw = re.sub(r"-\n\s*(?=[a-z])", "", raw)
    raw = re.sub(r"-\n\s*", "-", raw)
    lines = []
    for line in raw.split("\n"):
        text = re.sub(r"[ \t]+", " ", line).strip()
        if re.fullmatch(r"\d{1,3}", text):
            continue
        lines.append(text)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return text.strip()


def flatten(text: str) -> str:
    text = prepare(text)
    text = re.sub(r"##H[1-6]\s+", "", text)
    return re.sub(r"\s+", " ", text).strip()


def comparable(text: str) -> str:
    """Collapse whitespace and treat letter hyphens as optional.

    This is the only normalization the quote check allows.
    """
    text = flatten(text)
    text = re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z])", "", text)
    return text.strip()


def quote_in_text(quote: str, text: str) -> bool:
    needle = comparable(quote)
    return bool(needle) and needle in comparable(text)


def _pdf_pages(data: bytes) -> list[str]:
    tool = "pdftotext"
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
        handle.write(data)
        path = Path(handle.name)
    try:
        completed = subprocess.run(
            [tool, "-enc", "UTF-8", str(path), "-"],
            capture_output=True,
            check=False,
        )
    finally:
        path.unlink(missing_ok=True)
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace")[:200].strip()
        raise RuntimeError(detail or "pdftotext failed")
    raw = completed.stdout.decode("utf-8", errors="replace")
    pages = raw.split("\f")
    if pages and pages[-1] == "":
        pages.pop()
    return [prepare(page) for page in pages]


class _RegionParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.depth = 0
        self.open_regions: list[tuple[int, str, int]] = []
        self.regions: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        self._start(tag, attrs, void=tag in VOID_TAGS)

    def handle_startendtag(self, tag, attrs):
        self._start(tag, attrs, void=True)

    def _start(self, tag: str, attrs, void: bool) -> None:
        if not void:
            self.depth += 1
        if tag in SKIP_TAGS:
            self.skip += 1
            return
        if self.skip:
            return
        classes = dict(attrs).get("class") or ""
        if any(hint in classes for hint in CLASS_HINTS):
            self.open_regions.append((self.depth, classes, len(self.parts)))
        if tag in {"p", "div", "section", "article", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6", "li", "br"}:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("• ")
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append(f"##H{tag[1]} ")
        if void and tag in SKIP_TAGS:
            self.skip = max(0, self.skip - 1)

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self.skip:
            self.skip -= 1
        if not self.skip and tag in {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"}:
            self.parts.append("\n")
        if tag in VOID_TAGS:
            return
        still = []
        for depth, classes, start in self.open_regions:
            if depth == self.depth:
                self.regions.append((classes, "".join(self.parts[start:])))
            else:
                still.append((depth, classes, start))
        self.open_regions = still
        self.depth = max(0, self.depth - 1)

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def _mark_pull_quotes(raw: str) -> str:
    """Mark a paragraph that is only emphasized text so it is not counted as body text."""

    def replace(match: re.Match) -> str:
        inner = match.group(1)
        visible = re.sub(r"(?is)<[^>]+>", "", inner)
        emphasized = re.search(r"(?is)<em\b[^>]*>(.*?)</em>", inner)
        if not emphasized:
            return match.group(0)
        em_text = re.sub(r"(?is)<[^>]+>", "", emphasized.group(1))
        if len(em_text.strip()) >= 40 and len(visible.strip()) - len(em_text.strip()) < 8:
            return "<p>##SKIP " + visible + "</p>"
        return match.group(0)

    return re.sub(r"(?is)<p\b[^>]*>(.*?)</p>", replace, raw)


def html_to_text(raw: str) -> str:
    parser = _RegionParser()
    parser.feed(_mark_pull_quotes(raw))
    parser.close()
    chosen = ""
    for hint in CLASS_HINTS:
        matches = [text for classes, text in parser.regions if hint in classes]
        if not matches:
            continue
        best = max(matches, key=len)
        if len(flatten(best)) >= 400:
            chosen = best
            break
    if not chosen:
        chosen = "".join(parser.parts)
    return _cut_trailing(prepare(chosen))


def _cut_trailing(text: str) -> str:
    if len(text) < 800:
        return text
    for match in re.finditer(r"^##H[1-6]\s+(.+)$", text, re.M):
        title = re.sub(r"\s+", " ", match.group(1)).strip().lower()
        if title in STOP_HEADINGS and match.start() > 800:
            return text[: match.start()].strip()
    return text


def content_paragraphs(text: str) -> list[str]:
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        flat = flatten(block)
        if flat.startswith("##SKIP"):
            continue
        if len(flat) >= 80:
            paragraphs.append(flat)
    return paragraphs


def sections_of(text: str) -> list[tuple[str, str]]:
    """Return (title, body) for each heading. The body runs to the next heading of the same or higher level."""
    matches = list(re.finditer(r"^##H([1-6])\s+(.+)$", text, re.M))
    sections = []
    for index, match in enumerate(matches):
        level = int(match.group(1))
        title = match.group(2).strip()
        end = len(text)
        for later in matches[index + 1 :]:
            if int(later.group(1)) <= level:
                end = later.start()
                break
        sections.append((title, text[match.end() : end]))
    return sections


def _drop_running_headers(pages: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    for page in pages:
        for line in set(page.split("\n")):
            if 12 <= len(line) <= 90 and line.count(" ") <= 12:
                counts[line] = counts.get(line, 0) + 1
    threshold = max(3, len(pages) // 3)
    banned = {line for line, count in counts.items() if count >= threshold}
    if not banned:
        return pages
    cleaned = []
    for page in pages:
        kept = [line for line in page.split("\n") if line not in banned]
        cleaned.append("\n".join(kept).strip())
    return cleaned


def document_from_bytes(data: bytes) -> SourceDoc:
    if data.startswith(b"%PDF"):
        pages = _drop_running_headers(_pdf_pages(data))
        text = "\n\n".join(pages)
        return SourceDoc("pdf", pages, text, content_paragraphs(text))
    text = html_to_text(data.decode("utf-8", errors="replace"))
    return SourceDoc("html", [], text, content_paragraphs(text))


def locator_parts(locator: str) -> list[str]:
    return [part.strip() for part in locator.split(";") if part.strip()]


def page_numbers(part: str) -> list[int]:
    numbers = []
    for match in re.finditer(r"\bp\.\s*(\d+)(?:\s*(?:to|through)\s*(\d+))?", part, re.I):
        start = int(match.group(1))
        end = int(match.group(2) or start)
        if end < start or end - start > 4:
            end = start
        numbers.extend(range(start, end + 1))
    return numbers


def quoted_phrases(part: str) -> list[str]:
    found = re.findall(r"'([^']{12,})'", part)
    found.extend(re.findall(r'"([^"]{12,})"', part))
    return [phrase.strip() for phrase in found if phrase.strip()]


def section_hint(part: str) -> str:
    text = re.sub(r"\bp\.\s*\d+(?:\s*(?:to|through)\s*\d+)?", " ", part, flags=re.I)
    text = re.sub(r"'[^']*'", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" ,;:-")
    return text


def _heading_tokens(text: str) -> list[str]:
    tokens = re.sub(r"[^a-z0-9]+", " ", text.lower()).split()
    return [str(int(token)) if token.isdigit() else token for token in tokens]


def heading_matches(hint: str, title: str) -> bool:
    hint_tokens = _heading_tokens(hint)
    title_tokens = _heading_tokens(title)
    if not hint_tokens or not title_tokens:
        return False
    hint_text = " ".join(hint_tokens)
    title_text = " ".join(title_tokens)
    if hint_text in title_text or title_text in hint_text:
        return True
    useful = [token for token in hint_tokens if len(token) >= 4 or token.isdigit()]
    if len(useful) < 2:
        return False
    title_set = set(title_tokens)
    hits = sum(1 for token in useful if token in title_set)
    return hits >= 2 and hits / len(useful) >= 0.6


def _phrase_window(text: str, phrase: str) -> str:
    """The sentence that contains phrase, plus the text that follows it."""
    flat = flatten(text)
    needle = flatten(phrase).lower()
    index = flat.lower().find(needle)
    if index < 0 or len(needle) < 8:
        return ""
    start = max(0, index - 500)
    prior = flat[start:index]
    boundary = max(prior.rfind(". "), prior.rfind("? "), prior.rfind("! "))
    if boundary >= 0:
        start = start + boundary + 2
    return flat[start : index + 1800]


def _window_after(text: str, hint: str, limit: int = 2500) -> str:
    flat = flatten(text)
    index = flat.lower().find(flatten(hint).lower())
    if index < 0:
        return ""
    return flat[index : index + limit]


def _hint_windows(text: str, hint: str, limit: int = 2200) -> list[str]:
    """Windows that start at the hint, or at a long clause inside the hint."""
    flat = flatten(text)
    lowered = flat.lower()
    clauses = [hint]
    clauses.extend(part.strip() for part in re.split(r"[,:]", hint) if len(part.strip()) >= 12)
    windows = []
    seen = set()
    for clause in clauses:
        needle = flatten(clause).lower()
        if len(needle) < 8:
            continue
        start = 0
        while len(windows) < 6:
            index = lowered.find(needle, start)
            if index < 0:
                break
            window = flat[index : index + limit]
            if window not in seen:
                seen.add(window)
                windows.append(window)
            start = index + max(len(needle), 1)
    return windows


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower())


def _content_words(text: str) -> list[str]:
    words = []
    for token in _tokens(text):
        if token in STOPWORDS or (len(token) <= 2 and not token.isdigit()):
            continue
        words.append(token)
    return words


def _same_token(left: str, right: str) -> bool:
    if left == right:
        return True
    short, long = (left, right) if len(left) <= len(right) else (right, left)
    if len(short) < 5 or not long.startswith(short):
        return False
    return len(long) - len(short) <= 3


def _phrase_run(claim: str, segment: str) -> int:
    left = _tokens(claim)
    right = " ".join(_tokens(segment))
    best = 0
    for start in range(len(left)):
        for length in range(min(16, len(left) - start), 0, -1):
            if " ".join(left[start : start + length]) in right:
                best = max(best, length)
                break
    return best


def _hits(claim: str, segment: str) -> tuple[int, int]:
    wanted = _content_words(claim)
    found = _content_words(segment)
    hits = 0
    rare = 0
    for word in wanted:
        if any(_same_token(word, other) for other in found):
            hits += 1
            if len(word) >= 6:
                rare += 1
    return hits, rare


def _smashed(segment: str) -> bool:
    if segment.count("MUST:") + segment.count("SHOULD:") >= 2:
        return True
    words = segment.split()
    if len(words) < 12:
        return False
    duplicates = len(words) - len({word.lower() for word in words})
    return duplicates / len(words) > 0.25


def candidates(text: str) -> list[str]:
    found = []
    seen = set()
    pieces = []
    for block in re.split(r"\n\s*\n", prepare(text)):
        joined = flatten(block)
        for piece in re.split(r"\s*•\s*", joined):
            piece = piece.strip(" -")
            if len(piece) >= 40:
                pieces.append(piece)
    for piece in pieces:
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"“])", piece)
        for part in parts:
            part = part.strip(" •-")
            if not 40 <= len(part) <= 500 or part in seen or _smashed(part):
                continue
            seen.add(part)
            found.append(part)
    return found


def _acceptable(claim: str, segment: str) -> tuple[bool, int, int]:
    run = _phrase_run(claim, segment)
    hits, rare = _hits(claim, segment)
    total = max(len(_content_words(claim)), 1)
    ratio = hits / total
    short = len(segment) <= 420
    ok = False
    if run >= 8 and hits >= 3:
        ok = True
    elif run >= 5 and hits >= 4 and short:
        ok = True
    elif run >= 4 and hits >= 5 and rare >= 2 and short:
        ok = True
    elif run >= 3 and hits >= 6 and rare >= 4 and len(segment) <= 320:
        ok = True
    elif run >= 2 and hits >= 6 and rare >= 3 and ratio >= 0.45 and len(segment) <= 380:
        ok = True
    return ok, run, hits


def _strong(claim: str, segment: str) -> bool:
    run = _phrase_run(claim, segment)
    hits, _rare = _hits(claim, segment)
    total = max(len(_content_words(claim)), 1)
    return run >= 6 or (hits >= 8 and hits / total >= 0.5)


def best_quote(claim: str, text: str, must_contain: str = "") -> tuple[str, int, int]:
    best: tuple[int, int, int, str] | None = None
    needle = comparable(must_contain) if must_contain else ""
    for segment in candidates(text):
        if needle and needle not in comparable(segment):
            continue
        ok, run, hits = _acceptable(claim, segment)
        if not ok or not quote_in_text(segment, text):
            continue
        punctuated = 1 if segment[-1:] in ".!?" else 0
        rank = (run, hits, punctuated, -len(segment))
        if best is None or rank > best[:4]:
            best = (*rank, segment)
    if best is None:
        return "", 0, 0
    quote = _trim(best[4])
    if not quote_in_text(quote, text):
        return "", 0, 0
    return quote, best[0], best[1]


def _trim(quote: str) -> str:
    quote = re.sub(r"\s+", " ", quote).strip()
    if len(quote) <= QUOTE_LIMIT:
        return quote
    cut = quote[:QUOTE_LIMIT]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:")


def _clean_note(note: str) -> str:
    note = note.replace("\u2014", " - ").replace("\u2013", " - ").replace("\u2011", "-")
    note = re.sub(r"\s+", " ", note).strip()
    return note[:300]


def _page_text(doc: SourceDoc, numbers: list[int]) -> str:
    chunks = []
    for number in numbers:
        if 1 <= number <= len(doc.pages):
            chunks.append(doc.pages[number - 1])
    return "\n".join(chunks)


def _scopes(doc: SourceDoc, locator: str) -> list[tuple[str, str, str]]:
    """Return (text, label, phrase) scopes for one locator."""
    found = []
    for part in locator_parts(locator):
        pages = page_numbers(part)
        hint = section_hint(part)
        phrases = quoted_phrases(part)
        if doc.kind == "pdf" and pages:
            page_text = _page_text(doc, pages)
            if not page_text.strip():
                continue
            if hint:
                window = _window_after(page_text, hint)
                if window:
                    found.append((window, "section", ""))
            for phrase in phrases:
                window = _phrase_window(page_text, phrase)
                if window:
                    found.append((window, "phrase", phrase))
            found.append((page_text, "page", ""))
            continue
        if doc.kind != "html":
            continue
        paragraph = _paragraph_scope(doc, hint)
        if paragraph:
            found.append((paragraph, "paragraph", ""))
            continue
        if hint:
            for title, body in sections_of(doc.text):
                if heading_matches(hint, title):
                    found.append((flatten(title) + " " + body, "section", ""))
                    break
            for window in _hint_windows(doc.text, hint):
                found.append((window, "hint", ""))
        for phrase in phrases:
            window = _phrase_window(doc.text, phrase)
            if window:
                found.append((window, "phrase", phrase))
    return found


def _paragraph_scope(doc: SourceDoc, hint: str) -> str:
    match = re.fullmatch(r"paragraph\s+(\d+)", hint, re.I)
    if match:
        index = int(match.group(1))
        if 1 <= index <= len(doc.paragraphs):
            return doc.paragraphs[index - 1]
        return ""
    lowered = hint.lower()
    if lowered in {"opening paragraph", "first paragraph"} and doc.paragraphs:
        return doc.paragraphs[0]
    if lowered in {"closing paragraph", "final paragraph"} and doc.paragraphs:
        return doc.paragraphs[-1]
    return ""


def _propose_page(doc: SourceDoc, claim: str, recorded: list[int]) -> int:
    if doc.kind != "pdf":
        return 0
    best_page = 0
    best_rank = None
    for number, page in enumerate(doc.pages, start=1):
        if number in recorded:
            continue
        for segment in candidates(page):
            if not _strong(claim, segment):
                continue
            run = _phrase_run(claim, segment)
            hits, _rare = _hits(claim, segment)
            rank = (run, hits)
            if best_rank is None or rank > best_rank:
                best_rank = rank
                best_page = number
    return best_page


def _propose_section(doc: SourceDoc, claim: str, used_titles: set[str]) -> str:
    if doc.kind != "html":
        return ""
    best_title = ""
    best_rank = None
    for title, body in sections_of(doc.text):
        if title in used_titles:
            continue
        if len(flatten(title)) > 140:
            continue
        for segment in candidates(body):
            if not _strong(claim, segment):
                continue
            run = _phrase_run(claim, segment)
            hits, _rare = _hits(claim, segment)
            rank = (run, hits, -len(flatten(body)))
            if best_rank is None or rank > best_rank:
                best_rank = rank
                best_title = title
    return best_title


def _propose_paragraph(doc: SourceDoc, claim: str, recorded_text: str) -> int:
    best_index = 0
    best_rank = None
    for index, paragraph in enumerate(doc.paragraphs, start=1):
        if paragraph == recorded_text:
            continue
        for segment in candidates(paragraph):
            if not _strong(claim, segment):
                continue
            run = _phrase_run(claim, segment)
            hits, _rare = _hits(claim, segment)
            rank = (run, hits)
            if best_rank is None or rank > best_rank:
                best_rank = rank
                best_index = index
    return best_index


def decide(claim: str, locator: str, doc: SourceDoc, body_tag: str) -> Decision:
    """Choose an exact quote at the recorded locator, or a note that leaves it empty."""
    if body_tag == "unmatched":
        return Decision(
            status="not_found_at_locator",
            note="downloaded file hash does not match the archived hash",
        )
    if len(flatten(doc.text)) < 40:
        return Decision(
            status="not_found_at_locator",
            note="archived page does not include the document text",
        )
    scopes = _scopes(doc, locator)
    best_quote_text = ""
    best_rank = None
    best_detail = ""
    saw_scope = False
    recorded_paragraph = ""
    for text, label, phrase in scopes:
        saw_scope = True
        if label == "paragraph":
            recorded_paragraph = text
        quote, run, hits = best_quote(claim, text, must_contain=phrase)
        if not quote:
            continue
        rank = (run, hits, -len(quote))
        if best_rank is None or rank > best_rank:
            best_rank = rank
            best_quote_text = quote
            best_detail = f"filled run={run} hit={hits} via {label}"
    if best_quote_text:
        return Decision(quote=best_quote_text, detail=best_detail)

    recorded_pages = []
    for part in locator_parts(locator):
        recorded_pages.extend(page_numbers(part))
    proposed = _propose_page(doc, claim, recorded_pages)
    if proposed:
        return Decision(
            status="proposed_page",
            note=f"proposed page: p. {proposed}",
            detail="empty, proposed page",
        )
    if recorded_paragraph:
        other = _propose_paragraph(doc, claim, recorded_paragraph)
        if other:
            return Decision(
                status="not_found_at_locator",
                note=f"proposed paragraph: {other}",
                detail="empty, proposed paragraph",
            )
    title = _propose_section(doc, claim, set())
    if title and not saw_scope:
        return Decision(
            status="not_found_at_locator",
            note=_clean_note(f"proposed section: {flatten(title)}"),
            detail="empty, proposed section",
        )
    if not saw_scope:
        hint = " ".join(section_hint(part) for part in locator_parts(locator)).strip()
        if doc.kind == "html" and recorded_pages and not hint:
            note = "archived page has no numbered pages"
        elif hint:
            note = "recorded section is not in the archived page"
        else:
            note = "no supporting sentence at the recorded locator"
        return Decision(status="not_found_at_locator", note=note, detail="empty, no scope")
    return Decision(
        status="not_found_at_locator",
        note="no supporting sentence at the recorded locator",
        detail="empty, scope had no sentence",
    )
