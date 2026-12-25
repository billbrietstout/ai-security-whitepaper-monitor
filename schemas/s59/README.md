# S59 schemas (Phase 1)

Draft 2020-12 JSON Schemas extracted from Revision 2.1 of the S59
assessment specification.

| File | `$id` / `schema_version` | Use |
|---|---|---|
| `assessment.schema.json` | `s59-assessment/2.0.0` | Canonical and public-safe assessment, gap coverage, and corpus completeness records |
| `evidence.schema.json` | `s59-evidence/1.0.0` | Immutable claim evidence, input manifests, approvals, and sample manifests |

The held-only schema (`s59-held/1.0.0`) lives under
`.github/research-index/held-gap-assessment.schema.json`. Hard gate 10
forbids the held field name in monitor files outside `.github/`, including
schemas in this directory.

Phase 1 stores zero paper assessments. Canonical records, when later
authorized, go in `data/assessments/WP-nnnn.json`.
