"""Build the web version of TwinBrick it - a static folder that runs in the visitor's browser (no server code).

    python3 web/build.py OUT_DIR [--cache DIR] [--full-scipy]

OUT_DIR gets:
    index.html, app.js, app.css, worker.js       the page (web/)
    pyodide/        the Pyodide core and only the packages the engine needs: numpy, scipy (stripped to ndimage and
                    what it imports, unless --full-scipy), Pillow, trimesh (pure Python, from PyPI); a lock file
                    listing only those
    py/twinbrick_web.zip   twinbrick's engine (not the window), Legolize it's layout core, the glue (web/py)
    vendor/         Leaflet (the map), three.js r128 + OrbitControls (the 3D view, from twinbrick/vendor)
    img/            the Burg Altena picture (docs/images)
    data/nrw_tiles.json.gz   Geobasis NRW's tile lists (name, size) of DGM1, nDOM50 and LoD2 (~0.7 MB instead of the
                    three index.json of 3.5 MB each per visit; from twinbrick's cache when younger than 30 days)
    licenses/       the licences of everything shipped
Every download is pinned by its sha256 and kept in the cache (default ~/.cache/twinbrick-it/web), so a rebuild needs no
network. Nothing in OUT_DIR loads anything from another server; the page itself asks before it contacts the map and
data servers.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import shutil
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

PYODIDE = "314.0.8"
CORE = (f"https://github.com/pyodide/pyodide/releases/download/{PYODIDE}/pyodide-core-{PYODIDE}.tar.bz2",
        "ff3e5f9d9bc8e98ff30b99515535fc24d375994f47a978c61975d653e162ca37")
CORE_FILES = {"pyodide.mjs": "pyodide.esm.js", "pyodide.asm.mjs": "pyodide.asm.js",     # .js: any server types it
              "pyodide.asm.wasm": "pyodide.asm.wasm", "python_stdlib.zip": "python_stdlib.zip"}
PACKAGES = ("numpy", "scipy", "pillow")              # from Pyodide's own build (sha256 from its lock file)
PACKAGE_URL = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE}/full/"
TRIMESH = ("https://files.pythonhosted.org/packages/24/83/72e812f772daee66651f468c7b2535fa05eac27db26df7e614cae823c832/"
           "trimesh-4.11.5-py3-none-any.whl", "b225a94c8af79569f7167ca7eaaab4fd05c260da58a075599453d655835258ef")
LEAFLET = ("https://registry.npmjs.org/leaflet/-/leaflet-1.9.4.tgz",
           "84c65a256e50657896f54c33bd857b6849ebe94c817803be818bf32a3dde0b77")
# scipy: what `scipy.ndimage` needs (it imports scipy.special, whose Cython part imports scipy.linalg and its
# openblas); the rest of scipy stays out
SCIPY_KEEP = ("scipy/_lib/", "scipy/_external/", "scipy/ndimage/", "scipy/special/", "scipy/linalg/", "scipy.libs/")
SCIPY_DROP = ("/tests/", "/_precompute/", "scipy/_external/pyprima/", "scipy/_external/cobyqa/")
# Legolize it: the layout core and what its package imports when loaded (no window, no exports, no native libraries)
LEGO_FILES = ("__init__.py", "system.py", "layout.py", "analysis.py", "assembly.py", "mesh_io.py", "palette.py",
              "shapes.py", "voxelize.py", "pipeline.py")
TWINBRICK_FILES = ("__init__.py", "crs.py", "engine.py", "footprint.py", "landcover.py", "mesh.py", "net.py",
                   "osm.py", "site.py", "sources.py")
PAGE_FILES = ("index.html", "app.js", "app.css", "worker.js")
WEB_OVERPASS = ('OVERPASS = ["https://overpass-api.de/api/interpreter",\n'
                '            "https://overpass.private.coffee/api/interpreter"]')


def download(url: str, sha: str, cache: Path) -> Path:
    dest = cache / url.rsplit("/", 1)[1]
    if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == sha:
        return dest
    cache.mkdir(parents=True, exist_ok=True)
    print(f"  download {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "TwinBrick-it-build/0.1"})
    data = urllib.request.urlopen(req, timeout=300).read()
    got = hashlib.sha256(data).hexdigest()
    if got != sha:
        raise SystemExit(f"sha256 mismatch for {url}: {got}")
    dest.write_bytes(data)
    return dest


def strip_scipy(src: Path, dest: Path) -> None:
    """A copy of the scipy wheel with only the subpackages SCIPY_KEEP (and scipy's own top-level files)."""
    def kept(n: str) -> bool:
        top_file = n.startswith("scipy/") and n.count("/") == 1
        return (top_file or n.startswith(SCIPY_KEEP) or ".dist-info/" in n) and not any(d in n for d in SCIPY_DROP)

    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zo:
        for info in zi.infolist():
            n = info.filename
            if not kept(n):
                continue
            data = zi.read(n)
            if n.endswith(".dist-info/RECORD"):                 # the record of the files that are left
                data = "".join(ln + "\n" for ln in data.decode().splitlines() if kept(ln.split(",", 1)[0])).encode()
            zo.writestr(info, data)


def nrw_tiles() -> bytes:
    """Geobasis NRW's tile lists, gzipped JSON {"made", "products": {product: [[name, size], ...]}}."""
    from twinbrick import net, sources
    out = {}
    for prod, (path, _res) in sources.NRW_PRODUCTS.items():
        cached = net.CACHE / "nrw" / f"{prod}_index.json"
        if cached.exists() and time.time() - cached.stat().st_mtime < 30 * 86400:
            d = json.loads(cached.read_text())
        else:
            print(f"  download the {prod} tile list")
            req = urllib.request.Request(f"{sources.NRW_BASE}/{path}/index.json",
                                         headers={"User-Agent": "TwinBrick-it-build/0.1"})
            d = json.loads(urllib.request.urlopen(req, timeout=300).read())
        out[prod] = sorted([f["name"], int(f.get("size") or 0)] for ds in d.get("datasets", [])
                           for f in ds.get("files", []) if sources._nrw_key(f["name"]))
    body = json.dumps({"made": time.strftime("%Y-%m-%d"), "source": sources.NRW_BASE, "products": out},
                      separators=(",", ":")).encode()
    return gzip.compress(body, 9, mtime=0)


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build(out: Path, cache: Path, full_scipy: bool = False) -> dict:
    from twinbrick.engine import legolize_root
    out.mkdir(parents=True, exist_ok=True)
    for sub in ("pyodide", "py", "vendor", "img", "licenses", "data"):
        if (out / sub).exists():
            shutil.rmtree(out / sub)
    pyo = out / "pyodide"
    pyo.mkdir()
    # Pyodide core
    core = download(*CORE, cache)
    with tarfile.open(core) as tar:
        names = {m.name.split("/")[-1]: m for m in tar.getmembers() if m.isfile()}
        for f, to in list(CORE_FILES.items()) + [("pyodide-lock.json", "pyodide-lock.json")]:
            (pyo / to).write_bytes(tar.extractfile(names[f]).read())
    lock = json.loads((pyo / "pyodide-lock.json").read_text())
    # packages
    keep = {}
    for name in PACKAGES:
        p = lock["packages"][name]
        whl = download(PACKAGE_URL + p["file_name"], p["sha256"], cache)
        if name == "scipy" and not full_scipy:
            target = pyo / p["file_name"]                   # same name: the loader checks it against .dist-info
            strip_scipy(whl, target)
        else:
            target = pyo / p["file_name"]
            shutil.copyfile(whl, target)
        p = dict(p, file_name=target.name, sha256=sha256(target))
        keep[name] = p
    lock["packages"] = keep
    (pyo / "pyodide-lock.json").write_text(json.dumps(lock, separators=(",", ":")))
    trimesh = download(*TRIMESH, cache)
    shutil.copyfile(trimesh, pyo / trimesh.name)
    # the engine
    lego = legolize_root()
    if lego is None:
        raise SystemExit("Legolize it not found (TWINBRICK_LEGOLIZE, installed, or next to this folder)")
    (out / "py").mkdir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in TWINBRICK_FILES:
            text = (ROOT / "twinbrick" / f).read_text()
            if f == "net.py":                 # the web's Overpass servers only (twinbrick_web.WEB_OVERPASS)
                text, n = re.subn(r"^OVERPASS = \[.*?\]", WEB_OVERPASS, text, count=1, flags=re.S | re.M)
                if n != 1:
                    raise SystemExit("build: the OVERPASS list in twinbrick/net.py was not found")
            z.writestr(f"twinbrick/{f}", text)
        for f in LEGO_FILES:
            z.write(lego / "lego_engine" / f, f"lego_engine/{f}")
        z.write(HERE / "py" / "twinbrick_web.py", "twinbrick_web.py")
    code = f"twinbrick_web-{hashlib.sha256(buf.getvalue()).hexdigest()[:10]}.zip"
    (out / "py" / code).write_bytes(buf.getvalue())
    # map and 3D view
    v = out / "vendor"
    (v / "leaflet" / "images").mkdir(parents=True)
    with tarfile.open(download(*LEAFLET, cache)) as tar:
        for m in tar.getmembers():
            n = m.name
            if n in ("package/dist/leaflet.js", "package/dist/leaflet.css") or \
                    n.startswith("package/dist/images/") and n.endswith(".png"):
                (v / "leaflet" / n[len("package/dist/"):]).write_bytes(tar.extractfile(m).read())
            if n == "package/LICENSE":
                (out / "licenses").mkdir(exist_ok=True)
                (out / "licenses" / "leaflet_LICENSE.txt").write_bytes(tar.extractfile(m).read())
    (v / "three").mkdir()
    for f in ("three.min.js", "OrbitControls.js"):
        shutil.copyfile(ROOT / "twinbrick" / "vendor" / f, v / "three" / f)
    (out / "data").mkdir(exist_ok=True)
    (out / "data" / "nrw_tiles.json.gz").write_bytes(nrw_tiles())
    # OpenStreetMap data of the example places (ODbL): they work even when the Overpass servers are busy
    (out / "data" / "osm").mkdir(exist_ok=True)
    index = []
    for f in sorted((HERE / "data" / "osm").glob("*.json.gz")):
        d = json.loads(gzip.decompress(f.read_bytes()))
        index.append({"bbox": d["bbox"], "file": f.name, "stand": d.get("stand")})
        shutil.copyfile(f, out / "data" / "osm" / f.name)
    (out / "data" / "osm" / "index.json").write_text(json.dumps(index, separators=(",", ":")))
    (out / "img").mkdir()
    shutil.copyfile(ROOT / "docs" / "images" / "burg_altena_hero.jpg", out / "img" / "burg_altena.jpg")
    # licences
    lic = out / "licenses"
    lic.mkdir(exist_ok=True)
    shutil.copyfile(ROOT / "twinbrick" / "vendor" / "three_LICENSE", lic / "three_LICENSE.txt")
    shutil.copyfile(ROOT / "LICENSE", lic / "TwinBrick-it_GPL-3.0.txt")
    for whl in sorted(pyo.glob("*.whl")):
        with zipfile.ZipFile(whl) as z:
            for n in z.namelist():
                base = n.rsplit("/", 1)[-1]
                if ".dist-info/" in n and (base.upper().startswith(("LICENSE", "COPYING", "LICENCE")) or
                                           "/licenses/" in n.lower()) and not n.endswith("/"):
                    (lic / f"{whl.name.split('-')[0]}_{base}").write_bytes(z.read(n))
    (lic / "README.txt").write_text(
        "Shipped with TwinBrick it im Browser (all served from this site, nothing from other servers):\n"
        f"- Pyodide {PYODIDE} (MPL-2.0, github.com/pyodide/pyodide), with CPython (PSF licence)\n"
        "- numpy (BSD-3-Clause), scipy (BSD-3-Clause; ndimage and special only), Pillow (MIT-CMU), trimesh (MIT)\n"
        "- Leaflet 1.9.4 (BSD-2-Clause), three.js r128 (MIT)\n"
        "- data/osm: (c) OpenStreetMap contributors, Open Database License 1.0 (openstreetmap.org/copyright)\n"
        "- TwinBrick it (GPL-3.0) and the layout core of Legolize it (github.com/CalzitPLA/Legolize-it)\n")
    # the page
    page = {}
    for f in PAGE_FILES:
        src = HERE / f
        if src.exists():
            text = src.read_text()
            text = text.replace("__CODE_ZIP__", code).replace("__TRIMESH__", trimesh.name)
            text = text.replace("__BUILD__", time.strftime("%Y-%m-%d"))
            (out / f).write_text(text)
            page[f] = len(text.encode())
    sizes = {str(p.relative_to(out)): p.stat().st_size for p in sorted(out.rglob("*")) if p.is_file()}
    manifest = dict(pyodide=PYODIDE, code=code, trimesh=trimesh.name, packages=sorted(keep),
                    sizes=sizes, total_mb=round(sum(sizes.values()) / 1e6, 2),
                    load_mb=round(sum(s for n, s in sizes.items() if n.startswith(("pyodide/", "py/")) and
                                      not n.endswith(".json")) / 1e6, 2))
    (out / "build.json").write_text(json.dumps(manifest, indent=1))
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "twinbrick-it" / "web")
    ap.add_argument("--full-scipy", action="store_true", help="ship the whole scipy wheel (14 MB) instead of ndimage")
    a = ap.parse_args(argv)
    m = build(a.out, a.cache, a.full_scipy)
    print(f"{a.out}: {len(m['sizes'])} files, {m['total_mb']} MB ({m['load_mb']} MB loaded by the page's Python)")


if __name__ == "__main__":
    main()
