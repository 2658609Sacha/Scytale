"""The registry of data sources. main.py builds one subcommand per entry."""
from __future__ import annotations

from typing import NamedTuple, Type

from extract import BaseExtractor
from integrations.github import GitHubExtractor, GitHubTransformer
from integrations.jira import JiraExtractor, JiraTransformer
from transform import BaseTransformer


class Source(NamedTuple):
    extractor: Type[BaseExtractor]
    transformer: Type[BaseTransformer]
    help: str


REGISTRY: dict[str, Source] = {
    "github": Source(GitHubExtractor, GitHubTransformer,
                     "Review and check results of merged GitHub pull requests"),
    "jira": Source(JiraExtractor, JiraTransformer,
                   "Tickets from a Jira Cloud project"),
}
