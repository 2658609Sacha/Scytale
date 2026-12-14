"""Turns raw Jira issues into the ticket report.

Rules implemented (also described in the README):
  * Timestamps are converted to UTC ISO 8601.
  * resolution_days = days from created to resolved, empty while unresolved.
  * IS_DONE = the status category key is "done". Status names are customisable per
    project, the category behind them is not.
  * No assignee is reported as "Unassigned". A missing priority or reporter is left empty.
"""
from __future__ import annotations

from datetime import datetime, timezone

from transform import BaseTransformer


def parse_timestamp(value: str | None) -> datetime | None:
    """Parse a Jira timestamp such as 2026-03-01T09:30:00.000+0200 into UTC."""
    if not value:
        return None
    # Not datetime.fromisoformat: before Python 3.11 it rejects offsets without a colon.
    layout = "%Y-%m-%dT%H:%M:%S.%f%z" if "." in value else "%Y-%m-%dT%H:%M:%S%z"
    return datetime.strptime(value, layout).astimezone(timezone.utc)


def to_iso(moment: datetime | None) -> str | None:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ") if moment else None


class JiraTransformer(BaseTransformer):
    columns = ["issue_key", "summary", "issue_type", "status", "priority", "assignee", "reporter",
               "created", "resolved", "resolution_days", "IS_DONE"]

    def transform_record(self, record: dict) -> dict:
        fields = record["fields"]
        created = parse_timestamp(fields["created"])
        if created is None:
            raise ValueError("issue has no created date")
        resolved = parse_timestamp(fields.get("resolutiondate"))
        status = fields.get("status") or {}

        return {
            "issue_key": record["key"],
            "summary": fields.get("summary") or "",
            "issue_type": (fields.get("issuetype") or {}).get("name"),
            "status": status.get("name"),
            "priority": (fields.get("priority") or {}).get("name"),
            "assignee": (fields.get("assignee") or {}).get("displayName") or "Unassigned",
            "reporter": (fields.get("reporter") or {}).get("displayName"),
            "created": to_iso(created),
            "resolved": to_iso(resolved),
            "resolution_days": round((resolved - created).total_seconds() / 86400, 2) if resolved else None,
            "IS_DONE": (status.get("statusCategory") or {}).get("key") == "done",
        }

    def record_label(self, record: dict) -> str:
        return str(record.get("key", "?"))

    def sort_key(self, row: dict) -> str:
        return row["created"]

    def summary(self, rows: list[dict]) -> str:
        return f"{sum(r['IS_DONE'] for r in rows)} done"
