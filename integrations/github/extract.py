"""Fetches merged pull requests, with their reviews and checks, from the GitHub REST API."""
from __future__ import annotations

import logging
import os
import time
from typing import Iterator
from urllib.parse import quote

import requests

from extract import BaseExtractor, retry_after_seconds

BASE_URL = "https://api.github.com"
log = logging.getLogger(__name__)


class GitHubExtractor(BaseExtractor):
    """Records look like {"pr", "reviews", "check_runs", "commit_status", "required_checks"}."""

    output_subdir = ""  # GitHub came first and writes straight into --output-dir
    items_file = "merged_prs.json"
    failed_file = "failed_prs.json"
    items_dir = "prs"
    id_key = "number"
    item_noun = "PRs"

    def __init__(self, owner: str, repo: str, max_prs: int, out_dir, token: str | None = None,
                 session: requests.Session | None = None) -> None:
        super().__init__(out_dir, session)
        self.owner = owner
        self.repo = repo
        self.max_prs = max_prs
        self.token = token
        self.repo_url = f"{BASE_URL}/repos/{owner}/{repo}"
        self._required_cache: dict[str, dict | None] = {}  # one lookup per base branch, not per PR

    # ----------------------------------------------------------------------- #
    # Hooks
    # ----------------------------------------------------------------------- #
    @classmethod
    def add_arguments(cls, parser) -> None:
        parser.add_argument("--owner", default="home-assistant",
                            help="GitHub organisation or user (default: home-assistant)")
        parser.add_argument("--repo", default="core", help="Repository name (default: core)")
        parser.add_argument("--max-prs", type=int, default=50,
                            help="Maximum merged PRs to fetch (default: 50)")

    @classmethod
    def from_args(cls, args, out_dir) -> GitHubExtractor:
        return cls(owner=args.owner, repo=args.repo, max_prs=args.max_prs, out_dir=out_dir,
                   token=os.getenv("GITHUB_TOKEN"))

    @property
    def scope(self) -> str:
        return f"{self.owner}_{self.repo}"  # one folder per repository, so PR numbers can't collide

    def build_session(self) -> requests.Session:
        if not self.token:
            raise ValueError("No GitHub token provided. Set GITHUB_TOKEN in your .env file.")
        session = requests.Session()
        session.headers.update({
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        return session

    def rate_limit_wait(self, resp: requests.Response) -> float | None:
        """GitHub signals rate limits with 403 or 429.

        403 is also used for genuine permission errors, so only treat it as a rate limit
        if the headers say so.
        """
        if resp.status_code not in (403, 429):
            return None
        seconds = retry_after_seconds(resp)  # secondary rate limit
        if seconds is not None:
            return seconds + 1
        reset = resp.headers.get("X-RateLimit-Reset")  # Unix timestamp
        if resp.headers.get("X-RateLimit-Remaining") == "0" and reset:
            return max(int(reset) - time.time(), 0) + 1
        return None

    def paginate(self, url: str, params: dict | None = None,
                 items_key: str | None = None) -> Iterator[dict]:
        """Follow the Link header from page to page.

        items_key: some endpoints (e.g. check-runs) wrap the list in an object,
        like {"total_count": 3, "check_runs": [...]}. Pass the key name for those.
        """
        params = {**(params or {}), "per_page": 100}
        while url:
            resp = self.get(url, params=params)
            if resp.status_code == 404:
                log.warning("404 for %s", url)
                return
            data = resp.json()
            yield from (data[items_key] if items_key else data)

            # requests parses the Link header into resp.links.
            url = resp.links.get("next", {}).get("url")
            params = None  # the "next" URL already contains the query string

    def list_items(self) -> list[dict]:
        """Return up to max_prs merged PRs (no particular recency guarantee)."""
        merged: list[dict] = []
        for pr in self.paginate(f"{self.repo_url}/pulls", {"state": "closed"}):
            if pr.get("merged_at") is None:  # closed without merging
                continue
            merged.append(pr)
            if len(merged) >= self.max_prs:
                break  # stop paginating, no need for further requests

        log.info("Collected %d merged PRs", len(merged))
        return merged

    def item_id(self, item: dict) -> int:
        return item["number"]

    def enrich(self, item: dict) -> dict:
        """Add the PR's reviews, check results and the checks its base branch requires."""
        sha = item["head"]["sha"]
        base_branch = item["base"]["ref"]
        if base_branch not in self._required_cache:
            self._required_cache[base_branch] = self.fetch_required_checks(base_branch)
        return {
            "pr": item,
            "reviews": self.fetch_reviews(item["number"]),
            "check_runs": self.fetch_check_runs(sha),
            "commit_status": self.fetch_commit_status(sha),
            "required_checks": self._required_cache[base_branch],
        }

    def progress_note(self) -> str:
        """The /rate_limit endpoint doesn't count against your quota."""
        try:
            remaining = self.get(f"{BASE_URL}/rate_limit").json()["resources"]["core"]["remaining"]
        except (requests.RequestException, KeyError, ValueError):
            remaining = "unknown"
        return f"rate limit remaining: {remaining}"

    # ----------------------------------------------------------------------- #
    # Fetchers
    # ----------------------------------------------------------------------- #
    def fetch_reviews(self, pr_number: int) -> list[dict]:
        return list(self.paginate(f"{self.repo_url}/pulls/{pr_number}/reviews"))

    def fetch_check_runs(self, sha: str) -> list[dict]:
        return list(self.paginate(f"{self.repo_url}/commits/{sha}/check-runs", items_key="check_runs"))

    def fetch_commit_status(self, sha: str) -> dict:
        """Combined commit status (older CI systems report statuses, not check runs)."""
        resp = self.get(f"{self.repo_url}/commits/{sha}/status", params={"per_page": 100})
        return {} if resp.status_code == 404 else resp.json()

    def fetch_required_checks(self, branch: str) -> dict | None:
        """Discover which status checks are *required* on a branch, via repository rulesets.

        Returns {"source": "rulesets", "contexts": [...]} or None if it can't be determined.
        The transformer decides what to do in the None case (fallback assumption).

        Only rulesets are used: home-assistant/core enforces its rules through a
        ruleset, and classic branch protection reports nothing for it.
        """
        try:
            resp = self.get(f"{self.repo_url}/rules/branches/{quote(branch, safe='')}")
            if resp.status_code == 200:
                contexts = set()
                for rule in resp.json():
                    if rule.get("type") == "required_status_checks":
                        for check in rule.get("parameters", {}).get("required_status_checks", []):
                            contexts.add(check["context"])
                if contexts:
                    return {"source": "rulesets", "contexts": sorted(contexts)}
        except requests.RequestException as exc:
            log.warning("Could not read rulesets for %s: %s", branch, exc)

        log.warning("Required checks could not be determined for branch '%s'", branch)
        return None
