#!/usr/bin/env python3
"""Compile S59 Draft 2020-12 schemas and validate Section 3.3 examples."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import s59_schema  # noqa: E402

EXAMPLES = ROOT / "tests" / "fixtures" / "s59" / "examples"


def load(name: str) -> dict:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


class SchemaCompileTests(unittest.TestCase):
    def test_three_schemas_compile(self):
        for loader in (
            s59_schema.load_assessment_schema,
            s59_schema.load_evidence_schema,
            s59_schema.load_held_schema,
        ):
            schema = loader()
            s59_schema.validator_for(schema)

    def test_format_checker_registers_date_time(self):
        checker = s59_schema.format_checker()
        self.assertIn("date-time", checker.checkers)
        checker.check("2026-12-24T00:00:00Z", "date-time")
        with self.assertRaises(Exception):
            checker.check("not-a-timestamp", "date-time")
        with self.assertRaises(Exception):
            checker.check("2026-12-24", "date-time")
        checker.check("2026-12-24", "date")
        with self.assertRaises(Exception):
            checker.check("2026-02-30", "date")
        with self.assertRaises(Exception):
            checker.check("2026-13-01", "date")

    def test_explicit_date_time_helpers(self):
        self.assertTrue(s59_schema.is_utc_date_time("2026-12-24T12:00:00Z"))
        self.assertFalse(s59_schema.is_utc_date_time("not-a-timestamp"))
        self.assertFalse(s59_schema.is_utc_date_time("2026-12-24 12:00:00"))
        self.assertFalse(s59_schema.is_calendar_date("2026-02-30"))
        self.assertTrue(s59_schema.is_calendar_date("2026-12-24"))


class PositiveExampleTests(unittest.TestCase):
    def test_assessment_examples(self):
        schema = s59_schema.load_assessment_schema()
        for name in (
            "A-backfill-WP-0001.json",
            "B-metadata-pending-WP-0616.json",
            "C-secondary-summary-WP-0627.json",
            "E-gap-coverage-before-screening.json",
            "F-corpus-completeness.json",
        ):
            problems = s59_schema.schema_problems(load(name), schema, name)
            self.assertEqual(problems, [], msg=name)

    def test_evidence_examples(self):
        schema = s59_schema.load_evidence_schema()
        for name in (
            "D-claim-search.json",
            "G-gap-claim.json",
            "H-claim-screen-unresolved.json",
        ):
            problems = s59_schema.schema_problems(load(name), schema, name)
            self.assertEqual(problems, [], msg=name)

    def test_held_example_validates(self):
        schema = s59_schema.load_held_schema()
        field = s59_schema.held_only_field_names(schema)[0]
        record = {
            "schema_version": "s59-held/1.0.0",
            "record_type": "held_gap_assessment",
            "gap_question_id": "gap-agent-identity.q1",
            "gap_index_key": "agent-identity",
            field: "open",
            "assessment_status": "assessed",
            "coverage_search_ids": ["CS-20261224-001"],
            "held_review_note": "illustrative held record",
        }
        problems = s59_schema.schema_problems(record, schema, "held")
        self.assertEqual(problems, [])

    def test_held_pending_requires_null_status(self):
        schema = s59_schema.load_held_schema()
        field = s59_schema.held_only_field_names(schema)[0]
        record = {
            "schema_version": "s59-held/1.0.0",
            "record_type": "held_gap_assessment",
            "gap_question_id": "gap-agent-identity.q1",
            "gap_index_key": "agent-identity",
            field: "open",
            "assessment_status": "pending",
            "coverage_search_ids": [],
            "held_review_note": None,
        }
        problems = s59_schema.schema_problems(record, schema, "held-pending")
        self.assertTrue(problems)

    def test_auto_and_system_actor_names_rejected(self):
        schema = s59_schema.load_assessment_schema()
        record = load("B-metadata-pending-WP-0616.json")
        for name in ("Auto", "AUTO", "system", "System", "the Auto bot"):
            bad = json.loads(json.dumps(record))
            bad["recorded_by"] = {"type": "model", "name": name, "version": "1"}
            problems = s59_schema.schema_problems(bad, schema, name)
            self.assertTrue(problems, msg=name)

    def test_underscore_source_kind_rejected(self):
        schema = s59_schema.load_assessment_schema()
        record = load("C-secondary-summary-WP-0627.json")
        record["source_kind"] = "secondary_web_summary"
        problems = s59_schema.schema_problems(record, schema, "underscore-kind")
        self.assertTrue(problems)

    def test_unknown_fields_rejected(self):
        schema = s59_schema.load_assessment_schema()
        record = load("B-metadata-pending-WP-0616.json")
        record["verified_on"] = "2026-12-24"
        problems = s59_schema.schema_problems(record, schema, "unknown-field")
        self.assertTrue(problems)

    def test_impossible_date_on_gap_coverage_fails(self):
        schema = s59_schema.load_assessment_schema()
        record = load("E-gap-coverage-before-screening.json")
        record["computed_on"] = "2026-02-30"
        problems = s59_schema.schema_problems(record, schema, "impossible-date")
        self.assertTrue(problems)

    def test_non_timestamp_date_time_helper_fails(self):
        self.assertFalse(s59_schema.is_utc_date_time("yesterday"))
        self.assertFalse(s59_schema.is_utc_date_time("2026-13-40T99:99:99Z"))

    def test_python_enum_lists_match_schema(self):
        schema = s59_schema.load_assessment_schema()
        props = schema["$defs"]["paper_assessment"]["properties"]
        self.assertEqual(
            set(props["assessment_mode"]["enum"]),
            set(s59_schema.ASSESSMENT_MODE_VALUES),
        )
        self.assertEqual(
            set(props["validation_status"]["enum"]),
            set(s59_schema.VALIDATION_STATUS_VALUES),
        )
        access = set(schema["$defs"]["access_depth"]["enum"])
        self.assertEqual(access, set(s59_schema.EV_BASIS_VALUES))


if __name__ == "__main__":
    unittest.main()
