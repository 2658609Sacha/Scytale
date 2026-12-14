# Scytale

# PR Review & Checks Report

A Python script that pulls merged pull requests from a GitHub repository and reports, for each one, whether it:

- **passed code review** (`CR_Passed`): approved by at least one reviewer, and
- **passed its required status checks** (`CHECKS_PASSED`) before it was merged.

By default it analyses `home-assistant/core`. The output is a CSV report.

---

## Contents

1. [Prerequisites](#1-prerequisites)
2. [Get the code](#2-get-the-code)
3. [Create a GitHub personal access token](#3-create-a-github-personal-access-token-pat)
4. [Configure your token](#4-configure-your-token)
5. [Install dependencies](#5-install-dependencies)
6. [Run it](#6-run-it)
7. [Generating a new report](#7-generating-a-new-report)
8. [Output files](#8-output-files)
9. [How the report is calculated](#9-how-the-report-is-calculated)
10. [Assumptions and limitations](#10-assumptions-and-limitations)
11. [Troubleshooting](#11-troubleshooting)
12. [Project structure](#12-project-structure)

---

## 1. Prerequisites

- **Python 3.9 or newer.** Check with `python --version` (or `python3 --version`).
- **Git**, to clone the repository.
- A **GitHub account**, to create a personal access token.
- An internet connection.

## 2. Get the code

```bash
git clone https://github.com/<your-username>/<this-repo>.git
cd <this-repo>
```

## 3. Create a GitHub personal access token (PAT)

The script authenticates with GitHub using a personal access token. Each person running the project needs their own. Never share or commit yours.

1. Log in to GitHub and click your profile picture, then **Settings**.
2. In the left sidebar, scroll to the bottom and click **Developer settings**.
3. Click **Personal access tokens**, then choose **Fine-grained tokens**.
4. Click **Generate new token** and fill in:
   - **Token name:** anything memorable, e.g. `pr-report`.
   - **Expiration:** a short period such as 30 days is fine.
   - **Resource owner:** your own account.
   - **Repository access:** **Public repositories (read-only)**.
5. Click **Generate token** and **copy it immediately**. GitHub only shows it once. If you lose it, generate a new one.

> **If you get a `403` error when fetching check runs:** some GitHub endpoints don't list fine-grained tokens as supported. In that case create a **classic** token instead (Developer settings → Personal access tokens → **Tokens (classic)** → Generate new token). No scopes need to be ticked to read public repositories. Then use that token in the next step.

GitHub's settings pages are redesigned from time to time, so labels may differ slightly from the above.

## 4. Configure your token

The token is read from an environment variable called `GITHUB_TOKEN`, loaded from a `.env` file in the project root.

1. Copy the example file:

   ```bash
   # Mac / Linux
   cp .env.example .env

   # Windows (Command Prompt)
   copy .env.example .env
   ```

2. Open `.env` and replace the placeholder with your token. **No quotes and no spaces around `=`:**

   ```
   GITHUB_TOKEN=ghp_yourrealtokenhere
   ```

`.env` is listed in `.gitignore`, so it won't be committed. Confirm this with `git status`: `.env` should **not** appear in the list of changes. If you ever commit a token by accident, revoke it in GitHub settings straight away and create a new one.

## 5. Install dependencies

The only third-party packages are `requests` and `python-dotenv` (listed in `requirements.txt`). Using a virtual environment is recommended.

```bash
# Create a virtual environment
python -m venv .venv

# Activate it
#   Windows (Command Prompt):  .venv\Scripts\activate
#   Windows (PowerShell):      .venv\Scripts\Activate.ps1
#   Mac / Linux:               source .venv/bin/activate

# Install the packages
pip install -r requirements.txt
```

If `python` isn't recognised, try `python3` (Mac / Linux) or `py` (Windows).

## 6. Run it

From the project root:

```bash
python main.py
```

This runs two steps, in order:

1. **Extract:** fetches merged PRs from GitHub, plus each PR's reviews, check runs, commit statuses and the repository's required checks. Raw JSON is saved under `output/extract/`.
2. **Transform:** evaluates each PR and writes the detailed results and the final CSV report.

By default it processes the first **50** merged PRs of `home-assistant/core`. Progress is logged to the terminal.

### Command-line options

| Option | Default | Description |
|---|---|---|
| `--owner` | `home-assistant` | GitHub organisation or user that owns the repository |
| `--repo` | `core` | Repository name |
| `--max-prs` | `50` | Maximum number of merged PRs to process |
| `--output-dir` | `output` | Folder where all outputs are written |
| `--skip-extract` | off | Skip the GitHub calls and re-run only the transform step on existing extract data |

Examples:

```bash
# A quick test run
python main.py --max-prs 10

# A different repository, written to its own folder
python main.py --owner home-assistant --repo frontend --max-prs 30 --output-dir output_frontend

# Re-run only the transform step (no GitHub requests)
python main.py --skip-extract
```

## 7. Generating a new report

**Re-running the same repository** is safe and cheap: PRs already fetched are loaded from disk instead of being requested again, so increasing `--max-prs` only fetches the extra PRs. The combined files and the CSV are rewritten each run.

**Refreshing stale data:** saved PR files are never updated once written. To fetch a repository fresh, delete its folder under `output/extract/prs/` (for example `output/extract/prs/home-assistant_core/`), or the whole `output/` folder, and run again.

**Generating a report for a different repository:**

```bash
python main.py --owner <org-or-user> --repo <repo-name>
```

Each repository's saved PR files live in their own folder (`output/extract/prs/<owner>_<repo>/`), so different repositories never reuse each other's data. However, `extract.json`, `transform.json` and `report.csv` are overwritten by every run. To **keep** the earlier report as well, give the new run its own folder:

```bash
python main.py --owner <org-or-user> --repo <repo-name> --output-dir output_<repo-name>
```

**Changing the review or check rules:** edit `transform.py`, then run `python main.py --skip-extract` to rebuild the report instantly without calling GitHub.

## 8. Output files

```
output/
├── extract/
│   ├── extract.json        # all PR records combined (input to the transform step)
│   ├── merged_prs.json     # the raw list of merged PRs
│   ├── failed_prs.json     # PRs that couldn't be fetched, with the error (should be [])
│   └── prs/<owner>_<repo>/<number>.json   # one file per PR: PR, reviews, check runs, status, required checks
├── transform/
│   └── transform.json      # report rows plus the reasoning (who approved, which checks failed)
└── report/
    └── report.csv          # the final report
```

### `report.csv` columns

| Column | Meaning |
|---|---|
| `pr_number` | Pull request number |
| `pr_title` | Pull request title |
| `author` | GitHub username of whoever opened the PR (`ghost` if the account was deleted) |
| `merge_date` | When the PR was merged (ISO 8601, UTC) |
| `CR_Passed` | `True` if the PR passed code review (see below) |
| `CHECKS_PASSED` | `True` if all required checks passed (see below) |

The CSV is saved with a UTF-8 byte-order mark so that Excel displays special characters in titles correctly.

For the reason behind any individual result, look up the PR in `output/transform/transform.json`, which lists the approvers, anyone who requested changes, and any checks that did not pass.

## 9. How the report is calculated

### `CR_Passed`

- Only reviews submitted **on or before the merge time** count.
- Only `APPROVED`, `CHANGES_REQUESTED` and `DISMISSED` reviews matter. `COMMENTED` and unsubmitted `PENDING` reviews don't change anyone's approval status.
- For each reviewer, only their **most recent** meaningful review counts.
- The PR author's own reviews are **ignored**, so self-approval doesn't count.
- The PR **passes** if at least one reviewer's latest review is `APPROVED` **and** no reviewer's latest review is `CHANGES_REQUESTED`.

### `CHECKS_PASSED`

- The list of **required** checks is read from the repository's rulesets for the PR's base branch.
- Checks are evaluated on the PR's **head commit** (the last commit on the PR branch, which is what CI ran on before the merge). The merge commit isn't used because squash merges create a new commit that CI never ran on.
- A required check passes if **either** a check run with that exact name has completed with conclusion `success`, **or** a commit status with that exact name is `success`. Both are checked because GitHub has two separate mechanisms for reporting CI results.
- If a check was re-run, the most recent run is used.
- A required check that never reported counts as **not passed**.
- The PR **passes** only if **every** required check passed.
- **Fallback:** if the required checks can't be read for a repository (for example, it uses no rulesets or the settings aren't public), every check run and status that exists must have succeeded, and at least one must exist. `transform.json` records which basis was used for each PR (`required_checks` or `all_checks_fallback`).

## 10. Assumptions and limitations

- **Sample size, not full coverage.** The script processes the first `--max-prs` merged PRs GitHub returns, not necessarily the most recent. There are no recency guarantees.
- **Runtime scales with PR count.** Each PR needs several sequential API requests, so larger runs are slow. A 500-PR run took over an hour in testing, which is why the default is 50. API rate limits (5,000 requests per hour with a token) were not the bottleneck.
- **Rules reflect today, not the merge date.** Required checks and review settings are read as they are now. A PR merged under an older ruleset is judged against today's.
- **Check matching is by name only.** The app that reported a check isn't verified.
- **Only `success` counts as a passing check run.** `skipped` and `neutral` conclusions are treated as not passed.
- **Reviewer comparison uses the PR opener.** The "author" is whoever opened the PR, not anyone who later pushed commits to the branch.
- **Failed fetches are skipped.** If data for a PR can't be fetched, it is logged, listed in `failed_prs.json` and left out of the report. Re-running retries it.
- **Saved PR data is never refreshed automatically.** Once a PR's file exists it is reused on later runs (see [section 7](#7-generating-a-new-report) to refresh).
- **Public repositories only,** using a token with read access to public data.

### Possible improvements

- Fetch PRs concurrently (for example with a thread pool) to cut runtime, keeping to GitHub's secondary rate limits.
- Use GitHub's GraphQL API to fetch PRs with their reviews and checks in far fewer requests.
- Use conditional requests (ETags) so re-runs don't spend rate limit on unchanged data.
- Match required checks by app as well as name.

## 11. Troubleshooting

| Problem | Likely cause and fix |
|---|---|
| `ModuleNotFoundError` | Dependencies aren't installed, or the virtual environment isn't active. Activate it and run `pip install -r requirements.txt`. |
| `ValueError: No GitHub token provided` | `.env` is missing, is in the wrong folder (it must be in the project root), or the variable isn't named `GITHUB_TOKEN`. |
| `401 Unauthorized` | The token is wrong, expired or has a stray space or quote. Re-copy it or generate a new one. |
| `403 Forbidden` on check runs | Your fine-grained token may not be accepted for that endpoint. Use a classic token with no scopes (see [section 3](#3-create-a-github-personal-access-token-pat)). |
| `0 ok, N failed` in the log | Open `output/extract/failed_prs.json` and read the errors. |
| `ImportError: cannot import name 'run_transform'` | `transform.py` is empty, incomplete or an old version. Make sure the full file is in place. |
| `... not found. Run once without --skip-extract first.` | There is no extract data yet. Run `python main.py` without the flag. |
| Script pauses with "Rate limited. Sleeping..." | Normal. It waits for GitHub's limit to reset, then continues. |
| `python` not recognised | Try `python3` (Mac / Linux) or `py` (Windows). |

## 12. Project structure

```
.
├── main.py             # entry point: runs extract, then transform
├── extract.py          # fetches raw PR data from the GitHub REST API
├── transform.py        # evaluates reviews and checks, writes the report
├── utils.py            # shared JSON helpers
├── ai_utils/           # AI tool resources (markdown)
├── requirements.txt    # Python dependencies
├── .env.example        # template for your token (copy to .env)
├── .gitignore          # keeps .env out of version control
└── output/             # generated outputs (see section 8)
```
