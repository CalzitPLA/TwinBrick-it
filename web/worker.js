// TwinBrick it im Browser - the worker: Pyodide (self-hosted, ./pyodide/) runs the twinbrick engine (py/*.zip).
// Requests go out through a synchronous XMLHttpRequest - allowed in a worker, and the engine's code is synchronous
// (twinbrick.net.transport). The page sends "init" only after the visitor agreed; nothing here loads anything from
// another server by itself.
// Every module here is a .js file (build.py renames Pyodide's .mjs files): a server that does not know .mjs would
// serve it with a type a browser refuses for modules.
import { loadPyodide } from "./pyodide/pyodide.esm.js";
import createPyodideModule from "./pyodide/pyodide.asm.js";

const BASE = new URL("./", import.meta.url).href;

// The same for .wasm: compiling while downloading needs the type application/wasm; a server without it would stop
// Pyodide here, so such an answer is compiled from its bytes instead.
const isWasm = (r) => (r.headers.get("content-type") || "").split(";")[0].trim() === "application/wasm";
const compileStreaming = WebAssembly.compileStreaming, instantiateStreaming = WebAssembly.instantiateStreaming;
WebAssembly.compileStreaming = async (src) => {
  const r = await src;
  return isWasm(r) ? compileStreaming.call(WebAssembly, r) : WebAssembly.compile(await r.arrayBuffer());
};
WebAssembly.instantiateStreaming = async (src, imports) => {
  const r = await src;
  return isWasm(r) ? instantiateStreaming.call(WebAssembly, r, imports)
                   : WebAssembly.instantiate(await r.arrayBuffer(), imports);
};
let py = null;
let tw = null;
let busy = false;
let stats = { requests: 0, bytes: 0 };

const post = (type, data = {}) => self.postMessage({ type, ...data });
const log = (text) => post("log", { text: String(text) });

// one request, synchronous: {status, body (Uint8Array)}; throws on a network error (CORS, offline, timeout)
function syncRequest(url, data, timeoutS, range) {
  const x = new XMLHttpRequest();
  x.open(data ? "POST" : "GET", url, false);
  x.responseType = "arraybuffer";
  if (timeoutS) x.timeout = Math.round(timeoutS * 1000);
  if (data) x.setRequestHeader("Content-Type", "application/x-www-form-urlencoded");
  if (range) x.setRequestHeader("Range", range);          // "bytes=a-b": a CORS-safelisted header, no preflight
  x.send(data ? data : null);
  if (x.status === 0) throw new Error("no answer (network, CORS or timeout): " + url);
  const body = new Uint8Array(x.response || new ArrayBuffer(0));
  stats.requests += 1;
  stats.bytes += body.length;
  post("net", { url, status: x.status, bytes: body.length, total: stats.bytes, n: stats.requests });
  return { status: x.status, body };
}
self.syncRequest = syncRequest;
self.BASE_URL = BASE;

async function init(msg) {
  const t0 = performance.now();
  const pkgs = msg.packages || ["numpy", "scipy", "pillow"];
  log("Python (Pyodide) wird geladen ...");
  py = await loadPyodide({ indexURL: BASE + "pyodide/", packageBaseUrl: BASE + "pyodide/", stdout: log, stderr: log,
                           fullStdLib: false, createPyodideModule });
  const t1 = performance.now();
  log("Pakete: " + pkgs.join(", ") + " ...");
  await py.loadPackage(pkgs, { messageCallback: () => {}, errorCallback: log });
  for (const w of msg.wheels || []) await py.loadPackage(BASE + "pyodide/" + w, { messageCallback: () => {} });
  const t2 = performance.now();
  const zip = await (await fetch(BASE + "py/" + msg.code)).arrayBuffer();
  py.unpackArchive(zip, "zip", { extractDir: "/twinbrick" });
  py.runPython(`
import sys, json
sys.path.insert(0, "/twinbrick")
import js
from pyodide.ffi import to_js
import twinbrick_web
from twinbrick import net

def _transport(url, data, timeout):
    r = js.syncRequest(url, to_js(data) if data is not None else None, float(timeout or 0))
    body = r.body.to_bytes()
    if r.status >= 400:
        raise net.HTTPStatus(url, int(r.status), body[:200].decode("utf-8", "replace").strip()[:80])
    return body

def _ranged(url, a, b):
    r = js.syncRequest(url, None, 120.0, f"bytes={a}-{b}")
    body = r.body.to_bytes()
    if r.status == 200:                                  # the server ignored the range: the whole file
        return body[a:b + 1]
    if r.status != 206:
        raise net.HTTPStatus(url, int(r.status))
    return body

twinbrick_web.use_transport(_transport, _ranged, js.BASE_URL + "data/nrw_tiles.json.gz")
`);
  tw = py.pyimport("twinbrick_web");
  const t3 = performance.now();
  post("ready", { times: { pyodide_s: (t1 - t0) / 1000, packages_s: (t2 - t1) / 1000, engine_s: (t3 - t2) / 1000 } });
}

function plan(msg) {
  const r = py.globals.get("json").dumps(tw.plan(py.toPy(msg.params)));
  post("plan", { id: msg.id, plan: JSON.parse(r) });
}

function build(msg) {
  busy = true;
  stats = { requests: 0, bytes: 0 };
  try {
    const summary = JSON.parse(tw.build(JSON.stringify(msg.params), log));
    const files = {};
    const transfer = [];
    const dir = "/tmp/twinbrick/site/";
    for (const name of Object.keys(summary.files)) {
      if (name.endsWith(".npz")) continue;
      const a = py.FS.readFile(dir + name);
      files[name] = a.buffer;
      transfer.push(a.buffer);
    }
    summary.download = { requests: stats.requests, bytes: stats.bytes };
    self.postMessage({ type: "result", summary, files }, transfer);
  } catch (e) {
    let cache = null;
    try { cache = JSON.parse(py.globals.get("json").dumps(tw.cache_info())); } catch (e2) { /* none */ }
    post("error", { text: String(e && e.message ? e.message : e), cache });
  } finally {
    busy = false;
  }
}

function selftest() {
  const r = py.runPython(`
import json, sys, numpy, scipy, PIL, trimesh
from PIL import features
from scipy import ndimage
import twinbrick, lego_engine
json.dumps(dict(python=sys.version.split()[0], numpy=numpy.__version__, scipy=scipy.__version__,
                pillow=PIL.__version__, trimesh=trimesh.__version__, libtiff=features.check("libtiff"),
                zlib=features.check("zlib"), engine=twinbrick.__version__))
`);
  post("selftest", { info: JSON.parse(r) });
}

self.onmessage = async (ev) => {
  const msg = ev.data || {};
  try {
    if (msg.cmd === "init") await init(msg);
    else if (msg.cmd === "selftest") selftest();
    else if (msg.cmd === "plan") plan(msg);
    else if (msg.cmd === "build") build(msg);
  } catch (e) {
    post("error", { text: String(e && e.message ? e.message : e), cmd: msg.cmd });
  }
};
