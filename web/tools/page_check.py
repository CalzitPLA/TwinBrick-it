"""The web page end to end in headless Chromium: nothing external before consent, consent, Python ready, one build,
the 3D view, the downloads, screenshots.

    python3 web/tools/page_check.py BUILD_DIR --preset altena|heidelberg [--params JSON] [--cache] [--shots DIR]
        [--lang de|en] [--width 1280] [--timeout 1500] [--json out.json]

--cache answers the data requests from twinbrick's desktop cache (see run_check.py); without it every request goes
to the real servers. OpenStreetMap map tiles always come from the real server (a few, after consent).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp import Browser, Server  # noqa: E402
from run_check import from_cache  # noqa: E402


def hosts(reqs, since=0.0):
    return sorted({urllib.parse.urlparse(r["url"]).netloc for r in reqs if r["t"] >= since
                   and not r["url"].startswith(("http://localhost", "data:", "blob:"))})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("build", type=Path)
    ap.add_argument("--preset", default="altena")
    ap.add_argument("--params", default="", help="JSON merged into the form after the preset")
    ap.add_argument("--cache", action="store_true")
    ap.add_argument("--shots", type=Path)
    ap.add_argument("--lang", default="de")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--timeout", type=float, default=1500)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--plain-types", action="store_true", help="serve .mjs/.wasm as application/octet-stream")
    ap.add_argument("--overpass-down", action="store_true", help="every Overpass server answers 502 (the busy message)")
    a = ap.parse_args(argv)
    if a.shots:
        a.shots.mkdir(parents=True, exist_ok=True)
    report = {}
    console = []
    with Server(str(a.build), plain=a.plain_types) as srv, Browser(log=lambda s: console.append(s)) as br:
        def setup(p):
            p.viewport(a.width, 900, mobile=a.width < 700)
            p.send("Runtime.evaluate", expression=f"try{{localStorage.setItem('tb-lang','{a.lang}')}}catch(e){{}}")
            if a.cache or a.overpass_down:
                def answer(url, method, post):
                    if a.overpass_down and "interpreter" in url:
                        return 502
                    return from_cache(url, method, post) if a.cache else None
                p.intercept(answer)
        page = br.open(srv.url + "index.html", setup=setup)
        page.wait("document.readyState === 'complete' && !!document.getElementById('agree')", 60)
        page.eval(f"localStorage.setItem('tb-lang','{a.lang}'); document.querySelector('.langs button[data-lang={a.lang}]').click()")
        time.sleep(3)
        before = hosts(page.requests)
        report["external_before_consent"] = before
        report["requests_before_consent"] = len(page.requests)
        print("external hosts before consent:", before, f"({len(page.requests)} requests)", flush=True)
        if a.shots:
            page.screenshot(str(a.shots / f"1_start_{a.lang}_{a.width}.png"))
        t_consent = time.time()
        page.eval("document.getElementById('agree').click()")
        t0 = time.time()
        page.wait("window.twinbrickPage.state.ready", 300)
        report["python_ready_s"] = round(time.time() - t0, 1)
        print("python ready after", report["python_ready_s"], "s", flush=True)
        page.eval(f"document.getElementById('preset').value = '{a.preset}'; "
                  "document.getElementById('preset').dispatchEvent(new Event('change'))")
        if a.params:
            p = json.loads(a.params)
            for k, v in p.items():
                page.eval(f"(() => {{ const el = document.getElementById({json.dumps(k)}); el.value = {json.dumps(v)}; "
                          "el.dispatchEvent(new Event('change')); }})()")
        time.sleep(4)                                      # the plan and a few map tiles
        report["plan"] = page.eval("JSON.stringify(window.twinbrickPage.state.plan && "
                                   "{studs: twinbrickPage.state.plan.studs, base: twinbrickPage.state.plan.base_studs})")
        report["params"] = page.eval("window.twinbrickPage.params()")
        print("plan:", report["plan"], "params:", json.dumps(report["params"]), flush=True)
        if a.shots:
            page.screenshot(str(a.shots / f"2_tool_{a.preset}_{a.lang}_{a.width}.png"))
        t_build = time.time()
        page.eval("document.getElementById('go').click()")
        end = time.time() + a.timeout
        seen = 0
        while time.time() < end:
            st = page.eval("JSON.stringify({b: twinbrickPage.state.building, r: !!twinbrickPage.state.result, "
                           "s: document.getElementById('status').textContent, "
                           "log: document.getElementById('log').textContent})")
            st = json.loads(st)
            lines = st["log"].splitlines()
            for ln in lines[seen:]:
                print("  |", ln, flush=True)
            seen = len(lines)
            if not st["b"]:
                break
            time.sleep(3)
        report["build_wall_s"] = round(time.time() - t_build, 1)
        report["status"] = st["s"]
        ok = page.eval("!!twinbrickPage.state.result")
        report["ok"] = ok
        if ok:
            sm = page.eval("JSON.stringify((() => { const s = twinbrickPage.state.result; return {stats: s.stats, "
                           "times: s.times, download: s.download, files: s.files, parts: s.parts.length, "
                           "attribution: s.site.attribution, sources: s.site.sources}; })())")
            report["summary"] = json.loads(sm)
            time.sleep(3)
            report["viewer"] = page.eval("twinbrickPage.state.viewer && twinbrickPage.state.viewer.info()")
            report["downloads"] = page.eval("[...document.querySelectorAll('#downloads a')].map(a => a.download)")
            # the 3D view really draws: sample the canvas
            report["canvas_nonblank"] = page.eval(
                "(() => { const c = document.querySelector('#viewer canvas'); const g = document.createElement('canvas');"
                "g.width = 64; g.height = 64; const x = g.getContext('2d'); x.drawImage(c, 0, 0, 64, 64);"
                "const d = x.getImageData(0, 0, 64, 64).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++;"
                "return n; })()")
            print("summary:", json.dumps(report["summary"]["stats"]), report["summary"]["times"],
                  report["summary"]["download"], flush=True)
            print("viewer:", report["viewer"], "canvas pixels drawn (of 4096):", report["canvas_nonblank"])
            print("downloads:", report["downloads"])
            if a.shots:
                page.eval("document.getElementById('result').scrollIntoView()")
                time.sleep(1.5)
                page.screenshot(str(a.shots / f"3_result_{a.preset}_{a.lang}_{a.width}.png"))
                page.eval("document.getElementById('layer').value = Math.floor(document.getElementById('layer').max / 2);"
                          "document.getElementById('layer').dispatchEvent(new Event('input'))")
                time.sleep(1)
                page.screenshot(str(a.shots / f"4_half_{a.preset}_{a.width}.png"), full=False)
        else:
            print("NO RESULT:", st["s"])
            report["busy_box"] = page.eval("(() => { const b = document.getElementById('overpassHelp');"
                                           "return b && !b.hidden ? [...b.querySelectorAll('p')].filter(p => !p.hidden)"
                                           ".map(p => p.textContent) : null; })()")
            print("busy message:", report["busy_box"])
            if a.shots:
                page.eval("document.getElementById('go').scrollIntoView()")
                time.sleep(1)
                page.screenshot(str(a.shots / f"5_busy_{a.preset}_{a.lang}_{a.width}.png"), full=False)
        report["external_after_consent"] = hosts(page.requests, t_consent)
        print("external hosts after consent:", report["external_after_consent"], "| intercepted:", len(page.intercepted))
        report["mjs_requests"] = [r["url"] for r in page.requests if r["url"].endswith(".mjs")]
        print("requests for .mjs files:", report["mjs_requests"])
        report["errors"] = [c for c in console if "EXCEPTION" in c or "ERROR" in c][:20]
        if report["errors"]:
            print("console errors:", *report["errors"], sep="\n  ")
        if a.json:
            a.json.write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
