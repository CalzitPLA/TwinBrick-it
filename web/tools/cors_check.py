"""Can a browser page reach TwinBrick's data servers (CORS)? Opens web/tools/cors.html in headless Chromium from a
local server and prints one line per server: status, bytes, time, whether a preflight (OPTIONS) was sent.

    python3 web/tools/cors_check.py [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cdp import Browser, Server  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", type=Path)
    a = ap.parse_args(argv)
    tmp = Path(tempfile.mkdtemp(prefix="tb_cors_"))
    shutil.copyfile(Path(__file__).resolve().parent / "cors.html", tmp / "index.html")
    try:
        with Server(str(tmp)) as srv, Browser(log=lambda s: None) as br:
            page = br.open(srv.url)
            page.wait("window.R && R.done", 600, every=1)
            rows = page.eval("R.rows")
            pre = {r["url"] for r in page.requests if r["method"] == "OPTIONS"}
            for r in rows:
                r["preflight"] = r["url"] in pre
                print(f"{'OK  ' if r['ok'] else 'FAIL'} {r['name']:<44} {r['status']:>4} {r.get('bytes', 0):>8} B "
                      f"{r.get('ms', 0):>6} ms  {r['note'][:70]}")
            if a.json:
                a.json.write_text(json.dumps(rows, indent=1))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
