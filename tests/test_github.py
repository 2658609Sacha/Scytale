"""GitHub rules (pure functions) and the extractor against a fake API."""
import csv

import pytest

import main
from fake_github import MERGED_AT, REPO, FakeGitHub, check_run, review, status
from integrations.github import GitHubExtractor, GitHubTransformer
from integrations.github.transform import evaluate_checks, evaluate_code_review
from integrations.mock import make_response
from utils import load_json

BEFORE, LATER_BEFORE, AFTER = "2026-03-10T08:00:00Z", "2026-03-10T09:00:00Z", "2026-03-10T13:00:00Z"


def extractor_for(api, out_dir, max_prs=50):
    return GitHubExtractor("octo", "demo", max_prs, out_dir, session=api.session)


# --------------------------------------------------------------------------- #
# CR_Passed
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("reviews, passed", [
    pytest.param([], False, id="no reviews"),
    pytest.param([review("bob", "APPROVED")], True, id="approved"),
    pytest.param([review("alice", "APPROVED")], False, id="self-approval"),
    pytest.param([review("bob", "APPROVED", AFTER)], False, id="approved after merge"),
    pytest.param([review("bob", "APPROVED", MERGED_AT)], True, id="approved at merge time"),
    pytest.param([review("bob", "COMMENTED")], False, id="only commented"),
    pytest.param([review("bob", "COMMENTED", BEFORE), review("bob", "APPROVED", LATER_BEFORE)], True,
                 id="commented then approved"),
    pytest.param([review("bob", "APPROVED", BEFORE), review("bob", "COMMENTED", LATER_BEFORE)], True,
                 id="a later comment keeps the approval"),
    pytest.param([review("bob", "DISMISSED")], False, id="dismissed"),
    pytest.param([review("bob", "APPROVED", BEFORE), review("bob", "DISMISSED", LATER_BEFORE)], False,
                 id="approved then dismissed"),
    pytest.param([review("bob", "APPROVED"), review("carol", "CHANGES_REQUESTED")], False,
                 id="another reviewer requested changes"),
    pytest.param([review("bob", "APPROVED", LATER_BEFORE), review("bob", "CHANGES_REQUESTED", BEFORE)], True,
                 id="changes requested then approved, out of order"),
    pytest.param([review(None, "APPROVED")], True, id="deleted reviewer"),
    pytest.param([review("bob", "PENDING", None)], False, id="unsubmitted"),
])
def test_code_review(reviews, passed):
    assert evaluate_code_review(reviews, "alice", MERGED_AT)["passed"] is passed


# --------------------------------------------------------------------------- #
# CHECKS_PASSED
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("runs, statuses, passed", [
    pytest.param([check_run("build")], [], True, id="success"),
    pytest.param([check_run("build", "failure")], [], False, id="failure"),
    pytest.param([check_run("build", "skipped")], [], True, id="skipped"),
    pytest.param([check_run("build", "neutral")], [], True, id="neutral"),
    pytest.param([check_run("build", "cancelled")], [], False, id="cancelled"),
    pytest.param([check_run("build", None, status="in_progress")], [], False, id="still running"),
    pytest.param([], [status("build")], True, id="status API only"),
    pytest.param([], [status("build", "pending")], False, id="pending status"),
    pytest.param([], [], False, id="never reported"),
    pytest.param([check_run("other")], [], False, id="name does not match"),
    pytest.param([check_run("build"), check_run("other", "failure")], [], True, id="optional check failed"),
    pytest.param([check_run("build", "success", started_at=LATER_BEFORE),
                  check_run("build", "failure", started_at=BEFORE)], [], True, id="re-run fixed it"),
    pytest.param([check_run("build", "success", started_at=BEFORE),
                  check_run("build", "failure", started_at=LATER_BEFORE)], [], False, id="re-run broke it"),
])
def test_required_checks(runs, statuses, passed):
    result = evaluate_checks(runs, {"statuses": statuses}, {"contexts": ["build"]})
    assert result["passed"] is passed
    assert result["basis"] == "required_checks"


@pytest.mark.parametrize("runs, passed", [
    ([], False),
    ([check_run("build"), check_run("lint")], True),
    ([check_run("build"), check_run("lint", "skipped")], False),  # only success counts here
])
def test_fallback_when_required_checks_are_unknown(runs, passed):
    result = evaluate_checks(runs, None, None)
    assert result["passed"] is passed
    assert result["basis"] == "all_checks_fallback"


# --------------------------------------------------------------------------- #
# Report rows
# --------------------------------------------------------------------------- #
def test_deleted_author_is_reported_as_ghost():
    api = FakeGitHub()
    api.add_pr(1, author=None)
    row = GitHubTransformer("unused").transform_record({"pr": api.pulls[0]})
    assert row["author"] == "ghost"


def test_rows_are_newest_first_and_malformed_records_are_skipped(tmp_path):
    api = FakeGitHub()
    api.add_pr(1, merged_at="2026-03-01T00:00:00Z")
    api.add_pr(2, merged_at="2026-03-02T00:00:00Z")
    records = [{"pr": api.pulls[0]}, {"reviews": []}, None, {"pr": api.pulls[1]}]
    assert [row["pr_number"] for row in GitHubTransformer(tmp_path).run(records)] == [2, 1]


# --------------------------------------------------------------------------- #
# Extractor
# --------------------------------------------------------------------------- #
def test_follows_pagination_and_ignores_unmerged_prs(tmp_path):
    api = FakeGitHub()  # two items per page
    for number in (1, 2, 3, 4, 5):
        api.add_pr(number, merged_at=None if number == 2 else MERGED_AT)
    api.lists[f"{REPO}/commits/sha1/check-runs"] = [check_run(f"check {i}") for i in range(5)]

    records = extractor_for(api, tmp_path).run()

    assert [record["pr"]["number"] for record in records] == [1, 3, 4, 5]
    assert len(records[0]["check_runs"]) == 5
    assert api.paths().count(f"{REPO}/pulls") == 3
    assert api.paths().count(f"{REPO}/rules/branches/dev") == 1  # cached per branch


def test_stops_listing_once_max_prs_is_reached(tmp_path):
    api = FakeGitHub()
    for number in range(1, 7):
        api.add_pr(number)
    assert len(extractor_for(api, tmp_path, max_prs=2).run()) == 2
    assert api.paths().count(f"{REPO}/pulls") == 1


def test_resume_reuses_saved_prs(tmp_path):
    api = FakeGitHub()
    api.add_pr(1)
    first = extractor_for(api, tmp_path).run()

    api.add_pr(2)
    api.session.calls.clear()
    second = extractor_for(api, tmp_path).run()

    assert second[0] == first[0]
    assert len(second) == 2
    assert f"{REPO}/pulls/1/reviews" not in api.paths()
    assert f"{REPO}/pulls/2/reviews" in api.paths()


def test_permission_403_is_recorded_and_not_retried(tmp_path, sleeps):
    api = FakeGitHub()
    api.add_pr(1)
    api.add_pr(2)
    blocked = f"{REPO}/pulls/1/reviews"
    api.overrides[blocked] = lambda: make_response(403, {"message": "Forbidden"},
                                                   {"X-RateLimit-Remaining": "4000"})

    records = extractor_for(api, tmp_path).run()

    assert [record["pr"]["number"] for record in records] == [2]
    assert api.paths().count(blocked) == 1
    assert sleeps == []
    assert [f["number"] for f in load_json(tmp_path / "extract" / "failed_prs.json")] == [1]
    assert not (tmp_path / "extract" / "prs" / "octo_demo" / "1.json").exists()  # so a rerun retries it


@pytest.mark.parametrize("response, wait", [
    (make_response(403, headers={"Retry-After": "3"}), 4),
    (make_response(429, headers={"Retry-After": "3"}), 4),
    (make_response(403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1"}), 1),
    (make_response(403), None),
    (make_response(500, headers={"Retry-After": "3"}), None),
])
def test_rate_limit_detection(tmp_path, response, wait):
    assert extractor_for(FakeGitHub(), tmp_path).rate_limit_wait(response) == wait


def test_rate_limited_request_is_retried(tmp_path, sleeps):
    api = FakeGitHub()
    api.session.first = [make_response(403, headers={"Retry-After": "3"})]
    assert extractor_for(api, tmp_path).get(f"https://api.github.com{REPO}/pulls").status_code == 200
    assert sleeps == [4]


def test_unreadable_rulesets_fall_back(tmp_path):
    api = FakeGitHub()
    api.add_pr(1)
    api.overrides[f"{REPO}/rules/branches/dev"] = lambda: make_response(403)
    assert extractor_for(api, tmp_path).run()[0]["required_checks"] is None


# --------------------------------------------------------------------------- #
# Command line
# --------------------------------------------------------------------------- #
def test_missing_token(tmp_path):
    with pytest.raises(ValueError, match="No GitHub token provided"):
        main.main(["github", "--output-dir", str(tmp_path)])


def test_github_is_the_default_source():
    args = main.parse_args(["--max-prs", "10"])
    assert (args.source, args.owner, args.repo, args.max_prs) == ("github", "home-assistant", "core", 10)
    assert (args.output_dir, args.format, args.skip_extract) == ("output", "csv", False)
    assert main.parse_args([]).source == "github"


def test_end_to_end_keeps_the_documented_output_paths(tmp_path, monkeypatch):
    api = FakeGitHub()
    api.add_pr(1, title="Überprüfung, with a comma", reviews=[review("bob", "APPROVED")],
               runs=[check_run("build", "skipped")])
    monkeypatch.setattr(GitHubExtractor, "build_session", lambda self: api.session)

    main.main(["--owner", "octo", "--repo", "demo", "--output-dir", str(tmp_path)])

    for name in ("extract/extract.json", "extract/merged_prs.json", "extract/failed_prs.json",
                 "extract/prs/octo_demo/1.json", "transform/transform.json", "report/report.csv"):
        assert (tmp_path / name).exists(), name
    assert (tmp_path / "report" / "report.csv").read_bytes().startswith(b"\xef\xbb\xbf")  # BOM for Excel
    with (tmp_path / "report" / "report.csv").open(encoding="utf-8-sig", newline="") as f:
        assert list(csv.DictReader(f)) == [{
            "pr_number": "1", "pr_title": "Überprüfung, with a comma", "author": "alice",
            "merge_date": MERGED_AT, "CR_Passed": "True", "CHECKS_PASSED": "True",
        }]


def test_skip_extract_without_data(tmp_path):
    with pytest.raises(SystemExit, match="Run once without --skip-extract"):
        main.main(["--skip-extract", "--output-dir", str(tmp_path)])
