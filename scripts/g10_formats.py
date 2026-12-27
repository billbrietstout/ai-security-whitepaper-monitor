"""Shared G10 format recognition. Callers strictly inspect every yielded document."""
import json
from html.parser import HTMLParser

JSON_EXT = {".json", ".map", ".webmanifest", ".geojson", ".jsonld", ".topojson"}
LINES_EXT = {".jsonl", ".ndjson"}
HTML_EXT = {".html", ".htm", ".xhtml"}


class InlineJSON(HTMLParser):
    """Script bodies are raw text. Only attributes use HTML character references."""

    def __init__(self):
        super().__init__()
        self.active = False
        self.documents = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.active = any(
                key == "type" and (value or "").partition(";")[0].strip().lower()
                in {"application/json", "application/ld+json"}
                for key, value in attrs
            )
            if self.active:
                self.documents.append("")

    def handle_data(self, data):
        if self.active:
            self.documents[-1] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False


def extra_documents(ext, text):
    """Recognize whole UTF-8 JSON objects, arrays and strings, never fragments.

    Preserve pairs during recognition. A duplicate in a JSON prefix followed
    by prose must not trigger a failure before the complete syntax is known.
    Numbers, booleans and null cannot contain keys or strings.
    """
    candidate = text.removeprefix("\ufeff").lstrip(" \t\r\n")
    if candidate.startswith(("{", "[", '"')):
        try:
            json.loads(candidate, object_pairs_hook=list)
        except json.JSONDecodeError:
            pass
        else:
            yield candidate
            return
    if ext in HTML_EXT:
        parser = InlineJSON()
        parser.feed(text)
        parser.close()
        if parser.active:
            raise ValueError("unterminated inline JSON script")
        yield from parser.documents
