"""Download corpus sources into a git-ignored folder, recording the retrieval date.

Documents are never committed unless the licence allows it; only the URLs are. The retrieval
date written here is the one every answer cites.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import ssl
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from app.sources import SourceEntry

USER_AGENT = "RagAndNoBull/0.0 (portfolio project; https://github.com/leonarduk/RagAndNoBull)"

# opener(url) -> (body bytes, content-type header value)
Opener = Callable[[str], tuple[bytes, str]]


class FetchError(Exception):
    """A source could not be downloaded."""


def _ssl_context() -> ssl.SSLContext:
    """Verify against the system's trusted roots plus certifi's when it is installed.

    Python on Windows only sees roots Windows has already cached, so valid sites can fail without certifi.
    """
    context = ssl.create_default_context()
    try:
        import certifi
    except ImportError:
        return context
    context.load_verify_locations(certifi.where())
    return context


def _urllib_opener(url: str) -> tuple[bytes, str]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en"})
    try:
        with urllib.request.urlopen(request, timeout=60, context=_ssl_context()) as response:
            return response.read(), response.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        raise FetchError(f"{url} returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        hint = ""
        if isinstance(getattr(exc, "reason", None), ssl.SSLCertVerificationError):
            hint = " (if the site's certificate is valid, install the root certificates: pip install 'ragandnobull[certs]')"
        raise FetchError(f"cannot reach {url}: {exc}{hint}") from exc


def _extension(content_type: str, url: str) -> str:
    kind = content_type.split(";")[0].strip().lower()
    if kind == "application/pdf" or url.lower().endswith(".pdf"):
        return ".pdf"
    if kind in ("text/html", "application/xhtml+xml") or url.lower().endswith((".html", ".htm")):
        return ".html"
    return ".txt"


def meta_path(raw_dir: Path, source_id: str) -> Path:
    return raw_dir / f"{source_id}.meta.json"


def _archive(raw_dir: Path, meta: dict) -> None:
    """Move the current copy of a source to history/<id>/<retrieval date>-<hash>/ so old results stay reproducible."""
    target = raw_dir / "history" / meta["id"] / f"{meta['retrieved_on']}-{meta['sha256'][:12]}"
    target.mkdir(parents=True, exist_ok=True)
    for path in (raw_dir / meta["file"], meta_path(raw_dir, meta["id"])):
        if path.exists():
            path.replace(target / path.name)


def fetch_source(
    entry: SourceEntry,
    raw_dir: str | Path,
    opener: Opener | None = None,
    today: dt.date | None = None,
    refresh: bool = False,
) -> Path:
    """Download one source and write <id>.<ext> plus <id>.meta.json.

    Skips a source already downloaded from the same URL unless refresh is set. A replaced copy is archived.
    """
    raw_dir = Path(raw_dir)
    current = read_meta(raw_dir, entry.id)
    if current and current["url"] == entry.url and not refresh:
        return raw_dir / current["file"]
    body, content_type = (opener or _urllib_opener)(entry.url)
    if not body:
        raise FetchError(f"{entry.url} returned an empty body")
    raw_dir.mkdir(parents=True, exist_ok=True)
    if current:
        _archive(raw_dir, current)
    file_name = entry.id + _extension(content_type, entry.url)
    (raw_dir / file_name).write_bytes(body)
    meta = {
        "id": entry.id,
        "url": entry.url,
        "file": file_name,
        "content_type": content_type,
        "retrieved_on": (today or dt.datetime.now(dt.UTC).date()).isoformat(),
        "sha256": hashlib.sha256(body).hexdigest(),
        "bytes": len(body),
    }
    meta_path(raw_dir, entry.id).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return raw_dir / file_name


def read_meta(raw_dir: str | Path, source_id: str) -> dict | None:
    path = meta_path(Path(raw_dir), source_id)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
