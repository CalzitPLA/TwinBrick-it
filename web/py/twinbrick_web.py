"""TwinBrick it in the browser: the glue between the web page (web/worker.js runs it in Pyodide, in a Web Worker)
and the engine - the same `twinbrick` package as on the desktop.

    import twinbrick_web
    twinbrick_web.use_transport(fn)              # requests through the browser (a synchronous XMLHttpRequest)
    summary = twinbrick_web.build(json.dumps(params), say)

What differs from the desktop:
- the bricks: Legolize it's native libraries (libigl, manifold3d, vtk) do not run in a browser. Its layout core does
  (`lego_engine.layout.layout_connected`: the greedy with the running bond, colour per brick, repair passes - pure
  numpy). Its input here is not a voxelised mesh but the site's raster itself: TwinBrick's tiles are 2.5D stud
  columns (plus lollipop trees), so each cell's share of material and its colour follow straight from the heights and
  colours per raster cell. Plain plates only (Legolize it's "bricky" look; no slopes, tiles or round bricks): a
  simplified web brick layout - the full Legolize it is the desktop version.
- the downloads: LDraw (.ldr, one step per layer), a parts list (CSV and HTML), site.json, the plan, the mesh (PLY)
  for the desktop Legolize it, in one zip.
- the data come through the browser; the Overpass servers are the ones in WEB_OVERPASS (operators in the EU).
- nDOM50 (uncompressed, one row per strip; the server answers Range requests): only the rows of the site's box are
  fetched and kept as a smaller GeoTIFF where the engine expects the tile (16 MB per km tile -> 2-4 MB for a site).
- the Geobasis NRW tile lists (index.json, 3.5 MB each) come from this site as one small file made by web/build.py
  (LOCAL_INDEX); where a tile was renamed since (a 404), the live index.json gives its new name.

The page shows nothing it has not computed here: `build` returns one JSON summary and writes the files to OUT.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import math
import random
import re
import struct
import time
import urllib.parse
import zipfile
from pathlib import Path
from typing import Callable, Dict, List, Optional

import numpy as np
from scipy import ndimage as ndi

from twinbrick import net, sources
from twinbrick.site import OBJ_NONE, PITCH, PLATE, Site, SiteSpec

from lego_engine.analysis import connectivity, stats as model_stats
from lego_engine.layout import BrickModel, check_cover, layout_connected
from lego_engine.palette import NAMES, PALETTE
from lego_engine.pipeline import Legolizer, LegoSettings
from lego_engine.system import DEFAULT_SIZES, BrickSystem, normalise_sizes
from lego_engine.voxelize import hollow

OUT = Path("/tmp/twinbrick")
VERSION = "0.1"
# Overpass servers for the web version: operators in the EU only (the visitor's browser talks to them directly):
# overpass-api.de (Germany) and Private.coffee (an Austrian association; overpass.kumi.systems is its former name)
WEB_OVERPASS = ["https://overpass-api.de/api/interpreter",
                "https://overpass.private.coffee/api/interpreter"]

# LDraw: plates by (short, long) side -> part number (LDraw = BrickLink design number); parts lie along x
LDRAW_PLATES = {(1, 1): "3024", (1, 2): "3023", (1, 3): "3623", (1, 4): "3710", (1, 6): "3666", (1, 8): "3460",
                (2, 2): "3022", (2, 3): "3021", (2, 4): "3020", (2, 6): "3795", (2, 8): "3034"}
# Legolize it's palette names -> LDraw colour codes (LDConfig.ldr)
LDRAW_COLOURS = {"red": 4, "blue": 1, "yellow": 14, "green": 2, "white": 15, "black": 0, "orange": 25,
                 "light_grey": 7, "dark_grey": 8, "azure": 322, "lime": 27, "tan": 19, "dark_tan": 28,
                 "reddish_brown": 70, "medium_nougat": 84, "bright_light_orange": 191, "light_yellow": 18,
                 "cream": 503, "dark_orange": 484, "light_bluish_grey": 71, "lavender": 31, "dark_purple": 85,
                 "dark_blue": 272, "medium_blue": 73, "sand_blue": 379, "dark_red": 320, "dark_green": 288,
                 "light_nougat": 78, "nougat": 92, "pearl_gold": 297, "flat_silver": 179, "dark_bluish_grey": 72}
COLOUR_DE = {"red": "Rot", "blue": "Blau", "yellow": "Gelb", "green": "Grün", "white": "Weiß", "black": "Schwarz",
             "orange": "Orange", "light_grey": "Hellgrau (alt)", "dark_grey": "Dunkelgrau (alt)", "azure": "Azurblau",
             "lime": "Limette", "tan": "Beige", "dark_tan": "Dunkelbeige", "reddish_brown": "Rotbraun",
             "medium_nougat": "Mittel-Nougat", "bright_light_orange": "Hellorange", "light_yellow": "Hellgelb",
             "cream": "Creme", "dark_orange": "Dunkelorange", "light_bluish_grey": "Hellgrau",
             "lavender": "Lavendel", "dark_purple": "Dunkelviolett", "dark_blue": "Dunkelblau",
             "medium_blue": "Mittelblau", "sand_blue": "Sandblau", "dark_red": "Dunkelrot",
             "dark_green": "Dunkelgrün", "light_nougat": "Hell-Nougat", "nougat": "Nougat",
             "pearl_gold": "Perlgold", "flat_silver": "Silber (matt)", "dark_bluish_grey": "Dunkelgrau"}

say: Callable[[str], None] = print
ranged: Optional[Callable[[str, int, int], bytes]] = None     # (url, first byte, last byte) -> bytes
_crops: Dict[str, tuple] = {}                                  # nDOM tile name -> (top, bottom) northing kept


LOCAL_INDEX: Optional[str] = None          # URL of the NRW tile lists on this site (web/build.py: nrw_tiles.json.gz)
_base: Optional[Callable] = None
_lists: Optional[Dict[str, list]] = None   # product -> [[name, size], ...] from LOCAL_INDEX
_live: Dict[str, Dict[tuple, str]] = {}    # product -> tile -> name, from the live index.json (after a 404)
_PRODUCT_OF = {path: prod for prod, (path, _res) in sources.NRW_PRODUCTS.items()}


def use_transport(fn, ranged_fn=None, local_index: Optional[str] = None) -> None:
    """Requests through the browser: fn(url, data, timeout) -> bytes (twinbrick.net.transport); ranged_fn(url, a, b)
    -> bytes a..b of the file (for the nDOM50 rows); local_index: the NRW tile lists on this site."""
    global ranged, _base, LOCAL_INDEX, LOCAL_OSM
    _base = fn
    net.transport = _web_transport
    net.OVERPASS[:] = WEB_OVERPASS
    ranged = (lambda url, a, b: _renamed(url, lambda u: ranged_fn(u, a, b))) if ranged_fn else None
    LOCAL_INDEX = local_index
    LOCAL_OSM = local_index.rsplit("/", 1)[0] + "/osm/index.json" if local_index else None
    net.overpass = patient_overpass


# ------------------------------------------------------------------ OpenStreetMap: own data of the example places, patience
LOCAL_OSM: Optional[str] = None            # URL of data/osm/index.json on this site: [{bbox, file, stand}], see web/build.py
_osm_index: Optional[list] = None
_BBOX = re.compile(r"\((-?\d+\.\d+),(-?\d+\.\d+),(-?\d+\.\d+),(-?\d+\.\d+)\)")
WAITS = (6, 14, 30, 50, 70)                # seconds between the rounds: the servers ask for exponential backoff


def query_box(query: str) -> Optional[tuple]:
    m = _BBOX.search(query)
    return tuple(float(x) for x in m.groups()) if m else None


def light_query(query: str) -> str:
    """The same query with limits that fit its area. Overpass admits a query by the memory and time it declares: one
    that announces 1 GiB for a few streets is the first to be turned away on a busy evening."""
    b = query_box(query)
    if not b:
        return query
    km2 = (b[2] - b[0]) * 111.32 * (b[3] - b[1]) * 111.32 * math.cos(math.radians(b[0]))
    t, mib = int(min(180, 25 + 20 * km2)), int(min(1024, 48 + 64 * km2))
    return re.sub(r"\[timeout:\d+\](\[maxsize:\d+\])?", f"[timeout:{t}][maxsize:{mib * 1048576}]", query, count=1)


def osm_from_site(query: str) -> Optional[dict]:
    """The answer of a site query from this site's own data, when it covers the box (the example places)."""
    global _osm_index
    b = query_box(query)
    if not LOCAL_OSM or not b or "out geom;" not in query:
        return None
    try:
        if _osm_index is None:
            _osm_index = json.loads(_base(LOCAL_OSM, None, 60))
        for e in _osm_index:
            s, w, n, o = e["bbox"]
            if not (s <= b[0] and w <= b[1] and n >= b[2] and o >= b[3]):
                continue
            body = _base(LOCAL_OSM.rsplit("/", 1)[0] + "/" + e["file"], None, 120)
            if body[:2] == b"\x1f\x8b":
                body = gzip.decompress(body)
            return dict(elements=select_elements(json.loads(body)["elements"], b, 'way["building"]' in query),
                        stand=e.get("stand"))
    except Exception as ex:  # noqa: BLE001 - then the servers
        say(f"  OpenStreetMap data of this site not readable ({ex}): asking the servers")
    return None


def select_elements(elements: list, box: tuple, buildings: bool) -> list:
    """Of a larger area: what a query of `box` would have returned (objects whose bounds touch it)."""
    out = []
    for el in elements:
        g = el.get("bounds") or ({"minlat": el["lat"], "maxlat": el["lat"], "minlon": el["lon"], "maxlon": el["lon"]}
                                 if "lat" in el else None)
        if g and (g["maxlat"] < box[0] or g["minlat"] > box[2] or g["maxlon"] < box[1] or g["minlon"] > box[3]):
            continue
        t = el.get("tags", {})
        if not buildings and ("building" in t or "building:part" in t) and not any(
                k in t for k in ("highway", "railway", "waterway", "natural", "landuse", "leisure", "place", "man_made")):
            continue
        out.append(el)
    return out


def patient_overpass(query: str, timeout: float = 100, rounds: int = 6, sleep: Callable[[float], None] = time.sleep) -> dict:
    """net.overpass for the browser: own data first, small limits, growing pauses, servers that never answer are left."""
    key = net.CACHE / "overpass" / (hashlib.sha1(query.encode()).hexdigest() + ".json")
    if key.exists():
        return json.loads(key.read_text())
    d = osm_from_site(query)
    if d is not None:
        net.say(f"  OpenStreetMap: {len(d['elements'])} objects from this site (data as of {(d.get('stand') or '')[:10]})")
    else:
        body = urllib.parse.urlencode({"data": light_query(query)}).encode()
        silent: Dict[str, int] = {}
        last: Optional[Exception] = None
        for n in range(rounds):
            alive = [u for u in net._mirrors() if silent.get(u, 0) < 2] or net._mirrors()[:1]
            for url in alive:
                host = urllib.parse.urlparse(url).netloc
                try:
                    d = json.loads(net.request(url, body, min(timeout, 75)))
                    if "elements" not in d or "error" in (d.get("remark") or "").lower():
                        raise RuntimeError(d.get("remark", "no elements"))
                    (net.CACHE / "overpass").mkdir(parents=True, exist_ok=True)
                    (net.CACHE / "overpass" / "last_good.txt").write_text(url)
                    break
                except net.HTTPStatus as ex:
                    last = ex
                    net.say(f"  OpenStreetMap server {host}: busy (HTTP {ex.code}) - trying another")
                except Exception as ex:  # noqa: BLE001 - no answer, or an error instead of data
                    last = ex
                    silent[url] = silent.get(url, 0) + 1
                    net.say(f"  OpenStreetMap server {host}: no answer - trying another")
                d = None
            if d is not None:
                break
            if n + 1 < rounds:
                wait = int(WAITS[min(n, len(WAITS) - 1)] * (0.85 + 0.3 * random.random()))
                net.say(f"  OpenStreetMap: all servers busy, next try in {wait} s (round {n + 2} of {rounds})")
                sleep(wait)
        if d is None:
            raise RuntimeError(f"OpenStreetMap (Overpass) failed on every server: {last}")
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text(json.dumps(d))
    return d


def _nrw_product(url: str) -> Optional[str]:
    if not url.startswith(sources.NRW_BASE + "/"):
        return None
    return _PRODUCT_OF.get(url[len(sources.NRW_BASE) + 1:].rsplit("/", 1)[0])


def _local_lists() -> Dict[str, list]:
    global _lists
    if _lists is None:
        _lists = {}
        if LOCAL_INDEX:
            try:
                body = _base(LOCAL_INDEX, None, 60)
                if body[:2] == b"\x1f\x8b":
                    body = gzip.decompress(body)
                _lists = json.loads(body)["products"]
            except Exception as ex:  # noqa: BLE001 - then the live index.json
                say(f"  NRW tile list of this site not readable ({ex}): the live index instead")
    return _lists


def _web_transport(url: str, data: Optional[bytes], timeout: float) -> bytes:
    prod = _nrw_product(url) if data is None else None
    if prod and url.endswith("/index.json") and prod in _local_lists():
        files = [{"name": n, "size": str(sz)} for n, sz in _local_lists()[prod]]
        return json.dumps({"datasets": [{"files": files}]}).encode()
    return _renamed(url, lambda u: _base(u, data, timeout))


def _renamed(url: str, get: Callable[[str], bytes]) -> bytes:
    """get(url); on a 404 of a Geobasis tile whose name came from this site's list: the tile's name in the live
    index.json (Geobasis renames a tile when it is flown again: the year in its name)."""
    try:
        return get(url)
    except net.HTTPStatus as ex:
        prod = _nrw_product(url)
        if ex.code != 404 or not prod or url.endswith("/index.json") or not _lists:
            raise
        key = sources._nrw_key(url.rsplit("/", 1)[1])
        if prod not in _live:
            say(f"  {url.rsplit('/', 1)[1]}: renamed since - reading the live tile list")
            idx = json.loads(_base(url.rsplit("/", 1)[0] + "/index.json", None, 120))
            _live[prod] = {sources._nrw_key(f["name"]): f["name"] for d in idx.get("datasets", [])
                           for f in d.get("files", []) if sources._nrw_key(f["name"])}
        name = _live[prod].get(key)
        if not name or url.endswith("/" + name):
            raise
        return get(url.rsplit("/", 1)[0] + "/" + name)


# ------------------------------------------------------------------ nDOM50: only the rows of the site
_TYPES = {2: ("s", 1), 3: ("H", 2), 4: ("I", 4), 11: ("f", 4), 12: ("d", 8), 16: ("Q", 8)}


def crop_tiff(url: str, size: int, box, dest: Path, read: Callable[[str, int, int], bytes],
              margin: float = 25.0) -> Optional[tuple]:
    """The rows of an uncompressed float32 GeoTIFF (strips) that cover the grid box's northings (plus a margin), read
    with three range requests and written to `dest` as a GeoTIFF of those rows. Returns the northings kept (top,
    bottom), or None when the file is not of that kind or the crop would not save much (then nothing is written)."""
    head = read(url, 0, 7)
    e = "<" if head[:2] == b"II" else ">"
    if struct.unpack(e + "H", head[2:4])[0] != 42:
        return None
    ifd = struct.unpack(e + "I", head[4:8])[0]
    tail = read(url, ifd, min(size - 1, ifd + 65535) if size and size > ifd else ifd + 65535)   # the IFD and,
    # in Geobasis' files (IFD at the end), its arrays

    def at(off: int, n: int) -> bytes:
        if ifd <= off and off + n <= ifd + len(tail):
            return tail[off - ifd:off - ifd + n]
        return read(url, off, off + n - 1)
    tags = {}
    for k in range(struct.unpack(e + "H", tail[:2])[0]):
        tag, typ, cnt, raw = struct.unpack(e + "HHI4s", tail[2 + 12 * k:14 + 12 * k])
        if typ not in _TYPES or tag not in (256, 257, 258, 259, 273, 277, 278, 279, 284, 339, 33550, 33922):
            continue
        fmt, sz = _TYPES[typ]
        data = raw[:sz * cnt] if sz * cnt <= 4 else at(struct.unpack(e + "I", raw)[0], sz * cnt)
        tags[tag] = struct.unpack(e + fmt * cnt, data)
    first = lambda t, d=None: tags.get(t, (d,))[0]
    if (first(259, 1) != 1 or first(258) != 32 or first(339, 1) != 3 or first(277, 1) != 1 or first(284, 1) != 1
            or 33550 not in tags or 33922 not in tags):
        return None
    W, H, rps = first(256), first(257), first(278, first(257))
    offs, counts = tags[273], tags[279]
    px, tie = tags[33550][0], tags[33922]
    y0 = tie[4]
    e0, n0, e1, n1 = box
    r0 = max(0, int(math.floor((y0 - n1 - margin) / px)))
    r1 = min(H, int(math.ceil((y0 - n0 + margin) / px)))
    if r1 <= r0 or r1 - r0 > 0.8 * H:
        return None
    s0, s1 = r0 // rps, (r1 - 1) // rps + 1
    if any(offs[i] + counts[i] != offs[i + 1] for i in range(s0, s1 - 1)):
        return None
    data = read(url, offs[s0], offs[s1 - 1] + counts[s1 - 1] - 1)
    rows0, rows = s0 * rps, min(H, s1 * rps) - s0 * rps
    a = np.frombuffer(data, dtype=e + "f4")[:rows * W].reshape(rows, W)
    top = y0 - rows0 * px
    write_geotiff(dest, a, tags[33550], tie[:4] + (top,) + tie[5:])
    return top, top - rows * px


def write_geotiff(dest: Path, a: np.ndarray, scale, tie, rows_per_strip: int = 0) -> None:
    """A float32 GeoTIFF (little-endian, uncompressed; one strip, or strips of `rows_per_strip` rows) with its pixel
    scale and tie point - what the engine reads."""
    a = np.ascontiguousarray(a, "<f4")
    h, w = a.shape
    rps = rows_per_strip if 0 < rows_per_strip < h else h
    n = -(-h // rps)
    entries = [(256, 4, 1, w), (257, 4, 1, h), (258, 3, 1, 32), (259, 3, 1, 1), (262, 3, 1, 1), (273, 4, n, "offs"),
               (277, 3, 1, 1), (278, 4, 1, rps), (279, 4, n, "counts"), (284, 3, 1, 1), (339, 3, 1, 3),
               (33550, 12, 3, "scale"), (33922, 12, 6, "tie")]
    extra = 8 + 2 + 12 * len(entries) + 4
    where = {"scale": extra, "tie": extra + 24, "offs": extra + 72, "counts": extra + 72 + 4 * n}
    data_off = extra + 72 + 8 * n
    counts = [min(rps, h - k * rps) * w * 4 for k in range(n)]
    offs = [data_off + k * rps * w * 4 for k in range(n)]
    out = bytearray(b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", len(entries)))
    for tag, typ, cnt, val in entries:
        if isinstance(val, str):
            if cnt == 1:                                     # a single strip: the value itself
                val = (offs if val == "offs" else counts)[0]
                out += struct.pack("<HHII", tag, typ, cnt, val)
            else:
                out += struct.pack("<HHII", tag, typ, cnt, where[val])
        elif typ == 3:
            out += struct.pack("<HHIHH", tag, typ, cnt, val, 0)
        else:
            out += struct.pack("<HHII", tag, typ, cnt, val)
    out += struct.pack("<I", 0)
    out += struct.pack("<3d", *[float(x) for x in scale[:3]]) + struct.pack("<6d", *[float(x) for x in tie[:6]])
    out += struct.pack(f"<{n}I", *offs) + struct.pack(f"<{n}I", *counts)
    out += a.tobytes()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    tmp.write_bytes(bytes(out))
    tmp.replace(dest)


_geotiff_init = sources.GeoTiffTiles.__init__


def _geotiff_init_web(self, index, box, nodata_below: float = -1000.0):
    """sources.GeoTiffTiles in the browser: nDOM50 tiles cut to the box's rows before the engine opens them."""
    if ranged is not None and index.product == "ndom50":
        e0, n0, e1, n1 = box
        for t in index.tiles_for(box):
            name = index.names.get(t)
            if name is None:
                continue
            dest = net.CACHE / "nrw" / index.product / name
            need = (min(n1, t[1] * 1000 + 1000), max(n0, t[1] * 1000))
            kept = _crops.get(name)
            if dest.exists() and (kept is None or (kept[0] >= need[0] and kept[1] <= need[1])):
                continue                                     # the whole tile, or a crop that covers the box
            try:
                got = crop_tiff(index.url + name, index.sizes.get(t, 0), box, dest, ranged)
            except Exception as ex:  # noqa: BLE001 - any surprise: the whole tile instead
                say(f"  {name}: rows not readable ({ex}) - the whole tile")
                got = None
            if got:
                _crops[name] = got
                say(f"  download {name}: rows {got[0] - t[1] * 1000:.0f}..{got[1] - t[1] * 1000:.0f} m of the km tile "
                    f"({dest.stat().st_size / 1e6:.1f} MB of {index.sizes.get(t, 0) / 1e6:.1f} MB)")
            elif dest.exists() and kept is not None:
                dest.unlink()                                # a crop too small for this box: fetch the tile
                _crops.pop(name, None)
    _geotiff_init(self, index, box, nodata_below)


sources.GeoTiffTiles.__init__ = _geotiff_init_web


# ------------------------------------------------------------------ the site
def spec_from(params: Dict) -> SiteSpec:
    """The page's settings -> SiteSpec. Sizes in metres; rotation None = along the buildings."""
    shape = params.get("shape", "hexagon")
    size = params.get("size", [85.0, 85.0])
    if not isinstance(size, (list, tuple)):
        size = [float(size), float(size)]
    rot = params.get("rotation", "auto")
    source = params.get("source", "auto")              # auto | world (no NRW data) | nrw | flat (tests: no download)
    terrain = {"world": "terrarium", "nrw": "nrw", "flat": "flat"}.get(source, "auto")
    buildings = {"world": "osm", "nrw": "lod2", "flat": "osm"}.get(source, "auto")
    trees = params.get("trees", "auto")
    if source in ("world", "flat") and trees in ("auto", "ndom"):
        trees = "osm"
    return SiteSpec(lat=float(params["lat"]), lon=float(params["lon"]), shape=shape,
                    size=(float(size[0]), float(size[1] if len(size) > 1 else size[0])),
                    rotation=None if rot in (None, "auto") else float(rot),
                    hex_orientation=params.get("hex", "flat"), scale=float(params.get("scale", 500)),
                    vertical=float(params.get("vertical", 1.0)), terrain=terrain, buildings=buildings, trees=trees,
                    tree_style=params.get("tree_style", "auto"), theme=params.get("theme", "classic"),
                    name=_slug(params.get("name") or "twinbrick_site"))


def plan(params: Dict) -> Dict:
    """The tile's studs and size without any download (for the page's preview)."""
    site = Site(spec_from(params), say=lambda _t: None)
    p = site.plan()[0]
    rings = [r.tolist() for r in site.stud_outline_latlon(0, 0)]
    return dict(studs=list(p["studs"]), base_studs=p["base_studs"], size_cm=list(p["size_cm"]),
                area_m2=p["area_m2"], stud_m=site.layout.stud, plate_m=site.plate_m,
                outline=site.outline_latlon(0, 0).tolist(), stud_rings=rings, nrw_mb=nrw_estimate(site, params))


_sizes: Dict[str, Dict[tuple, int]] = {}


def nrw_estimate(site: Site, params: Dict) -> Optional[float]:
    """MB the site's Geobasis NRW tiles will take (DGM1 and LoD2 whole, nDOM50 its rows), from this site's tile
    lists - None outside NRW, for the worldwide data, or without the lists."""
    if params.get("source", "auto") not in ("auto", "nrw") or not (site.crs.zone == 32 and
                                                                     sources.in_nrw(site.lat, site.lon)):
        return None
    if net.transport is None or not _local_lists():
        return None
    if not _sizes:
        for prod, files in _local_lists().items():
            _sizes[prod] = {sources._nrw_key(n): sz for n, sz in files}
    box = site.fetch_box()
    total = 0
    for t in sources.NRWIndex.tiles_for(None, box):
        total += _sizes.get("dgm1", {}).get(t, 0) + _sizes.get("lod2", {}).get(t, 0)
        rows = (min(box[3], t[1] * 1000 + 1000) - max(box[1], t[1] * 1000) + 50) / 1000
        total += _sizes.get("ndom50", {}).get(t, 0) * (min(1.0, rows) if rows <= 0.8 else 1.0)
    return round(total / 1e6, 1)


def build(params_json: str, progress: Callable[[str], None] = print) -> str:
    """Fetch, build the tile, lay the bricks, write the downloads to OUT. Returns the summary as JSON."""
    global say
    say = progress
    params = json.loads(params_json)
    if net.transport is not None:
        net.OVERPASS[:] = WEB_OVERPASS                   # these two only, never another host
    t_all = time.time()
    spec = spec_from(params)
    out = OUT / "site"
    out.mkdir(parents=True, exist_ok=True)
    for f in out.iterdir():
        if f.is_file():
            f.unlink()
    site = Site(spec, say=say)
    times = {}
    t0 = time.time()
    site.fetch()
    times["fetch_s"] = round(time.time() - t0, 1)
    t0 = time.time()
    tiles = site.build(out, mesh=bool(params.get("mesh", True)))
    times["tile_s"] = round(time.time() - t0, 1)
    tile = tiles[0]
    t0 = time.time()
    say("bricks: simplified web layout (Legolize it's layout core, plates) ...")
    br = lay_bricks(site, tile)
    times["bricks_s"] = round(time.time() - t0, 1)
    t0 = time.time()
    files = write_downloads(site, tile, br, out, params)
    times["export_s"] = round(time.time() - t0, 1)
    times["total_s"] = round(time.time() - t_all, 1)
    st = br["stats"]
    say(f"{st['bricks']} parts in {st['layers']} layers, {st['groups']} group(s), {st['floating']} floating  "
        f"[{times['bricks_s']:.1f} s]")
    rec = json.loads((out / "site.json").read_text())
    return json.dumps(dict(viewer=br["viewer"], stats=st, parts=br["parts"], times=times, files=files,
                           site=dict(place=rec["place"], shape=rec["shape"], scale=rec["scale"],
                                     orientation=rec["orientation"], sources=rec["sources"],
                                     attribution=rec["attribution"], tile=rec["tiles"][0], notes=site.notes,
                                     name=spec.name)))


def cache_info() -> Dict:
    """What this session has already loaded from Geobasis NRW (kept in the worker's memory for the next try)."""
    files = [f for f in (net.CACHE / "nrw").rglob("*") if f.is_file() and not f.name.endswith("_index.json")
             and not f.name.endswith(".part")] if (net.CACHE / "nrw").exists() else []
    return dict(nrw_files=len(files), nrw_mb=round(sum(f.stat().st_size for f in files) / 1e6, 1))


# ------------------------------------------------------------------ bricks from the raster
def cells(site: Site, tile) -> Dict:
    """Occupancy and colours per cell (stud x stud x plate) straight from the tile's raster: the share of material
    with Legolize it's sampling (3 heights per plate; every raster cell of the stud), the colour of the surface a
    cell shows (the top where the top lies in it, else the side: wall/tree above the ground, ground colour below it,
    the base colour on the tile's outer side and in the lowest plate), lollipop trees as their trunk and crown."""
    S = site.sub
    ni, nj = tile.studs.shape
    zmm = lambda z: np.maximum((np.asarray(z, float) - site.datum) * site.mm * site.spec.vertical, PLATE)
    top = np.where(tile.region, zmm(tile.top), 0.0)
    ground = np.minimum(zmm(tile.ground), top)
    tree_tops = [float(zmm(t["top"])) for t in tile.trees]
    nz = int(math.ceil(max([float(top.max())] + tree_tops) / PLATE)) + 1
    idx = {n: k for k, n in enumerate(NAMES)}
    pal = np.array([PALETTE[n] for n in NAMES])

    def snap(rgb):                                     # the theme's colours are palette colours: nearest in RGB
        flat = rgb.reshape(-1, 3)
        uniq, inv = np.unique(np.round(flat, 4), axis=0, return_inverse=True)
        k = np.argmin(((uniq[:, None, :] - pal[None]) ** 2).sum(-1), axis=1)
        return k[inv.ravel()].reshape(rgb.shape[:-1]).astype(np.int16)

    top_c, side_c, ground_c = snap(tile.top_rgb), snap(tile.side_rgb), snap(tile.ground_rgb)
    base_c = idx[site.palette["base"]]
    border = tile.studs & ~ndi.binary_erosion(np.pad(tile.studs, 1), structure=[[0, 1, 0], [1, 1, 1], [0, 1, 0]])[1:-1, 1:-1]
    border_r = np.repeat(np.repeat(border, S, 0), S, 1)
    t3 = top * 3.0 / PLATE - 0.5                       # samples below the top: ceil(t3 - 3k), clipped to 0..3
    kt = np.ceil(top / PLATE - 1e-6).astype(int) - 1  # the plate the top lies in
    frac = np.zeros((ni, nj, nz), np.float32)
    colour = np.full((ni, nj, nz), -1, np.int16)
    ncol = len(NAMES)
    for k in range(nz):
        c = np.clip(np.ceil(t3 - 3 * k), 0, 3)
        frac[:, :, k] = c.reshape(ni, S, nj, S).sum(axis=(1, 3)) / (3.0 * S * S)
        present = tile.region & (kt >= k)
        if not present.any():
            continue
        zmid = (k + 0.5) * PLATE
        col = np.where(kt == k, top_c, np.where(zmid < ground, np.where(border_r, base_c, ground_c), side_c))
        if k == 0:
            col = np.where(kt == 0, top_c, base_c)
        w = np.where(kt == k, 2, 1) * present          # the top surface counts double
        counts = np.zeros((ni, nj, ncol), np.int32)
        si = np.repeat(np.arange(ni), S)[:, None] * np.ones((1, nj * S), int)
        sj = np.ones((ni * S, 1), int) * np.repeat(np.arange(nj), S)[None, :]
        np.add.at(counts, (si[present], sj[present], col[present]), w[present])
        has = counts.sum(-1) > 0
        colour[:, :, k] = np.where(has, counts.argmax(-1), -1)
    frac[~tile.studs] = 0.0
    # lollipop trees: trunk (one stud, from a plate below the ground into the crown) and crown (an ellipsoid with a
    # flat underside at a fifth of its height) - the bodies twinbrick.mesh.tree_meshes makes, sampled 3 x 3 x 3
    sub = (np.arange(3) + 0.5) / 3
    for t in tile.trees:
        zg, zb, zt = float(zmm(t["ground"])) - PLATE, float(zmm(t["bottom"])), float(zmm(t["top"]))
        if zt - zb < PLATE:
            continue
        cut = zb + 0.2 * (zt - zb)
        cx, cy = (t["i"] + 0.5) * PITCH, (t["j"] + 0.5) * PITCH
        rx = t["r"] * site.mm
        rz = (zt - zb) / 2
        cz = (zb + zt) / 2
        r_st = int(math.ceil(rx / PITCH)) + 1
        i0, i1 = max(0, t["i"] - r_st), min(ni, t["i"] + r_st + 1)
        j0, j1 = max(0, t["j"] - r_st), min(nj, t["j"] + r_st + 1)
        k0, k1 = max(0, int(zg // PLATE)), min(nz, int(math.ceil(zt / PLATE)) + 1)
        I, J, K = np.meshgrid(np.arange(i0, i1), np.arange(j0, j1), np.arange(k0, k1), indexing="ij")
        X = (I[..., None, None, None] + sub[:, None, None]) * PITCH
        Y = (J[..., None, None, None] + sub[None, :, None]) * PITCH
        Z = (K[..., None, None, None] + sub[None, None, :]) * PLATE
        crown = (((X - cx) / rx) ** 2 + ((Y - cy) / rx) ** 2 + ((Z - cz) / rz) ** 2 <= 1.0) & (Z >= cut)
        trunk = (I[..., None, None, None] == t["i"]) & (J[..., None, None, None] == t["j"]) & \
                (Z >= zg) & (Z <= cut + PLATE / 2) & np.ones_like(X, bool)
        fc = crown.reshape(*I.shape, -1).mean(-1)
        ft = (trunk & ~crown).reshape(*I.shape, -1).mean(-1)
        blk = frac[i0:i1, j0:j1, k0:k1]
        cblk = colour[i0:i1, j0:j1, k0:k1]
        tree_cell = (fc + ft >= 0.5) & (blk < 0.5)
        cblk[tree_cell] = np.where(ft[tree_cell] > fc[tree_cell], idx[site.palette["trunk"]],
                                   idx[site.palette[t["colour"]]])
        frac[i0:i1, j0:j1, k0:k1] = np.maximum(blk, np.minimum(1.0, fc + ft))
    return dict(frac=frac, colour=colour, nz=nz)


def lay_bricks(site: Site, tile, shell: int = 3, threshold: float = 0.5) -> Dict:
    """Legolize it's layout on the cells: hollow (a shell of 3 plates), one colour per visible brick, the running
    bond and the repair passes; exact cover checked. Returns the viewer data, stats and the parts list."""
    c = cells(site, tile)
    occ_full = c["frac"] >= threshold - 1e-9
    occ = hollow(occ_full, shell)
    snapped = np.where(occ, np.maximum(c["colour"], 0), -2).astype(np.int32)
    missing = occ & (c["colour"] < 0)                 # a cell filled without a colour (rounding): its column's colour
    if missing.any():
        snapped[missing] = NAMES.index(site.palette["ground"])
    inside = ndi.binary_erosion(occ, structure=ndi.generate_binary_structure(3, 1), border_value=0)
    labels = snapped.copy()
    labels[inside] = -1
    sizes = normalise_sizes(DEFAULT_SIZES, 8)
    model = layout_connected(occ, sizes, 0, 1.5, labels=labels)
    model, occ, dropped = drop_loose_tops(model, occ)
    problems = check_cover(model, occ)
    if problems:
        raise RuntimeError("the brick layout is not exact: " + "; ".join(problems[:3]))
    rgb = Legolizer._source_colours(model, (np.zeros(occ.shape + (3,)), labels, snapped), LegoSettings())
    st = model_stats(model, BrickSystem(), "plate")
    con = connectivity(model)
    names = [NAMES[int(np.argmin(((np.array([PALETTE[n] for n in NAMES]) - c_) ** 2).sum(1)))] for c_ in rgb]
    cols, cidx, rows, parts = [], {}, [], {}
    for n, b in enumerate(model.bricks):
        nm = names[n]
        if nm not in cidx:
            cidx[nm] = len(cols)
            cols.append(nm)
        rows.append([b.layer, b.i, b.j, b.w, b.d, 0, 0, cidx[nm]])
        key = (min(b.w, b.d), max(b.w, b.d), nm)
        parts[key] = parts.get(key, 0) + 1
    order = np.argsort([r[0] for r in rows], kind="stable")
    rows = [rows[i] for i in order]
    counts = {}
    for r in rows:
        counts[r[7]] = counts.get(r[7], 0) + 1
    viewer = dict(cell=[PITCH, PITCH, PLATE], kinds=[""],
                  colours=[dict(hex="#%02x%02x%02x" % tuple(int(round(v * 255)) for v in PALETTE[nm]), name=nm,
                                parts=counts.get(k, 0)) for k, nm in enumerate(cols)],
                  b=rows, floating=[int(np.where(order == f)[0][0]) for f in con["floating"]])
    part_list = [dict(w=a, d=b_, colour=nm, colour_de=COLOUR_DE.get(nm, nm), ldraw=LDRAW_PLATES.get((a, b_), ""),
                      ldraw_colour=LDRAW_COLOURS.get(nm, 16),
                      hex="#%02x%02x%02x" % tuple(int(round(v * 255)) for v in PALETTE[nm]), count=n)
                 for (a, b_, nm), n in sorted(parts.items(), key=lambda kv: (kv[0][2], -kv[0][0] * kv[0][1]))]
    stats = dict(bricks=st["bricks"], layers=st["layers"], groups=con["groups"], floating=len(con["floating"]),
                 stable=bool(st.get("stable", not con["floating"])), size_mm=st["size_mm"],
                 cells=int(occ.sum()), solid_cells=int(occ_full.sum()), grid=list(occ.shape), dropped=dropped)
    return dict(model=model, names=names, viewer=viewer, stats=stats, parts=part_list)


def drop_loose_tops(model, occ, rounds: int = 3):
    """Small parts (1x1, 1x2) that hold on to nothing and carry nothing go: the topmost plate of a tree crown that the
    greedy left without a part below it to clip onto (the desktop Legolize it keeps them as "floating"). Returns the
    model, the occupancy without them and how many went."""
    occ = occ.copy()
    dropped = 0
    for _ in range(rounds):
        con = connectivity(model)
        nz = model.ids.shape[2]
        loose = set()
        for f in con["floating"]:
            b = model.bricks[f]
            carries = b.layer + 1 < nz and (model.ids[b.i:b.i + b.w, b.j:b.j + b.d, b.layer + 1] >= 0).any()
            if b.w * b.d <= 2 and not carries:
                loose.add(f)
        if not loose:
            break
        keep = [b for n, b in enumerate(model.bricks) if n not in loose]
        ids = np.full(model.ids.shape, -1, np.int32)
        for n, b in enumerate(keep):
            ids[b.i:b.i + b.w, b.j:b.j + b.d, b.layer] = n
        for f in loose:
            b = model.bricks[f]
            occ[b.i:b.i + b.w, b.j:b.j + b.d, b.layer] = False
        model = BrickModel(bricks=keep, ids=ids, sizes=model.sizes, layer_axis=dict(model.layer_axis))
        dropped += len(loose)
    return model, occ, dropped


# ------------------------------------------------------------------ downloads
def ldraw(model, names: List[str], title: str, attribution: List[str]) -> str:
    """The bricks as an LDraw model: one STEP per plate layer (LDraw viewers show it as building steps). x = the
    model's right, LDraw -y = up, LDraw z = the model's back; 1 stud = 20 LDU, 1 plate = 8 LDU."""
    lines = [f"0 {title}", f"0 Name: {_slug(title)}.ldr", "0 Author: TwinBrick it (web)",
             "0 // made with TwinBrick it (github.com/CalzitPLA/TwinBrick-it), simplified web brick layout"]
    lines += [f"0 // data: {a}" for a in attribution]
    by_layer: Dict[int, list] = {}
    for n, b in enumerate(model.bricks):
        by_layer.setdefault(b.layer, []).append((b, names[n]))
    for k in sorted(by_layer):
        for b, nm in by_layer[k]:
            part = LDRAW_PLATES.get((min(b.w, b.d), max(b.w, b.d)))
            if part is None:
                continue
            x = (b.i + b.w / 2) * 20
            z = (b.j + b.d / 2) * 20
            y = -(b.layer + 1) * 8
            rot = "1 0 0 0 1 0 0 0 1" if b.w >= b.d else "0 0 1 0 1 0 -1 0 0"
            lines.append(f"1 {LDRAW_COLOURS.get(nm, 16)} {x:g} {y:g} {z:g} {rot} {part}.dat")
        lines.append("0 STEP")
    return "\r\n".join(lines) + "\r\n"


def parts_csv(parts: List[Dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["part", "size", "ldraw_id", "colour", "colour_de", "ldraw_colour", "count"])
    for p in parts:
        w.writerow([f"Plate {p['w']} x {p['d']}", f"{p['w']}x{p['d']}", p["ldraw"], p["colour"], p["colour_de"],
                    p["ldraw_colour"], p["count"]])
    return buf.getvalue()


def parts_html(parts: List[Dict], title: str, stats: Dict, attribution: List[str], lang: str = "de") -> str:
    de = lang != "en"
    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    rows = "".join(
        f'<tr><td><span class="sw" style="background:{p["hex"]}"></span>{esc(p["colour_de"] if de else p["colour"].replace("_", " "))}</td>'
        f'<td>{"Platte" if de else "Plate"} {p["w"]} × {p["d"]}</td><td>{p["ldraw"]}</td><td>{p["ldraw_colour"]}</td>'
        f'<td class="n">{p["count"]}</td></tr>' for p in parts)
    total = sum(p["count"] for p in parts)
    head = ("Farbe", "Teil", "LDraw-Nr.", "LDraw-Farbe", "Anzahl") if de else \
        ("Colour", "Part", "LDraw no.", "LDraw colour", "Count")
    note = ("Vereinfachte Web-Version (nur Platten); die volle Legolize-it-Version gibt es für den Desktop: "
            "github.com/CalzitPLA/TwinBrick-it" if de else
            "Simplified web version (plates only); the full Legolize it version is the desktop one: "
            "github.com/CalzitPLA/TwinBrick-it")
    size = stats.get("size_mm", [0, 0, 0])
    return f"""<!doctype html><html lang="{'de' if de else 'en'}"><head><meta charset="utf-8">
<title>{esc(title)} – {'Teileliste' if de else 'Parts list'}</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;margin:24px;color:#222}}table{{border-collapse:collapse}}
td,th{{border-bottom:1px solid #ddd;padding:4px 10px;text-align:left}}td.n{{text-align:right}}
.sw{{display:inline-block;width:14px;height:14px;border:1px solid #888;margin-right:6px;vertical-align:-2px}}
small{{color:#555}}</style></head><body>
<h1>{esc(title)}</h1>
<p>{total} {'Teile' if de else 'parts'} · {stats.get('layers', 0)} {'Lagen' if de else 'layers'} ·
{size[0] / 10:.1f} × {size[1] / 10:.1f} × {size[2] / 10:.1f} cm</p>
<table><tr>{''.join(f'<th>{h}</th>' for h in head)}</tr>{rows}</table>
<p><small>{note}</small></p>
<p><small>{'Daten' if de else 'Data'}: {'; '.join(esc(a) for a in attribution)}</small></p>
</body></html>"""


def write_downloads(site: Site, tile, br: Dict, out: Path, params: Dict) -> Dict:
    rec = json.loads((out / "site.json").read_text())
    for t in rec.get("tiles", []):                   # file names, not the worker's paths
        t["files"] = {k: Path(v).name for k, v in t.get("files", {}).items()}
    rec["bricks_web"] = dict(engine=f"TwinBrick it web {VERSION} (Pyodide): Legolize it's layout core on the raster, "
                                    "plates only (simplified; the desktop version lays slopes, tiles and round bricks)",
                             stats=br["stats"], parts=[{k: p[k] for k in ("w", "d", "colour", "ldraw", "count")}
                                                       for p in br["parts"]])
    (out / "site.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    name = site.spec.name or "twinbrick_site"
    title = params.get("title") or name.replace("_", " ")
    attribution = rec.get("attribution", [])
    (out / "model.ldr").write_text(ldraw(br["model"], br["names"], title, attribution))
    (out / "parts.csv").write_text(parts_csv(br["parts"]))
    (out / "parts.html").write_text(parts_html(br["parts"], title, br["stats"], attribution, params.get("lang", "de")))
    (out / "LIZENZEN.txt").write_text(
        "TwinBrick it (github.com/CalzitPLA/TwinBrick-it), GPL-3.0; brick layout: Legolize it's layout core "
        "(github.com/CalzitPLA/Legolize-it).\r\nData - please keep these notes with what you share:\r\n"
        + "".join(f"- {a}\r\n" for a in attribution))
    zpath = out / f"{name}.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in ("model.ldr", "parts.csv", "parts.html", "site.json", "site_plan.png", "site.ply", "LIZENZEN.txt"):
            if (out / f).exists():
                z.write(out / f, f"{name}/{f}")
    return {f.name: f.stat().st_size for f in sorted(out.iterdir()) if f.is_file()}


def _slug(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9äöüÄÖÜß_-]+", "_", str(s)).strip("_")
    return (s or "twinbrick_site")[:60]
