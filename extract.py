"""extract.py - the extract step shared by every integration.

BaseExtractor owns everything that is the same for every API: HTTP retries, rate-limit
waits, saving raw JSON, resuming and recording failures. An integration subclasses it and
fills in the hooks that describe its API (see integrations/ and ai_utils/ARCHITECTURE.md).
"""
from __future__ import annotations

import argparse
import logging
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterator

import requests

from utils import load_json, save_json

log = logging.getLogger(__name__)


def retry_after_seconds(resp: requests.Response) -> float | None:
    """Seconds to wait according to the Retry-After header, or None if absent or unreadable.

    The header may hold a number of seconds or an HTTP date.
    """
    value = resp.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(float(int(value)), 0.0)
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max((when - datetime.now(timezone.utc)).total_seconds(), 0.0)


class BaseExtractor(ABC):
    """Template for "list items, enrich each one, save the raw JSON"."""

    # Folder inside --output-dir. None means the source's registered name; "" means no subfolder.
    output_subdir: str | None = None
    items_file = "items.json"          # the raw list, as returned by list_items()
    failed_file = "failed_items.json"  # items whose enrichment failed
    items_dir = "items"                # parent of the one-file-per-item folder
    id_key = "id"                      # name of the id field in failed_file
    item_noun = "items"                # used in log messages
    # Reuse items saved by an earlier run. Turn off when items can change after being saved.
    resume = True

    max_retries = 3
    request_timeout = 30  # seconds
    progress_every = 25   # items

    def __init__(self, out_dir, session: requests.Session | None = None) -> None:
        self.out_dir = Path(out_dir)
        self._session = session

    @property
    def session(self) -> requests.Session:
        """The authenticated session, built on first use."""
        if self._session is None:
            self._session = self.build_session()
        return self._session

    # ----------------------------------------------------------------------- #
    # Hooks every integration must implement
    # ----------------------------------------------------------------------- #
    @classmethod
    @abstractmethod
    def add_arguments(cls, parser: argparse.ArgumentParser) -> None:
        """Add this source's own command-line options."""

    @classmethod
    @abstractmethod
    def from_args(cls, args: argparse.Namespace, out_dir: Path) -> BaseExtractor:
        """Create an extractor from parsed options and environment variables."""

    @property
    @abstractmethod
    def scope(self) -> str:
        """Folder name that keeps items from different repos/projects apart."""

    @abstractmethod
    def build_session(self) -> requests.Session:
        """Return an authenticated session. Raise ValueError if credentials are missing."""

    @abstractmethod
    def paginate(self, url: str, params: dict | None = None,
                 items_key: str | None = None) -> Iterator[dict]:
        """Yield items across all pages, lazily, so callers can stop early."""

    @abstractmethod
    def list_items(self) -> list[dict]:
        """Return the items to process."""

    @abstractmethod
    def item_id(self, item: dict) -> str | int:
        """Return the item's unique id. Also its file name, so it must be filename-safe."""

    # ----------------------------------------------------------------------- #
    # Optional hooks
    # ----------------------------------------------------------------------- #
    def enrich(self, item: dict) -> dict:
        """Make any extra calls for one item and return the record to save."""
        return item

    def rate_limit_wait(self, resp: requests.Response) -> float | None:
        """Seconds to wait if resp says we are rate limited, otherwise None."""
        if resp.status_code != 429:
            return None
        seconds = retry_after_seconds(resp)
        return None if seconds is None else seconds + 1

    def progress_note(self) -> str:
        """Extra text for the periodic progress message."""
        return ""

    # ----------------------------------------------------------------------- #
    # Shared behaviour
    # ----------------------------------------------------------------------- #
    def get(self, url: str, params: dict | None = None) -> requests.Response:
        """Single place for every GET: handles rate limits, transient errors and 404s.

        Returns the response for any 2xx or 404 (the caller decides what a 404 means).
        Raises requests.RequestException for anything else, once retries are exhausted.
        """
        for attempt in range(1, self.max_retries + 1):
            is_last_attempt = attempt == self.max_retries
            backoff = 2 ** attempt

            # Network-level failures (timeouts, dropped connections): back off and retry.
            try:
                resp = self.session.get(url, params=params, timeout=self.request_timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if is_last_attempt:
                    raise
                log.warning("Network error (%s). Retrying in %ss", exc, backoff)
                time.sleep(backoff)
                continue

            if resp.status_code == 404 or 200 <= resp.status_code < 300:
                return resp

            wait = self.rate_limit_wait(resp)
            if wait is not None and not is_last_attempt:
                log.warning("Rate limited. Sleeping %.0fs before retrying", wait)
                time.sleep(wait)
                continue

            if resp.status_code >= 500 and not is_last_attempt:
                log.warning("Server error %s. Retrying in %ss", resp.status_code, backoff)
                time.sleep(backoff)
                continue

            # APIs usually explain the problem in the body, which HTTPError leaves out.
            log.error("HTTP %s for %s: %s", resp.status_code, url, resp.text[:500])
            resp.raise_for_status()
            raise requests.HTTPError(f"Unexpected status {resp.status_code} for {url}", response=resp)

        raise RuntimeError(f"Exhausted retries for {url}")  # defensive, should be unreachable

    def run(self) -> list[dict]:
        """List the items, enrich each one and save raw JSON as we go. Returns the records."""
        self.session  # build it now, so missing credentials fail before any work is done

        extract_dir = self.out_dir / "extract"
        item_dir = extract_dir / self.items_dir / self.scope

        items = self.list_items()
        save_json(items, extract_dir / self.items_file)

        records: list[dict] = []
        failed: list[dict] = []
        for i, item in enumerate(items, start=1):
            item_id = self.item_id(item)
            item_file = item_dir / f"{item_id}.json"

            # Resume support: reuse anything already fetched on a previous run.
            if self.resume and item_file.exists():
                records.append(load_json(item_file))
                continue

            try:
                record = self.enrich(item)
            except requests.RequestException as exc:
                log.error("Failed to fetch data for %s: %s", item_id, exc)
                failed.append({self.id_key: item_id, "error": str(exc)})
                continue  # no file written, so a rerun will retry this item

            save_json(record, item_file)
            records.append(record)

            if i % self.progress_every == 0:
                note = self.progress_note()
                log.info("Processed %d/%d %s%s", i, len(items), self.item_noun,
                         f" ({note})" if note else "")

        save_json(failed, extract_dir / self.failed_file)
        save_json(records, extract_dir / "extract.json")  # combined output of this step
        log.info("Extract finished: %d %s ok, %d failed", len(records), self.item_noun, len(failed))
        return records
