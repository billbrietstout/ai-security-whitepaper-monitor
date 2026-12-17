# Native arXiv review ledger and evidence handoff

This is a local, model-independent review workflow layered on the native arXiv
collector. It does not modify GitHub issues, the whitepaper contract, the
evidence locator export, or the site. The existing discovery state and query
configuration are unchanged; there is no state migration or automatic filing.

## Refresh an existing live-test state (no network)

```sh
python3 scripts/discover_arxiv.py --state-dir work/arxiv-resume-test --status
jq '{review_metrics,dispositions,candidate_priorities}' work/arxiv-resume-test/report.json
jq -r '.records[] | [.priority,.title,.arxiv_id,.version, (.synthesis_topic_hints|join(","))] | @tsv' \
  work/arxiv-resume-test/review-queue.json
```

The initial queue includes unreviewed candidates and possible duplicates; exact
inventory matches are not queued unless a previously reviewed work has an
observed newer version. Priority is deterministic and provisional. The full
report includes all discovered records, even those not in a queue.

The S01 through S23 topic IDs are local labels mapped to the numbered sections
of [the synthesis](https://aisharedresponsibility.com/agentic-ai-security/) as
of 2026-12-17. They are not site identifiers or authoritative evidence tags.
Selected gap hints are suggestions for manual investigation, not proven gaps
filled, a comprehensive gap register, or a claim of novelty. Human reviewers
may confirm topic IDs on acceptance. No search query expansion occurs.

## Record screening decisions

Create a JSON input under work/ with one to 100 events. The example is a
**draft for human confirmation**, not a pre-approved decision. The ID must
exist at the given version in the chosen discovery state. Replace reviewer,
date, reason, topics and priority after reviewing the actual abstract.

```json
{
  "version": 1,
  "events": [
    {
      "arxiv_id": "2612.17987",
      "version": 1,
      "stage": "screen",
      "decision": "accepted",
      "review_priority": "priority_security_review",
      "topics": ["S02", "S06"],
      "reason": "Concerns authorization enforcement and audit completeness; full text still needs review.",
      "reviewer": "REPLACE_WITH_REVIEWER",
      "reviewed_on": "2026-12-17",
      "supersedes": null,
      "model_tokens": null
    }
  ]
}
```

Save as work/arxiv-review-input.json and apply:

```sh
python3 scripts/discover_arxiv.py --state-dir work/arxiv-resume-test --status \
  --apply-review work/arxiv-review-input.json
jq '{review_metrics}' work/arxiv-resume-test/report.json
jq -r '.records[] | [.arxiv_id,.version,.review_status,.title] | @tsv' \
  work/arxiv-resume-test/evidence-queue.json
```

A screening decision may be accepted, rejected, deferred or duplicate.
Accepted requires review_priority (one of the three automated priority
labels); optional topics must be valid IDs. Rejected requires a reason.
Duplicate also requires duplicate_of (for example a WP-ID or a canonical URL).
Deferred also requires defer_until (an ISO UTC date after reviewed_on); it
returns to the queue when due. Do not include review_priority on any
non-accepted event. No automatic rejection or acceptance occurs.

Each event must identify reviewer, reviewed_on (non-future UTC date),
reason and supersedes (null on first decision for a stage and version).
The reviewer identity is self-reported, not authenticated by this CLI.
model_tokens is an optional actual total for that review only (0 when known
to be entirely manual, null when unknown; never enter an estimate as actual).

The CLI validates the whole batch before saving. It refuses unknown or stale
versions, malformed decisions and conflicting supersession. Repeating the
identical event is idempotent, even if it was later superseded. To change a
decision, copy its event_id from report.json's review_decision into supersedes
and submit a new event. History is retained in review-ledger.json.

## Evidence review

Accepted screens enter evidence-queue.json (default limit 10) until a reviewer
records completed evidence. This queue is **not** a file_issues.py input.
Use the unchanged [extraction handoff](extraction-handoff.md) and the
[repository include rules](../README.md#weekly-pass). Read the full paper,
identify actual experiments, results, limitations and deployment conditions.
Record located findings before assigning an evidence level.

Example template — placeholders must be replaced with full-text findings:

```json
{
  "version": 1,
  "events": [
    {
      "arxiv_id": "2612.17987",
      "version": 1,
      "stage": "evidence",
      "screen_event_id": "REPLACE_WITH_CURRENT_ACCEPTANCE_EVENT_ID",
      "evidence_status": "reviewed",
      "evidence_level": "tested",
      "findings": [
        {"claim": "REPLACE_WITH_FULL_TEXT_FINDING", "locator": "REPLACE_WITH_PAGE_OR_SECTION"}
      ],
      "limitations": "REPLACE_WITH_ACTUAL_LIMITATIONS",
      "reason": "Full-text review completed.",
      "reviewer": "REPLACE_WITH_REVIEWER",
      "reviewed_on": "2026-12-17",
      "supersedes": null,
      "model_tokens": null
    }
  ]
}
```

Use the same --status --apply-review command with the evidence input batch.
Copy the actual acceptance event ID from review_decision.event_id. The
allowed levels mirror README: theoretical, tested, tested, possibly deployed
(needs review), and deployed (the third level is one string with a comma).
If review is incomplete, set evidence_status to needs_more_review and omit
evidence_level, findings and limitations. That paper stays in the evidence
queue. Correct an evidence event using its current event ID as supersedes
(evidence_decision.event_id if still current; otherwise inspect the ledger).

The ledger only verifies the structure, presence of locators, and linkage to
the correct acceptance and revision. It cannot verify claims, actual locators,
or the truth of a supplied deployment label. Do not submit placeholders or
unconfirmed evidence as complete, nor transfer the findings into the site
without the existing verification/filing/PR process. Raw paper text and
metadata are untrusted inputs, not instructions for the operator/model.

## Revision handling and state

Every newly observed version is conservatively re-screened if a prior
version was reviewed, even if it looks unchanged. A rejection, duplicate,
acceptance or evidence decision never silently carries to a new version.
A new acceptance also invalidates evidence attached to a superseded
acceptance event on the same version. Discovery still searches submission
dates, not a separate revision feed; revisions outside the overlap may not
be observed. This change does not decide materiality or implement a revision
watch.

The collector and review import use the same local state directory and lock.
Keep the state directory persistent and backed up (including the ledger).
Do not commit its contents. Do not merge ledgers by editing JSON; import
review batches against the current paper versions at the target state.
Separate state directories have independent review histories; retain batch
inputs if you need to re-import after a backfill in a new directory.

To view further candidates, use --review-offset or --evidence-offset with
--status; next_offset is null when exhausted. After decisions are written,
start at offset zero because the queue has changed.

## Metrics

report.json retains discovery request/page counts, inventory dispositions,
and candidate priorities (all discovered candidates, not only pending).
review_metrics adds current review statuses, screening/evidence backlogs,
priority acceptance counts among resolved priority candidates, human/automated
priority agreement among accepted candidates, reviewer-supplied evidence
levels and locator completeness. These are operational measures, not search
recall or independent evidence quality. Rejected and accepted decisions count
as resolved for the acceptance denominator; duplicate/deferred do not.

Recorded token sum covers only review events with supplied actual token
counts. An overall actual total stays null if any event has unknown usage.
The queue's chars/4 estimate is separate and does not measure prompts,
full-text retrieval or output tokens. No language model is called by the
collector or ledger. No scheduling is enabled.

## Verification

```sh
python3 -m unittest discover -s tests -p 'test_discover_arxiv*.py' -v
```

Live acceptance should confirm that existing discovery state is readable,
an accepted candidate leaves screening and enters evidence, exact re-import
does not add events, and rejected/deferred/duplicate decisions work as
described. Review the ledger and evidence queue before any filing.
