"""The web version's glue (web/py/twinbrick_web.py), offline on the desktop: a synthetic site through the same
build the browser runs - Legolize it's layout core on the raster, exact cover, the downloads - and the nDOM50 rows
read with range requests."""
import json
import sys
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

from conftest import LAT, LON, ROOT

sys.path.insert(0, str(ROOT / "web" / "py"))
import twinbrick_web as tw  # noqa: E402


def test_a_site_in_bricks_and_its_downloads(world, tmp_path, monkeypatch):
    monkeypatch.setattr(tw, "OUT", tmp_path / "web")
    params = dict(lat=LAT, lon=LON, shape="square", size=[100, 100], rotation=0, scale=250, source="flat",
                  tree_style="lollipop", name="Test Ort", mesh=True, lang="en")
    s = json.loads(tw.build(json.dumps(params), lambda _t: None))
    st = s["stats"]
    assert st["bricks"] > 100 and st["floating"] == 0 and st["groups"] == 1    # loose crown tops dropped
    assert st["cells"] <= st["solid_cells"]                     # hollow: a shell of 3 plates
    rows = s["viewer"]["b"]
    assert len(rows) == st["bricks"] and rows == sorted(rows, key=lambda r: r[0])
    assert sum(p["count"] for p in s["parts"]) == st["bricks"]
    assert all(p["ldraw"] for p in s["parts"])                  # every plate has an LDraw number
    names = {c["name"] for c in s["viewer"]["colours"]}
    assert {"white", "red", "dark_bluish_grey"} <= names         # walls, roofs, the base (classic theme)
    out = tmp_path / "web" / "site"
    ldr = (out / "model.ldr").read_text().splitlines()
    parts = [ln for ln in ldr if ln.startswith("1 ")]
    assert len(parts) == st["bricks"] and sum(ln == "0 STEP" for ln in ldr) == st["layers"]
    assert all(len(ln.split()) == 15 and ln.endswith(".dat") for ln in parts)
    rec = json.loads((out / "site.json").read_text())
    assert rec["bricks_web"]["stats"]["bricks"] == st["bricks"]
    assert all("/" not in v for t in rec["tiles"] for v in t["files"].values())
    with zipfile.ZipFile(out / "Test_Ort.zip") as z:
        got = {n.split("/", 1)[1] for n in z.namelist()}
    assert {"model.ldr", "parts.csv", "parts.html", "site.json", "site_plan.png", "site.ply", "LIZENZEN.txt"} <= got


def test_the_plan_needs_no_download():
    p = tw.plan(dict(lat=LAT, lon=LON, shape="hexagon", size=85, scale=500, rotation="auto"))
    assert p["studs"] == [42, 36] and p["base_studs"] > 1000 and len(p["outline"]) == 6


def test_ndom_rows_by_range_requests(tmp_path):
    a = np.arange(400 * 300, dtype=np.float32).reshape(400, 300) / 7.0         # 400 rows of 0.5 m: 200 m
    src = tmp_path / "full.tif"
    tw.write_geotiff(src, a, (0.5, 0.5, 0.0), (0.0, 0.0, 0.0, 407000.0, 5683200.0, 0.0), rows_per_strip=1)
    data = src.read_bytes()                                                     # one row per strip, like nDOM50
    reads = []

    def read(url, lo, hi):
        reads.append(hi - lo + 1)
        return data[lo:hi + 1]
    box = (407010.0, 5683080.0, 407100.0, 5683120.0)                           # 40 m of the 200
    kept = tw.crop_tiff("x", len(data), box, tmp_path / "crop.tif", read, margin=5.0)
    assert kept is not None and kept[0] >= box[3] + 5 and kept[1] <= box[1] - 5
    assert sum(reads) < 0.5 * len(data)
    im = Image.open(tmp_path / "crop.tif")
    tie = im.tag_v2[33922]
    b = np.asarray(im, np.float32)
    r0 = int(round((5683200.0 - tie[4]) / 0.5))
    assert tie[4] == kept[0] and np.array_equal(b, a[r0:r0 + b.shape[0]])


# ------------------------------------------------------------------ OpenStreetMap: own data first, patience with busy servers
Q = ('[out:json][timeout:180][maxsize:1073741824];(\nway["highway"](49.410000,8.700000,49.412000,8.703000);\n'
     'way["building"](49.410000,8.700000,49.412000,8.703000);\n);out geom;')


def _el(i, lat, lon, **tags):
    return dict(type="way", id=i, tags=tags, bounds=dict(minlat=lat, maxlat=lat + 1e-4, minlon=lon, maxlon=lon + 1e-4))


def test_a_light_query_declares_what_its_area_needs():
    small = tw.light_query(Q)
    assert "[timeout:25][maxsize:5" in small and small.count("out geom;") == 1 and "1073741824" not in small
    big = tw.light_query(Q.replace("49.412000", "49.600000").replace("8.703000", "9.000000"))
    assert "[timeout:180][maxsize:1073741824]" in big
    assert tw.light_query("[out:json][timeout:90];way(1);out geom tags;").startswith("[out:json][timeout:90]")


def test_example_places_come_from_this_site(tmp_path, monkeypatch):
    import gzip
    els = [_el(1, 49.411, 8.701, building="yes"), _el(2, 49.411, 8.702, highway="path"), _el(3, 49.5, 8.9, highway="path")]
    files = {"osm/index.json": json.dumps([dict(bbox=[49.40, 8.69, 49.42, 8.72], file="a.json.gz", stand="2026-12-01T21:00:00Z")]).encode(),
             "osm/a.json.gz": gzip.compress(json.dumps(dict(elements=els)).encode())}
    monkeypatch.setattr(tw, "_base", lambda u, d, t: files[u.split("data/", 1)[1]])
    monkeypatch.setattr(tw, "LOCAL_OSM", "https://x/data/osm/index.json")
    monkeypatch.setattr(tw, "_osm_index", None)
    monkeypatch.setattr(tw.net, "CACHE", tmp_path)
    monkeypatch.setattr(tw.net, "request", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no server needed")))
    assert [e["id"] for e in tw.patient_overpass(Q)["elements"]] == [1, 2]
    q2 = Q.replace('way["building"](49.410000,8.700000,49.412000,8.703000);\n', "")
    assert [e["id"] for e in tw.patient_overpass(q2)["elements"]] == [2]


def test_busy_servers_are_asked_again_with_growing_pauses(tmp_path, monkeypatch):
    monkeypatch.setattr(tw, "LOCAL_OSM", None)
    monkeypatch.setattr(tw.net, "CACHE", tmp_path)
    monkeypatch.setattr(tw.net, "OVERPASS", list(tw.WEB_OVERPASS))
    asked, slept, told = [], [], []
    monkeypatch.setattr(tw.net, "say", told.append)

    def request(url, body, timeout):
        asked.append(url)
        if "private" in url:
            raise TimeoutError("no answer")
        if len(asked) < 8:
            raise tw.net.HTTPStatus(url, 504, "busy")
        return b'{"elements": []}'
    monkeypatch.setattr(tw.net, "request", request)
    assert tw.patient_overpass(Q, sleep=slept.append)["elements"] == []
    assert sum("private" in u for u in asked) == 2                       # a server that never answers is left alone
    assert slept == sorted(slept) and len(slept) >= 4 and slept[0] >= 5
    assert any("next try in" in x for x in told)
    n = len(asked)
    assert tw.patient_overpass(Q)["elements"] == [] and len(asked) == n   # the second time from the cache
