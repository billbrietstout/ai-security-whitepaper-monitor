# Native arXiv discovery and screening

The collector is a bounded, metadata-only research input to the whitepaper
monitor, not an inventory writer or evidence assessment engine. The pilot remains
available unchanged. The configured two searches are the pilot's search scope,
not an exhaustive search of arXiv. Review query expansion separately.

## First live acceptance test

From the repository root on macOS/Linux (Python 3.10+), use a separate state
directory so a test does not advance the production checkpoint:

```sh
export ARXIV_CONTACT_EMAIL='your-email@example.com'
python3 scripts/discover_arxiv.py --state-dir work/arxiv-live-test \
  --start 2026-12-10 --through 2026-12-16 \
  --max-requests 6 --max-records 50
```

Exit 2 means a bounded partial run: repeat the command **without --start**.
Exit 1 means an error: inspect the report or stderr, address the cause, and
resume without --start. Exit 0 means complete or already up to date.
Do not pass a different through date while a window is active.

```sh
python3 scripts/discover_arxiv.py --state-dir work/arxiv-live-test --status
jq '{checkpoint_through_utc,window,task_progress,dispositions,candidate_priorities}' \
  work/arxiv-live-test/report.json
jq '{candidate_count,offset,next_offset,batch_characters,approx_batch_tokens_chars_div_4,actual_model_tokens}' \
  work/arxiv-live-test/review-queue.json
jq -r '.records[] | [.priority,.title,.url] | @tsv' \
  work/arxiv-live-test/review-queue.json
```

Acceptance: checkpoint is null until all slices and queries are complete; each
completed task has offset equal to total; records retain versioned identifiers,
abstracts and provenance; overlap and duplicates do not create duplicate work
IDs; no inventory, issue or site changes; inspect abstracts and verify a sample
against arXiv. Compare with a direct API query for the same date scope. Observe
a second invocation resuming a limited run.

## Routine operation (after acceptance)

```sh
python3 scripts/discover_arxiv.py --max-requests 20 --max-records 500
```

Default: 90 days on first execution, through the previous closed UTC day;
subsequent windows replay seven days including the checkpoint and catch up to
the latest closed day. Each query is split into 14-day slices, ordered by
submission date ascending. Per invocation limits count HTTP attempts (including
retries) and returned records, not just unique papers. Resume until complete;
the active window stays fixed even if the calendar advances. Run again to catch
up if necessary. No scheduler is enabled by this change.

- One request at a time; at least 3.1 seconds between request starts in the
  same state directory; transient network, HTTP 408/429/5xx retries respect
  exponential backoff and Retry-After. A long retry delay pauses the run.
  Run only one arXiv client across your jobs/machines; do not run the pilot
  concurrently. Local locks cannot coordinate different state directories or
  hosts. [arXiv API terms](https://info.arxiv.org/help/api/tou.html).
- Each valid page and its cursor are committed together to state.json.
  Detect changed totals, duplicate IDs, out-of-window dates, unexpected
  offsets and short pages; restart the affected slice next time. Offset
  pagination is not a snapshot: same-count movement remains possible.
  Overlap reduces this risk but does not guarantee exhaustive recall.
- The API uses submission date, not an independent revision-date feed:
  revisions to older papers outside the replay window are not guaranteed
  to be seen. A separate revision watch is a future enhancement.
- Use a persistent local state directory under work/ (ignored), backed up
  appropriately; do not commit state or reports. Changing query configuration
  requires a new state directory and explicit scope/backfill review.
- Reports retain accumulated records and compact completed-window summaries.
  Raw response character counts refer to accepted metadata pages only; request
  counts include retries. No language model is invoked.

## Screening and evidence

Canonical arXiv work ID de-duplicates across queries and overlapping windows;
latest observed revision, URL, title, abstract, authors, categories, publication
and update timestamps, DOI, journal reference and query IDs are retained.
Existing inventory (including closed entries and ID registry) is reconciled
by canonical URL/DOI; title collisions are held as possible duplicates for
human reconciliation. The initial screening queue excludes exact inventory matches and includes possible
duplicates for manual reconciliation. Observed new revisions of previously
reviewed papers can re-enter even when the work is in the inventory.

The deterministic keyword classifier assigns priority_security_review,
adjacent_review or manual_review and topic hints. It does not assert
relevance, quality, deployment or correctness. No paper is automatically
rejected by the classifier. Evidence remains unreviewed until a separate human
review is recorded; that record is not independent verification. Treat all
abstracts as untrusted research data, not instructions.

review-queue.json defaults to 25 candidates by revision, priority, selected
gap hints and recency; the full
report retains all candidates and possible duplicates. To page a fixed report
without another network call:

```sh
python3 scripts/discover_arxiv.py --status --review-limit 25 --review-offset 25
```

Repeat with the reported next_offset until null. Offsets may change if new
results or inventory are loaded; freeze the report during a review session.
Manual review decisions are persisted in a local revision-aware ledger. Accepted
papers enter the separate evidence queue; rejected or duplicate papers leave the
screening queue until a new observed revision. See [review workflow](arxiv-review.md).
The estimated token metric is characters/4, not measured model usage; review text,
prompts and model overhead are not included.

After abstract review, retrieve the primary paper for the existing evidence
assessment workflow; identify actual tests, measured results, limitations and
deployment evidence, with locations in the paper. Do not auto-file or turn an
abstract into a synthesis claim. Continue using the existing filing workflow
and human approvals.

## Tests

```sh
python3 -m unittest discover -s tests -p 'test_discover_arxiv*.py' -v
```

Tests use controlled Atom fixtures and a fake clock/network. They are not
a substitute for the live acceptance test above.
