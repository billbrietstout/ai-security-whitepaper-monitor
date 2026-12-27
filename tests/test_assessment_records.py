#!/usr/bin/env python3
"""Assessment directory layout and 32-field paper_assessment validation."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import assessment_audit as audit  # noqa: E402
import s59_schema  # noqa: E402
import s59_regression_fixtures as shared
import validate_whitepapers  # noqa: E402

EXAMPLES = ROOT / "tests" / "fixtures" / "s59" / "examples"
VALID_RECORD_FILE = EXAMPLES / "B-metadata-pending-WP-0616.json"


def valid_record() -> dict:
    return json.loads(VALID_RECORD_FILE.read_text(encoding="utf-8"))


def valid_record_text() -> str:
    return VALID_RECORD_FILE.read_text(encoding="utf-8")


def document_with(*wp_ids: str) -> dict:
    papers = []
    for wp_id in wp_ids:
        papers.append({
            "wp_id": wp_id,
            "decision": "include",
            "state": "open",
            "url": f"https://example.invalid/{wp_id}",
            "issue_number": 1,
        })
    return {"papers": papers, "id_registry": []}


THIN_SIX_FIELD = {
    "wp_id": "WP-0616",
    "assessment_mode": "full_fresh_read",
    "assessment_basis": "extracted",
    "ev_basis": "full-text-reviewed",
    "validation_status": "pass",
    "read_surface": "full_document",
}

NONSTRING_VALUES = ([], {}, 1, True, False, None, "not_a_real_value")

ENUM_FIELDS = (
    ("assessment_mode", False),
    ("ev_basis", True),
    ("validation_status", False),
    ("assessment_basis", False),
    ("read_surface", False),
    ("source_kind", True),
    ("ev", True),
    ("fetch_outcome", True),
    ("digest_kind", True),
    ("trigger_reason", True),
)


class AssessmentDirectoryScanTests(unittest.TestCase):
    def test_empty_dir_with_sentinels_is_ok(self):
        problems = validate_whitepapers.check_assessments(
            document_with(), s59_schema.ASSESSMENTS_DIR
        )
        self.assertEqual(problems, [])

    def test_committed_assessments_dir_has_no_records(self):
        paths, problems = s59_schema.scan_assessment_directory(
            s59_schema.ASSESSMENTS_DIR
        )
        self.assertEqual(paths, [])
        self.assertEqual(problems, [])


class AssessmentValidatorTests(unittest.TestCase):
    def _check(self, files: dict[str, str], document: dict | None = None) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for rel, text in files.items():
                path = directory / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            if document is None:
                document = document_with("WP-0616")
            return validate_whitepapers.check_assessments(document, directory)


    def test_shared_raw_and_semantic_cases(self):
        for name, raw in shared.raw_cases().items():
            with self.subTest(raw=name):
                self.assertEqual(bool(self._check({"WP-0616.json": raw})), name != "clean")
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "WP-0616.json"
                    path.write_text(raw, encoding="utf-8")
                    _, problems = audit.load_assessment_records(Path(tmp))
                    self.assertEqual(bool(problems), name != "clean")
                    hits = audit.g10_hits([path], s59_schema.held_only_field_names()[0])
                    self.assertEqual(bool(hits), name != "clean")
        for name, record in shared.semantic_cases().items():
            with self.subTest(record=name):
                raw = json.dumps(record)
                self.assertEqual(bool(self._check({"WP-0616.json": raw})), name != "clean")
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "WP-0616.json"
                    path.write_text(raw, encoding="utf-8")
                    _, problems = audit.load_assessment_records(Path(tmp))
                    self.assertEqual(bool(problems), name != "clean")

    def test_missing_each_of_32_fields_rejected(self):
        for field in shared.FULL_RECORD:
            with self.subTest(field=field):
                record = dict(shared.FULL_RECORD)
                del record[field]
                self.assertTrue(self._check({"WP-0616.json": json.dumps(record)}))

    def test_shared_g10_formats(self):
        for rel, raw, reject in shared.format_cases():
            with self.subTest(path=rel, payload=raw):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    subprocess.run(["git", "init", "-q", tmp], check=True)
                    path = root / rel
                    path.parent.mkdir(exist_ok=True)
                    path.write_text(raw, encoding="utf-8")
                    subprocess.run(["git", "add", "--", rel], cwd=root, check=True)
                    errors = s59_schema.repository_g10_problems(root, root / "data/assessments")
                    self.assertEqual(bool(errors), reject, errors)
                    if reject:
                        self.assertIn(rel, errors[0])

    def test_g10_repository_scope(self):
        # A tracked documentation or schema file outside the old three-folder
        # scan must fail, including a decoded held key. Held directory is excluded.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".github").mkdir()
            (root / ".github" / "held.json").write_text(shared.raw_cases()["escaped_key"])
            (root / "docs").mkdir()
            path = root / "docs" / "fixture.json"
            path.write_text(shared.raw_cases()["clean"])
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            self.assertEqual(s59_schema.repository_g10_problems(root, root / "data"), [])
            path.write_text(shared.raw_cases()["escaped_key"])
            self.assertTrue(s59_schema.repository_g10_problems(root, root / "data"))

    def test_entrypoint_rejects_semantically_invalid_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "WP-0616.json").write_text(
                json.dumps(shared.semantic_cases()["same_actor"]), encoding="utf-8"
            )
            with mock.patch.object(s59_schema, "ASSESSMENTS_DIR", directory), \
                 mock.patch.object(sys, "argv", ["validate_whitepapers.py", "--schema-only"]):
                with self.assertRaises(SystemExit) as exc:
                    validate_whitepapers.main()
                self.assertEqual(exc.exception.code, 1)

    def test_audit_entrypoint_rejects_semantically_invalid_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "assessments"
            directory.mkdir()
            (directory / "WP-0616.json").write_text(
                json.dumps(shared.semantic_cases()["repeated_key"]), encoding="utf-8"
            )
            with mock.patch.object(audit, "ASSESSMENTS_DIR", directory):
                self.assertEqual(audit.main([
                    "baseline", "--no-network", "--out-dir", str(Path(tmp) / "out")
                ]), 1)

    def test_validator_rejects_invalid_assessment_record(self):
        cases = {
            "malformed JSON": {"WP-0616.json": "{not json"},
            "non-object": {"WP-0616.json": "[]"},
            "thin six-field": {"WP-0616.json": json.dumps(THIN_SIX_FIELD)},
            "empty object": {"WP-0616.json": "{}"},
            "wrong record type": {
                "WP-0616.json": json.dumps({
                    **valid_record(),
                    "record_type": "gap_coverage",
                })
            },
        }
        for name, files in cases.items():
            with self.subTest(name=name):
                problems = self._check(files)
                self.assertTrue(problems, msg=name)

    def test_validator_rejects_subfolder_records(self):
        problems = self._check({"nested/WP-0616.json": valid_record_text()})
        self.assertTrue(any("subfolder" in item for item in problems))
        self.assertTrue(
            any("nested/WP-0616.json" in item for item in problems)
        )

    def test_validator_rejects_uppercase_json(self):
        problems = self._check({"WP-0616.JSON": valid_record_text()})
        self.assertTrue(any(".JSON" in item for item in problems))
        self.assertTrue(problems)

    def test_validator_rejects_stray_files(self):
        problems = self._check({"notes.txt": "not an assessment"})
        self.assertTrue(any("unexpected file" in item for item in problems))

    def test_validator_rejects_thin_six_field_records(self):
        problems = self._check({"WP-0616.json": json.dumps(THIN_SIX_FIELD)})
        self.assertTrue(any("missing required field" in item for item in problems))
        joined = " ".join(problems)
        self.assertIn("schema_version", joined)
        self.assertIn("recorded_by", joined)

    def test_validator_accepts_valid_full_32_field_record(self):
        record = valid_record()
        self.assertEqual(len(record), 32)
        self.assertEqual(
            set(record), set(s59_schema.PAPER_ASSESSMENT_REQUIRED_FIELDS)
        )
        problems = self._check({
            "WP-0616.json": valid_record_text(),
            "README.md": "# Canonical assessment records\n",
            ".gitkeep": "",
        })
        self.assertEqual(problems, [])

    def test_validator_rejects_unknown_wp_id(self):
        problems = self._check(
            {"WP-0616.json": valid_record_text()},
            document=document_with("WP-0001"),
        )
        self.assertTrue(any("included open paper" in item for item in problems))

    def test_paper_assessment_has_32_required_fields(self):
        schema = s59_schema.load_assessment_schema()
        required = schema["$defs"]["paper_assessment"]["required"]
        self.assertEqual(len(required), 32)
        self.assertEqual(
            list(required), list(s59_schema.PAPER_ASSESSMENT_REQUIRED_FIELDS)
        )


class EnumAllowListTests(unittest.TestCase):
    def test_bad_and_nonstring_enum_values_rejected(self):
        schema = s59_schema.load_assessment_schema()
        mode_spec = schema["$defs"]["paper_assessment"]["properties"]["assessment_mode"]
        self.assertIn("enum", mode_spec)
        self.assertEqual(
            set(mode_spec["enum"]),
            set(s59_schema.ASSESSMENT_MODE_VALUES),
        )
        self.assertEqual(
            set(mode_spec["enum"]),
            {
                "metadata_only_pending",
                "backfill_from_extraction",
                "full_fresh_read",
                "limited_read",
                "triggered_revalidation",
            },
        )
        for field, nullable in ENUM_FIELDS:
            for bad in NONSTRING_VALUES:
                if bad is None and nullable:
                    continue
                record = valid_record()
                record[field] = bad
                try:
                    problems = s59_schema.paper_assessment_record_problems(
                        record, "WP-0616"
                    )
                except TypeError as exc:
                    self.fail(
                        f"{field}={bad!r} raised TypeError: {exc}"
                    )
                self.assertTrue(
                    problems,
                    msg=f"{field}={bad!r} must be rejected",
                )

    def test_assessment_mode_allow_list_rejects_unknown_string(self):
        record = valid_record()
        record["assessment_mode"] = "not_a_real_mode"
        problems = s59_schema.paper_assessment_record_problems(record, "WP-0616")
        self.assertTrue(any("assessment_mode" in item for item in problems))


class AuditScanTests(unittest.TestCase):
    def test_audit_rejects_subfolder_and_uppercase_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            nested = directory / "nested"
            nested.mkdir()
            (nested / "WP-0616.json").write_text(valid_record_text(), encoding="utf-8")
            (directory / "WP-0001.JSON").write_text(valid_record_text(), encoding="utf-8")
            records, problems = audit.load_assessment_records(directory)
            self.assertEqual(records, {})
            self.assertTrue(any("subfolder" in item for item in problems))
            self.assertTrue(
                any("nested/WP-0616.json" in item for item in problems)
            )
            self.assertTrue(any(".JSON" in item for item in problems))

    def test_audit_loads_canonical_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "WP-0616.json").write_text(
                valid_record_text(), encoding="utf-8"
            )
            (directory / "README.md").write_text("# ok\n", encoding="utf-8")
            (directory / ".gitkeep").write_text("", encoding="utf-8")
            records, problems = audit.load_assessment_records(directory)
            self.assertEqual(problems, [])
            self.assertIn("WP-0616", records)
            self.assertEqual(records["WP-0616"]["assessment_mode"], "metadata_only_pending")


if __name__ == "__main__":
    unittest.main()
