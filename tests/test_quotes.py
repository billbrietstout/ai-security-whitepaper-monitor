#!/usr/bin/env python3
"""Tests for exact quotes and the archived-text check."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_quotes  # noqa: E402
import consolidate_locators  # noqa: E402
import quote_text  # noqa: E402
import validate_whitepapers  # noqa: E402


PAGE = (
    "Other material comes first.\n\n"
    "Tool implementations should not rely on the LLM to perform security-critical "
    "operations, validate inputs, or enforce constraints. Later sentences stay here."
)


def pdf_doc(pages: list[str]) -> quote_text.SourceDoc:
    prepared = [quote_text.prepare(page) for page in pages]
    return quote_text.SourceDoc("pdf", prepared, "\n\n".join(prepared), quote_text.content_paragraphs("\n\n".join(prepared)))


def html_doc(html: str) -> quote_text.SourceDoc:
    text = quote_text.html_to_text(html)
    return quote_text.SourceDoc("html", [], text, quote_text.content_paragraphs(text))


class NormalizationTests(unittest.TestCase):
    def test_whitespace_and_line_break_hyphens_match(self):
        source = "The control plane is integrity-\nprotected with an HMAC."
        self.assertTrue(quote_text.quote_in_text("integrity-protected with an HMAC.", source))
        self.assertTrue(quote_text.quote_in_text("integrityprotected with an HMAC.", source))
        self.assertTrue(
            quote_text.quote_in_text(
                "Tool implementations should not rely on the LLM.",
                "Tool implementations   should not\nrely on the LLM.",
            )
        )

    def test_a_different_sentence_does_not_match(self):
        self.assertFalse(
            quote_text.quote_in_text("This sentence was never written in the source.", PAGE)
        )


class PickerTests(unittest.TestCase):
    def test_copies_the_source_sentence(self):
        doc = pdf_doc([PAGE])
        claim = (
            "Tool implementations do not rely on the LLM to perform security-critical "
            "operations, validate inputs, or enforce constraints."
        )
        decision = quote_text.decide(claim, "p. 1", doc, "matched")
        self.assertTrue(decision.quote.startswith("Tool implementations should not rely on the LLM"))
        self.assertIn("security-critical operations", decision.quote)
        self.assertEqual(decision.status, "")
        self.assertTrue(quote_text.quote_in_text(decision.quote, PAGE))
        self.assertLessEqual(len(decision.quote), 400)

    def test_a_different_page_is_a_note_and_the_quote_stays_empty(self):
        other = (
            "Servers must reconcile them against the principal authenticated by the access token "
            "and must treat a mismatch as a security-relevant failure rather than resolving it "
            "in favor of the claim."
        )
        doc = pdf_doc(["This page discusses logging and network diagrams only.", other])
        claim = (
            "Servers reconcile identity claims against the authenticated principal and treat a "
            "mismatch as a security failure, never resolving it in favor of the claim."
        )
        decision = quote_text.decide(claim, "p. 1", doc, "matched")
        self.assertEqual(decision.quote, "")
        self.assertEqual(decision.status, "proposed_page")
        self.assertEqual(decision.note, "proposed page: p. 2")

    def test_each_claim_keeps_its_own_quote(self):
        html = """
        <article>
          <h2>SAF Tactics</h2>
          <p>Tool poisoning hides malicious instructions inside a tool description that the model later obeys.</p>
          <h2>Consent fatigue</h2>
          <p>Repeated approval prompts train a person to accept a dangerous tool call without reading it.</p>
        </article>
        """
        doc = html_doc(html)
        first = quote_text.decide(
            "Tool poisoning hides malicious instructions inside a tool description.",
            "README.md, SAF Tactics",
            doc,
            "html",
        )
        second = quote_text.decide(
            "Repeated approval prompts train a person to accept a dangerous tool call.",
            "README.md, Consent fatigue",
            doc,
            "html",
        )
        self.assertIn("tool description", first.quote)
        self.assertIn("approval prompts", second.quote)
        self.assertNotEqual(first.quote, second.quote)

    def test_a_paragraph_quote_stays_inside_that_paragraph(self):
        html = """
        <main>
          <p>RBAC is solving yesterday's identity problem while autonomous systems are making decisions with access they already have.</p>
          <p>A 2026 industry survey found that while 90 percent of organizations claimed visibility into their AI footprint, 59 percent admitted shadow AI was operating outside governance.</p>
        </main>
        """
        doc = html_doc(html)
        claim = "A 2026 survey found 90 percent of organizations claimed visibility while 59 percent admitted shadow AI ran outside governance."
        decision = quote_text.decide(claim, "paragraph 1", doc, "html")
        self.assertEqual(decision.quote, "")
        self.assertIn("proposed paragraph: 2", decision.note)

    def test_a_hash_mismatch_does_not_copy_a_pdf_sentence(self):
        doc = pdf_doc([PAGE])
        decision = quote_text.decide("Tool implementations do not rely on the LLM.", "p. 1", doc, "unmatched")
        self.assertEqual(decision.quote, "")
        self.assertEqual(decision.note, "downloaded file hash does not match the archived hash")

    def test_html_region_skips_the_navigation(self):
        html = """
        <nav><p>Skip this navigation sentence about unrelated product tours and menus.</p></nav>
        <div class="markdown-body">
          <h2>SAF Tactics</h2>
          <p>Tool poisoning hides malicious instructions inside a tool description that the model later obeys.</p>
        </div>
        """
        doc = html_doc(html)
        self.assertNotIn("navigation sentence", doc.text)
        self.assertIn("Tool poisoning", doc.text)


class CheckTests(unittest.TestCase):
    def test_a_quote_must_appear_in_the_extracted_text(self):
        evidence = {
            "papers": {
                "WP-0001": {
                    "axioms": [
                        {
                            "bullet": None,
                            "text": "A claim.",
                            "locator": "p. 1",
                            "quote": "Tool implementations should not rely on the LLM to perform security-critical operations, validate inputs, or enforce constraints.",
                        }
                    ],
                    "invariants": [],
                    "principles": [],
                }
            }
        }
        archive = {"papers": {"WP-0001": {"url": "https://example.org/a.pdf", "source_sha256": "abc"}}}

        def fetch(url):
            self.assertEqual(url, "https://example.org/a.pdf")
            return b"<html><p>" + PAGE.encode() + b"</p></html>"

        problems = check_quotes.quote_problems(evidence, archive, fetch)
        self.assertEqual(problems, [])

        evidence["papers"]["WP-0001"]["axioms"][0]["quote"] = "A sentence that is not in the document at all."
        problems = check_quotes.quote_problems(evidence, archive, fetch)
        self.assertTrue(any("not in the archived text" in problem for problem in problems))

    def test_a_pdf_hash_mismatch_fails_before_reading(self):
        evidence = {
            "papers": {
                "WP-0001": {
                    "axioms": [{"bullet": None, "text": "A claim.", "locator": "p. 1", "quote": "Hello there."}],
                    "invariants": [],
                    "principles": [],
                }
            }
        }
        archive = {"papers": {"WP-0001": {"url": "https://example.org/a.pdf", "source_sha256": "0" * 64}}}

        def fetch(url):
            return b"%PDF-1.7 not really"

        problems = check_quotes.quote_problems(evidence, archive, fetch)
        self.assertTrue(any("PDF hash does not match" in problem for problem in problems))

    def test_filled_quote_cannot_also_carry_a_status(self):
        document = {
            "papers": [{"wp_id": "WP-0001", "axioms": [], "invariants": [], "principles": []}],
            "id_registry": [{"wp_id": "WP-0001", "url": "https://example.org/a"}],
        }
        evidence = {
            "version": 1,
            "description": "Test locators.",
            "papers": {
                "WP-0001": {
                    "axioms": [
                        {
                            "bullet": None,
                            "text": "A claim.",
                            "locator": "p. 1",
                            "quote": "Exact words.",
                            "quote_status": "not_found_at_locator",
                        }
                    ],
                    "invariants": [],
                    "principles": [],
                }
            },
        }
        problems = validate_whitepapers.check_extraction_evidence(document, evidence)
        self.assertTrue(any("quote_status on a filled quote" in problem for problem in problems))


class MergeTests(unittest.TestCase):
    def test_an_empty_quote_keeps_its_note(self):
        generated, _counts = consolidate_locators.consolidate(
            {
                "papers": [
                    {
                        "wp_id": "WP-0001",
                        "url": "https://example.org/a",
                        "axioms": ["Alpha"],
                        "invariants": [],
                        "principles": [],
                    }
                ]
            },
            [
                (
                    "data/sample.json",
                    [
                        {
                            "link": "https://example.org/a",
                            "axioms": [{"text": "Alpha", "ref": "p. 1"}],
                            "invariables": [],
                            "principles": [],
                        }
                    ],
                )
            ],
        )
        existing = json.loads(json.dumps(generated))
        claim = existing["papers"]["WP-0001"]["axioms"][0]
        claim["quote"] = ""
        claim["quote_status"] = "not_found_at_locator"
        claim["quote_note"] = "no supporting sentence at the recorded locator"
        merged = consolidate_locators.merge_kept(generated, existing)
        kept = merged["papers"]["WP-0001"]["axioms"][0]
        self.assertEqual(kept["quote"], "")
        self.assertEqual(kept["quote_status"], "not_found_at_locator")
        self.assertEqual(kept["quote_note"], "no supporting sentence at the recorded locator")


if __name__ == "__main__":
    unittest.main()
