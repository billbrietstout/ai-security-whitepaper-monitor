#!/usr/bin/env python3
"""Tests for the site inventory publish path list."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import open_site_pr  # noqa: E402


# These four entries are the paths this publish writes from PUBLISHED_PATHS
# in billbrietstout/ai-shared-responsibility scripts/monitor_sync_pr.py.
# The proposal reports in that tuple stay out of this publish.
MIRRORED_PUBLISHED_PATHS = (
    "build/fixtures/whitepapers.json",
    "data/whitepaper-inventory.slim.json",
    "agentic-ai-security/index.html",
    "assess/whitepaper-assessment/index.html",
)

GENERATOR = """\
from pathlib import Path
root = Path.cwd()
slim = root / "data" / "whitepaper-inventory.slim.json"
slim.parent.mkdir(parents=True, exist_ok=True)
slim.write_text('{"count": 9}\\n', encoding="utf-8")
for rel in (
    "agentic-ai-security/index.html",
    "assess/whitepaper-assessment/index.html",
):
    path = root / rel
    if not path.is_file():
        continue
    path.write_text(path.read_text(encoding="utf-8").replace("COUNT", "9"), encoding="utf-8")
"""


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )


def git_ok(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    result = git(repo, *args)
    if result.returncode != 0:
        raise AssertionError((result.stderr or result.stdout or "").strip())
    return result


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def init_repo(repo: Path) -> None:
    repo.mkdir(parents=True)
    git_ok(repo, "init")
    git_ok(repo, "config", "user.name", "Test")
    git_ok(repo, "config", "user.email", "test@example.com")


def porcelain_paths(text: str) -> set[str]:
    paths = set()
    for line in text.splitlines():
        if len(line) < 4:
            continue
        body = line[3:]
        if " -> " in body:
            body = body.split(" -> ", 1)[1]
        paths.add(body)
    return paths


def seed_site(repo: Path, *, assessment_page: bool = True) -> None:
    write(repo, "data/whitepapers.json", '{"count": 1}\n')
    write(repo, "data/whitepapers.slim.json", '{"count": 1}\n')
    write(
        repo,
        "data/index.json",
        json.dumps(
            {
                "updated": "2026-11-01",
                "files": [
                    {"file": "whitepapers.json", "record_count": 1},
                    {"file": "whitepapers.slim.json", "record_count": 1},
                ],
            },
            indent=1,
        )
        + "\n",
    )
    write(repo, "build/fixtures/whitepapers.json", '{"updated": "old"}\n')
    write(repo, "data/whitepaper-inventory.slim.json", '{"count": 1}\n')
    write(repo, "agentic-ai-security/index.html", "<p>COUNT</p>\n")
    if assessment_page:
        write(repo, "assess/whitepaper-assessment/index.html", "<p>COUNT</p>\n")
    write(repo, "data/ai-agentic-principles.json", '{"count": 1}\n')
    write(repo, "build/generate_whitepaper_inventory.py", GENERATOR)
    git_ok(repo, "add", "-A")
    git_ok(repo, "commit", "-m", "base")


def built_inventory(directory: Path) -> None:
    write(
        directory,
        "whitepapers.json",
        json.dumps({"updated": "2026-12-08", "count": 2, "extracted_count": 1}) + "\n",
    )
    write(directory, "whitepapers.slim.json", '{"count": 2}\n')


class PublishedPathTests(unittest.TestCase):
    def test_site_paths_include_the_pages_the_build_writes(self):
        for rel in MIRRORED_PUBLISHED_PATHS:
            self.assertIn(rel, open_site_pr.SITE_PATHS)
        self.assertEqual(
            open_site_pr.SITE_PATHS[-4:],
            MIRRORED_PUBLISHED_PATHS,
        )
        blocked = {
            "reports/whitepapers-changes.json",
            "reports/principles-diff.md",
            "reports/ai-agentic-principles.candidate.json",
            "reports/ai-agentic-principles.slim.candidate.json",
            "data/ai-agentic-principles.json",
            "data/ai-agentic-principles.slim.json",
            "data/security-principles.json",
        }
        self.assertTrue(blocked.isdisjoint(open_site_pr.SITE_PATHS))

    def test_status_and_commit_share_the_stamped_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "site"
            built = root / "built"
            monitor = root / "monitor.json"
            init_repo(work)
            seed_site(work)
            built.mkdir()
            built_inventory(built)
            monitor.write_text('{"updated": "new"}\n', encoding="utf-8")
            # A catalog edit must stay out of the inventory commit.
            write(work, "data/ai-agentic-principles.json", '{"count": 99}\n')
            git_ok(work, "add", "--", "data/ai-agentic-principles.json")

            full = open_site_pr.apply_inventory(work, built, monitor)
            self.assertEqual(full["count"], 2)
            status = open_site_pr.published_status(work)
            self.assertEqual(status.returncode, 0, status.stderr)
            changed = porcelain_paths(status.stdout)
            self.assertIn("agentic-ai-security/index.html", changed)
            self.assertIn("assess/whitepaper-assessment/index.html", changed)
            self.assertIn("data/whitepaper-inventory.slim.json", changed)
            self.assertNotIn("data/ai-agentic-principles.json", changed)

            staged = open_site_pr.stage_published(work)
            self.assertEqual(staged.returncode, 0, staged.stderr)
            commit = open_site_pr.commit_published(work, "Update the inventory")
            self.assertEqual(commit.returncode, 0, commit.stderr)
            names = git_ok(work, "show", "--name-only", "--format=", "HEAD").stdout.splitlines()
            self.assertIn("agentic-ai-security/index.html", names)
            self.assertIn("assess/whitepaper-assessment/index.html", names)
            self.assertIn("data/whitepaper-inventory.slim.json", names)
            self.assertNotIn("data/ai-agentic-principles.json", names)
            self.assertEqual(
                (work / "agentic-ai-security" / "index.html").read_text(encoding="utf-8"),
                "<p>9</p>\n",
            )
            self.assertEqual(
                (work / "assess" / "whitepaper-assessment" / "index.html").read_text(encoding="utf-8"),
                "<p>9</p>\n",
            )
            pending = git_ok(work, "diff", "HEAD", "--name-only").stdout
            self.assertIn("data/ai-agentic-principles.json", pending)
            self.assertNotIn("agentic-ai-security/index.html", pending)

    def test_a_missing_page_does_not_block_the_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "site"
            built = root / "built"
            monitor = root / "monitor.json"
            init_repo(work)
            seed_site(work, assessment_page=False)
            built.mkdir()
            built_inventory(built)
            monitor.write_text('{"updated": "new"}\n', encoding="utf-8")
            open_site_pr.apply_inventory(work, built, monitor)
            commit = open_site_pr.commit_published(work, "Update the inventory")
            self.assertEqual(commit.returncode, 0, commit.stderr)
            names = git_ok(work, "show", "--name-only", "--format=", "HEAD").stdout.splitlines()
            self.assertIn("agentic-ai-security/index.html", names)
            self.assertNotIn("assess/whitepaper-assessment/index.html", names)

    def test_an_unchanged_inventory_has_an_empty_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "site"
            built = root / "built"
            monitor = root / "monitor.json"
            init_repo(work)
            seed_site(work)
            built.mkdir()
            built_inventory(built)
            monitor.write_text('{"updated": "new"}\n', encoding="utf-8")
            open_site_pr.apply_inventory(work, built, monitor)
            first = open_site_pr.commit_published(work, "Update the inventory")
            self.assertEqual(first.returncode, 0, first.stderr)
            open_site_pr.apply_inventory(work, built, monitor)
            status = open_site_pr.published_status(work)
            self.assertEqual(status.returncode, 0, status.stderr)
            self.assertEqual(status.stdout.strip(), "")

    def test_a_failed_site_build_hides_the_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "site"
            built = root / "built"
            monitor = root / "monitor.json"
            init_repo(work)
            seed_site(work)
            write(
                work,
                "build/generate_whitepaper_inventory.py",
                "import sys\nprint('leaked secret-token-value', file=sys.stderr)\nsys.exit(1)\n",
            )
            built.mkdir()
            built_inventory(built)
            monitor.write_text('{"updated": "new"}\n', encoding="utf-8")
            with self.assertRaises(SystemExit) as caught:
                open_site_pr.apply_inventory(
                    work,
                    built,
                    monitor,
                    secrets=["secret-token-value"],
                )
            message = str(caught.exception)
            self.assertIn("The site inventory build failed.", message)
            self.assertNotIn("secret-token-value", message)
            self.assertIn("[redacted]", message)

    def test_pull_request_body_names_the_stamped_pages(self):
        body = open_site_pr.pull_request_body(
            {"count": 515, "extracted_count": 152}
        )
        self.assertIn("/agentic-ai-security/index.html", body)
        self.assertIn("/assess/whitepaper-assessment/index.html", body)
        self.assertIn("/data/whitepaper-inventory.slim.json", body)
        self.assertIn("515 included papers, 152 with extraction.", body)
        self.assertIn("not a principle-catalog change", body)
        self.assertNotIn("\u2014", body)


if __name__ == "__main__":
    unittest.main()
