"""On-disk HTTP cache: response body plus ETag / Last-Modified, one pair of files per URL.

Layout: `<root>/<host>/<path segments>/<name>.body` and `<name>.meta.json`. Segments are
reduced to safe characters, so a URL can never point outside `root`. The meta file stores the
full URL and is checked on read, so two URLs that sanitize to the same name never mix.
"""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9._-]")
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"}
for number in range(1, 10):
    WINDOWS_RESERVED.add(f"COM{number}")
    WINDOWS_RESERVED.add(f"LPT{number}")


@dataclass
class CacheEntry:
    url: str
    content: bytes
    etag: str | None
    last_modified: str | None


def safe_segment(segment: str) -> str:
    """Return a file-name-safe version of one URL path segment ("" if it should be dropped)."""
    cleaned = UNSAFE_CHARS.sub("_", segment)
    if cleaned == "" or cleaned == ".":
        return ""
    if cleaned.endswith("."):
        # Windows drops trailing dots from names, and ".." must never mean "parent folder".
        cleaned = cleaned + "_"
    stem = cleaned.split(".")[0].upper()
    if stem in WINDOWS_RESERVED:
        cleaned = "_" + cleaned
    return cleaned


class DiskCache:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def base_path(self, url: str) -> Path:
        """Return the path for `url` without the `.body` / `.meta.json` suffix."""
        parts = urlsplit(url)
        host = safe_segment(parts.netloc)
        if host == "":
            raise ValueError(f"URL has no host: {url}")
        segments: list[str] = []
        for raw in parts.path.split("/"):
            segment = safe_segment(raw)
            if segment != "":
                segments.append(segment)
        if len(segments) == 0 or parts.path.endswith("/"):
            segments.append("_index")
        if parts.query != "":
            digest = hashlib.sha256(parts.query.encode("utf-8")).hexdigest()[:16]
            segments[-1] = segments[-1] + "@" + digest
        path = self.root / host
        for segment in segments:
            path = path / segment
        return path

    def get(self, url: str) -> CacheEntry | None:
        base = self.base_path(url)
        meta_path = with_suffix(base, ".meta.json")
        body_path = with_suffix(base, ".body")
        if not meta_path.is_file() or not body_path.is_file():
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(meta, dict) or meta.get("url") != url:
            return None
        return CacheEntry(
            url=url,
            content=body_path.read_bytes(),
            etag=meta.get("etag"),
            last_modified=meta.get("last_modified"),
        )

    def put(self, url: str, content: bytes, etag: str | None, last_modified: str | None) -> None:
        base = self.base_path(url)
        base.parent.mkdir(parents=True, exist_ok=True)
        meta_path = with_suffix(base, ".meta.json")
        # Remove the old meta first: if writing the body fails part way, the entry reads as
        # missing instead of pairing the old validators with a new body.
        meta_path.unlink(missing_ok=True)
        write_atomic(with_suffix(base, ".body"), content)
        meta = {"url": url, "etag": etag, "last_modified": last_modified}
        write_atomic(meta_path, json.dumps(meta, indent=2).encode("utf-8"))


def with_suffix(base: Path, suffix: str) -> Path:
    return base.with_name(base.name + suffix)


def write_atomic(path: Path, data: bytes) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(data)
    os.replace(temp, path)
