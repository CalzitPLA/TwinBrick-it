"""Downloads with a cache (~/.cache/twinbrick-it), retries, and an Overpass client with mirrors.

Every file is fetched once and kept: elevation tiles, NRW tiles and Overpass answers (keyed by the query's hash).
Requests carry a generic user agent and nothing about the user; the only thing a server learns is the area asked for.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Optional

CACHE = Path(os.environ.get("TWINBRICK_CACHE", Path.home() / ".cache" / "twinbrick-it"))
AGENT = "legolize-it-geo/0.1"            # generic: nothing about the user
OVERPASS = ["https://overpass-api.de/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
            "https://overpass.private.coffee/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter"]

say: Callable[[str], None] = print

# How a request goes out. None: urllib (the desktop). The web version (twinbrick in Pyodide, in a browser's Web Worker:
# web/) sets a function (url, data, timeout) -> the answer's body as bytes, raising HTTPStatus on an HTTP error; the
# browser then sets its own headers and decompresses.
transport: Optional[Callable[[str, Optional[bytes], float], bytes]] = None


class Offline(RuntimeError):
    pass


class HTTPStatus(RuntimeError):
    """An HTTP error answer (404, 429, 502 ...)."""

    def __init__(self, url: str, code: int, reason: str = ""):
        super().__init__(f"HTTP {code}{' ' + reason if reason else ''}: {url}")
        self.url, self.code = url, int(code)


def request(url: str, data: Optional[bytes] = None, timeout: float = 120) -> bytes:
    """One request (a POST when `data` is given): the answer's body, decompressed. Raises HTTPStatus on an HTTP
    error, other exceptions on network errors."""
    if transport is not None:
        return transport(url, data, timeout)
    req = urllib.request.Request(url, data=data, headers={"User-Agent": AGENT, "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            return body
    except urllib.error.HTTPError as ex:
        raise HTTPStatus(url, ex.code, str(ex.reason or "")) from ex


def offline() -> bool:
    return os.environ.get("TWINBRICK_OFFLINE", "") not in ("", "0")


def fetch(url: str, dest: Path, retries: int = 4, timeout: float = 120, data: Optional[bytes] = None) -> Path:
    """The file at `url`, downloaded once to `dest` (atomically). Raises FileNotFoundError on a 404."""
    dest = Path(dest)
    if dest.exists():
        return dest
    if offline():
        raise Offline(f"offline and not cached: {url}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for n in range(retries):
        try:
            body = request(url, data, timeout)
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(body)
            tmp.replace(dest)
            return dest
        except HTTPStatus as ex:
            if ex.code == 404:
                raise FileNotFoundError(url) from ex
            last = ex
        except Exception as ex:  # noqa: BLE001 - network errors of any kind: retry
            last = ex
        time.sleep(2.0 * (n + 1))
    raise RuntimeError(f"download failed: {url}: {last}")


def fetch_json(url: str, dest: Path, max_age_days: Optional[float] = None) -> dict:
    dest = Path(dest)
    if dest.exists() and max_age_days is not None and time.time() - dest.stat().st_mtime > max_age_days * 86400 \
            and not offline():
        try:
            dest.unlink()
        except OSError:
            pass
    return json.loads(fetch(url, dest).read_text())


def _mirrors():
    """The Overpass servers, the one that answered last first (busy servers come and go: 2026-11, the main one was
    often "at capacity" while a mirror answered in seconds)."""
    try:
        last = (CACHE / "overpass" / "last_good.txt").read_text().strip()
    except OSError:
        last = ""
    return sorted(OVERPASS, key=lambda u: u != last)


def overpass(query: str, timeout: float = 100, rounds: int = 3) -> dict:
    """The answer of an Overpass query (JSON), cached by the query's hash; the servers are tried in turn, a few rounds
    with growing pauses."""
    key = CACHE / "overpass" / (hashlib.sha1(query.encode()).hexdigest() + ".json")
    if key.exists():
        return json.loads(key.read_text())
    if offline():
        raise Offline("offline and the OpenStreetMap query is not cached")
    body = urllib.parse.urlencode({"data": query}).encode()
    last, wait = None, 2.0
    mirrors = _mirrors()
    for n in range(rounds * len(mirrors)):
        url = mirrors[n % len(mirrors)]
        try:
            d = json.loads(request(url, body, timeout))
            if "elements" not in d:
                raise RuntimeError(d.get("remark", "no elements"))
            if d.get("remark") and "error" in d["remark"].lower():
                raise RuntimeError(d["remark"])
            key.parent.mkdir(parents=True, exist_ok=True)
            key.write_text(json.dumps(d))
            (key.parent / "last_good.txt").write_text(url)
            return d
        except Exception as ex:  # noqa: BLE001 - busy servers answer 429/502/504 or time out: the next one
            last = ex
            say(f"  OpenStreetMap server {urllib.parse.urlparse(url).netloc}: {ex} - trying another")
            if (n + 1) % len(mirrors) == 0:                   # a whole round failed: wait before the next
                time.sleep(wait)
                wait = min(wait * 3, 60)
    raise RuntimeError(f"OpenStreetMap (Overpass) failed on every server: {last}")
