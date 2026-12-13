"""main.py - entry point. Currently runs the extract step; transform comes next."""
import argparse
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

from extract import run_extract

log = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Extract merged PR data from GitHub.")
    parser.add_argument("--owner", default="home-assistant", help="GitHub organisation or user")
    parser.add_argument("--repo", default="core", help="Repository name")
    parser.add_argument("--max-prs", type=int, default=200, help="Maximum merged PRs to fetch")
    parser.add_argument("--output-dir", default="output", help="Folder for step outputs")
    return parser.parse_args()


def main() -> None:
    load_dotenv()  # reads GITHUB_TOKEN from .env into the environment
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = parse_args()

    records = run_extract(
        token=os.getenv("GITHUB_TOKEN"),
        owner=args.owner,
        repo=args.repo,
        max_prs=args.max_prs,
        out_dir=Path(args.output_dir),
    )
    log.info("Done. %d PR records written to %s", len(records), Path(args.output_dir) / "extract.json")


if __name__ == "__main__":
    main()