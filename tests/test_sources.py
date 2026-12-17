"""Validate the proposed source registry without network calls or writes."""
import csv
import json
import unittest
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]


def canonical_url(value):
    parsed = urlsplit(value)
    return (parsed.scheme.lower(), parsed.netloc.lower(),
            parsed.path.rstrip("/"), parsed.query)


class SourceRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = json.loads((ROOT / "data/sources.json").read_text())
        cls.schema = json.loads((ROOT / "schemas/sources.schema.json").read_text())
        cls.sources = cls.registry["sources"]

    def test_schema(self):
        Draft202012Validator.check_schema(self.schema)
        Draft202012Validator(self.schema, format_checker=FormatChecker()).validate(self.registry)

    def test_unique_source_ids_and_catalog_urls(self):
        ids = [row["id"] for row in self.sources]
        urls = [canonical_url(row["url"]) for row in self.sources]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(urls), len(set(urls)))
        for row in self.sources:
            self.assertNotIn(canonical_url(row["url"]),
                             {canonical_url(u) for u in row["alternate_urls"]},
                             row["id"])

    def test_consistent_publisher_identity(self):
        publishers = {}
        for row in self.sources:
            prior = publishers.setdefault(row["publisher_id"], row["publisher"])
            self.assertEqual(prior, row["publisher"], row["publisher_id"])

    def test_legacy_watch_list_migrated_exactly_once(self):
        with (ROOT / "data/watch-list-full.tsv").open(newline="", encoding="utf-8") as stream:
            legacy = list(csv.DictReader(stream, delimiter="\t"))
        expected = {(r["Organization"], r["Tab"], r["Catalog URL"],
                     r["Last checked"] or None, r["Notes"]) for r in legacy}
        records = [r["legacy"] for r in self.sources if r["legacy"] is not None]
        actual = {(r["organization"], r["tab"], r["url"],
                   r["last_checked"], r["notes"]) for r in records}
        self.assertEqual(actual, expected)
        self.assertEqual(len(records), len(legacy))
        for row in self.sources:
            if row["legacy"] and row["url"] != row["legacy"]["url"]:
                self.assertIn(row["legacy"]["url"], row["alternate_urls"])

    def test_monitoring_timestamps(self):
        for row in self.sources:
            attempt, success = row["last_attempt_at"], row["last_success_at"]
            if success:
                self.assertIsNotNone(attempt)
                self.assertLessEqual(datetime.fromisoformat(success.replace("Z", "+00:00")),
                                     datetime.fromisoformat(attempt.replace("Z", "+00:00")))
            if row["last_result"] == "success":
                self.assertEqual(attempt, success)


if __name__ == "__main__":
    unittest.main()
