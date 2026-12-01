"""A small driver for headless Chromium over the DevTools protocol (no Playwright needed): open a page, evaluate
JavaScript, wait for a condition, record every network request (the page's and its workers'), take screenshots.

    with Browser() as b:
        page = b.open("http://localhost:8765/")
        page.wait("window.twinbrickReady === true", 120)
        print(page.eval("document.title"))

Needs `chromium` (or CHROMIUM=...) and the `websocket-client` package. Nothing here starts a window: Chromium runs
with --headless=new and a throw-away profile.
"""
from __future__ import annotations

import base64
import itertools
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional

import websocket


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("localhost", 0))
        return s.getsockname()[1]


class Page:
    def __init__(self, ws_url: str, log: Callable[[str], None]):
        self.ws = websocket.create_connection(ws_url, timeout=600, suppress_origin=True)
        self.ids = itertools.count(1)
        self.pending: Dict[int, Any] = {}
        self.cond = threading.Condition()
        self.requests: List[Dict] = []
        self.console: List[str] = []
        self.log = log
        self.sessions: List[str] = []
        self.alive = True
        self.lock = threading.Lock()
        self.interceptor: Optional[Callable[[str, str, Optional[str]], Optional[bytes]]] = None
        self.intercepted: List[str] = []
        threading.Thread(target=self._reader, daemon=True).start()
        self.send("Target.setAutoAttach", autoAttach=True, waitForDebuggerOnStart=False, flatten=True)
        for d in ("Page", "Runtime", "Network", "Log"):
            self.send(f"{d}.enable")

    # ------------------------------------------------------------------ protocol
    def _reader(self):
        while self.alive:
            try:
                msg = json.loads(self.ws.recv())
            except Exception:  # noqa: BLE001 - closed
                self.alive = False
                with self.cond:
                    self.cond.notify_all()
                return
            if "id" in msg:
                with self.cond:
                    self.pending[msg["id"]] = msg
                    self.cond.notify_all()
                continue
            self._event(msg)

    def _event(self, msg):
        m, p, sid = msg.get("method"), msg.get("params", {}), msg.get("sessionId")
        if m == "Target.attachedToTarget":
            s = p["sessionId"]
            self.sessions.append(s)
            for d in ("Runtime", "Network", "Log"):
                self.send(f"{d}.enable", _session=s, _wait=False)
            if self.interceptor is not None:
                self.send("Fetch.enable", _session=s, _wait=False, patterns=[{"urlPattern": "http*"}])
            self.send("Runtime.runIfWaitingForDebugger", _session=s, _wait=False)
        elif m == "Fetch.requestPaused":
            self._paused(p, sid)
        elif m == "Network.requestWillBeSent":
            r = p["request"]
            self.requests.append(dict(url=r["url"], method=r["method"], t=time.time(), worker=bool(sid),
                                      type=p.get("type", "")))
        elif m == "Runtime.consoleAPICalled":
            text = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))
            line = ("[worker] " if sid else "") + f"{p.get('type')}: {text}"
            self.console.append(line)
            self.log(line)
        elif m == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            line = ("[worker] " if sid else "") + "EXCEPTION: " + str(d.get("exception", {}).get("description")
                                                                         or d.get("text"))
            self.console.append(line)
            self.log(line)
        elif m == "Log.entryAdded":
            e = p.get("entry", {})
            line = f"log {e.get('level')}: {e.get('text')} {e.get('url', '')}"
            self.console.append(line)
            self.log(line)

    def _paused(self, p, sid):
        r = p["request"]
        url = r["url"]
        body = None
        if self.interceptor is not None and not url.startswith(("http://localhost", "http://127.")):
            try:
                body = self.interceptor(url, r["method"], r.get("postData"))
            except Exception as ex:  # noqa: BLE001
                self.log(f"interceptor: {ex}")
        if body is None:
            self.send("Fetch.continueRequest", _session=sid, _wait=False, requestId=p["requestId"])
            return
        if isinstance(body, int):                            # an HTTP error status instead of an answer
            self.intercepted.append(url)
            self.send("Fetch.fulfillRequest", _session=sid, _wait=False, requestId=p["requestId"], responseCode=body,
                      responseHeaders=[{"name": "Access-Control-Allow-Origin", "value": "*"},
                                       {"name": "Content-Type", "value": "text/plain"}],
                      body=base64.b64encode(b"busy (test)").decode())
            return
        self.intercepted.append(url)
        self.send("Fetch.fulfillRequest", _session=sid, _wait=False, requestId=p["requestId"], responseCode=200,
                  responseHeaders=[{"name": "Access-Control-Allow-Origin", "value": "*"},
                                   {"name": "Content-Type", "value": "application/octet-stream"}],
                  body=base64.b64encode(body).decode())

    def intercept(self, fn: Callable[[str, str, Optional[str]], Optional[bytes]]):
        """Answer requests from `fn(url, method, post_data)` (bytes) where it has an answer, else the network."""
        self.interceptor = fn
        self.send("Fetch.enable", patterns=[{"urlPattern": "http*"}])
        for s in self.sessions:
            self.send("Fetch.enable", _session=s, _wait=False, patterns=[{"urlPattern": "http*"}])

    def send(self, method: str, _session: Optional[str] = None, _wait: bool = True, _timeout: float = 600, **params):
        i = next(self.ids)
        msg = {"id": i, "method": method, "params": params}
        if _session:
            msg["sessionId"] = _session
        with self.lock:
            self.ws.send(json.dumps(msg))
        if not _wait:
            return None
        end = time.time() + _timeout
        with self.cond:
            while i not in self.pending:
                if not self.alive or time.time() > end:
                    raise TimeoutError(method)
                self.cond.wait(1.0)
            r = self.pending.pop(i)
        if "error" in r:
            raise RuntimeError(f"{method}: {r['error']}")
        return r.get("result", {})

    # ------------------------------------------------------------------ helpers
    def goto(self, url: str):
        self.send("Page.navigate", url=url)

    def eval(self, expr: str, timeout: float = 600) -> Any:
        r = self.send("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True, _timeout=timeout)
        if r.get("exceptionDetails"):
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description")
                               or r["exceptionDetails"].get("text"))
        return r.get("result", {}).get("value")

    def wait(self, expr: str, timeout: float = 120, every: float = 0.5) -> Any:
        end = time.time() + timeout
        while time.time() < end:
            try:
                v = self.eval(expr)
            except RuntimeError:
                v = None
            if v:
                return v
            time.sleep(every)
        raise TimeoutError(expr)

    def screenshot(self, path: str, full: bool = True):
        if full:
            m = self.send("Page.getLayoutMetrics")
            w, h = m["cssContentSize"]["width"], m["cssContentSize"]["height"]
            r = self.send("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                          clip=dict(x=0, y=0, width=w, height=min(h, 16000), scale=1))
        else:
            r = self.send("Page.captureScreenshot", format="png")
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["data"]))

    def viewport(self, width: int, height: int, mobile: bool = False):
        self.send("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=mobile)

    def close(self):
        self.alive = False
        try:
            self.ws.close()
        except Exception:  # noqa: BLE001
            pass


class Browser:
    def __init__(self, log: Callable[[str], None] = print, webgl: bool = True):
        self.log = log
        self.port = _free_port()
        self.profile = tempfile.mkdtemp(prefix="tb_chromium_")
        exe = os.environ.get("CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser") \
            or shutil.which("google-chrome")
        if not exe:
            raise RuntimeError("no chromium found (set CHROMIUM)")
        args = [exe, "--headless=new", f"--remote-debugging-port={self.port}", f"--user-data-dir={self.profile}",
                "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--mute-audio",
                "--window-size=1280,900", "--disable-background-networking", "--disable-component-update",
                "--disable-sync", "--metrics-recording-only", "--no-pings"]
        if webgl:
            args += ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
        self.proc = subprocess.Popen(args + ["about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://localhost:{self.port}/json/version", timeout=1).read()
                break
            except OSError:
                time.sleep(0.2)
        self.pages: List[Page] = []

    def open(self, url: str, setup: Optional[Callable[[Page], None]] = None) -> Page:
        """A new tab with `url`; `setup(page)` runs before it loads (interception, viewport)."""
        req = urllib.request.Request(f"http://localhost:{self.port}/json/new?about:blank", method="PUT")
        t = json.loads(urllib.request.urlopen(req, timeout=10).read())
        page = Page(t["webSocketDebuggerUrl"], self.log)
        if setup is not None:
            setup(page)
        page.goto(url)
        self.pages.append(page)
        return page

    def close(self):
        for p in self.pages:
            p.close()
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class Server:
    """A static file server for a folder (localhost only), in a thread."""

    def __init__(self, root: str, port: int = 0, plain: bool = False):
        """plain: .mjs and .wasm as application/octet-stream - a server that does not know those types."""
        import functools
        import http.server
        handler = functools.partial(_PlainHandler if plain else _QuietHandler, directory=root)
        self.httpd = http.server.ThreadingHTTPServer(("localhost", port or _free_port()), handler)
        self.port = self.httpd.server_address[1]
        self.url = f"http://localhost:{self.port}/"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


try:
    import http.server as _hs

    class _QuietHandler(_hs.SimpleHTTPRequestHandler):
        extensions_map = {**_hs.SimpleHTTPRequestHandler.extensions_map, ".wasm": "application/wasm",
                          ".mjs": "text/javascript", ".whl": "application/zip", ".json": "application/json"}

        def log_message(self, *a):
            pass

    class _PlainHandler(_QuietHandler):
        extensions_map = {**_QuietHandler.extensions_map, ".wasm": "application/octet-stream",
                          ".mjs": "application/octet-stream"}
except ImportError:  # pragma: no cover
    pass
