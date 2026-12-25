#!/usr/bin/env python3
"""Load S59 Draft 2020-12 schemas and validate with explicit date formats.

jsonschema's default FormatChecker does not register date-time unless an
extra package is installed. This module always registers date and
date-time checkers so impossible dates and non-timestamps fail.
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSESSMENT_SCHEMA_PATH = ROOT / "schemas" / "s59" / "assessment.schema.json"
EVIDENCE_SCHEMA_PATH = ROOT / "schemas" / "s59" / "evidence.schema.json"
HELD_SCHEMA_PATH = (
    ROOT / ".github" / "research-index" / "held-gap-assessment.schema.json"
)
ASSESSMENTS_DIR = ROOT / "data" / "assessments"

DATE_RE = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
DATE_TIME_RE = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_assessment_schema() -> dict:
    return load_json(ASSESSMENT_SCHEMA_PATH)


def load_evidence_schema() -> dict:
    return load_json(EVIDENCE_SCHEMA_PATH)


def load_held_schema() -> dict:
    return load_json(HELD_SCHEMA_PATH)


def held_only_field_names(schema: dict | None = None) -> list[str]:
    """Return held-only field names from the held schema, never a literal.

    The scanner matches the property whose enum includes partially-addressed,
    which is unique to the held gap status field. Scripts outside .github/
    must not spell that field name.
    """
    if schema is None:
        schema = load_held_schema()
    names = []
    for key, spec in (schema.get("properties") or {}).items():
        if not isinstance(spec, dict):
            continue
        enum = spec.get("enum")
        if isinstance(enum, list) and "partially-addressed" in enum:
            names.append(key)
    return names


def is_calendar_date(value: object) -> bool:
    if not isinstance(value, str):
        return True
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def is_utc_date_time(value: object) -> bool:
    """Accept YYYY-MM-DDTHH:MM:SSZ only. Reject non-timestamps."""
    if not isinstance(value, str):
        return True
    if len(value) != 20 or not value.endswith("Z"):
        return False
    try:
        datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def format_checker():
    try:
        from jsonschema import FormatChecker
    except ImportError:
        raise SystemExit(
            "jsonschema is not installed. "
            "Run: python3 -m pip install -r scripts/requirements.txt"
        ) from None

    checker = FormatChecker()

    @checker.checks("date", raises=ValueError)
    def _check_date(value):
        if not is_calendar_date(value):
            raise ValueError("not a real calendar date")
        return True

    @checker.checks("date-time", raises=ValueError)
    def _check_date_time(value):
        if not is_utc_date_time(value):
            raise ValueError("not a UTC date-time timestamp")
        return True

    return checker


def validator_for(schema: dict):
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        raise SystemExit(
            "jsonschema is not installed. "
            "Run: python3 -m pip install -r scripts/requirements.txt"
        ) from None
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=format_checker())


def schema_problems(document: dict, schema: dict, label: str) -> list[str]:
    validator = validator_for(schema)
    problems = []
    for error in sorted(validator.iter_errors(document), key=lambda item: list(item.path)):
        location = "/".join(str(part) for part in error.path) or "(file)"
        problems.append(f"{label}: {location}: {error.message}")
    return problems
