#!/usr/bin/env python3
"""Tests for source hashing. These tests do not download a paper."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import archive_source  # noqa: E402
import inventory  # noqa: E402
import validate_whitepapers  # noqa: E402

HASH_A = "a" * 64
HASH_B = "b" * 64
CAPTURE = "https://web.archive.org/web/20200102030405id_/https://example.org/paper.pdf"
NOW = "2026-12-08T12:00:00Z"
LATER = "2026-12-08T13:00:00Z"


def fetched(url: str, digest: str = HASH_A) -> archive_source.FetchResult:
    return archive_source.FetchResult(digest, 12, "application/pdf", url, b"%PDF-1.4")


def inventory_doc():
    return {
        "papers": [
            {
                "wp_id": "WP-0002",
                "url": "https://example.org/paper.pdf",
                "issue_number": 2,
            },
            {
                "wp_id": "WP-0003",
                "url": "https://example.org/other.pdf",
                "issue_number": 3,
            },
        ]
    }


class CaptureUrlTests(unittest.TestCase):
    def test_id_form_is_kept_and_other_forms_are_rewritten(self):
        raw = "http://web.archive.org/web/20200102030405/https://example.org/paper.pdf"
        self.assertEqual(archive_source.canonical_capture_url(raw), CAPTURE)
        self.assertEqual(archive_source.canonical_capture_url(CAPTURE), CAPTURE)
        self.assertEqual(archive_source.canonical_capture_url("https://example.org/paper.pdf"), "")

    def test_availability_payload_uses_a_successful_snapshot(self):
        payload = {
            "archived_snapshots": {
                "closest": {
                    "available": True,
                    "status": "200",
                    "url": "http://web.archive.org/web/20200102030405/https://example.org/paper.pdf",
                }
            }
        }
        self.assertEqual(archive_source.capture_from_availability(payload), CAPTURE)
        payload["archived_snapshots"]["closest"]["status"] = "404"
        self.assertEqual(archive_source.capture_from_availability(payload), "")

    def test_a_pdf_response_must_start_with_the_pdf_marker(self):
        self.assertEqual(archive_source.reject_body("https://example.org/paper.pdf", "application/pdf", b"%PDF", 10), "")
        self.assertEqual(
            archive_source.reject_body("https://example.org/paper.pdf", "text/html", b"<html>", 10),
            "response is not a PDF",
        )
        self.assertEqual(
            archive_source.reject_body(
                "https://github.com/org/repo/blob/main/paper.pdf",
                "text/html",
                b"<html>",
                10,
            ),
            "",
        )
        self.assertEqual(archive_source.reject_body("https://example.org/notes", "text/html", b"<html>", 10), "")

    def test_a_non_http_url_is_refused_before_a_download(self):
        with self.assertRaises(archive_source.FetchError):
            archive_source.fetch_source("file:///etc/passwd")


class RecordTests(unittest.TestCase):
    def test_a_second_run_keeps_the_hash_and_the_time(self):
        archive = {"version": 1, "papers": {}}
        calls = {"capture": 0}

        def find_capture(url, digest):
            calls["capture"] += 1
            return CAPTURE

        first = archive_source.archive_papers(
            ["WP-0002"],
            inventory_doc(),
            archive,
            fetch=lambda url: fetched(url),
            find_capture=find_capture,
            now=NOW,
        )
        self.assertEqual(first[0]["status"], "recorded")
        self.assertEqual(archive["papers"]["WP-0002"]["source_archived_at"], NOW)
        self.assertEqual(archive["papers"]["WP-0002"]["source_archive"], CAPTURE)
        second = archive_source.archive_papers(
            ["WP-0002"],
            inventory_doc(),
            archive,
            fetch=lambda url: fetched(url),
            find_capture=find_capture,
            now=LATER,
        )
        self.assertEqual(second[0]["status"], "unchanged")
        self.assertEqual(calls["capture"], 1)
        self.assertEqual(archive["papers"]["WP-0002"]["source_sha256"], HASH_A)
        self.assertEqual(archive["papers"]["WP-0002"]["source_archived_at"], NOW)

    def test_a_changed_hash_is_reported_and_not_stored(self):
        archive = {
            "version": 1,
            "papers": {
                "WP-0002": {
                    "url": "https://example.org/paper.pdf",
                    "source_sha256": HASH_A,
                    "source_archived_at": NOW,
                    "source_archive": CAPTURE,
                }
            },
        }
        calls = {"capture": 0}

        def find_capture(url, digest):
            calls["capture"] += 1
            return ""

        results = archive_source.archive_papers(
            ["WP-0002"],
            inventory_doc(),
            archive,
            fetch=lambda url: fetched(url, HASH_B),
            find_capture=find_capture,
            now=LATER,
        )
        self.assertEqual(results[0]["status"], "changed")
        self.assertEqual(calls["capture"], 0)
        self.assertEqual(archive["papers"]["WP-0002"]["source_sha256"], HASH_A)
        self.assertEqual(archive["papers"]["WP-0002"]["source_archived_at"], NOW)
        self.assertEqual(archive_source.exit_code(results), 3)
        text = archive_source.format_results(results)
        self.assertIn("hash changed", text)
        self.assertIn(HASH_A, text)
        self.assertIn(HASH_B, text)
        self.assertIn("Recorded hash kept", text)

    def test_a_fetch_error_does_not_drop_a_paper_recorded_in_the_same_run(self):
        archive = {"version": 1, "papers": {}}

        def fetch(url):
            if url.endswith("other.pdf"):
                raise archive_source.FetchError("HTTP 404")
            return fetched(url)

        results = archive_source.archive_papers(
            ["WP-0002", "WP-0003", "WP-9999"],
            inventory_doc(),
            archive,
            fetch=fetch,
            find_capture=lambda url, digest: "",
            now=NOW,
        )
        self.assertEqual([item["status"] for item in results], ["recorded", "fetch_error", "unknown"])
        self.assertIn("WP-0002", archive["papers"])
        self.assertNotIn("source_archive", archive["papers"]["WP-0002"])
        self.assertEqual(archive_source.exit_code(results), 1)

    def test_a_different_url_does_not_replace_the_record(self):
        archive = {
            "version": 1,
            "papers": {
                "WP-0002": {
                    "url": "https://example.org/old.pdf",
                    "source_sha256": HASH_A,
                    "source_archived_at": NOW,
                }
            },
        }
        results = archive_source.archive_papers(
            ["WP-0002"],
            inventory_doc(),
            archive,
            fetch=lambda url: fetched(url),
            find_capture=lambda url, digest: CAPTURE,
            now=LATER,
        )
        self.assertEqual(results[0]["status"], "url_differs")
        self.assertEqual(archive["papers"]["WP-0002"]["url"], "https://example.org/old.pdf")
        self.assertNotIn("source_archive", archive["papers"]["WP-0002"])
        self.assertEqual(archive_source.exit_code(results), 1)

    def test_an_existing_capture_is_used_when_its_hash_matches(self):
        saved = {"called": False}

        def lookup(url):
            return CAPTURE

        def save(url):
            saved["called"] = True
            return ""

        def fetch_hash(url):
            self.assertEqual(url, CAPTURE)
            return HASH_A

        found = archive_source.find_matching_capture(
            "https://example.org/paper.pdf",
            HASH_A,
            lookup=lookup,
            save=save,
            fetch_hash=fetch_hash,
        )
        self.assertEqual(found, CAPTURE)
        self.assertFalse(saved["called"])

    def test_a_new_save_is_kept_only_when_the_hash_matches(self):
        fresh = "https://web.archive.org/web/20261208120000id_/https://example.org/paper.pdf"

        def fetch_hash(url):
            if "20200102" in url:
                return HASH_B
            return HASH_A

        found = archive_source.find_matching_capture(
            "https://example.org/paper.pdf",
            HASH_A,
            lookup=lambda url: CAPTURE,
            save=lambda url: fresh,
            fetch_hash=fetch_hash,
        )
        self.assertEqual(found, fresh)
        missed = archive_source.find_matching_capture(
            "https://example.org/paper.pdf",
            HASH_A,
            lookup=lambda url: "",
            save=lambda url: "",
            fetch_hash=fetch_hash,
        )
        self.assertEqual(missed, "")


class InventoryFieldTests(unittest.TestCase):
    def test_fields_attach_only_when_the_url_matches(self):
        document = {
            "papers": [
                {"wp_id": "WP-0002", "url": "https://example.org/paper.pdf"},
                {"wp_id": "WP-0003", "url": "https://example.org/other.pdf"},
            ]
        }
        archive = {
            "version": 1,
            "papers": {
                "WP-0002": {
                    "url": "https://example.org/paper.pdf",
                    "source_sha256": HASH_A,
                    "source_archived_at": NOW,
                    "source_archive": CAPTURE,
                },
                "WP-0003": {
                    "url": "https://example.org/not-the-inventory-url.pdf",
                    "source_sha256": HASH_B,
                    "source_archived_at": NOW,
                },
            },
        }
        inventory.apply_source_archive(document, archive)
        self.assertEqual(document["papers"][0]["source_sha256"], HASH_A)
        self.assertEqual(document["papers"][0]["source_archive"], CAPTURE)
        self.assertNotIn("source_sha256", document["papers"][1])

    def test_a_paper_field_must_match_the_archive_record(self):
        document = {
            "id_registry": [
                {"wp_id": "WP-0002", "url": "https://example.org/paper.pdf", "issue_number": 2}
            ],
            "papers": [
                {
                    "wp_id": "WP-0002",
                    "url": "https://example.org/paper.pdf",
                    "source_sha256": HASH_B,
                    "source_archived_at": NOW,
                }
            ],
        }
        archive = {
            "version": 1,
            "papers": {
                "WP-0002": {
                    "url": "https://example.org/paper.pdf",
                    "source_sha256": HASH_A,
                    "source_archived_at": NOW,
                }
            },
        }
        problems = validate_whitepapers.check_source_archive(document, archive)
        self.assertTrue(any("source_sha256" in problem for problem in problems))

    def test_build_inventory_copies_an_explicit_archive(self):
        body = """**Source:** Example Lab
**Link:** https://example.org/paper.pdf
"""
        issue = {
            "number": 2,
            "title": "Paper",
            "state": "open",
            "html_url": "https://github.com/example/papers/issues/2",
            "body": body,
        }
        archive = {
            "version": 1,
            "papers": {
                "WP-0001": {
                    "url": "https://example.org/paper.pdf",
                    "source_sha256": HASH_A,
                    "source_archived_at": NOW,
                }
            },
        }
        document = inventory.build_inventory(
            [issue],
            updated="2026-12-08",
            repository="example/papers",
            source_archive=archive,
        )
        self.assertEqual(document["papers"][0]["wp_id"], "WP-0001")
        self.assertEqual(document["papers"][0]["source_sha256"], HASH_A)
        self.assertEqual(validate_whitepapers.check_schema(document), [])


if __name__ == "__main__":
    unittest.main()
