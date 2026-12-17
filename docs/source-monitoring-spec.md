# Source registry and monitoring specification (proposal v1)

## Why

The inventory has broad coverage of industry guidance but citation-only academic discovery favors work already recognized by the tracked issuers. Expand discovery independently and collect evidence candidates without confusing guidance with demonstrated security effectiveness.

## What this PR changes

- `data/sources.json` is a **proposed** machine-readable replacement for the watch list, not the paper inventory. It retains all 44 entries and their notes from `data/watch-list-full.tsv`, plus the available October 3 refresh notes, and adds 26 proposed discovery endpoints (70 total).
- Each endpoint has a stable ID. Multiple intentional collections/feeds from the same publisher share a publisher ID; do not count these as independent publishers or independent evidence. Distinct endpoints may overlap; deduplicate work across all endpoints.
- `baseline` means inherited scope; `proposed` means not approved or active; `active` means approved for a future pilot; `paused` or `retired` means no scheduled discovery. Do not remove stable IDs. Keep TSV historical and unchanged during transition.
- URL corrections use newer official catalogs where publicly reviewed. Other migrated URLs retain historical alternatives. Public catalog review means the catalog page was accessible in the review, not that an automated fetch works, papers were screened, or a monitoring pass succeeded.
- Layer and topic tags are **routing hints**, not control mappings or assertions of complete coverage; broad baseline tags require refinement during pilot. Frequency and priority are proposals rather than scheduled jobs. `on_publication` means check when proceedings are announced, with a weekly notice check; roll event-specific URLs forward when a new edition is confirmed.

No issues, WP identifiers, exported inventory, evidence tags, extraction logic, publishing workflow, or site are changed by this PR. Existing weekly pass and include rules remain authoritative until a reviewed pilot and an explicit policy change. New evidence streams produce review candidates only. Do not file CVEs, news, talks, model/system cards or incident records as whitepapers by default.

## How: staged monitoring

| Stream | Proposed cadence | Discovery |
|---|---|---|
| Baseline guidance and provider research | weekly (ATLAS monthly plus release alerts if available) | existing catalogs, official feeds and repositories |
| Academic | weekly and on proceedings publication | direct arXiv queries and conference proceedings, independent of citation chains |
| Protocol specifications | weekly or monthly | official indexes; status and versions |
| Vulnerabilities and threat intelligence | daily for designated pilot sources, weekly for others | primary disclosures, advisories and reports; candidates only |
| Operational evidence | weekly/monthly | incident database plus primary evidence; filter broad harms to security |
| Practitioner conferences | on publication | technical papers; separately flag talks |

Start with P1 sources; P2 follows after cost and yield are measured. Do not enable a daily schedule until the owner approves workload and quotas. Track missing geographic coverage separately: Japan, South Korea, China and India need a follow-up official-source audit (including native-language catalogs). Consider additional sources such as IACR, DEF CON and OECD incident reports after access and suitability checks; they are not declared verified or active here.

### Discovery and screening steps

1. Read registry and existing issue inventory (including closed duplicates/delete candidates). For each due approved endpoint, use the official feed or index first; respect robots, API limits and paywalls. Log HTTP and parsing failures rather than interpreting them as no new papers.
2. Fetch only new or revised items since the last successful checkpoint, with a seven-day overlap for delayed indexing; no checkpoint means do a bounded 90-day initial scan, then request approval for a larger backfill. Do not advance the checkpoint on partial failure. For event proceedings, use release/version and edition instead of date alone.
3. For direct arXiv discovery, use the API guide in the registry. Search relevant combinations of categories (cs.CR, cs.AI, cs.LG, cs.SE) and title/abstract terms (agent security, prompt injection, adversarial ML, poisoning, model security, delegation, tool authorization, AI supply chain, agent evaluation, model provenance, vulnerability, AI-enabled cyber defense). Use submitted/updated date constraints, paging and repository-prescribed API limits. Keep the existing one-level backward citation pass; direct searches complement it. Record exact query, dates and result count. Do not claim exhaustive coverage.
4. Normalize URL, DOI and arXiv ID (strip version for identity but retain version for evidence). Compare against open and closed issues and other candidates. Use title/author/year matching to flag likely preprint-to-proceedings duplicates for review, not automatic deletion. Keep one WP ID per existing repository rules; attach alternate provenance in screening notes. Joint publications remain one artifact.
5. Screen public source text for material AI security relevance. Reject press releases, event logistics, generic AI safety/ethics and product marketing without substantive security relevance. For proprietary standards, use only authorized public summaries; never infer inaccessible text. Draft specifications must be labeled as drafts; vendor claims are not validation.
6. Metadata first: record source ID, discovery URL, artifact title, primary URL, publication date/version, authors, DOI/arXiv ID, category, candidate disposition, decision reason, and whether a paper is accessible. Keep these in a **review log** (not yet a change to the filing queue schema). Only read full text and extract principles for candidates passing inclusion; prioritize novel principles, gaps, counterexamples and empirical evidence. Existing README include rules still govern paper filing. Use `scripts/file_issues.py` for approved paper candidates only; never create issues directly, change existing WP identity, or bypass duplicate/rate-limit safeguards.
7. Record a candidate evidence assessment separately from the existing inventory tags. Distinguish guidance/formal analysis, experiments/benchmarks, independent replication, controlled testing on a deployed system, observed production incidents, and measured operational control effectiveness. Distinguish an observed incident from proof of a mitigation. Cite the exact claim and supporting method/results. Existing evidence tags are unchanged until a later schema migration is approved.
8. Hand off new principles and contradictions to synthesis review through the existing process; the inventory export does not automatically rewrite the principles catalog.

### Monitoring state and metrics

For each endpoint log start/end UTC, status (success, partial, blocked, error), counts discovered, screened, novel, duplicate, excluded and pending, and errors. Only update `last_success_at` after full successful discovery; for a success, set `last_attempt_at` to the same completion timestamp. For other outcomes, update attempt and result but preserve the previous success. Null means unknown. Legacy `last_checked` was a reported check, not proof that all content was captured. Do not periodically commit logs containing private data or tokens; summarize the run, retain detailed checkpoints per existing conventions.

Track these weekly:
- eligible source checks attempted and completed, coverage ratio = completed / due; list failed, partial and overdue sources
- new unique candidate papers and accepted papers by stream and publisher, and source-to-paper provenance
- discovery latency (publication to first discovery), count missing dates separately
- distinct evidence types and independently sourced claims by topic and SRF layer
- new gaps, contradicted claims, limitations, and gaps with credible validation
- screening workload and token budget; defer low-value P2 backlog before dropping P1 checks.

Do not report recall against the entire research ecosystem without an independent denominator. Use sample proceedings and known papers as recall probes.

## Who and acceptance

| Role | Responsibility |
|---|---|
| Research Lead | Own source coverage, screening, evidence and weekly reports |
| Principal Site Data & Knowledge Architect | Review stable IDs, deduplication and data contract; design later evidence migration |
| Schedule | Implement approved collection adapters, checkpoints, budget and CI in a later PR |
| Librarian | Reconcile candidates with existing inventory; preserve bibliographic identity |
| Chief of Staff | Track approval, pilots, blockers and handoffs |
| Repository owner | Approve source scope, cadence and any expansion of inclusion rules; merge PRs |

Acceptance for this draft: schema valid, IDs and primary URLs unique, all legacy entries preserved, no fabricated live monitoring state, all new endpoints proposed, no changes to inventory or publication workflows. Existing CI discovers the new tests. Review the source registry and approve a bounded P1 pilot before modifying discovery execution. Test with recent known papers, including the USENIX 2026 papers in the discussion; report missed and duplicate candidates. Subsequent PRs should implement adapters, tracking/checkpoints and (separately) evidence classification and inclusion-policy changes.
