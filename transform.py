"""transform.py - the transform step shared by every integration.

BaseTransformer loops over the extracted records, skips malformed ones, sorts the rows and
writes the detailed JSON and the report. The rules themselves live in each integration
(for example integrations/github/transform.py).
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from pathlib import Path

from utils import REPORT_FORMATS, save_json, write_csv, write_parquet

log = logging.getLogger(__name__)


class BaseTransformer(ABC):
    """Template for "turn raw records into report rows"."""

    columns: list[str] = []  # the report columns, in order; each subclass defines its own
    sort_reverse = True      # newest first, when sort_key() is a date

    def __init__(self, out_dir, report_format: str = "csv") -> None:
        if report_format not in REPORT_FORMATS:
            raise ValueError(f"Unknown report format {report_format!r}, expected one of {REPORT_FORMATS}")
        self.out_dir = Path(out_dir)
        self.report_format = report_format

    @property
    def report_path(self) -> Path:
        return self.out_dir / "report" / f"report.{self.report_format}"

    # ----------------------------------------------------------------------- #
    # Hooks
    # ----------------------------------------------------------------------- #
    @abstractmethod
    def transform_record(self, record: dict) -> dict:
        """Return one row: every report column, plus any extra detail for transform.json."""

    def record_label(self, record: dict) -> str:
        """Identify a record in log messages."""
        return str(record.get("id", "?"))

    def sort_key(self, row: dict):
        """Value to sort rows by. The default keeps the extracted order."""
        return 0

    def summary(self, rows: list[dict]) -> str:
        """Extra text for the final log message."""
        return ""

    # ----------------------------------------------------------------------- #
    # Shared behaviour
    # ----------------------------------------------------------------------- #
    def run(self, records: list[dict]) -> list[dict]:
        """Transform all records; save detailed JSON and the final report."""
        rows: list[dict] = []
        for record in records:
            try:
                rows.append(self.transform_record(record))
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                log.error("Skipping %s, malformed record: %r", self._safe_label(record), exc)

        rows.sort(key=self.sort_key, reverse=self.sort_reverse)
        save_json(rows, self.out_dir / "transform" / "transform.json")

        write = write_parquet if self.report_format == "parquet" else write_csv
        write(rows, self.columns, self.report_path)

        note = self.summary(rows)
        log.info("Transform finished: %d rows%s", len(rows), f" ({note})" if note else "")
        return rows

    def _safe_label(self, record) -> str:
        """record_label() for records that may be too broken to label."""
        try:
            return self.record_label(record)
        except (KeyError, TypeError, AttributeError):
            return "?"
