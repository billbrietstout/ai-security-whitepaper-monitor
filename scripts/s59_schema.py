#!/usr/bin/env python3
"""Load S59 Draft 2020-12 schemas and validate with explicit date formats.

jsonschema's default FormatChecker does not register date-time unless an
extra package is installed. This module always registers date and
date-time checkers so impossible dates and non-timestamps fail.
"""
from __future__ import annotations

import datetime
import json
import re
import subprocess
from pathlib import Path

if __package__:
    from . import g10_formats
else:
    import g10_formats

ROOT = Path(__file__).resolve().parents[1]
ASSESSMENT_SCHEMA_PATH = ROOT / "schemas" / "s59" / "assessment.schema.json"
EVIDENCE_SCHEMA_PATH = ROOT / "schemas" / "s59" / "evidence.schema.json"
HELD_SCHEMA_PATH = (
    ROOT / ".github" / "research-index" / "held-gap-assessment.schema.json"
)
ASSESSMENTS_DIR = ROOT / "data" / "assessments"

DATE_RE = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
DATE_TIME_RE = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"
WP_ID_RE = re.compile(r"^WP-[0-9]{4}$")
CANONICAL_RECORD_NAME_RE = re.compile(r"^WP-[0-9]{4}\.json$")
ALLOWED_ASSESSMENT_SENTINELS = frozenset({".gitkeep", "README.md"})

# 32 canonical paper_assessment fields from S59 Rev 2.1 Section 3.1.
PAPER_ASSESSMENT_REQUIRED_FIELDS = (
    "schema_version",
    "record_type",
    "wp_id",
    "assessment_mode",
    "assessment_basis",
    "read_surface",
    "ev_basis",
    "source_kind",
    "origin_id",
    "derived_from",
    "ev",
    "srf_layers",
    "gap_areas",
    "gap_index_addressed",
    "gap_screen",
    "recorded_by",
    "assessor",
    "validator",
    "recorded_on",
    "assessed_on",
    "prompt_version",
    "source_url",
    "source_http_status",
    "fetch_outcome",
    "source_digest",
    "digest_kind",
    "source_version",
    "extraction_digest",
    "validation_status",
    "last_validated_at",
    "revalidation_required",
    "trigger_reason",
)

ASSESSMENT_MODE_VALUES = frozenset({
    "metadata_only_pending",
    "backfill_from_extraction",
    "full_fresh_read",
    "limited_read",
    "triggered_revalidation",
})
ASSESSMENT_BASIS_VALUES = frozenset({"extracted", "metadata"})
READ_SURFACE_VALUES = frozenset({
    "full_document",
    "source_passages",
    "existing_extraction",
    "abstract_page",
    "landing_page",
    "inventory_row",
    "none",
})
EV_BASIS_VALUES = frozenset({
    "full-text-reviewed",
    "passage-reviewed",
    "abstract-only",
    "inventory-only",
    "not-opened",
})
SOURCE_KIND_VALUES = frozenset({
    "law-regulation",
    "standard",
    "framework-guidance",
    "paper",
    "talk",
    "secondary-web-summary",
})
EV_VALUES = frozenset({"theoretical", "tested", "possibly_deployed", "deployed"})
VALIDATION_STATUS_VALUES = frozenset({
    "not_validated",
    "pass",
    "needs_update",
    "superseded",
    "unverifiable",
})
DIGEST_KIND_VALUES = frozenset({"raw_bytes", "canonical_text"})
FETCH_OUTCOME_VALUES = frozenset({
    "unchanged",
    "content_changed",
    "new_arxiv_version",
    "permanent_redirect",
    "temporary_redirect",
    "bot_blocked_403",
    "rate_limited_429",
    "challenge_page",
    "dynamic_html_noise",
    "network_timeout_transient",
    "server_error_transient",
    "gone_unconfirmed",
    "confirmed_gone_404_410",
    "no_baseline",
    "unsafe_url_refused",
})
TRIGGER_REASON_VALUES = frozenset({
    "source_unreachable",
    "redirect_to_different_document",
    "content_changed",
    "new_version",
    "newly_cited",
    "gap_promotion_check",
    "batch_error",
    "prompt_major_change",
    "scheduled_sample",
})
ACTOR_TYPE_VALUES = frozenset({"human", "model"})
SRF_LAYER_VALUES = frozenset({"L1", "L2", "L3", "L4", "L5"})
GAP_INDEX_KEY_VALUES = frozenset({
    "adversarial-ml",
    "agent-identity",
    "architectural-risk",
    "data-security",
    "decommissioning-availability",
    "delegation-chains",
    "emerging-risk-models",
    "enterprise-readiness",
    "ephemeral-execution",
    "human-factors",
    "human-oversight",
    "incident-response",
    "llm-appsec",
    "mcp-security",
    "observability",
    "post-quantum-cryptography",
    "red-teaming",
    "risk-governance",
    "shared-responsibility",
    "supply-chain",
    "supply-chain-provenance",
    "untrusted-input",
    "zero-standing-privilege",
})
GAP_SCREEN_OUTCOME_VALUES = frozenset({
    "covers",
    "partially_covers",
    "no_coverage",
    "inconclusive",
})
GAP_SCREEN_METHOD_VALUES = frozenset({
    "full_read",
    "extraction_only",
    "abstract_only",
    "landing_page_only",
})

# String enum fields on paper_assessment. True means JSON null is also allowed.
PAPER_ASSESSMENT_STRING_ENUMS = (
    ("assessment_mode", ASSESSMENT_MODE_VALUES, False),
    ("assessment_basis", ASSESSMENT_BASIS_VALUES, False),
    ("read_surface", READ_SURFACE_VALUES, False),
    ("ev_basis", EV_BASIS_VALUES, True),
    ("source_kind", SOURCE_KIND_VALUES, True),
    ("ev", EV_VALUES, True),
    ("fetch_outcome", FETCH_OUTCOME_VALUES, True),
    ("digest_kind", DIGEST_KIND_VALUES, True),
    ("validation_status", VALIDATION_STATUS_VALUES, False),
    ("trigger_reason", TRIGGER_REASON_VALUES, True),
)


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


def unique_json_members(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def contains_held(value, needles) -> bool:
    if isinstance(value, dict):
        return any(contains_held(k, needles) or contains_held(v, needles)
                   for k, v in value.items())
    if isinstance(value, list):
        return any(contains_held(v, needles) for v in value)
    return isinstance(value, str) and any(
        needle.casefold() in value.casefold() for needle in needles
    )


def load_public_json(text: str, needles=None):
    """Decode before checking keys and values; never discard duplicate members."""
    if needles is None:
        needles = held_only_field_names()
    if contains_held(text, needles):
        raise ValueError("G10 held field")
    value = json.loads(text, object_pairs_hook=unique_json_members)
    if contains_held(value, needles):
        raise ValueError("G10 held field")
    return value


def g10_files(root: Path, assessments: Path) -> list[Path]:
    """All tracked repository files except .github/, plus local assessment inputs."""
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
    paths = {
        root / name for name in output.decode("utf-8").split("\0")
        if name and name != ".github" and not name.startswith(".github/")
    }
    if assessments.is_dir():
        paths.update(p for p in assessments.rglob("*") if p.is_file())
    return sorted(paths)


def g10_hits(paths: list[Path], needle: str, root: Path) -> list[str]:
    hits = []
    for path in paths:
        rel = path.relative_to(root) if path.is_relative_to(root) else path
        try:
            text = path.read_text(encoding="utf-8")
            if contains_held(text, [needle]):
                hits.append(str(rel))
                continue
            ext = path.suffix.lower()
            if ext in g10_formats.JSON_EXT:
                load_public_json(text, [needle])
            elif ext in g10_formats.LINES_EXT:
                for line in text.splitlines():
                    if line.strip():
                        load_public_json(line, [needle])
            else:
                for document in g10_formats.extra_documents(ext, text):
                    load_public_json(document, [needle])
        except (OSError, ValueError, RecursionError) as exc:
            hits.append(f"{rel}: {exc}")
    return hits


def repository_g10_problems(root: Path, assessments: Path) -> list[str]:
    try:
        paths = g10_files(root, assessments)
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        return [f"G10 cannot enumerate files: {exc}"]
    return [f"G10: {hit}" for needle in held_only_field_names()
            for hit in g10_hits(paths, needle, root)]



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
    try:
        errors = list(validator.iter_errors(document))
    except TypeError as exc:
        return [f"{label}: value has a type that is not allowed ({exc})"]
    for error in sorted(errors, key=lambda item: list(item.path)):
        location = "/".join(str(part) for part in error.path) or "(file)"
        problems.append(f"{label}: {location}: {error.message}")
    return problems


def _type_name(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def enum_string_problems(
    value: object,
    allowed: frozenset[str],
    label: str,
    *,
    nullable: bool,
) -> list[str]:
    """Reject non-strings before membership so a list or int never TypeErrors."""
    if value is None:
        if nullable:
            return []
        return [f"{label}: must be a string, not null"]
    if not isinstance(value, str):
        return [f"{label}: must be a string, not {_type_name(value)}"]
    if value not in allowed:
        return [f"{label}: {value!r} is not an allowed value"]
    return []


def enum_array_problems(
    value: object,
    allowed: frozenset[str],
    label: str,
    *,
    nullable: bool = True,
) -> list[str]:
    if value is None:
        if nullable:
            return []
        return [f"{label}: must be an array, not null"]
    if not isinstance(value, list):
        return [f"{label}: must be an array, not {_type_name(value)}"]
    problems = []
    for index, item in enumerate(value):
        problems.extend(
            enum_string_problems(
                item, allowed, f"{label}[{index}]", nullable=False
            )
        )
    return problems


def paper_assessment_enum_problems(record: dict, label: str) -> list[str]:
    """Check every paper_assessment enum, type first, then the allow-list."""
    problems = []
    for field, allowed, nullable in PAPER_ASSESSMENT_STRING_ENUMS:
        if field not in record:
            continue
        problems.extend(
            enum_string_problems(
                record.get(field), allowed, f"{label}: {field}", nullable=nullable
            )
        )
    problems.extend(
        enum_array_problems(
            record.get("srf_layers"), SRF_LAYER_VALUES, f"{label}: srf_layers"
        )
    )
    problems.extend(
        enum_array_problems(
            record.get("gap_areas"), GAP_INDEX_KEY_VALUES, f"{label}: gap_areas"
        )
    )
    problems.extend(
        enum_array_problems(
            record.get("gap_index_addressed"),
            GAP_INDEX_KEY_VALUES,
            f"{label}: gap_index_addressed",
        )
    )
    for actor_field in ("recorded_by", "assessor", "validator"):
        actor = record.get(actor_field)
        if actor is None:
            continue
        if not isinstance(actor, dict):
            problems.append(
                f"{label}: {actor_field}: must be an object, not {_type_name(actor)}"
            )
            continue
        if "type" in actor:
            problems.extend(
                enum_string_problems(
                    actor.get("type"),
                    ACTOR_TYPE_VALUES,
                    f"{label}: {actor_field}.type",
                    nullable=False,
                )
            )
    screen = record.get("gap_screen")
    if isinstance(screen, list):
        for index, entry in enumerate(screen):
            entry_label = f"{label}: gap_screen[{index}]"
            if not isinstance(entry, dict):
                problems.append(
                    f"{entry_label}: must be an object, not {_type_name(entry)}"
                )
                continue
            if "gap_index_key" in entry:
                problems.extend(
                    enum_string_problems(
                        entry.get("gap_index_key"),
                        GAP_INDEX_KEY_VALUES,
                        f"{entry_label}.gap_index_key",
                        nullable=False,
                    )
                )
            if "outcome" in entry:
                problems.extend(
                    enum_string_problems(
                        entry.get("outcome"),
                        GAP_SCREEN_OUTCOME_VALUES,
                        f"{entry_label}.outcome",
                        nullable=False,
                    )
                )
            if "method" in entry:
                problems.extend(
                    enum_string_problems(
                        entry.get("method"),
                        GAP_SCREEN_METHOD_VALUES,
                        f"{entry_label}.method",
                        nullable=False,
                    )
                )
    elif screen is not None:
        problems.append(
            f"{label}: gap_screen: must be an array, not {_type_name(screen)}"
        )
    return problems


def scan_assessment_directory(directory: Path) -> tuple[list[Path], list[str]]:
    """Find canonical WP-nnnn.json records and report every unexpected path.

    Walks subfolders so a nested file or uppercase .JSON name is rejected
    instead of ignored. Top-level .gitkeep and README.md are allowed.
    """
    problems: list[str] = []
    records: list[Path] = []
    if not directory.is_dir():
        return [], [f"missing assessments directory {directory}"]

    def rel(path: Path) -> str:
        try:
            return str(path.relative_to(directory)).replace("\\", "/")
        except ValueError:
            return path.name

    for child in sorted(directory.iterdir(), key=lambda item: item.name):
        if child.is_dir():
            problems.append(f"unexpected subfolder in assessments: {child.name}")
            nested_paths = sorted(child.rglob("*"), key=lambda item: str(item))
            for nested in nested_paths:
                if nested.is_dir():
                    problems.append(
                        f"unexpected subfolder in assessments: {rel(nested)}"
                    )
                elif nested.is_file():
                    problems.append(
                        f"assessment file is in a subfolder: {rel(nested)}"
                    )
            continue
        if not child.is_file():
            problems.append(f"unexpected path in assessments: {child.name}")
            continue
        name = child.name
        if name in ALLOWED_ASSESSMENT_SENTINELS:
            continue
        if CANONICAL_RECORD_NAME_RE.fullmatch(name):
            records.append(child)
            continue
        if name.endswith(".JSON"):
            problems.append(f"uppercase .JSON is not allowed: {name}")
        elif name.lower().endswith(".json"):
            problems.append(f"assessment file name is not canonical: {name}")
        else:
            problems.append(f"unexpected file in assessments: {name}")
    return records, problems


def paper_assessment_record_problems(
    record: object,
    wp_id: str,
    schema: dict | None = None,
) -> list[str]:
    """Validate one paper_assessment object against the 32-field schema."""
    label = f"assessment {wp_id}"
    if not isinstance(record, dict):
        return [f"{label}: must be a JSON object"]
    problems: list[str] = []
    missing = [
        field for field in PAPER_ASSESSMENT_REQUIRED_FIELDS if field not in record
    ]
    if missing:
        problems.append(
            f"{label}: missing required field(s): {', '.join(missing)}"
        )
    extra = [
        key for key in record
        if key not in PAPER_ASSESSMENT_REQUIRED_FIELDS
    ]
    if extra:
        problems.append(
            f"{label}: unexpected field(s): {', '.join(sorted(extra))}"
        )
    if record.get("record_type") != "paper_assessment":
        problems.append(f"{label}: record_type must be paper_assessment")
    if record.get("wp_id") != wp_id:
        problems.append(f"{label}: wp_id does not match file name")
    elif not isinstance(record.get("wp_id"), str) or not WP_ID_RE.fullmatch(
        str(record.get("wp_id"))
    ):
        problems.append(f"{label}: wp_id is not WP- and four digits")
    for held_name in held_only_field_names():
        if contains_held(record, [held_name]):
            problems.append(
                f"{label}: held-only field is not allowed on a monitor assessment record"
            )
            break
    assessor, validator = record.get("assessor"), record.get("validator")
    if isinstance(assessor, dict) and isinstance(validator, dict):
        if all(assessor.get(k) == validator.get(k) for k in ("type", "name", "version")):
            problems.append(f"{label}: validator must be a different party from assessor")
    screen = record.get("gap_screen")
    if isinstance(screen, list) and all(
        isinstance(entry, dict) and isinstance(entry.get("gap_index_key"), str)
        for entry in screen
    ):
        keys = [entry["gap_index_key"] for entry in screen]
        if len(keys) != len(set(keys)):
            problems.append(f"{label}: gap_screen repeats a gap_index_key")
        if record.get("assessment_mode") == "full_fresh_read" or len(keys) == 23:
            if len(keys) != 23 or set(keys) != GAP_INDEX_KEY_VALUES:
                problems.append(f"{label}: gap_screen must include each of the 23 keys exactly once")
    problems.extend(paper_assessment_enum_problems(record, label))
    if schema is None:
        schema = load_assessment_schema()
    try:
        problems.extend(schema_problems(record, schema, label))
    except TypeError as exc:
        problems.append(f"{label}: value has a type that is not allowed ({exc})")
    return problems
