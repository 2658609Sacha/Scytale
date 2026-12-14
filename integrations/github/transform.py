"""Turns raw pull request records into the review/checks report.

Rules implemented (also described in the README):

CR_Passed
  * Only reviews submitted on or before the merge time count.
  * Only APPROVED, CHANGES_REQUESTED and DISMISSED reviews matter. COMMENTED (and
    unsubmitted PENDING) reviews don't change anyone's approval status.
  * For each reviewer, only their MOST RECENT meaningful review counts.
  * The PR author's own reviews are ignored (self-approval doesn't count).
  * Passed = at least one reviewer's latest review is APPROVED, and no reviewer's
    latest review is CHANGES_REQUESTED.

CHECKS_PASSED
  * The required check names come from the repository ruleset (see extract.py).
  * A required name passes if EITHER a check run with that exact name is completed
    with conclusion "success", "skipped" or "neutral", OR a commit status with that
    exact context is "success". GitHub itself lets a PR merge when a required check
    is skipped or neutral. If a check was re-run, the most recent run is used.
  * A required check that never reported counts as NOT passed.
  * Passed = every required check passed.
  * Fallback (only if the required list could not be fetched): every check run /
    status that exists must have succeeded, and at least one must exist. Here only
    "success" counts, because nothing says the skipped checks were optional.
  * The rules reflect the repository settings today, not at each PR's merge time.
"""
from __future__ import annotations

from transform import BaseTransformer

MEANINGFUL_REVIEW_STATES = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}
REQUIRED_CHECK_CONCLUSIONS = {"success", "skipped", "neutral"}
FALLBACK_CHECK_CONCLUSIONS = {"success"}
ACCEPTED_STATUS_STATES = {"success"}


# --------------------------------------------------------------------------- #
# Code review
# --------------------------------------------------------------------------- #
def evaluate_code_review(reviews: list[dict], author: str | None, merged_at: str) -> dict:
    """Decide whether a PR passed code review before it was merged."""
    # ISO 8601 UTC timestamps sort correctly as plain strings.
    submitted = sorted((r for r in reviews if r.get("submitted_at")),
                       key=lambda r: r["submitted_at"])

    latest_state: dict[str, str] = {}  # reviewer -> state of their latest meaningful review
    for review in submitted:
        if review["submitted_at"] > merged_at:
            continue  # submitted after the merge
        if review.get("state") not in MEANINGFUL_REVIEW_STATES:
            continue  # COMMENTED etc. don't change approval status
        reviewer = (review.get("user") or {}).get("login") or f"unknown-{review.get('id')}"
        if reviewer == author:
            continue  # self-review doesn't count
        latest_state[reviewer] = review["state"]  # later reviews overwrite earlier ones

    approvers = sorted(r for r, state in latest_state.items() if state == "APPROVED")
    blockers = sorted(r for r, state in latest_state.items() if state == "CHANGES_REQUESTED")
    return {
        "passed": bool(approvers) and not blockers,
        "approved_by": approvers,
        "changes_requested_by": blockers,
    }


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #
def evaluate_checks(check_runs: list[dict], commit_status: dict | None,
                    required_checks: dict | None) -> dict:
    """Decide whether the required checks passed on the PR's head commit."""
    # If a check was re-run, keep only the most recent run per name.
    runs_by_name: dict[str, dict] = {}
    for run in sorted(check_runs, key=lambda r: r.get("started_at") or ""):
        runs_by_name[run["name"]] = run

    statuses_by_context = {s["context"]: s for s in (commit_status or {}).get("statuses", [])}

    required = (required_checks or {}).get("contexts") or []
    if required:
        basis, names = "required_checks", required
        accepted_conclusions = REQUIRED_CHECK_CONCLUSIONS
    else:
        basis, names = "all_checks_fallback", sorted(set(runs_by_name) | set(statuses_by_context))
        accepted_conclusions = FALLBACK_CHECK_CONCLUSIONS

    def passed(name: str) -> bool:
        run = runs_by_name.get(name)
        if run and run.get("status") == "completed" and run.get("conclusion") in accepted_conclusions:
            return True
        status = statuses_by_context.get(name)
        return bool(status and status.get("state") in ACCEPTED_STATUS_STATES)

    not_passed = [name for name in names if not passed(name)]
    return {
        "passed": bool(names) and not not_passed,
        "basis": basis,
        "checked": names,
        "not_passed": not_passed,
    }


# --------------------------------------------------------------------------- #
# Assembly
# --------------------------------------------------------------------------- #
class GitHubTransformer(BaseTransformer):
    columns = ["pr_number", "pr_title", "author", "merge_date", "CR_Passed", "CHECKS_PASSED"]

    def transform_record(self, record: dict) -> dict:
        """Turn one extracted record into a report row plus supporting detail."""
        pr = record["pr"]
        author = (pr.get("user") or {}).get("login")  # None for deleted accounts
        review = evaluate_code_review(record.get("reviews") or [], author, pr["merged_at"])
        checks = evaluate_checks(record.get("check_runs") or [], record.get("commit_status"),
                                 record.get("required_checks"))
        return {
            "pr_number": pr["number"],
            "pr_title": pr.get("title") or "",
            "author": author or "ghost",  # GitHub's name for deleted users
            "merge_date": pr["merged_at"],
            "CR_Passed": review["passed"],
            "CHECKS_PASSED": checks["passed"],
            "details": {"review": review, "checks": checks},
        }

    def record_label(self, record: dict) -> str:
        return f"PR #{(record.get('pr') or {}).get('number', '?')}"

    def sort_key(self, row: dict) -> str:
        return row["merge_date"]

    def summary(self, rows: list[dict]) -> str:
        return (f"{sum(r['CR_Passed'] for r in rows)} passed review, "
                f"{sum(r['CHECKS_PASSED'] for r in rows)} passed checks")
