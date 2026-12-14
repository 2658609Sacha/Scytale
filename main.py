"""main.py - entry point: runs extract, then transform, producing the CSV report."""
import argparse
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

from extract import run_extract
from transform import run_transform
from utils import load_json

log = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a PR review/checks report from GitHub.")
    parser.add_argument("--owner", default="home-assistant", help="GitHub organisation or user")
    parser.add_argument("--repo", default="core", help="Repository name")
    parser.add_argument("--max-prs", type=int, default=50, help="Maximum merged PRs to fetch")
    parser.add_argument("--output-dir", default="output", help="Folder for step outputs")
    parser.add_argument("--skip-extract", action="store_true",
                        help="Reuse an existing output/extract/extract.json instead of calling GitHub")
    return parser.parse_args()


def main() -> None:
    load_dotenv()  # reads GITHUB_TOKEN from .env into the environment
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = parse_args()
    out_dir = Path(args.output_dir)

    # Step 1: extract
    if args.skip_extract:
        extract_file = out_dir / "extract" / "extract.json"
        if not extract_file.exists():
            raise SystemExit(f"{extract_file} not found. Run once without --skip-extract first.")
        records = load_json(extract_file)
        log.info("Skipped extract, loaded %d records from %s", len(records), extract_file)
    else:
        records = run_extract(
            token=os.getenv("GITHUB_TOKEN"),
            owner=args.owner,
            repo=args.repo,
            max_prs=args.max_prs,
            out_dir=out_dir,
        )

    # Step 2: transform
    run_transform(records, out_dir)
    log.info("Done. Report written to %s", out_dir / "report" / "report.csv")


if __name__ == "__main__":
    main()