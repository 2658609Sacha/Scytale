"""utils.py - small helpers shared by the pipeline steps."""
import json
from pathlib import Path


def save_json(data, path) -> None:
    """Write data to path as pretty-printed JSON, creating folders as needed."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def load_json(path):
    """Read and parse a JSON file."""
    return json.loads(Path(path).read_text(encoding="utf-8"))