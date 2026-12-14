# Example spec: Jira

The completed spec for `/add-integration jira`. It reproduces `integrations/jira/`.

| Item | Value |
|---|---|
| What one report row represents | One ticket (issue) in a Jira Cloud project |
| List endpoint | `GET {JIRA_BASE_URL}/rest/api/3/search/jql` ([docs](https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-search/)). The older `/rest/api/3/search` is being removed |
| Limits on the query | `jql` must be bounded, meaning it has a restriction. `ORDER BY` alone is rejected |
| Fields | Only ids are returned by default, so request `summary, issuetype, status, priority, assignee, reporter, created, resolutiondate` |
| Authentication | HTTP Basic with the Atlassian email and an API token ([docs](https://developer.atlassian.com/cloud/jira/platform/basic-auth-for-rest-apis/)) |
| Environment variables | `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN` |
| Paging | Send `nextPageToken` from the response body. The last page has `isLast: true` and no token. Request up to 100 per page |
| Rate limiting | 429 with `Retry-After` in seconds ([docs](https://developer.atlassian.com/cloud/jira/platform/rate-limiting/)). The default hook handles it |
| Extra calls per item | None |
| Item id and scope | `key`. Scope is the project key, or `custom_jql` if only `--jql` is given |
| Can items change? | Yes, so `resume = False` |
| Sort order | `created`, newest first |

## CLI options

| Option | Default | Notes |
|---|---|---|
| `--project` | none | Required unless `--jql` or `--mock` is given. Letters, digits and underscores only |
| `--jql` | `project = "<KEY>" ORDER BY created DESC` | Replaces the default query. The key is quoted in case it is a reserved word |
| `--max-issues` | `50` | At least 1 |
| `--mock` | off | Uses project `DEMO` |

## Report columns

| Column | Source |
|---|---|
| `issue_key` | `key` |
| `summary` | `fields.summary` |
| `issue_type` | `fields.issuetype.name` |
| `status` | `fields.status.name` |
| `priority` | `fields.priority.name`, empty if null |
| `assignee` | `fields.assignee.displayName`, `Unassigned` if null |
| `reporter` | `fields.reporter.displayName`, empty if null |
| `created` | `fields.created`, in UTC |
| `resolved` | `fields.resolutiondate`, in UTC, empty if null |
| `resolution_days` | `resolved` minus `created` in days, 2 decimals, empty if unresolved |
| `IS_DONE` | `fields.status.statusCategory.key == "done"`. Status names can be customised, categories can't |

## Mock data

Seven issues on two pages (four, then three), after one 429 with `Retry-After: 0`. They include an unassigned issue, one without a priority, one without a reporter, summaries with accents, an emoji and Japanese text, several UTC offsets, and "Done" statuses with other names (`Released`, `Won't Fix`).

## Edge cases

- Timestamps look like `2026-03-12T09:15:30.000+0200`, with no colon in the offset.
- A 404 from the search endpoint means the site address is wrong. Raise an error instead of writing an empty report.
- Stop with an error if the same page token is returned twice.

## Not confirmed

- Not tested against a live Jira site.
- Whether API tokens with restricted scopes work with the site address. The Basic auth page doesn't cover them.
