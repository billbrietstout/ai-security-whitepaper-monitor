# Source-monitor validation and bounded pilot — 2026-12-17

## Decision

Proceed with a narrow, review-only pilot, not unattended filing. All 26 proposed catalog URLs returned the expected publisher or source page via web retrieval. That is **catalog validation**, not proof that an API, scraper, or feed works, that all content was discoverable, or that this source has passed a scheduled check. No registry status, checkpoint, issue, evidence tag, WP ID or downstream publication changes were made.

The source review is in [data/source-pilot-plan.json](../data/source-pilot-plan.json). Five endpoints were piloted, 18 are recommended next after adapter-specific validation, and three are held (USENIX SAIS pending proceedings, Black Hat until paper/talk segregation, CNCF general blog until specific project feeds). Initial cadence is weekly for threat intelligence and advisories, not daily. Proposed cadence is not an active schedule. NIST CSRC is a high-value next-stage source for PQC and secure development; narrow it to relevant topics and deduplicate baseline NIST records. Missing geographic/language coverage remains open.

## Data contract review

The registry schema is suitable for the approved **catalog inventory**, not yet sufficient to be a scheduled collector's contract. The merge correctly preserves 44 legacy endpoints, distinguishes publisher from endpoint, separates status from observed check results, and validates preservation, uniqueness and date formats.

| Finding | Severity / recommendation |
|---|---|
| URL accessibility differs from automated retrieval and coverage | High. Use per-run status (success, partial, blocked, error), exact query and adapter; never advance checkpoint for a ranked sample or partial result. |
| `method` identifies a class, not an executable adapter | High. Add a versioned per-source adapter config with actual endpoint, query, date field/edition, pagination, timeout, budget, and rate-limit settings. Do not infer executable URL from the catalog root (arXiv guide, USENIX calendar, GitHub landing page). |
| Registry mixes configuration and operational state | High for concurrency. Retain current fields for compatibility, separate mutable check state into a later append-only run log/checkpoint model; timestamps UTC with explicit offset; partial cannot advance success. |
| Unique primary URLs are tested, but alternate URLs and publisher IDs can still change or collide | Medium. Enforce stable ID and publisher lineage versus base revision; flag alias overlaps, preserve historical endpoints, never merge solely by title. |
| Existing topic tags and L1–L5 are routing hints | Medium. Introduce a stable taxonomy mapping/version only after review; avoid claiming coverage merely from broad tags. |
| Paper inventory lacks candidate stream identity and evidence detail | High before filing. Keep drafts, incidents, vulnerabilities and talks apart from papers. Later schema migration needs provenance, work/version identities, evidence basis and claim-specific validation; no change to current WP IDs. |
| Runtime metrics not yet schema-enforced | Medium. Add a run contract for timestamps, exact query, pagination, returned/unique/eligible counts, rejection reason, evidence provenance and coverage status. Source run ID cannot substitute for actual publication evidence. |

This PR implements an independent, deterministic triage step, a separate source plan, and review records. It also provides an optional native arXiv metadata adapter (offline fixture-tested; live API access not verified during this run). It does **not** alter the registry schema, enable a scheduler or install other collectors. This boundary prevents premature changes to the accepted data contract. The review flags are implementation requirements for subsequent connector work.

## Pilot protocol

- 5 endpoints, 6 targeted web searches, each returning 5 ranked search results; 2 follow-up checks resolved current Internet-Draft versions, 1 deliberately chosen positive duplicate control was added. 33 total records. The USENIX 2026 sample is a separate retrospective recall probe, not within the 90-day window.
- Recent cohort: 2026-09-18 through 2026-12-17 inclusive (a 90-day lookback). Titles, URLs, dates, assessment, query IDs and source IDs are recorded in [the input](../runs/2026-12-17-source-pilot-input.json).
- No direct arXiv API or complete proceedings crawl was performed; web-retrieval results were ranked and bounded, so coverage is partial. No automated source checkpoints advanced. No full papers reviewed end-to-end; one targeted methods/limitations spot-check and two unviewable HTML attempts recorded.
- Reconciliation against the actual December 15 issue-derived export: 615 records (including closed/duplicates) and the persistent ID registry. For local processing, project the full export to the exact fields used by the script; the repository script accepts the full export directly. The script compares canonical source URLs (arXiv versions, IETF families, GHSA identity, known marketing query params) and normalized exact titles. Title matches require manual review; no automatic deduplication or filing. DOI/author fuzzy matching and CVE aliases across different sources are follow-up work.

## Discovery yield

| Endpoint | Records screened | Paper review candidates | Non-paper evidence candidates | Other dispositions |
|---|---:|---:|---:|---|
| arXiv | 10 | 6 | 0 | 4 outside window |
| USENIX Security | 6 | 4 | 0 | 1 catalog, 1 possible inventory duplicate (known positive WP-0558) |
| IETF | 7 | 0 | 3 | 3 superseded draft revisions, 1 catalog |
| Google Threat Intelligence | 5 | 0 | 3 | 2 localization duplicates |
| GitHub advisories | 5 | 0 | 2 | 3 catalog results |
| Total | 33 | 10 | 8 | 15 not advanced |

18/33 (54.5%) advanced to review; 14 recent, 4 retrospective. The control adds one deliberately chosen duplicate, so this is a sample-screening proportion, not a measured discovery precision or ecosystem recall. Candidate does not mean novel confirmed paper; no exact URL or normalized-title match found for these 18 in the export. Check alternate titles, DOI and author identities before filing, and keep non-paper evidence separate. No papers accepted or filed, no controls added, no synthesis changes.

## Evidence quality

| Candidate evidence classification | Count | Qualification |
|---|---:|---|
| Benchmark/formal | 6 | 5 benchmark, 1 benchmark plus formal analysis. |
| Testing deployed systems claimed | 2 | Attack or security-control evaluation against real systems, not operational mitigation effectiveness. |
| Observational study claimed | 1 | Real-world adoption data; not evidence that a mitigation works. |
| Not assessed beyond relevance | 1 | Full-text verification required. |
| Individual Internet-Draft | 3 | Proposals, not IETF-endorsed standards. |
| Incident reports | 3 | First-party responder accounts, potential overlap across reports, not three independent incidents or replications. |
| Reviewed advisories | 2 | Distinct documented disclosures; no inference of observed exploitation. |

Operational control effectiveness established by this sample: **zero**. These are provisional, claim-specific classifications from primary publication abstracts, official draft metadata, primary reports and advisory summaries. No independent replication confirmed. Do not convert them automatically into current inventory evidence tags.

Highest-value follow-up:
- [LLM Agent Authorization Across Context Compaction](https://arxiv.org/html/2611.32194v1), sections V-A and VI: benchmark and formal work indicates provenance may be lost across compaction; authors explicitly identify production integration of the proposed gate as future work. The paper is directly relevant to agent authorization, user-intent provenance, memory, delegation and the SRF's L3/L4 boundary. Spot-check not a complete review.
- [Intent-Aware Protection for AI Agents](https://arxiv.org/abs/2611.16122): intent drift can matter even for permitted actions; review benchmark design and enforcement implications.
- [Vulnerable Models in the AI Supply Chain](https://arxiv.org/abs/2610.12893): empirical adoption and provenance claims relevant to L2/L5; HTML body not accessible in this review.
- [When Consent Outlives Context](https://arxiv.org/abs/2609.33910): persistent authority and consent scope; live-system test claims need verification, HTML body unavailable in this review.
- [GTIG November threat tracker](https://cloud.google.com/blog/topics/threat-intelligence/agentic-threat-activity-crosses-a-significant-threshold): operational threat-actor automation relates to offensive AI, SOC response latency and control adaptation; first-party threat intelligence, not effectiveness validation.
- [IETF agent identity draft](https://datatracker.ietf.org/doc/draft-pandey-agent-identity/) and [intent-token draft](https://datatracker.ietf.org/doc/draft-chen-oauth-agent-intent-token/): monitor version and standards status; keep separate from standards and tested controls.
- [MCP TypeScript](https://github.com/advisories/GHSA-6qxp-vccf-f47h) and [Python](https://github.com/advisories/GHSA-qx49-fqc8-xw99) reviewed disclosures support the need to test identity/authorization binding and verify remediation, but are not papers.

## Token expenditure and budget

Six discovery search responses totaled 67,971 characters. Compact curated input (including notes, spot-check metadata and queries) is 15,702 characters. At a **rough characters / 4** conversion, that is ~16,993 vs ~3,926 tokens of text payload (~77% smaller). These are not provider-billed token counts or observed Grok quota savings; retrieval, follow-up page review, model prompts, outputs, hidden reasoning, and inventory transfer are excluded. Actual model tokens unavailable. Full-text reading would add further cost.

The Python triage itself uses **no model calls**. It deduplicates against local JSON without presenting 615 inventory records to an LLM. Use this design for ongoing cost control:
- run collection, date filtering, normalization and comparison in deterministic code;
- cap at 5 sources, 6 searches, 35 records, 10 per source initially; split high-yield source backlogs by date rather than silently drop them;
- pass only new candidate metadata to a model, review at most three full papers per weekly pilot after approval; prioritize new evidence/contradictions over repeated guidance;
- record actual input/output tokens from the provider if available; otherwise separately record character volume, model calls and full-text reads. Do not equate token estimate with weekly usage allowance.

The machine-readable output is [here](../runs/2026-12-17-source-pilot-report.json).

## Reproduce

From repository root (no network, tokens or GitHub writes needed):

```bash
python3 -m unittest discover -s tests -p 'test_source_monitor_pilot.py' -v
python3 scripts/source_monitor_pilot.py \
  --batch runs/2026-12-17-source-pilot-input.json \
  --out /tmp/source-pilot-report.json
```

Results may change as the issue-derived export changes. Use the December 15 export for exact historical reproduction; the saved run report preserves the results against that export. For a new pilot, use the source plan, copy the batch format with a new date and exact queries, read public results, mark coverage partial if limited, then run the script. Do not automate issue creation or change source status until an adapter pilot has verified collection completeness and owner approves intake policy.

An optional native arXiv adapter is included for the next metadata-only sample. It uses the [official API](https://info.arxiv.org/help/api/user-manual.html), two HTTPS queries, five metadata records per query, an explicit 90-day submitted-date range, a 20-second timeout, and spacing between requests. It aborts on malformed or excessive responses, and creates a new output file only after both calls complete. It intentionally has no pagination or full-text review; the first call may have more hits than the returned cap. It was tested against mock Atom feeds, not the live API. On an authorized network, run:

```bash
python3 scripts/discover_arxiv_pilot.py --date 2026-12-17 \
  --contact-email YOUR_CONTACT_EMAIL --out /tmp/arxiv-pilot.json
python3 scripts/source_monitor_pilot.py --batch /tmp/arxiv-pilot.json \
  --out /tmp/arxiv-pilot-report.json
```

The email is sent only in the API User-Agent and not stored in the run. No new issue is created. Native API metadata hits still require relevance/evidence review.

## Review gates

1. Approve the five-source plan and separate evidence intake; paper candidates need full text and work identity checks.
2. Live-test the native arXiv API adapter (date-bounded metadata-only query); implement resumable pagination after checking query precision and workload. Then IETF latest-draft and GitHub advisory APIs. Add a proceedings adapter per verified edition. Do not conflate source URL validation with adapter success.
3. Run two further weekly samples and measure actual cost/latency and duplicate rate before enabling routines or daily schedules.
4. Design separate evidence schema for observed attacks and control efficacy, with provenance and explicit verification state; coordinate with synthesis and threat inventory maintainers.
