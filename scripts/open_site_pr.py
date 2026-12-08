#!/usr/bin/env python3
"""Open a pull request on the site repo with the included-paper inventory.

The token must be able to push a branch and open a pull request on
billbrietstout/ai-shared-responsibility. The script reads SITE_REPO_TOKEN,
GITHUB_TOKEN, or GH_TOKEN. It does not print those values.

    python3 scripts/site_inventory.py --out /tmp/site-inventory
    python3 scripts/open_site_pr.py --from /tmp/site-inventory

It copies the included-paper files into the site checkout, runs
build/generate_whitepaper_inventory.py there, and commits the data files
plus the HTML pages that build stamps. It does not force-push. It does
not merge the pull request.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SITE_REPO = "billbrietstout/ai-shared-responsibility"
DEFAULT_BASE = "develop"
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898283+github-actions[bot]@users.noreply.github.com"
URL_CREDENTIALS = re.compile(r"(https?://)[^/@\s]+@")

# One list for the change check and the commit.
# The fixture, the slim inventory, and the two HTML pages follow
# PUBLISHED_PATHS in billbrietstout/ai-shared-responsibility
# scripts/monitor_sync_pr.py, in that same order. That tuple also names
# proposal reports under reports/. This publish does not write those
# reports. build/generate_whitepaper_inventory.py writes the slim inventory
# and stamps the two HTML pages. The site checks validate-principles and
# verify compare those pages with a fresh run of the build.
SITE_PATHS = (
    "data/whitepapers.json",
    "data/whitepapers.slim.json",
    "data/index.json",
    "build/fixtures/whitepapers.json",
    "data/whitepaper-inventory.slim.json",
    "agentic-ai-security/index.html",
    "assess/whitepaper-assessment/index.html",
)

sys.path.insert(0, str(ROOT / "scripts"))
import gh_rate  # noqa: E402
import site_inventory  # noqa: E402


def token() -> str:
    value = (
        os.environ.get("SITE_REPO_TOKEN")
        or os.environ.get("GITHUB_TOKEN")
        or os.environ.get("GH_TOKEN")
        or ""
    ).strip()
    if not value:
        raise SystemExit(
            "Set SITE_REPO_TOKEN, GITHUB_TOKEN, or GH_TOKEN with permission "
            "to open a pull request on the site repository."
        )
    return value


def git_error(result: subprocess.CompletedProcess[str], secrets: list[str]) -> str:
    """Return git's stderr with tokens and URL credentials removed."""
    text = (result.stderr or result.stdout or "").strip()
    text = gh_rate.redact(text, [value for value in secrets if value])
    text = URL_CREDENTIALS.sub(r"\1***@", text)
    return text[-800:]


def run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True, check=False)


def present_paths(root: Path) -> list[str]:
    """Return SITE_PATHS that exist after the site build.

    The site generator skips a page that is not in the tree. A missing
    page must not make git add fail.
    """
    return [rel for rel in SITE_PATHS if (root / rel).is_file()]


def apply_inventory(
    work: Path,
    built: Path,
    monitor_export: Path,
    secrets: list[str] | None = None,
) -> dict:
    """Copy the inventory into a site checkout and run the site build."""
    full_path = built / "whitepapers.json"
    slim_path = built / "whitepapers.slim.json"
    if not full_path.is_file() or not slim_path.is_file():
        raise SystemExit("Missing whitepapers.json or whitepapers.slim.json in --from")
    full = json.loads(full_path.read_text(encoding="utf-8"))
    dest_full = work / "data" / "whitepapers.json"
    dest_slim = work / "data" / "whitepapers.slim.json"
    dest_full.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(full_path, dest_full)
    # The site CI check (whitepapers-fixture) compares this copy with the monitor export.
    dest_fixture = work / "build" / "fixtures" / "whitepapers.json"
    dest_fixture.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(monitor_export, dest_fixture)
    # The site builds its slim inventory from the fixture and stamps the
    # HTML pages. CI fails when either result is stale.
    generator = work / "build" / "generate_whitepaper_inventory.py"
    if generator.is_file():
        built_slim = run([sys.executable, str(generator)], cwd=work)
        if built_slim.returncode != 0:
            raise SystemExit(
                "The site inventory build failed.\n" + git_error(built_slim, secrets or [])
            )
    shutil.copyfile(slim_path, dest_slim)
    site_inventory.patch_index(
        work / "data" / "index.json",
        full["count"],
        full["count"],
        full["updated"],
    )
    return full


def published_status(root: Path) -> subprocess.CompletedProcess[str]:
    paths = present_paths(root)
    if not paths:
        return subprocess.CompletedProcess(args=["git", "status"], returncode=0, stdout="", stderr="")
    return run(["git", "status", "--porcelain", "--", *paths], cwd=root)


def stage_published(root: Path) -> subprocess.CompletedProcess[str]:
    paths = present_paths(root)
    if not paths:
        return subprocess.CompletedProcess(args=["git", "add"], returncode=0, stdout="", stderr="")
    return run(["git", "add", "--", *paths], cwd=root)


def commit_published(root: Path, message: str) -> subprocess.CompletedProcess[str]:
    paths = present_paths(root)
    if not paths:
        raise SystemExit("No site inventory paths to commit.")
    return run(["git", "commit", "-m", message, "--", *paths], cwd=root)


def pull_request_body(full: dict) -> str:
    count = full["count"]
    extracted = full.get("extracted_count", 0)
    return (
        "Copies included papers from `billbrietstout/ai-security-whitepaper-monitor` "
        "into `/data/whitepapers.json` and `/data/whitepapers.slim.json`.\n"
        "\n"
        "Refreshes `/data/whitepaper-inventory.slim.json` and the inventory "
        "counts on `/agentic-ai-security/index.html` and "
        "`/assess/whitepaper-assessment/index.html`.\n"
        "\n"
        f"Count: {count} included papers, {extracted} with extraction.\n"
        "This is an inventory, not a principle-catalog change.\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from", dest="source_dir", default="")
    parser.add_argument("--repo", default=os.environ.get("SITE_REPO", DEFAULT_SITE_REPO))
    parser.add_argument("--base", default=os.environ.get("SITE_PR_BASE", DEFAULT_BASE))
    args = parser.parse_args()

    if args.source_dir:
        built = Path(args.source_dir)
    else:
        built = Path(tempfile.mkdtemp(prefix="site-inventory-"))
        subprocess.check_call(
            [sys.executable, str(ROOT / "scripts" / "site_inventory.py"), "--out", str(built)],
            cwd=ROOT,
        )

    full_path = built / "whitepapers.json"
    slim_path = built / "whitepapers.slim.json"
    if not full_path.is_file() or not slim_path.is_file():
        raise SystemExit("Missing whitepapers.json or whitepapers.slim.json in --from")

    auth = token()
    env = os.environ.copy()
    env["GH_TOKEN"] = auth
    env["GITHUB_TOKEN"] = auth
    today = datetime.now(timezone.utc).date().isoformat()
    branch = f"inventory/{today}"

    work = Path(tempfile.mkdtemp(prefix="site-repo-"))
    try:
        gh_rate.run_github_cli(
            ["gh", "repo", "clone", args.repo, str(work), "--", "--branch", args.base, "--depth", "1"],
            write=False,
            cwd=ROOT,
            env=env,
            secrets=[auth],
            echo=False,
        )
    except gh_rate.WriteBudgetExceeded as exc:
        raise SystemExit(str(exc)) from None
    except SystemExit:
        raise SystemExit(
            "Could not clone the site repository. Check SITE_REPO_TOKEN and SITE_PR_BASE."
        ) from None

    full = apply_inventory(work, built, ROOT / "data" / "whitepapers.json", secrets=[auth])

    status = published_status(work)
    if status.returncode != 0:
        raise SystemExit("git status failed on the site clone.\n" + git_error(status, [auth]))
    if not status.stdout.strip():
        print("Site inventory is already current. No pull request.")
        return

    run(["git", "checkout", "-b", branch], cwd=work)
    staged = stage_published(work)
    if staged.returncode != 0:
        raise SystemExit("git add failed on the site clone.\n" + git_error(staged, [auth]))
    run(["git", "config", "user.name", BOT_NAME], cwd=work)
    run(["git", "config", "user.email", BOT_EMAIL], cwd=work)
    message = f"Update the whitepaper inventory from the monitor ({today})"
    commit = commit_published(work, message)
    if commit.returncode != 0:
        raise SystemExit("git commit failed on the site clone.\n" + git_error(commit, [auth]))
    push = run(
        [
            "git",
            "-c", "credential.helper=",
            "-c", "credential.helper=!gh auth git-credential",
            "push", "-u", "origin", branch,
        ],
        cwd=work,
        env=env,
    )
    if push.returncode != 0:
        raise SystemExit("git push to the site repository failed.\n" + git_error(push, [auth]))
    try:
        opened = gh_rate.run_github_cli(
            [
                "gh", "pr", "create",
                "--repo", args.repo,
                "--base", args.base,
                "--head", branch,
                "--title", message,
                "--body", pull_request_body(full),
            ],
            write=True,
            cwd=work,
            env=env,
            secrets=[auth],
            echo=False,
        )
    except gh_rate.WriteBudgetExceeded as exc:
        raise SystemExit(str(exc)) from None
    except SystemExit:
        raise SystemExit("Could not open the site pull request.") from None
    print(opened.strip() or f"Opened a pull request into {args.base}.")


if __name__ == "__main__":
    main()
