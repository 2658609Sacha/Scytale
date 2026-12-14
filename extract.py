from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from urllib.parse import quote

import requests

from utils import save_json

BASE_URL = "https://api.github.com"
REQUEST_TIMEOUT = 30  # seconds
log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Plumbing
# --------------------------------------------------------------------------- #
def build_session(token: str) -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    return session


def get_with_retry(session: requests.Session, url: str, params: dict | None = None,
                   max_retries: int = 3) -> requests.Response:
    """Single place for every GET: handles rate limits, transient errors and 404s.

    Returns the response for any 2xx or 404 (the caller decides what a 404 means).
    Raises requests.HTTPError for other failures once retries are exhausted.
    """
    for attempt in range(1, max_retries + 1):
        is_last_attempt = attempt == max_retries

        # Network-level failures (timeouts, dropped connections): back off and retry.
        try:
            resp = session.get(url, params=params, timeout=REQUEST_TIMEOUT)
        except (requests.ConnectionError, requests.Timeout) as exc:
            if is_last_attempt:
                raise
            wait = 2 ** attempt
            log.warning("Network error (%s). Retrying in %ss", exc, wait)
            time.sleep(wait)
            continue

        # Rate limiting. 403 is also used for genuine permission errors, so only
        # treat it as a rate limit if the headers say so.
        if resp.status_code in (403, 429):
            retry_after = resp.headers.get("Retry-After")  # secondary rate limit
            remaining = resp.headers.get("X-RateLimit-Remaining")
            reset = resp.headers.get("X-RateLimit-Reset")  # Unix timestamp

            if retry_after:
                wait = int(retry_after) + 1
            elif remaining == "0" and reset:
                wait = max(int(reset) - time.time(), 0) + 1
            else:
                resp.raise_for_status()  # a real permission problem, don't retry

            if is_last_attempt:
                resp.raise_for_status()
            log.warning("Rate limited. Sleeping %.0fs before retrying", wait)
            time.sleep(wait)
            continue

        # Server errors: back off and retry.
        if resp.status_code >= 500:
            if is_last_attempt:
                resp.raise_for_status()
            wait = 2 ** attempt
            log.warning("Server error %s. Retrying in %ss", resp.status_code, wait)
            time.sleep(wait)
            continue

        # 404 is returned to the caller; anything else unexpected raises.
        if resp.status_code == 404:
            return resp
        resp.raise_for_status()
        return resp

    raise RuntimeError(f"Exhausted retries for {url}")  # defensive, should be unreachable


def paginate(session: requests.Session, url: str, params: dict | None = None,
             items_key: str | None = None):
    """Yield items across all pages.

    items_key: some endpoints (e.g. check-runs) wrap the list in an object,
    like {"total_count": 3, "check_runs": [...]}. Pass the key name for those.
    """
    params = {**(params or {}), "per_page": 100}
    while url:
        resp = get_with_retry(session, url, params=params)
        if resp.status_code == 404:
            log.warning("404 for %s", url)
            return
        data = resp.json()
        yield from (data[items_key] if items_key else data)

        # requests parses the Link header into resp.links.
        url = resp.links.get("next", {}).get("url")
        params = None  # the "next" URL already contains the query string


def get_rate_limit_remaining(session: requests.Session) -> str:
    """The /rate_limit endpoint doesn't count against your quota."""
    try:
        resp = get_with_retry(session, f"{BASE_URL}/rate_limit")
        return str(resp.json()["resources"]["core"]["remaining"])
    except (requests.RequestException, KeyError, ValueError):
        return "unknown"


# --------------------------------------------------------------------------- #
# Fetchers
# --------------------------------------------------------------------------- #
def fetch_merged_prs(session, owner: str, repo: str, max_prs: int) -> list[dict]:
    """Return up to max_prs merged PRs (no particular recency guarantee)."""
    url = f"{BASE_URL}/repos/{owner}/{repo}/pulls"
    params = {"state": "closed"}

    merged: list[dict] = []
    for pr in paginate(session, url, params):
        if pr.get("merged_at") is None:  # closed without merging
            continue
        merged.append(pr)
        if len(merged) >= max_prs:
            break  # stop paginating, no need for further requests

    log.info("Collected %d merged PRs", len(merged))
    return merged


def fetch_reviews(session, owner: str, repo: str, pr_number: int) -> list[dict]:
    url = f"{BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}/reviews"
    return list(paginate(session, url))


def fetch_check_runs(session, owner: str, repo: str, sha: str) -> list[dict]:
    url = f"{BASE_URL}/repos/{owner}/{repo}/commits/{sha}/check-runs"
    return list(paginate(session, url, items_key="check_runs"))


def fetch_commit_status(session, owner: str, repo: str, sha: str) -> dict:
    """Combined commit status (older CI systems report statuses, not check runs)."""
    url = f"{BASE_URL}/repos/{owner}/{repo}/commits/{sha}/status"
    resp = get_with_retry(session, url, params={"per_page": 100})
    return {} if resp.status_code == 404 else resp.json()


def fetch_required_checks(session, owner: str, repo: str, branch: str) -> dict | None:
    """Discover which status checks are *required* on a branch, via repository rulesets.

    Returns {"source": "rulesets", "contexts": [...]} or None if it can't be determined.
    transform.py decides what to do in the None case (fallback assumption).

    Only rulesets are used: home-assistant/core enforces its rules through a
    ruleset, and classic branch protection reports nothing for it.
    """
    safe_branch = quote(branch, safe="")

    try:
        resp = get_with_retry(session, f"{BASE_URL}/repos/{owner}/{repo}/rules/branches/{safe_branch}")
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


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
def run_extract(token: str, owner: str, repo: str, max_prs: int, out_dir: Path) -> list[dict]:
    """Fetch merged PRs plus reviews/checks for each, saving raw JSON as we go.

    Returns a list of records: {"pr", "reviews", "check_runs", "commit_status", "required_checks"}.
    """
    if not token:
        raise ValueError("No GitHub token provided. Set GITHUB_TOKEN in your .env file.")

    out_dir = Path(out_dir)
    extract_dir = out_dir / "extract"
    pr_dir = extract_dir / "prs" / f"{owner}_{repo}"  # one folder per repository, so PR numbers can't collide
    session = build_session(token)

    merged_prs = fetch_merged_prs(session, owner, repo, max_prs)
    save_json(merged_prs, extract_dir / "merged_prs.json")

    required_cache: dict[str, dict | None] = {}  # one lookup per base branch, not per PR
    records: list[dict] = []
    failed: list[dict] = []

    for i, pr in enumerate(merged_prs, start=1):
        number = pr["number"]
        pr_file = pr_dir / f"{number}.json"

        # Resume support: reuse anything already fetched on a previous run.
        if pr_file.exists():
            records.append(json.loads(pr_file.read_text(encoding="utf-8")))
            continue

        try:
            sha = pr["head"]["sha"]
            base_branch = pr["base"]["ref"]
            if base_branch not in required_cache:
                required_cache[base_branch] = fetch_required_checks(session, owner, repo, base_branch)

            record = {
                "pr": pr,
                "reviews": fetch_reviews(session, owner, repo, number),
                "check_runs": fetch_check_runs(session, owner, repo, sha),
                "commit_status": fetch_commit_status(session, owner, repo, sha),
                "required_checks": required_cache[base_branch],
            }
        except requests.RequestException as exc:
            log.error("Failed to fetch data for PR #%s: %s", number, exc)
            failed.append({"number": number, "error": str(exc)})
            continue  # no file written, so a rerun will retry this PR

        save_json(record, pr_file)
        records.append(record)

        if i % 25 == 0:
            log.info("Processed %d/%d PRs (rate limit remaining: %s)",
                     i, len(merged_prs), get_rate_limit_remaining(session))

    save_json(failed, extract_dir / "failed_prs.json")
    save_json(records, extract_dir / "extract.json")  # combined output of this step
    log.info("Extract finished: %d PRs ok, %d failed", len(records), len(failed))
    return records