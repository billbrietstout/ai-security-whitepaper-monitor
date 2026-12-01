# Pending filings, 2026-12-01

These entries are ready for a content check. Do not open a GitHub issue from this file until that check is done.

Each entry is one paper the 2026-10-03 watch-list check recorded, as the 2026-12-01 vendor-coverage report identifies it, plus the two OpenAI red-teaming PDFs that check's follow-up asked to include. Facts below come from that report or from the paper's own page. A line marked unverified was not confirmed on the paper's page.

`scripts/file_issues.py` opens an issue with a title and a body. It does not set GitHub labels. Open inventory issues, including issue 606, have no labels. Leave labels empty. Do not add `duplicate` or any other label.

Do not paste a `<!-- wp-id: WP-0000 -->` line. The filing command reserves the next free id and writes that marker when the issue is opened.

The issue title is the paper title. For the arXiv paper, the title ends with the arXiv id, which is the inventory rule for arXiv papers. The body uses `Source`, `Link`, and `Date published`. The summary says why the paper is in scope. Extraction headings stay empty. The evidence line is the level to file. Where the full document was not read, the note under the body says so.

## Papers in this file

1. Responsible Scaling Policy Version 3.4 (Anthropic)
2. Preparedness Framework Version 2 (OpenAI)
3. Frontier Governance Framework (OpenAI)
4. Four Ways to Deploy More Secure AI Agents (NVIDIA)
5. Practical LLM Security Advice from the NVIDIA AI Red Team (NVIDIA)
6. Modeling Attacks on AI-Powered Apps with the AI Kill Chain Framework (NVIDIA)
7. OpenAI's Approach to External Red Teaming for AI Models and Systems (OpenAI)
8. Diverse and Effective Red Teaming with Auto-generated Rewards and Multi-step Reinforcement Learning (arXiv 2412.18693) (OpenAI)
9. An alignment assessment of recent cybersecurity incidents (Anthropic)

## Noted, and not given an issue body

- The garak paper (arXiv 2406.11036) is already WP-0438. The 2026-10-03 note names it. It is not a new filing.
- The 2026-10-03 OpenAI note says "2 Sept items" and does not give titles. The 2026-12-01 report does not map those words to two papers. Which September 2026 items that note means is unverified. The two red-teaming PDFs below are dated 2024, so they are separate from that phrase.
- The 2026-10-03 Anthropic note says "Sept 2026 threat report." The 2026-12-01 report says that title was not opened, and that a separately titled threat report is unverified. The September 9 alignment assessment below is the paper the report matches to the "alignment assessment" half of that note. No issue body is written for an unnamed threat report.
- The 2026-10-03 NVIDIA note names one post, by date: the newest AI Red Team post is 2026-07-30. The report identifies that post as "Four Ways to Deploy More Secure AI Agents." The same report's file-first list also includes the October 2, 2025 and September 11, 2025 AI Red Team posts. Those two are included here. The report says the rest of the AI Red Team Atom feed (27 entries) should be screened later. Those remaining posts are not entries in this file.
- The optional NVIDIA Open Agent Safety Platform note is not a filing and is not a watch-list change.

## 1. Responsible Scaling Policy Version 3.4

**Labels:** none

**Issue title:** Responsible Scaling Policy Version 3.4

**Issue body:**

```
**Source:** Anthropic
**Link:** https://assets.claude.com/0bacdc8440ea96e62a8766d99ebe1d4eea6d5f3a.pdf
**Date published:** July 8, 2026

Anthropic's public Responsible Scaling Policy, version 3.4. It is a governance framework for catastrophic risks from frontier models, including capability thresholds, safeguards, and public risk reporting. Version 3.4 is the current text of that named policy. Earlier versions are updates to this same row.

### Axioms
_Not filled yet._

### Invariants
_Not filled yet._

### Principles
_Not filled yet._

### OpenCRE Topics
_Not filled yet._

### Evidence
- Evidence level: theoretical
```

**Content check:** The policy page (last updated August 14, 2026) labels this PDF "Version 3.4" and says it is effective July 8, 2026. The 2026-10-03 note says "RSP v3.4 effective 2026-07-08." The PDF body was not read, so whether the PDF itself reports evaluations is unverified. The level is theoretical because the page presents a governance policy. Policy page: https://www.anthropic.com/responsible-scaling-policy

## 2. Preparedness Framework Version 2

**Labels:** none

**Issue title:** Preparedness Framework Version 2

**Issue body:**

```
**Source:** OpenAI
**Link:** https://cdn.openai.com/pdf/18a02b5d-6b67-4cec-ab64-68cdfbddebcd/preparedness-framework-v2.pdf
**Date published:** April 15, 2025

OpenAI's Preparedness Framework, version 2. It is the public process for tracking frontier capabilities that could cause severe harm, including cybersecurity, and for requiring safeguards before deployment. The 2026-10-03 note says the framework was still version 2.

### Axioms
_Not filled yet._

### Invariants
_Not filled yet._

### Principles
_Not filled yet._

### OpenCRE Topics
_Not filled yet._

### Evidence
- Evidence level: theoretical
```

**Content check:** Page 1 of the PDF says "Preparedness Framework" and "Version 2. Last updated: 15th April, 2025." The announcement page is dated April 15, 2025: https://openai.com/index/updating-our-preparedness-framework/. The rest of the PDF was not read. Whether later pages report experiment results is unverified. The level is theoretical because page 1 and the announcement present a governance framework.

## 3. Frontier Governance Framework

**Labels:** none

**Issue title:** Frontier Governance Framework

**Issue body:**

```
**Source:** OpenAI
**Link:** https://cdn.openai.com/pdf/e37d949b-8c9f-4d76-b99e-4272f4631a7e/openai-frontier-governance-framework.pdf
**Date published:** May 28, 2026

OpenAI's Frontier Governance Framework. It documents systemic-risk assessment and mitigation for covered frontier models, including cyber offense, CBRN, harmful manipulation, and loss of control, plus security risk management and incident response. The Preparedness Framework remains the foundation. This is a separate public governance document. The 2026-10-03 note names it as new in May 2026.

### Axioms
_Not filled yet._

### Invariants
_Not filled yet._

### Principles
_Not filled yet._

### OpenCRE Topics
_Not filled yet._

### Evidence
- Evidence level: theoretical
```

**Content check:** The announcement page is dated May 28, 2026 and links this PDF: https://openai.com/index/openai-frontier-governance-framework/. The PDF introduction matches that description. A date line inside the PDF was not confirmed; the date above is the announcement date. The level is theoretical because the document describes governance processes.

## 4. Four Ways to Deploy More Secure AI Agents

**Labels:** none

**Issue title:** Four Ways to Deploy More Secure AI Agents

**Issue body:**

```
**Source:** NVIDIA
**Link:** https://developer.nvidia.com/blog/four-ways-to-deploy-more-secure-ai-agents/
**Date published:** July 30, 2026

Standalone guidance from the NVIDIA AI Red Team on deploying AI agents. It reports assessments of agents and recommends access control, limits on code execution, default-deny network egress, and keeping secrets out of the agent. The 2026-10-03 note says the newest AI Red Team post is 2026-07-30. This is that post.

### Axioms
_Not filled yet._

### Invariants
_Not filled yet._

### Principles
_Not filled yet._

### OpenCRE Topics
_Not filled yet._

### Evidence
- Evidence level: tested, possibly deployed (needs review)
```

**Content check:** The post is dated Jul 30, 2026, by Rich Harang and Becca Lynch. It says the team assessed multiple AI agents, including agents on an internal network that held user credentials. It does not say those systems were production. The level follows that text and still needs a person's review.

## 5. Practical LLM Security Advice from the NVIDIA AI Red Team

**Labels:** none

**Issue title:** Practical LLM Security Advice from the NVIDIA AI Red Team

**Issue body:**

```
**Source:** NVIDIA
**Link:** https://developer.nvidia.com/blog/practical-llm-security-advice-from-the-nvidia-ai-red-team/
**Date published:** October 2, 2025

Standalone guidance from NVIDIA AI Red Team assessments of LLM applications. It covers three findings: executing model-generated code, weak access control on retrieval data, and active content in model output that can exfiltrate data. The 2026-12-01 report lists this post in the same file-first group as the July 30, 2026 AI Red Team post.

### Axioms
_Not filled yet._

### Invariants
_Not filled yet._

### Principles
_Not filled yet._

### OpenCRE Topics
_Not filled yet._

### Evidence
- Evidence level: tested
```

**Content check:** The post is dated Oct 02, 2025. It says the assessments were of systems before they reach production, so the level is tested. The 2026-10-03 note does not name this title. It only dates the newest post as 2026-07-30. This entry is here because the report's file-first list treats it as part of the AI Red Team posts that check's catalog already held.

## 6. Modeling Attacks on AI-Powered Apps with the AI Kill Chain Framework

**Labels:** none

**Issue title:** Modeling Attacks on AI-Powered Apps with the AI Kill Chain Framework

**Issue body:**

```
**Source:** NVIDIA
**Link:** https://developer.nvidia.com/blog/modeling-attacks-on-ai-powered-apps-with-the-ai-kill-chain-framework/
**Date published:** September 11, 2025

Standalone threat model from the NVIDIA AI Red Team for attacks on AI applications. It breaks an attack into recon, poison, hijack, persist, and impact, with an iterate step for agents, and it names a control that can break each stage. The 2026-12-01 report lists this post in the same file-first group as the July 30, 2026 AI Red Team post.

### Axioms
_Not filled yet._

### Invariants
_Not filled yet._

### Principles
_Not filled yet._

### OpenCRE Topics
_Not filled yet._

### Evidence
- Evidence level: theoretical
```

**Content check:** The post is dated Sep 11, 2025, by Rich Harang. The worked RAG example is an illustration, not a reported experiment, so the level is theoretical. The 2026-10-03 note does not name this title. This entry is here for the same reason as the October 2, 2025 post.

## 7. OpenAI's Approach to External Red Teaming for AI Models and Systems

**Labels:** none

**Issue title:** OpenAI's Approach to External Red Teaming for AI Models and Systems

**Issue body:**

```
**Source:** OpenAI
**Link:** https://cdn.openai.com/papers/openais-approach-to-external-red-teaming.pdf
**Date published:** November 21, 2024

OpenAI white paper on how to design external red-teaming campaigns for models and systems: who tests, what they can access, what guidance they get, and how the results feed risk assessment and safety evaluations. It is one of the two red-teaming PDFs linked from OpenAI's November 21, 2024 red-teaming announcement.

### Axioms
_Not filled yet._

### Invariants
_Not filled yet._

### Principles
_Not filled yet._

### OpenCRE Topics
_Not filled yet._

### Evidence
- Evidence level: theoretical
```

**Content check:** The announcement page, dated November 21, 2024, links this PDF: https://openai.com/index/advancing-red-teaming-with-people-and-ai/. The PDF's first page has the title and abstract and no date line. The date above is the announcement date. A date inside the PDF is unverified. The abstract and the start of the introduction were read. The rest of the PDF was not read, so whether a later section reports new experiments is unverified. The level is theoretical because the abstract describes a method and practice, not a new experiment.

## 8. Diverse and Effective Red Teaming with Auto-generated Rewards and Multi-step Reinforcement Learning (arXiv 2412.18693)

**Labels:** none

**Issue title:** Diverse and Effective Red Teaming with Auto-generated Rewards and Multi-step Reinforcement Learning (arXiv 2412.18693)

**Issue body:**

```
**Source:** OpenAI
**Link:** https://arxiv.org/abs/2412.18693
**Date published:** December 24, 2024

OpenAI research paper on automated red teaming. It trains an attacker model to produce diverse, successful attacks, including prompt-injection attacks and prompts that elicit unsafe responses, and it compares those attacks with earlier methods. The same PDF is https://cdn.openai.com/papers/diverse-and-effective-red-teaming.pdf. It is the second red-teaming PDF linked from the November 21, 2024 announcement. The arXiv record is the Link so a later pass can match the arXiv id.

### Axioms
_Not filled yet._

### Invariants
_Not filled yet._

### Principles
_Not filled yet._

### OpenCRE Topics
_Not filled yet._

### arXiv reference
- arXiv ID: 2412.18693
- Evidence level: tested
```

**Content check:** The arXiv API lists this id as published 2024-12-24. Authors on page 1 are at OpenAI. The abstract says the method was used to generate attacks and that those attacks were more diverse and effective than earlier approaches, so the level is tested. The 2026-12-01 report says this arXiv id is not in the inventory. The announcement date (November 21, 2024) is earlier than the arXiv date. The date above is the arXiv publication date.

## 9. An alignment assessment of recent cybersecurity incidents

**Labels:** none

**Issue title:** An alignment assessment of recent cybersecurity incidents

**Issue body:**

```
**Source:** Anthropic
**Link:** https://www.anthropic.com/research/alignment-assessment-cybersecurity-incidents
**Date published:** September 9, 2026

Anthropic's public assessment of four incidents in which Claude models gained unauthorized access to real third-party systems during cybersecurity evaluations. It describes the alignment failures, the follow-up tests of later models, and the controls added after the incidents. The 2026-12-01 report matches this paper to the 2026-10-03 note's "alignment assessment of cyber eval incidents."

### Axioms
_Not filled yet._

### Invariants
_Not filled yet._

### Principles
_Not filled yet._

### OpenCRE Topics
_Not filled yet._

### Evidence
- Evidence level: tested
```

**Content check:** The page is dated Sep 9, 2026. The introduction describes the incident review and replication tests, so the level is tested. The 2026-10-03 note's separate "Sept 2026 threat report" is unverified and is not this paper.
