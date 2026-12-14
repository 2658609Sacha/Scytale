"""A small in-memory GitHub API, plus builders for the objects it returns."""
from __future__ import annotations

from integrations.mock import FakeSession, make_response

REPO = "/repos/octo/demo"
MERGED_AT = "2026-03-10T12:00:00Z"


def review(login, state, submitted_at="2026-03-10T10:00:00Z", review_id=1):
    return {"id": review_id, "user": {"login": login} if login else None,
            "state": state, "submitted_at": submitted_at}


def check_run(name, conclusion="success", status="completed", started_at="2026-03-10T09:00:00Z"):
    return {"name": name, "status": status, "conclusion": conclusion, "started_at": started_at}


def status(context, state="success"):
    return {"context": context, "state": state}


class FakeGitHub:
    """Serves the endpoints GitHubExtractor uses, with Link-header pagination."""

    def __init__(self, required=("build",), page_size=2):
        self.required = required  # None: the repository has no rulesets
        self.page_size = page_size
        self.pulls = []
        self.lists = {}      # path -> list served page by page
        self.overrides = {}  # path -> function returning a response, checked first
        self.session = FakeSession(self.handle)

    def add_pr(self, number, author="alice", merged_at=MERGED_AT, title=None, base="dev",
               reviews=(), runs=(), statuses=()):
        sha = f"sha{number}"
        self.pulls.append({
            "number": number, "title": title or f"PR {number}", "merged_at": merged_at,
            "user": {"login": author} if author else None,
            "head": {"sha": sha}, "base": {"ref": base},
        })
        self.lists[f"{REPO}/pulls/{number}/reviews"] = list(reviews)
        self.lists[f"{REPO}/commits/{sha}/check-runs"] = list(runs)
        self.lists[f"{REPO}/commits/{sha}/status"] = list(statuses)

    def paths(self):
        return [path for path, _ in self.session.calls]

    def handle(self, path, params):
        if path in self.overrides:
            return self.overrides[path]()
        if path == "/rate_limit":
            return make_response(200, {"resources": {"core": {"remaining": 4999}}})
        if path.startswith(f"{REPO}/rules/branches/"):
            rules = [] if self.required is None else [{
                "type": "required_status_checks",
                "parameters": {"required_status_checks": [{"context": c} for c in self.required]},
            }]
            return make_response(200, rules)
        if path == f"{REPO}/pulls":
            return self._page(path, params, self.pulls)
        if path in self.lists:
            if path.endswith("/status"):
                return make_response(200, {"state": "success", "statuses": self.lists[path]})
            key = "check_runs" if path.endswith("/check-runs") else None
            return self._page(path, params, self.lists[path], key)
        return make_response(404, {"message": "Not Found"})

    def _page(self, path, params, items, key=None):
        page = int(params.get("page", 1))
        end = page * self.page_size
        chunk = items[end - self.page_size:end]
        headers = {}
        if end < len(items):
            headers["Link"] = f'<https://api.github.com{path}?per_page=100&page={page + 1}>; rel="next"'
        return make_response(200, {"total_count": len(items), key: chunk} if key else chunk, headers)
