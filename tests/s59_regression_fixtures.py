"""S59 H1/M2 shared synthetic regression inputs (identical in both repositories)."""
import copy
import json

FULL_RECORD = {'schema_version': 's59-assessment/2.0.0',
 'record_type': 'paper_assessment',
 'wp_id': 'WP-0616',
 'assessment_mode': 'full_fresh_read',
 'assessment_basis': 'extracted',
 'read_surface': 'full_document',
 'ev_basis': 'full-text-reviewed',
 'source_kind': 'paper',
 'origin_id': None,
 'derived_from': None,
 'ev': None,
 'srf_layers': [],
 'gap_areas': [],
 'gap_index_addressed': [],
 'gap_screen': [{'gap_index_key': 'adversarial-ml',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'agent-identity',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'architectural-risk',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'data-security',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'decommissioning-availability',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'delegation-chains',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'emerging-risk-models',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'enterprise-readiness',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'ephemeral-execution',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'human-factors',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'human-oversight',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'incident-response',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'llm-appsec',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'mcp-security',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'observability',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'post-quantum-cryptography',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'red-teaming',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'risk-governance',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'shared-responsibility',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'supply-chain',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'supply-chain-provenance',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'untrusted-input',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None},
                {'gap_index_key': 'zero-standing-privilege',
                 'outcome': 'no_coverage',
                 'method': 'full_read',
                 'locator': None}],
 'recorded_by': {'type': 'model', 'name': 'EXAMPLE-RECORDER', 'version': 'illustrative-1'},
 'assessor': {'type': 'model', 'name': 'EXAMPLE-ASSESSOR', 'version': '1.0.0'},
 'validator': {'type': 'human', 'name': 'EXAMPLE-VALIDATOR', 'version': None},
 'recorded_on': '2026-12-24',
 'assessed_on': '2026-12-24',
 'prompt_version': {'semver': '2.3.0',
                    'sha256': 'abababababababababababababababababababababababababababababababab'},
 'source_url': 'https://example.invalid/WP-0616',
 'source_http_status': None,
 'fetch_outcome': None,
 'source_digest': 'abababababababababababababababababababababababababababababababab',
 'digest_kind': 'raw_bytes',
 'source_version': None,
 'extraction_digest': None,
 'validation_status': 'pass',
 'last_validated_at': '2026-12-24T12:00:00Z',
 'revalidation_required': False,
 'trigger_reason': None}


def semantic_cases():
    clean = copy.deepcopy(FULL_RECORD)
    same_actor = copy.deepcopy(clean)
    same_actor["validator"] = copy.deepcopy(same_actor["assessor"])
    repeated = copy.deepcopy(clean)
    repeated["gap_screen"][-1] = {
        **repeated["gap_screen"][0], "locator": "different locator"
    }
    return {"clean": clean, "same_actor": same_actor, "repeated_key": repeated}


def raw_cases():
    clean = json.dumps(FULL_RECORD)
    held = "working_" + r"\u0069" + "nternal_gap_status"
    # source_version is permissive and would otherwise validate.
    escaped_value = clean.replace('"source_version": null',
                                  '"source_version": "' + held + '"')
    escaped_key = clean[:-1] + ', "' + held + '": "open"}'
    # The second value wins with ordinary json.loads, hiding the first.
    overwritten = clean.replace('"source_version": null',
                                '"source_version": "' + held +
                                '", "source_version": null')
    duplicate_clean = clean.replace('"source_version": null',
                                    '"source_version": "old", "source_version": null')
    escaped_duplicate_key = clean.replace('"source_version": null',
                                         r'"source_\u0076ersion": "old", "source_version": null')
    return {"clean": clean, "escaped_value": escaped_value,
            "escaped_key": escaped_key, "overwritten": overwritten,
            "duplicate_clean": duplicate_clean,
            "escaped_duplicate_key": escaped_duplicate_key}


def format_cases():
    """Yield path, tracked text, expected rejection for both G10 entrypoints."""
    held = r"\u0077orking_internal_gap_status"
    for members, reject in [
        ('"names":["clean"]', False),
        ('"names":["' + held + '"]', True),
        ('"names":[],"' + held + '":1', True),
        ('"names":[],"names":["clean"]', True),
        (r'"names":[],"na\u006des":["clean"]', True),
    ]:
        doc = '{"version":3,"sources":[],"mappings":"",' + members + '}'
        for path in ("bundle.js.map", "bundle.MaP", "x.JsOn", "x.JSONL",
                     "x.webmanifest", "payload", "notes.txt", "x.dat"):
            yield path, doc, reject
        yield "index.html", '<script type="application/json">' + doc + '</script>', reject
        yield "x.HTM", '<SCRIPT TYPE=Application/JSON>' + doc + '</SCRIPT>', reject
        yield ".github/internal.map", doc, False
        yield ".github/test.html", '<script type="application/json">' + doc + '</script>', False
    for path in ("broken.MAP", "broken.JSON", "broken.JsOnL"):
        yield path, '{"unfinished":', True
    yield "bad.html", '<script type="application/json">{</script>', True
    yield "items", ' \n[{"field":"' + held + '"}] ', True
    yield "string.dat", '"' + held + '"', True
    yield "sample.txt", '{"x":1,"x":2} is an example', False
    yield "notes", '[draft] unfinished', False
    yield "code.js", 'const o = {"x":1,"x":2};', False
    yield "page.html", '<script>const x = 1;</script>', False
    yield "empty.html", '<script type="application/json"></script>', True
    yield "open.html", '<script type="application/json">{}', True
    yield "multi.html", '<script type="application/json">{}</script>' + (
        '<script type="application/json">{"key":"' + held + '"}</script>'), True
    yield "lines.NDJSON", '{}\n{"key":"' + held + '"}', True
    yield "bom", '\ufeff{"key":"' + held + '"}', True
