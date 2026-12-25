# Canonical assessment records

Layout: one file per included paper, named `WP-nnnn.json`, matching
`s59-assessment/2.0.0` (`record_type` `paper_assessment`).

Phase 1 of S59 stores **zero** assessment records. This directory is the
empty valid layout. Do not add placeholder or sample paper files here.

The Wave 0 baseline audit (`scripts/assessment_audit.py baseline`) must
pass against an empty directory: every included paper is pending, and
`pending_without_record` equals `total_included`.

Held-only fields stay out of this directory. They belong only under
`.github/research-index/` in the site repository, never in these
public-safe records.
