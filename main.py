"""main.py - entry point: runs extract, then transform, for one data source.

    python main.py                      # GitHub, the default source
    python main.py github --max-prs 10
    python main.py jira --mock
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

from integrations import REGISTRY
from utils import REPORT_FORMATS, load_json, require_parquet

DEFAULT_SOURCE = "github"
log = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    """One subcommand per registered source: its own options plus the shared ones."""
    parser = argparse.ArgumentParser(
        description="Extract data from an API and build a report.",
        epilog=f"Without a source, '{DEFAULT_SOURCE}' is used. "
               "Run 'python main.py <source> --help' to see a source's options.",
    )
    subparsers = parser.add_subparsers(dest="source", required=True, metavar="source")
    for name, source in REGISTRY.items():
        sub = subparsers.add_parser(name, help=source.help, description=source.help)
        source.extractor.add_arguments(sub)
        sub.add_argument("--output-dir", default="output", help="Folder for step outputs (default: output)")
        sub.add_argument("--format", choices=REPORT_FORMATS, default="csv", help="Report format (default: csv)")
        sub.add_argument("--skip-extract", action="store_true",
                         help="Reuse the existing extract.json instead of calling the API")
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Options with no source in front (e.g. "--max-prs 10") belong to the default source.
    if not argv or (argv[0].startswith("-") and argv[0] not in ("-h", "--help")):
        argv.insert(0, DEFAULT_SOURCE)
    return build_parser().parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    load_dotenv()  # reads credentials from .env into the environment
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = parse_args(argv)
    source = REGISTRY[args.source]
    subdir = source.extractor.output_subdir
    out_dir = Path(args.output_dir) / (args.source if subdir is None else subdir)

    if args.format == "parquet":
        require_parquet()  # fail now rather than after a long extract

    # Step 1: extract
    if args.skip_extract:
        extract_file = out_dir / "extract" / "extract.json"
        if not extract_file.exists():
            raise SystemExit(f"{extract_file} not found. Run once without --skip-extract first.")
        records = load_json(extract_file)
        log.info("Skipped extract, loaded %d records from %s", len(records), extract_file)
    else:
        records = source.extractor.from_args(args, out_dir).run()

    # Step 2: transform
    transformer = source.transformer(out_dir, args.format)
    transformer.run(records)
    log.info("Done. Report written to %s", transformer.report_path)


if __name__ == "__main__":
    main()
