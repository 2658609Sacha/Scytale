"""utils.py - small helpers shared by the pipeline steps."""
from __future__ import annotations

import csv
import json
from pathlib import Path

REPORT_FORMATS = ("csv", "parquet")


# --------------------------------------------------------------------------- #
# JSON
# --------------------------------------------------------------------------- #
def save_json(data, path) -> None:
    """Write data to path as pretty-printed JSON, creating folders as needed."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_json(path):
    """Read and parse a JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
def write_csv(rows: list[dict], columns: list[str], path) -> None:
    """Write only the given columns of rows to a CSV file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig adds a BOM so Excel on Windows displays special characters correctly.
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def require_parquet():
    """Import and return pandas, or explain how to install what Parquet needs.

    Imported here rather than at the top so that CSV-only users need neither package.
    """
    try:
        import pandas
        import pyarrow  # noqa: F401  (the engine pandas uses to write Parquet)
    except ImportError as exc:
        raise ImportError("Parquet output needs two optional packages: pip install pandas pyarrow") from exc
    return pandas


def write_parquet(rows: list[dict], columns: list[str], path) -> None:
    """Write only the given columns of rows to a Parquet file."""
    pandas = require_parquet()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pandas.DataFrame(rows, columns=columns).to_parquet(path, engine="pyarrow", index=False)
