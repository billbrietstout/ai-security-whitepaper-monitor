# AI Security Whitepaper Monitor

Last updated: November 4, 2026

## What this repo is

This repo is the source of truth for the AI security whitepaper inventory. Each paper is a GitHub issue in this repo. `data/whitepapers.json` and `data/whitepapers.csv` are built from those issues.

The papers come from CoSAI and its MOSAIC partners, OWASP, SANS, CSA, CIS, BIML, government agencies such as NIST and CISA, vendor labs, peer standards bodies and coalitions.

Grok Bot adds and updates papers by filing issues here. A person can do the same.

The inventory also holds arXiv papers that the monitored papers cite. These are filed as issues with `(arXiv ID)` at the end of the title.

## What an issue contains

Open issues are papers in the inventory. Closed issues are delete candidates (papers marked for removal) or duplicates.

Put the organization on a `Source:` line and the paper URL on a `Link:` line:

```
**Source:** organization name
**Link:** https://example.org/paper.pdf
**Date published:** March 2026
```

The paper URL is the `Link:` line. Some older issues also have a hidden line:

```
<!-- sheet-url: URL -->
```

That line records the URL from the old sheet row. The export reads it when the line is present. A new issue can omit it.

An issue opened by `scripts/file_issues.py` also has this hidden line:

```
<!-- wp-id: WP-0542 -->
```

The line is the marker for that WP- id. The script searches issue bodies for the marker before it opens an issue. When the issue is new and the id is free, the export keeps the id from the marker. When the line is absent, the export assigns the next free id.

Each paper has a stable id such as `WP-0001`. The id is tied to the paper's URL and to the issue that received it. The same issue keeps the same id from one export to the next. An id stays on that URL for the life of the inventory, including after the issue is closed.

Ids already in use on October 30, 2026 are kept. Issue 1 is `WP-0001`. Issue 161 is `WP-0154`. Six URLs were filed twice, and each copy kept its own id. A later issue for a URL that already has an id does not get a second id. A new URL receives the next free id. Issues 162 through 172 are `WP-0161` through `WP-0171`.

A private GitHub Project board may still show Status, Source org, URL, Date published, SRF layer, and Decision. The issues in this repo are public. The export reads the issue, not the board.

## How to update the inventory

1. Open an issue for a new paper, or edit the issue for a paper that changed. Use the `Source:` and `Link:` lines above. The issue title is the paper title.
2. To drop a paper, close its issue and add these lines:

```
**Decision:** Delete candidate
**Reason:** one sentence on why it is out
```

3. To mark a duplicate announcement, close its issue and add these lines:

```
**Decision:** Duplicate
**Reason:** name the paper that this issue repeats
```

The export also reads a closed issue with the GitHub label `duplicate` as a duplicate when the Decision line is absent.

4. From a checkout of this repo, rebuild the export:

```bash
python3 scripts/export_whitepapers.py
```

The script uses `GITHUB_TOKEN` or `GH_TOKEN` when one of those variables is set. If neither is set, it uses the `gh` login already on the machine. The script keeps the token out of its output.

To print counts without writing files:

```bash
python3 scripts/sync_issues.py
```

5. Commit `data/whitepapers.json` and `data/whitepapers.csv`, and open a pull request.

GitHub Actions runs the check named `validate-whitepapers` on every push and every pull request. The check does these things:

- It validates `data/whitepapers.json` against `schemas/whitepapers.schema.json`.
- It checks that each `WP-` id is unique, and that an id already tied to a URL stays on that URL.
- It validates `data/extraction-evidence.json` and checks that every WP- id in that file is in the inventory. When a locator names a bullet index, that bullet must still match.
- It validates `data/source-archive.json` and checks that those hashes match the optional fields on the papers.
- It checks that every record points at an issue that exists in this repo, and that the export matches those issues.

The last item needs GitHub. `--schema-only` runs the other items and does not call GitHub.

`scripts/validate_whitepapers.py` is the same check. Install its dependency once per environment:

```bash
python3 -m pip install -r scripts/requirements.txt
```

Then run the full check, or the local schema check:

```bash
python3 scripts/validate_whitepapers.py
python3 scripts/validate_whitepapers.py --schema-only
```

The full check needs the token the same way the export does. `--schema-only` checks the schema and the WP- id rules and does not call GitHub. Set `VALIDATION_BASE_REF` when the last accepted export is on a branch other than `master`.

## Proposed source registry

Review [data/sources.json](data/sources.json) and the [monitoring specification](docs/source-monitoring-spec.md) for the planned source expansion. The registry preserves the historical watch list and separates existing scope from proposed discovery endpoints. The existing weekly pass and inclusion rules below remain unchanged until the owner approves a pilot and follow-up implementation. Run `python3 -m unittest discover -s tests -p 'test_sources.py' -v` to validate the registry locally.

The first bounded source-discovery pilot is documented in [docs/source-monitoring-pilot-2026-12-17.md](docs/source-monitoring-pilot-2026-12-17.md). It is a manual, review-only discovery sample with deterministic triage, not an enabled collector or change to the current weekly pass.

## Weekly pass

Grok Bot runs a weekly pass. Screen papers first, then file one batch at a time. The filing command writes `runs/<date>.json` after every issue and every project add. Run it again to continue. It does not start the queue over.

Screening rules:

1. Check the tracked organizations for new AI security guidance. Skip press releases, events, catalog pages, and duplicates. For vendor labs, keep standalone public guidance, including guidance posts on an official engineering or red-team blog that the watch list names. Skip product docs, model cards, system cards, and product release notes.
2. Collect the arXiv papers that each monitored paper cites. Look each one up in the arXiv API and go one level deep only. Do not follow the references of a cited paper.
3. Screen those arXiv papers with the same include rules. Compare them with all open and closed issues by URL and arXiv ID.
4. For each paper that passes, add an item to a queue file. The issue title for an arXiv paper ends with `(arXiv ID)`. You can set `arxiv_id`, `cited_by`, and `evidence_level` on the queue item. The filed issue then has an `arXiv reference` section with the arXiv ID, the monitored issues that cite it, and an evidence level.
5. Fill empty Axioms, Invariants, Principles and OpenCRE Topics fields from the source when you edit an issue by hand. The issue heading is `### Invariants`. Older issues may still say `### Invariables`; the export reads that heading too. A section is still empty when its only line is `_Not filled yet._`, `Not extracted yet.`, or `Not extracted yet. The next pass will fill this from the paper.` Each real bullet starts with `- `. A wrapped line with no dash continues the bullet above it. A line with no dash and no bullet above it is left out. The filing command does not close or delete an issue, and it does not edit an issue that already exists.

Evidence levels:

- `theoretical` means the work argues, surveys or proposes, with no new experiments.
- `tested` means the work ran experiments or evaluations.
- `tested, possibly deployed (needs review)` means the work ran experiments, and deployment words in the text are not confirmed yet.
- `deployed` means the work tested real deployed systems or reports results from production.

The level is judged from what the work did, not from its abstract. An organization guidance document with no experiments is `theoretical`, unless it reports tested or deployed practice. A level marked `provisional` or `needs review` came from an automated read of the paper text and has not been checked by a person yet. Every included paper needs one of these levels. The line is `- Evidence level: ...` under `### arXiv reference` or `### Evidence`. The export copies that section into `legacy_notes`.

```bash
python3 scripts/missing_evidence.py
```

The first arXiv pass ran on November 3, 2026. It found 668 unique arXiv papers cited by the inventory. 400 passed the include rules and were added as issues. 2 were already in the inventory. That run also opened duplicate issues after GitHub returned server errors, and it pushed the export straight to `master`. Use the commands below for later passes.

### File a batch

Install the checker once per environment:

```bash
python3 -m pip install -r scripts/requirements.txt
```

Write the screened papers to `work/queue.json`. The `work/` directory is gitignored.

```json
{
  "items": [
    {
      "title": "Paper title",
      "source": "Organization name",
      "url": "https://example.org/paper.pdf",
      "date_published": "March 2026",
      "summary": "One sentence from the paper."
    }
  ]
}
```

If you omit `wp_id`, the command reserves the next free id in the run file before it calls GitHub.

File up to 25 papers. On a long queue, set the batch size from 25 to 50.

```bash
python3 scripts/file_issues.py run --queue work/queue.json --batch-size 25
```

The command writes `runs/<UTC date>.json` and `runs/latest.txt`. Each item is `pending`, `issue_open`, `done`, or `already_filed`. At the top of the file, `done` and `pending` list WP- ids. `created_issues` maps a WP- id to the issue number the command opened.

Run the same command again, with or without `--queue`, to resume. When you omit `--date`, the command follows `runs/latest.txt`. Pass `--date YYYY-MM-DD` to select a run, including a run that was still pending after UTC midnight. If `latest.txt` points at a finished run and you pass a new queue, the command starts today's file.

`GITHUB_TOKEN` or `GH_TOKEN` must be able to open issues. `GITHUB_PROJECTS_TOKEN` must be able to add items to GitHub Project 2. The script reads those variables and does not print them. If you omit `GITHUB_PROJECTS_TOKEN`, the project step uses the issue token.

The script lists issue bodies and searches for `<!-- wp-id: WP-0000 -->` before it opens an issue. It does not use the Search API for that check, because search lags behind the issue list. After a 403, 429, 5xx, timeout, or dropped connection, it lists again before it creates. It opens another issue only after that list finishes and the marker is still absent. Project adds use the same check.

### Rate limits

GitHub allows 5,000 authenticated requests an hour. Content-creating requests are tighter: 80 a minute and 500 an hour. That includes issue creates, comments, edits, and project changes. A write costs 5 points. Each REST endpoint allows 900 points a minute, and GraphQL allows 2,000 points a minute. Concurrency is capped at 100.

`scripts/file_issues.py`, the project add, the inventory pull request, and the site pull request send their GitHub writes through `scripts/gh_rate.py`. Reads from the export and the validator use the same helper for retries. Reads do not spend the write budget.

The helper sends one request at a time. It waits 1 second between content-creating calls. It stops at 400 writes in an hour, which stays under the 500 write cap. It logs `X-RateLimit-Remaining` on stderr. When GitHub returns 403 or 429, it follows `Retry-After` when that header is present. When `X-RateLimit-Remaining` is 0, it waits until `X-RateLimit-Reset`. Otherwise it waits 60 seconds and doubles that wait, and it gives up after 5 retries. A dropped connection uses that same wait. Before a create is sent again, the helper lists issues and looks for the wp-id marker.

A weekly batch of 25 papers is 25 issue creates and 25 project adds: 50 writes. That finishes inside the hourly budget.

```bash
python3 scripts/file_issues.py run --queue work/queue.json --batch-size 25 --write-delay 1 --write-budget 400
```

`GITHUB_WRITE_DELAY` is the gap in seconds. The minimum is 1, so the run stays at or under 60 creates a minute. `GITHUB_HOURLY_WRITE_BUDGET` defaults to 400 and cannot be set above 450. `GITHUB_RATE_MAX_RETRIES` defaults to 5.

A long backfill is several runs. Each paper costs two writes, so one hour at the default budget files about 200 papers. Use a batch size of 50, and when the command says the budget is spent, wait until the time it prints, then run the same command again. Exit code 2 means the budget stop. The printed time is when the oldest write in that hour ages out. The run file still lists the pending WP- ids. Keep one filing command at a time on one checkout. `runs/gh-write-log.json` stores the write times for that hour and contains no token.

```bash
python3 scripts/file_issues.py run --queue work/queue.json --batch-size 50
```

See what is left:

```bash
python3 scripts/file_issues.py show
```

### Pull request

Rebuild the export from the issues:

```bash
python3 scripts/export_whitepapers.py
```

Check the schema and the WP- id rules on the machine:

```bash
python3 scripts/validate_whitepapers.py --schema-only
```

Put the export on a branch and open a pull request. Do not push to `master`.

```bash
git checkout -b weekly/2026-11-04
python3 scripts/open_inventory_pr.py
```

`scripts/open_inventory_pr.py` runs the schema check, commits `data/whitepapers.json`, `data/whitepapers.csv`, `data/extraction-evidence.json`, `data/source-archive.json`, and `runs/`, pushes the current branch, and opens a pull request into `master`. It refuses `master` and `main`. It does not force-push. Wait until the GitHub check `validate-whitepapers` passes, then merge the pull request.

## Site publish

Included papers also land on aisharedresponsibility.com as `/data/whitepapers.json` and `/data/whitepapers.slim.json`. After the export is on `master`, GitHub Actions opens a pull request on `billbrietstout/ai-shared-responsibility`. The workflow needs a repository secret named `SITE_REPO_TOKEN` that can push a branch and open a pull request on that repo. The pull request also commits the slim inventory and the inventory counts on `agentic-ai-security/index.html` and `assess/whitepaper-assessment/index.html`. The site build stamps those pages. The site checks fail when the pages stay at the old counts.

To publish by hand:

```bash
python3 scripts/site_inventory.py --out /tmp/site-inventory
python3 scripts/open_site_pr.py --from /tmp/site-inventory
```

The site files are an inventory. They do not rewrite the principle catalogs.

The check also reads the issues and compares them with the export. `--schema-only` does not do that read. CI does.

## Locators

Each extracted axiom, invariant, and principle can keep a page or section and a short exact quote. Those locators live in `data/extraction-evidence.json`, keyed by WP- id. The issue body stays the bullet text only.

A paper with no locator is left out of that file. The September 28 and October 3, 2026 runs stored a page or section in `ref` and did not store a separate quote. `scripts/consolidate_locators.py` copies the rows that map to a WP- id. It does not invent locators. A quote already typed into the tracked file is kept.

A quote is copied from the recorded page or section. It is the document's own words. `scripts/fill_quotes.py` reads each archived source and fills a quote only when that place contains a sentence it can copy. When it cannot, it leaves `quote` empty and sets `quote_status` and `quote_note`. A note can name a different page. The locator stays as recorded.

`scripts/check_quotes.py` downloads the archived sources and checks that every filled quote appears in the extracted text. The comparison ignores extra spaces and line-break hyphenation. PDF text is read with `pdftotext`. The check needs network access, so CI does not run it. Pass `--check-quotes` to `scripts/validate_whitepapers.py` to run it with the other checks.

```bash
python3 scripts/consolidate_locators.py
python3 scripts/consolidate_locators.py --write
python3 scripts/fill_quotes.py --write
python3 scripts/check_quotes.py
```

The writing rules are in [docs/extraction-prompt.md](docs/extraction-prompt.md).

## Source archive

A paper can record three optional fields:

- `source_sha256` is the SHA-256 of the bytes fetched from the paper URL.
- `source_archived_at` is the UTC time of that fetch. A later run leaves this time in place when the hash still matches.
- `source_archive` is a Wayback Machine capture URL for those same bytes. The URL uses the `id_` form, which returns the original file. It is stored only when the capture hashes to `source_sha256`.

The source file itself stays out of the repo. Many sources are PDFs. Saving each copy would grow the repo by the whole file. A capture URL is a short string, and the hash says which bytes were read. The Internet Archive fetches the URL on its own, so the command checks the capture against the hash before it stores the URL. When no capture matches, the hash and the time are still stored and `source_archive` is omitted.

`data/source-archive.json` is the record. The export copies the fields onto the paper. The next export keeps them. The command does not edit GitHub issues.

```bash
python3 scripts/archive_source.py WP-0025
python3 scripts/archive_source.py WP-0025 WP-0154 WP-0582
python3 scripts/archive_source.py --batch work/archive-ids.txt
```

The batch file has one WP- id per line. A `#` starts a comment.

Run the same command again to confirm the hash. When the hash matches, the stored hash and the stored time stay as they are. When the hash differs, the command prints both hashes and leaves the stored hash in place. It does not replace a stored hash. Exit code 3 means a hash changed. Exit code 1 means a fetch failed or a WP- id is unknown.

The site files from `scripts/site_inventory.py` do not copy these fields.

## Files

- `data/whitepapers.json` is the versioned inventory. `version` is the file format. `updated` is the date the file was written. `id_registry` lists every `WP-` id, the issue that received it, and the URL it belongs to. The registry keeps an id after a paper drops out of the issue list, so the id is not given to a different URL. The second extraction list is `invariants`. Older issue headings may say `### Invariables`; the export reads that heading into the same list. `source_sha256`, `source_archived_at`, and `source_archive` are optional. They are present only after `scripts/archive_source.py` records that paper.
- `data/whitepapers.csv` is the same papers in a spreadsheet, one row per paper, keyed by `WP-` id. The three archive columns are empty until a paper is archived.
- `data/extraction-evidence.json` holds a page or section and a short quote for each extracted axiom, invariant, and principle, keyed by WP- id.
- `data/source-archive.json` holds the hash, the fetch time, and the capture URL. The export copies those fields onto the paper when the URL still matches.
- `schemas/whitepapers.schema.json` is the contract for the inventory JSON file.
- `schemas/extraction-evidence.schema.json` is the contract for the locator file.
- `schemas/source-archive.schema.json` is the contract for the archive file.
- `scripts/export_whitepapers.py` writes the JSON and CSV files.
- `scripts/sync_issues.py` reads the issues and prints counts. It does not write files and it does not edit issues.
- `scripts/validate_whitepapers.py` is the check that CI runs. `--schema-only` is the local schema, WP- id, locator, and archive check.
- `scripts/archive_source.py` fetches one paper or a batch, records the SHA-256 and the fetch time, and stores a Wayback capture when the bytes match.
- `scripts/consolidate_locators.py` copies locators from the dated evidence files into `data/extraction-evidence.json`.
- `scripts/file_issues.py` opens one batch of issues and adds them to GitHub Project 2. It resumes from `runs/<date>.json`.
- `scripts/gh_rate.py` paces GitHub writes, keeps the hourly budget, and retries rate limits. `runs/gh-write-log.json` stores the write times.
- `scripts/open_inventory_pr.py` commits the export on the current branch and opens a pull request. It does not push `master`.
- `scripts/site_inventory.py` writes the included-paper JSON files that the site serves.
- `scripts/open_site_pr.py` copies those files into `billbrietstout/ai-shared-responsibility`, commits the pages the site build stamps, and opens a pull request. It needs `SITE_REPO_TOKEN`.
- `runs/` holds the checkpoint for each weekly pass. `runs/latest.txt` names the date to resume.
- `AGENTS.md` lists the commands, the rules, and the known traps.
- `docs/extraction-handoff.md` explains how to extract Axioms, Invariants, Principles, and OpenCRE Topics from a paper into an issue.
- `scripts/requirements.txt` lists the packages the check installs.
- `data/` also holds paste files, watch lists, change logs and extraction notes from before October 31, 2026. Those files record the old sheet work. The live inventory is the issues and `data/whitepapers.json`.
- `scripts/sheet_sync.py` and `scripts/extraction.py` stop immediately. They used to read and write the sheet.

## Native arXiv discovery

The resumable arXiv collector is a read-only, bounded metadata discovery and
title/abstract screening stage. See [the arXiv discovery runbook](docs/arxiv-discovery.md)
for configuration, live acceptance tests, checkpoint resumption, review queues
and evidence limitations. The [review workflow](docs/arxiv-review.md) adds a
local, revision-aware human screening ledger and separate evidence-review queue.
It does not file issues, modify inventory, or publish
site data.

## Branch protection

The default branch in this repo is `master`. The weekly pass opens a pull request. It does not push to `master`. Protect `master` so a direct push cannot skip the check. A commit cannot turn that setting on. Set it in GitHub. If you later rename the default branch to `main`, use the same rules on `main`.

1. Open Settings, then Rules, then Rulesets. (A classic branch protection rule under Branches is the same idea.)
2. Add a ruleset that targets the default branch, `master`.
3. Require a pull request before merging.
4. Require the status check `validate-whitepapers` to pass before merging.
5. Do not allow administrators to bypass the rule, unless you have a written reason to keep a bypass.

## License

The license for this data is not set yet. This repo has no LICENSE file.

