"""Run the web build in headless Chromium: the feasibility page (Pyodide loads, selftest, one build) and report the
times, the network requests and the result.

    python3 web/tools/run_check.py BUILD_DIR --params '{"lat":51.3001,"lon":7.6749,"shape":"hexagon","size":85,
        "scale":500,"rotation":"auto"}' [--cache] [--timeout 1200] [--json out.json]

--cache answers data requests (Geobasis NRW, Overpass, Terrain Tiles) from twinbrick's desktop cache
(~/.cache/twinbrick-it) where it has them, through the DevTools protocol - for development runs that should not load
the public servers again. Without it every request goes to the real servers (the CORS check).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp import Browser, Server  # noqa: E402

CACHE = Path.home() / ".cache" / "twinbrick-it"
NRW = {"hm/dgm1_tiff/dgm1_tiff/": "dgm1", "hm/ndom50_tiff/ndom50_tiff/": "ndom50", "3dg/lod2_gml/lod2_gml/": "lod2"}


def from_cache(url: str, method: str, post):
    if url.startswith("https://www.opengeodata.nrw.de/produkte/geobasis/"):
        rest = url.split("/produkte/geobasis/", 1)[1]
        for pre, prod in NRW.items():
            if rest.startswith(pre):
                name = rest[len(pre):]
                p = CACHE / "nrw" / (f"{prod}_index.json" if name == "index.json" else f"{prod}/{name}")
                return p.read_bytes() if p.exists() else None
    if "interpreter" in url and method == "POST" and post:
        q = urllib.parse.parse_qs(post).get("data", [""])[0]
        p = CACHE / "overpass" / (hashlib.sha1(q.encode()).hexdigest() + ".json")
        return p.read_bytes() if p.exists() else None
    m = re.search(r"/terrarium/(\d+)/(\d+)/(\d+)\.png$", url)
    if m:
        p = CACHE / "terrarium" / m.group(1) / f"{m.group(2)}_{m.group(3)}.png"
        return p.read_bytes() if p.exists() else None
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("build", type=Path)
    ap.add_argument("--params", default="")
    ap.add_argument("--cache", action="store_true")
    ap.add_argument("--timeout", type=float, default=1200)
    ap.add_argument("--json", type=Path)
    a = ap.parse_args(argv)
    manifest = json.loads((a.build / "build.json").read_text())
    page_src = (Path(__file__).resolve().parent / "feas.html").read_text()
    page_src = page_src.replace("__CODE_ZIP__", manifest["code"]).replace("__TRIMESH__", manifest["trimesh"])
    feas = a.build / "feas.html"
    feas.write_text(page_src)
    lines = []
    t0 = time.time()
    try:
        with Server(str(a.build)) as srv, Browser(log=lambda s: lines.append(s)) as br:
            url = srv.url + "feas.html" + ("#" + urllib.parse.quote(a.params) if a.params else "")
            page = br.open(url, setup=(lambda p: p.intercept(from_cache)) if a.cache else None)
            page.wait("window.T && (T.selftest || T.error)", 300)
            ready = page.eval("JSON.stringify([T.ready, T.selftest, T.error])")
            print("ready/selftest:", ready, f"[{time.time() - t0:.1f} s]", flush=True)
            res = None
            if a.params:
                last = 0
                end = time.time() + a.timeout
                while time.time() < end:
                    st = page.eval("JSON.stringify({r: !!T.result, e: T.error, n: T.log.length})")
                    st = json.loads(st)
                    logs = page.eval(f"JSON.stringify(T.log.slice({last}))")
                    for ln in json.loads(logs):
                        print("  |", ln, flush=True)
                    last = st["n"]
                    if st["r"] or st["e"]:
                        break
                    time.sleep(2)
                res = json.loads(page.eval("JSON.stringify({result: T.result, error: T.error, files: T.fileSizes, "
                                           "net: T.net})"))
                if res["result"]:
                    r = res["result"]
                    print("stats:", json.dumps(r["stats"]))
                    print("times:", r["times"], "wall:", round(r["wall_s"], 1), "download:", r.get("download"))
                    print("files:", res["files"])
                else:
                    print("ERROR:", res["error"])
            ext = sorted({urllib.parse.urlparse(r["url"]).netloc for r in page.requests
                          if not r["url"].startswith(("http://localhost", "data:", "blob:"))})
            print("external hosts requested:", ext, "| intercepted:", len(page.intercepted))
            if a.json:
                a.json.write_text(json.dumps(dict(ready=json.loads(ready), result=res, requests=page.requests,
                                                  console=page.console[-200:]), indent=1))
    finally:
        feas.unlink(missing_ok=True)
        errs = [ln for ln in lines if "EXCEPTION" in ln or "error" in ln.lower()][:20]
        if errs:
            print("console errors:", *errs, sep="\n  ")


if __name__ == "__main__":
    main()
