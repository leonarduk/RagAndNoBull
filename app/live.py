"""What every live lookup shares: reading <corpus>/live.yaml, and a careful download."""
from __future__ import annotations

import datetime as dt
import email.utils
import http.client
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Callable, Collection

import yaml

from app.fetch import _ssl_context

FOUND = "found"
NOT_FOUND = "not_found"  # a correct result: the source has nothing for this request
INVALID = "invalid_request"
LOOKUP_FAILED = "lookup_failed"

MAX_DOWNLOAD = 30_000_000  # bytes
DOWNLOAD_SECONDS = 60
USER_AGENT = "live-travel-lookup/0.1"


class LiveConfigError(Exception):
    """<corpus>/live.yaml is missing or malformed."""


class LookupFailed(Exception):
    """The source could not be reached or read."""


@dataclass(frozen=True)
class Download:
    body: bytes
    updated_at: dt.datetime | None  # when the source says it last changed


Downloader = Callable[[str], Download]


def load_section(corpus_dir: str | Path, name: str, required: Collection[str], optional: Collection[str] = ()) -> dict | None:
    """One source's settings from live.yaml, or None when the corpus does not have that source."""
    path = Path(corpus_dir) / "live.yaml"
    try:
        section = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get(name)
    except (OSError, yaml.YAMLError, AttributeError) as exc:
        raise LiveConfigError(f"cannot read {path}: {exc}") from exc
    if section is None:
        return None
    if not isinstance(section, dict) or not all(isinstance(section.get(key), str) for key in required):
        raise LiveConfigError(f"{path}: {name} needs {', '.join(sorted(required))}")
    if unknown := set(section) - set(required) - set(optional):
        raise LiveConfigError(f"{path}: unknown {name} settings: {', '.join(sorted(map(str, unknown)))}")
    return section


def phrases(section: dict, key: str) -> tuple[str, ...]:
    value = section.get(key) or []
    if not are_strings(value):
        raise LiveConfigError(f"live.yaml: {key} must be a list of phrases")
    return tuple(value)


def check_https(*urls: str) -> None:
    if not all(url.startswith("https://") for url in urls):
        raise LiveConfigError("live.yaml: every address a lookup contacts must start with https://")


def are_strings(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


class _SameHostRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl)[:2] != urllib.parse.urlsplit(req.full_url)[:2]:
            raise LookupFailed("the source redirected to another address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str, max_bytes: int = MAX_DOWNLOAD, seconds: float = DOWNLOAD_SECONDS) -> Download:
    """Fetch one file, within a size and time limit, without following redirects to other hosts."""
    opener = urllib.request.build_opener(_SameHostRedirects, urllib.request.HTTPSHandler(context=_ssl_context()))
    deadline, body = monotonic() + seconds, bytearray()
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=20) as response:
            while part := response.read1(65_536):
                body += part
                if len(body) > max_bytes:
                    raise LookupFailed(f"the download is larger than {max_bytes} bytes")
                if monotonic() > deadline:
                    raise LookupFailed(f"the download took longer than {seconds} seconds")
            length, updated = response.headers.get("Content-Length"), response.headers.get("Last-Modified")
    except urllib.error.HTTPError as exc:
        raise LookupFailed(f"HTTP {exc.code}") from exc
    except (OSError, http.client.HTTPException) as exc:  # OSError includes URLError and timeouts
        raise LookupFailed(f"cannot reach the source: {exc}") from exc
    if length and length.isdigit() and int(length) != len(body):
        raise LookupFailed("the download was cut short")
    return Download(bytes(body), _http_date(updated))


def _http_date(text: str | None) -> dt.datetime | None:
    try:
        parsed = email.utils.parsedate_to_datetime(text or "")
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def stamp(moment: dt.datetime | None) -> str | None:
    return moment.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if moment else None


def parse_day(text: str) -> dt.date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text, re.ASCII):
        raise ValueError("the date must look like 2030-01-31")
    return dt.date.fromisoformat(text)
