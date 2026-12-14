"""Fetches tickets from the Jira Cloud REST API v3.

Endpoint: GET /rest/api/3/search/jql
Docs: https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-search/
"""
from __future__ import annotations

import argparse
import logging
import os
import re
from typing import Iterator

import requests

from extract import BaseExtractor
from integrations.jira.mock import build_mock_session

SEARCH_PATH = "/rest/api/3/search/jql"
PAGE_SIZE = 100
# The endpoint returns only issue ids unless fields are requested by name.
FIELDS = ["summary", "issuetype", "status", "priority", "assignee", "reporter", "created", "resolutiondate"]
PROJECT_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]*")

MOCK_BASE_URL = "https://example.atlassian.net"
MOCK_PROJECT = "DEMO"

log = logging.getLogger(__name__)


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


class JiraExtractor(BaseExtractor):
    """Records are Jira issues exactly as the API returns them."""

    items_file = "issues.json"
    failed_file = "failed_issues.json"
    items_dir = "issues"
    id_key = "key"
    item_noun = "issues"
    # Tickets keep changing, and the listing already returns them in full, so reusing
    # saved files would save no requests and report old statuses.
    resume = False

    def __init__(self, out_dir, project: str | None = None, jql: str | None = None,
                 max_issues: int = 50, base_url: str | None = None, email: str | None = None,
                 api_token: str | None = None, mock: bool = False,
                 session: requests.Session | None = None) -> None:
        super().__init__(out_dir, session)
        if mock:
            base_url = MOCK_BASE_URL
            project = project or MOCK_PROJECT
        if not project and not jql:
            raise ValueError("Give a Jira project key (--project) or a query (--jql).")
        # Checked because the key goes into the query and into a folder name.
        if project and not PROJECT_KEY.fullmatch(project):
            raise ValueError(f"Invalid Jira project key: {project!r}")

        self.project = project.upper() if project else None
        # The query must be bounded (have a restriction), so "ORDER BY" alone is rejected.
        # The key is quoted in case it is a JQL reserved word.
        self.jql = jql or f'project = "{self.project}" ORDER BY created DESC'
        self.max_issues = max_issues
        self.base_url = (base_url or "").rstrip("/")
        self.email = email
        self.api_token = api_token
        self.mock = mock

    # ----------------------------------------------------------------------- #
    # Hooks
    # ----------------------------------------------------------------------- #
    @classmethod
    def add_arguments(cls, parser) -> None:
        parser.add_argument("--project", help="Jira project key, e.g. ABC (required unless --jql or --mock)")
        parser.add_argument("--jql", help="Custom JQL query; replaces the default query for --project")
        parser.add_argument("--max-issues", type=positive_int, default=50,
                            help="Maximum issues to fetch (default: 50)")
        parser.add_argument("--mock", action="store_true",
                            help="Use built-in sample responses instead of a real Jira site")

    @classmethod
    def from_args(cls, args, out_dir) -> JiraExtractor:
        return cls(
            out_dir=out_dir,
            project=args.project,
            jql=args.jql,
            max_issues=args.max_issues,
            mock=args.mock,
            base_url=os.getenv("JIRA_BASE_URL"),
            email=os.getenv("JIRA_EMAIL"),
            api_token=os.getenv("JIRA_API_TOKEN"),
        )

    @property
    def scope(self) -> str:
        return self.project or "custom_jql"

    def build_session(self) -> requests.Session:
        if self.mock:
            return build_mock_session()

        credentials = {"JIRA_BASE_URL": self.base_url, "JIRA_EMAIL": self.email,
                       "JIRA_API_TOKEN": self.api_token}
        missing = [name for name, value in credentials.items() if not value]
        if missing:
            raise ValueError(f"Missing Jira credentials. Set {', '.join(missing)} in your .env file.")
        if not self.base_url.startswith("https://"):
            raise ValueError("JIRA_BASE_URL must start with https://, e.g. https://your-site.atlassian.net")

        session = requests.Session()
        session.auth = (self.email, self.api_token)  # HTTP Basic auth
        session.headers.update({"Accept": "application/json"})
        return session

    def paginate(self, url: str, params: dict | None = None,
                 items_key: str | None = None) -> Iterator[dict]:
        """Follow nextPageToken from the response body until the last page."""
        params = dict(params or {})
        while True:
            resp = self.get(url, params=params)
            if resp.status_code == 404:
                raise requests.HTTPError(f"404 for {url}. Check JIRA_BASE_URL.", response=resp)
            data = resp.json()
            yield from data.get(items_key or "issues") or []

            token = data.get("nextPageToken")  # absent on the last page
            if data.get("isLast") or not token:
                return
            if token == params.get("nextPageToken"):
                raise RuntimeError("Jira returned the same page token twice, stopping to avoid an endless loop")
            params["nextPageToken"] = token

    def list_items(self) -> list[dict]:
        params = {
            "jql": self.jql,
            "fields": ",".join(FIELDS),
            "maxResults": min(PAGE_SIZE, self.max_issues),
        }
        issues: list[dict] = []
        for issue in self.paginate(f"{self.base_url}{SEARCH_PATH}", params):
            issues.append(issue)
            if len(issues) >= self.max_issues:
                break  # stop paginating, no need for further requests

        log.info("Collected %d issues", len(issues))
        return issues

    def item_id(self, item: dict) -> str:
        return item["key"]
