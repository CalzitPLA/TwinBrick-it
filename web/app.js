// TwinBrick it im Browser - the page: consent, map, settings, the worker (Pyodide + twinbrick), the 3D view and the
// downloads. Nothing is loaded from another server before the visitor agrees; Leaflet, three.js and Pyodide are files
// of this site and are loaded only when needed.
"use strict";
(() => {
const CODE = "__CODE_ZIP__", TRIMESH = "__TRIMESH__";
const $ = (id) => document.getElementById(id);
const PRESETS = {
  altena: { lat: 51.3001, lon: 7.6749, shape: "hexagon", size: 85, scale: 500, name: "Burg Altena", theme: "sauerland" },
  heidelberg: { lat: 49.4130, lon: 8.7105, shape: "hexagon", size: 120, scale: 1000, name: "Heidelberg Altstadt", theme: "classic" },
};
const LIMIT_STUDS = 9000, WARN_STUDS = 3500;          // base studs: beyond this a browser tab struggles

// ------------------------------------------------------------------ texts
const EN = {
  kicker: "Workshop", title: "TwinBrick it in your browser",
  lead: "Pick a place on the map, a shape and a scale – your browser fetches the open geodata (terrain, buildings, trees, paths, water) and turns it into a model of plastic bricks. Everything is computed on your own computer.",
  step1: "Choose place, shape and size on the map", step2: "“Compute”: load the data, build the model and the bricks",
  step3: "Look at it in 3D, build it up layer by layer, download it",
  desktop: 'This is a simplified web version. The full version with Legolize it (slopes, tiles, round bricks, building manual) runs on your own computer: <a href="https://github.com/CalzitPLA/TwinBrick-it#readme" rel="noopener">TwinBrick it on GitHub</a>.',
  heroalt: "Burg Altena as a brick model: the castle with its keep and slate roofs on the wooded hill",
  herocap: "Burg Altena as a brick model – where TwinBrick it began (data: Geobasis NRW).",
  consentH: "Before we start: the map and the data come from other servers",
  consent1: "So far this page has loaded nothing from other servers – Python, the libraries, the map and the 3D view are all served by hexascan.de. For the map and the geodata your browser has to talk to these servers directly:",
  srvTiles: '<span class="host">tile.openstreetmap.org</span> – map images (OpenStreetMap Foundation, United Kingdom)',
  srvOverpass: '<span class="host">overpass-api.de</span> and <span class="host">overpass.private.coffee</span> – OpenStreetMap data through the Overpass API (paths, water, woods, buildings; run in Germany and Austria)',
  srvAws: '<span class="host">s3.amazonaws.com</span> – elevation “Terrain Tiles” (AWS Open Data, Amazon Web Services)',
  srvNrw: '<span class="host">www.opengeodata.nrw.de</span> – Geobasis NRW: terrain, 3D buildings and trees for places in North Rhine-Westphalia',
  consent2: "These servers see your IP address and which area you ask for – nothing else. Nothing of this is loaded without your consent. The consent applies to this visit only.",
  agree: "I agree – load the map and data: map images from tile.openstreetmap.org, OpenStreetMap data via overpass-api.de and overpass.private.coffee, elevation from the AWS Terrain Tiles (s3.amazonaws.com) and from Geobasis NRW (www.opengeodata.nrw.de). My IP address is sent to these servers.",
  place: "Place", go: "Go", examples: "Examples", choose: "– choose –", exAltena: "Burg Altena (NRW, Germany)",
  exHeidelberg: "Heidelberg, old town", clickHint: "Tip: a click on the map sets the centre.", name: "Name",
  shape: "Shape", square: "Square", rectangle: "Rectangle", hexagon: "Hexagon", circle: "Circle",
  sizeHex: "Side length", sizeSquare: "Side length", sizeRect: "Width × depth", sizeCircle: "Diameter",
  orient: "Orientation", rotAuto: "along the buildings", rotAngle: "Angle",
  scaleH: "Scale and look", scale: "Scale", vertical: "Heights", vert1: "true to scale", vert15: "×1.5", vert2: "doubled",
  treesL: "Trees", treeAuto: "automatic", treeLolli: "lollipop trees", treeCanopy: "canopy", treeFlat: "flat (colour only)",
  colours: "Colours", thClassic: "classic", thSauer: "Sauerland (slate)", thMinimal: "few colours", thArch: "architectural model",
  sourceL: "Data", srcAuto: "automatic: Geobasis NRW in NRW, else worldwide", srcWorld: "worldwide: OpenStreetMap + Terrain Tiles (smaller downloads)",
  srcNrw: "Geobasis NRW only", meshL: "also the 3D mesh (PLY) for Legolize it on the desktop",
  opBusy: "The OpenStreetMap servers are busy right now – that happens now and then with these free, volunteer-run servers. Please try again in a few minutes. The example places Burg Altena and Heidelberg work even now: their OpenStreetMap data are on this site.",
  mapHint: "Click sets the centre · the wheel zooms after you clicked into the map.", build: "Compute",
  resultH: "Your model",
  simplified: 'Simplified web version: plates only, no slopes, tiles or round bricks. The full Legolize it version is the desktop one: <a href="https://github.com/CalzitPLA/TwinBrick-it#readme" rel="noopener">TwinBrick it on GitHub</a>.',
  viewHint: "Drag turns · wheel/two fingers zoom · right-drag pans", vIso: "Oblique", vTop: "From above", play: "▶ Play the build-up",
  partsH: "Parts list", dlH: "Download", srcH: "Data sources and licences",
  attNrw: 'Geobasis NRW (Digitaler Zwilling NRW: DGM1, LoD2, nDOM50) – <a href="https://www.govdata.de/dl-de/zero-2-0" rel="noopener">Data licence Germany – Zero – version 2.0</a>',
  attOsm: 'Map and map data: © <a href="https://www.openstreetmap.org/copyright" rel="noopener">OpenStreetMap contributors</a>, ODbL 1.0',
  attTerrain: 'Elevation worldwide: Terrain Tiles (AWS Open Data, Mapzen/Tilezen) from SRTM, GMTED2010, ETOPO1, EU-DEM (Copernicus), 3DEP (USGS) and others – <a href="https://github.com/tilezen/joerd/blob/master/docs/attribution.md" rel="noopener">attribution</a>',
  attSoft: 'Software: <a href="https://github.com/CalzitPLA/TwinBrick-it" rel="noopener">TwinBrick it</a> (GPL-3.0) with the layout core of <a href="https://github.com/CalzitPLA/Legolize-it" rel="noopener">Legolize it</a>, Pyodide, NumPy, SciPy, Pillow, trimesh, Leaflet, three.js – all served by hexascan.de (<a href="licenses/README.txt">licences</a>).',
  attKeep: "Please name these sources when you share a model – they are also in site.json and in the parts list. Bricks: the parts fit the common 8 mm system; TwinBrick it is not affiliated with any maker.",
};
const T = {
  de: {
    loadingPy: "Python wird geladen (ca. 23 MB, nur beim ersten Mal) …", ready: "Bereit.", readyIn: (s) => `Python bereit (${s} s).`,
    working: "Rechne …", done: (s) => `Fertig in ${s} s.`, error: "Fehler: ", tooBig: (n) => `Zu groß für den Browser (${n} Noppen). Bitte kleiner wählen oder einen kleineren Maßstab (z. B. 1:1000).`,
    slow: (n) => `${n} Noppen – das kann einige Minuten dauern.`, studs: (a, b, n) => `${a} × ${b} Noppen (${n} auf der Grundplatte)`,
    cm: (a, b) => `${a} × ${b} cm`, stud: (m) => `1 Noppe = ${m} m`, layer: (k, n) => `Lage ${k} von ${n}`,
    dl: (a, b) => `${a} MB geladen · ${b} Anfragen`, autoNote: "Ausrichtung: wird beim Berechnen aus den Gebäuden bestimmt",
    nrwHint: "In NRW: genaue Daten von Geobasis NRW – je nach Ort 10–80 MB Download (die 3D-Gebäude-Kacheln sind groß).",
    nrwMb: (m) => `Download Geobasis NRW ca. ${m} MB`,
    worldHint: "Weltweit: OpenStreetMap und Terrain Tiles – meist nur wenige MB.",
    f: { parts: "Teile", layers: "Lagen", size: "Größe", stable: "hält zusammen", groups: "Gruppen", time: "Rechenzeit (ohne Laden)", data: "Daten geladen", yes: "ja", no: "nein – lose Teile" },
    th: ["Farbe", "Teil", "LDraw", "Anzahl"], plate: "Platte",
    files: { zip: "Alles als ZIP (LDraw, Teileliste, site.json, Plan, Netz)", ldr: "LDraw-Modell (.ldr) – z. B. für LeoCAD oder BrickLink Studio",
             json: "site.json – Georeferenz und Quellen", html: "Teileliste zum Drucken (HTML)", csv: "Teileliste (CSV)",
             png: "Plan (PNG)", ply: "3D-Netz (PLY) – für Legolize it am Desktop" },
    planAlt: "Plan des Modells: Farben je Noppe, Gebäude und Bäume schattiert", coordsBad: "Koordinaten nicht erkannt (Beispiel: 51.3001, 7.6749)",
    wait: (s, r, n) => `OpenStreetMap ist ausgelastet. Nächster Versuch in ${s} s (Runde ${r} von ${n}) – bitte die Seite offen lassen.`,
    busy: "Rechnet schon …", net: "Netz", retry: "Server beschäftigt – versuche den anderen …",
    opShort: "OpenStreetMap-Server ausgelastet – bitte in ein paar Minuten noch einmal „Berechnen“.",
    opCached: (n, mb) => `Schon in dieser Sitzung geladen: ${n} Datei${n === 1 ? "" : "en"} von Geobasis NRW (${mb} MB) – sie werden beim nächsten Versuch nicht noch einmal geladen, solange diese Seite offen bleibt.`,
  },
  en: {
    loadingPy: "Loading Python (about 23 MB, only the first time) …", ready: "Ready.", readyIn: (s) => `Python ready (${s} s).`,
    working: "Computing …", done: (s) => `Done in ${s} s.`, error: "Error: ", tooBig: (n) => `Too big for a browser (${n} studs). Please choose a smaller area or a smaller scale (e.g. 1:1000).`,
    slow: (n) => `${n} studs – this may take a few minutes.`, studs: (a, b, n) => `${a} × ${b} studs (${n} on the base)`,
    cm: (a, b) => `${a} × ${b} cm`, stud: (m) => `1 stud = ${m} m`, layer: (k, n) => `layer ${k} of ${n}`,
    dl: (a, b) => `${a} MB loaded · ${b} requests`, autoNote: "Orientation: found from the buildings when computing",
    nrwHint: "In NRW: precise data from Geobasis NRW – 10–80 MB download depending on the place (the 3D building tiles are large).",
    nrwMb: (m) => `Geobasis NRW download about ${m} MB`,
    worldHint: "Worldwide: OpenStreetMap and Terrain Tiles – usually a few MB only.",
    f: { parts: "parts", layers: "layers", size: "size", stable: "holds together", groups: "groups", time: "computing (without loading)", data: "data loaded", yes: "yes", no: "no – loose parts" },
    th: ["Colour", "Part", "LDraw", "Count"], plate: "Plate",
    files: { zip: "Everything as ZIP (LDraw, parts list, site.json, plan, mesh)", ldr: "LDraw model (.ldr) – e.g. for LeoCAD or BrickLink Studio",
             json: "site.json – georeference and sources", html: "Parts list for printing (HTML)", csv: "Parts list (CSV)",
             png: "Plan (PNG)", ply: "3D mesh (PLY) – for Legolize it on the desktop" },
    planAlt: "Plan of the model: colours per stud, buildings and trees shaded", coordsBad: "Coordinates not recognised (example: 51.3001, 7.6749)",
    wait: (s, r, n) => `OpenStreetMap is busy. Next try in ${s} s (round ${r} of ${n}) – please keep this page open.`,
    busy: "Already computing …", net: "network", retry: "server busy – trying the other one …",
    opShort: "OpenStreetMap servers busy – please press “Compute” again in a few minutes.",
    opCached: (n, mb) => `Already loaded in this session: ${n} file${n === 1 ? "" : "s"} from Geobasis NRW (${mb} MB) – they are not loaded again on the next try as long as this page stays open.`,
  },
};
const DE = {};
document.querySelectorAll("[data-i18n]").forEach((el) => (DE[el.dataset.i18n] = el.textContent));
document.querySelectorAll("[data-i18n-html]").forEach((el) => (DE[el.dataset.i18nHtml] = el.innerHTML));
document.querySelectorAll("[data-i18n-alt]").forEach((el) => (DE[el.dataset.i18nAlt] = el.alt));
let lang = (navigator.language || "de").toLowerCase().startsWith("de") ? "de" : "en";
try { lang = localStorage.getItem("tb-lang") || lang; } catch (e) { /* storage blocked */ }
const t = () => T[lang];
function applyLang(l) {
  lang = l;
  try { localStorage.setItem("tb-lang", l); } catch (e) { /* ignore */ }
  document.documentElement.lang = l;
  const d = l === "en" ? EN : DE;
  document.querySelectorAll("[data-i18n]").forEach((el) => { if (d[el.dataset.i18n] != null) el.textContent = d[el.dataset.i18n]; });
  document.querySelectorAll("[data-i18n-html]").forEach((el) => { if (d[el.dataset.i18nHtml] != null) el.innerHTML = d[el.dataset.i18nHtml]; });
  document.querySelectorAll("[data-i18n-alt]").forEach((el) => { if (d[el.dataset.i18nAlt] != null) el.alt = d[el.dataset.i18nAlt]; });
  document.querySelectorAll(".langs button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.lang === l)));
  shapeChanged(false);
  showPlanInfo();
  if (state.result) showResult(state.result, state.files, false);
}

// ------------------------------------------------------------------ state
const state = { worker: null, ready: false, building: false, map: null, centre: { lat: 51.3001, lon: 7.6749 },
                plan: null, planId: 0, result: null, files: null, urls: [], viewer: null, t0: 0, stage: 0 };

function loadScript(src) {
  return new Promise((res, rej) => { const s = document.createElement("script"); s.src = src; s.onload = res;
    s.onerror = () => rej(new Error("could not load " + src)); document.head.appendChild(s); });
}
function loadCss(href) {
  const l = document.createElement("link"); l.rel = "stylesheet"; l.href = href; document.head.appendChild(l);
}

// ------------------------------------------------------------------ consent
$("agree").addEventListener("click", async () => {
  $("consent").hidden = true;
  $("tool").hidden = false;
  startWorker();
  loadCss("vendor/leaflet/leaflet.css");
  try {
    await loadScript("vendor/leaflet/leaflet.js");
    initMap();
  } catch (e) { setStatus(t().error + e.message, true); }
  $("tool").scrollIntoView({ behavior: "smooth", block: "start" });
});

// ------------------------------------------------------------------ worker
function startWorker() {
  if (state.worker) return;
  setStatus(t().loadingPy);
  const w = new Worker("worker.js", { type: "module" });
  state.worker = w;
  state.tInit = performance.now();
  w.onmessage = (ev) => {
    const m = ev.data;
    if (m.type === "log") log(m.text);
    else if (m.type === "net") onNet(m);
    else if (m.type === "ready") {
      state.ready = true;
      $("go").disabled = false;
      setStatus(t().readyIn(((performance.now() - state.tInit) / 1000).toFixed(0)));
      requestPlan();
    } else if (m.type === "plan") { if (m.id === state.planId) { state.plan = m.plan; drawPlan(); } }
    else if (m.type === "result") onResult(m.summary, m.files);
    else if (m.type === "error") onError(m.text, m.cmd, m.cache);
  };
  w.onerror = (e) => onError(e.message || "worker error");
  w.postMessage({ cmd: "init", code: CODE, wheels: [TRIMESH] });
}
function onNet(m) {
  if (!state.building) return;
  setStatus(t().working + " " + t().dl((m.total / 1e6).toFixed(1), m.n));
}
function onError(text, cmd, cache) {
  if (cmd === "plan") return;
  state.building = false;
  $("go").disabled = !state.ready;
  log("ERROR: " + text);
  setStatus(t().error + String(text).split("\n").slice(-1)[0], true);
  if (/Overpass/.test(text)) {                   // both OpenStreetMap servers busy: try again later, no other host
    setStatus(t().opShort, true);
    const c = $("opCached");
    c.hidden = !(cache && cache.nrw_files > 0);
    if (!c.hidden) c.textContent = t().opCached(cache.nrw_files, cache.nrw_mb.toFixed(1).replace(".", lang === "de" ? "," : "."));
    $("overpassHelp").hidden = false;
  }
}
function log(text) {
  const el = $("log");
  el.textContent += text + "\n";
  if (el.textContent.length > 60000) el.textContent = el.textContent.slice(-50000);
  el.scrollTop = el.scrollHeight;
  const stages = [["terrain:", 12], ["OpenStreetMap:", 25], ["buildings:", 55], ["trees:", 70], ["tile ", 80], ["site.ply", 86], ["bricks:", 90]];
  for (const [k, v] of stages) if (text.trimStart().startsWith(k) && v > state.stage) { state.stage = v; $("bar").style.width = v + "%"; }
  if (/trying another/.test(text)) setStatus(t().retry);
  const w = /all servers busy, next try in (\d+) s \(round (\d+) of (\d+)\)/.exec(text);
  if (w) osmWait(+w[1], w[2], w[3]); else clearInterval(state.osmTimer);
}
function osmWait(s, round, rounds) {       // both OpenStreetMap servers busy: count down to the next try
  const end = Date.now() + s * 1000;
  $("overpassHelp").hidden = false;
  clearInterval(state.osmTimer);
  const tick = () => { const r = Math.ceil((end - Date.now()) / 1000); if (r <= 0) { clearInterval(state.osmTimer); setStatus(t().retry); } else setStatus(t().wait(r, round, rounds)); };
  tick();
  state.osmTimer = setInterval(tick, 500);
}
function setStatus(text, bad = false) { const s = $("status"); s.textContent = text; s.classList.toggle("warn", bad); }

// ------------------------------------------------------------------ settings
function shape() { return document.querySelector("input[name=shape]:checked").value; }
function params() {
  const s = shape();
  const size = +$("size").value || 85;
  const rot = document.querySelector("input[name=rot]:checked").value === "auto" ? "auto" : +$("angle").value;
  return { lat: state.centre.lat, lon: state.centre.lon, shape: s,
           size: s === "rectangle" ? [size, +$("size2").value || size] : [size, size],
           rotation: rot, scale: +$("scale").value, vertical: +$("vertical").value, tree_style: $("trees").value,
           theme: $("theme").value, source: $("source").value, mesh: $("mesh").checked, lang,
           name: $("name").value || "twinbrick", title: $("name").value || "TwinBrick it" };
}
function shapeChanged(update = true) {
  const s = shape();
  const key = { hexagon: "sizeHex", square: "sizeSquare", rectangle: "sizeRect", circle: "sizeCircle" }[s];
  $("sizeLabel").textContent = lang === "en" ? EN[key] : { sizeHex: "Seitenlänge", sizeSquare: "Seitenlänge", sizeRect: "Breite × Tiefe", sizeCircle: "Durchmesser" }[key];
  $("size2box").hidden = s !== "rectangle";
  if (update) changed();
}
document.querySelectorAll("input[name=shape]").forEach((r) => r.addEventListener("change", () => shapeChanged()));
["size", "size2", "scale", "vertical", "trees", "theme", "source", "mesh"].forEach((id) => $(id).addEventListener("change", changed));
$("size").addEventListener("input", changed);
$("angle").addEventListener("input", () => {
  $("angleOut").textContent = $("angle").value + "°";
  document.querySelector("input[name=rot][value=angle]").checked = true;
  changed();
});
document.querySelectorAll("input[name=rot]").forEach((r) => r.addEventListener("change", changed));
document.querySelectorAll(".langs button").forEach((b) => b.addEventListener("click", () => applyLang(b.dataset.lang)));
$("preset").addEventListener("change", () => {
  const p = PRESETS[$("preset").value];
  if (!p) return;
  document.querySelector(`input[name=shape][value=${p.shape}]`).checked = true;
  $("size").value = p.size; $("scale").value = p.scale; $("name").value = p.name; $("theme").value = p.theme;
  document.querySelector("input[name=rot][value=auto]").checked = true;
  shapeChanged(false);
  setCentre(p.lat, p.lon, true);
});
$("setCoords").addEventListener("click", () => {
  const c = parseCoords($("coords").value);
  if (!c) { setStatus(t().coordsBad, true); return; }
  setCentre(c[0], c[1], true);
});
$("coords").addEventListener("keydown", (e) => { if (e.key === "Enter") $("setCoords").click(); });

function parseCoords(s) {
  s = s.trim();
  const dms = /(\d+)[°\s]+(\d+)['′\s]+([\d.,]+)["″]?\s*([NS])[,;\s]+(\d+)[°\s]+(\d+)['′\s]+([\d.,]+)["″]?\s*([EOW])/i.exec(s);
  if (dms) {
    const v = (d, m, x, h) => (+d + +m / 60 + parseFloat(x.replace(",", ".")) / 3600) * (/[SW]/i.test(h) ? -1 : 1);
    return [v(dms[1], dms[2], dms[3], dms[4]), v(dms[5], dms[6], dms[7], dms[8])];
  }
  const m = /^\s*(-?\d+(?:[.,]\d+)?)\s*[,;\s]\s*(-?\d+(?:[.,]\d+)?)\s*$/.exec(s.replace(/(\d),(\d+)\s*[,;]\s*/, "$1.$2, "));
  if (!m) return null;
  const lat = parseFloat(m[1].replace(",", ".")), lon = parseFloat(m[2].replace(",", "."));
  return Math.abs(lat) <= 85 && Math.abs(lon) <= 180 ? [lat, lon] : null;
}
let changeTimer = 0;
function changed() {
  drawApprox();
  clearTimeout(changeTimer);
  changeTimer = setTimeout(requestPlan, 250);
  const p = params();
  $("studInfo").textContent = t().stud((p.scale * 8 / 1000).toFixed(2).replace(/\.?0+$/, ""));
  const nrw = p.source === "nrw" || (p.source === "auto" && p.lon >= 5.8 && p.lon <= 9.5 && p.lat >= 50.3 && p.lat <= 52.55);
  $("dataHint").textContent = nrw ? t().nrwHint : t().worldHint;
}

// ------------------------------------------------------------------ map
let approx = null, exact = null, studLayer = null, centreMark = null;
function initMap() {
  const L = window.L;
  const map = L.map("map", { scrollWheelZoom: false, zoomSnap: 0.5 }).setView([state.centre.lat, state.centre.lon], 16);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright" rel="noopener">OpenStreetMap</a>',
  }).addTo(map);
  map.on("click", (e) => { map.scrollWheelZoom.enable(); setCentre(e.latlng.lat, e.latlng.lng, false); });
  map.on("mouseout", () => map.scrollWheelZoom.disable());
  state.map = map;
  centreMark = L.circleMarker([state.centre.lat, state.centre.lon], { radius: 4, color: "#8C6420", weight: 2, fillOpacity: 1 }).addTo(map);
  changed();
}
function setCentre(lat, lon, pan) {
  state.centre = { lat, lon };
  $("coords").value = `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
  if (state.map) {
    centreMark.setLatLng([lat, lon]);
    if (pan) state.map.setView([lat, lon], 16);
  }
  changed();
}
function localToLatLon(u, v, lat0, lon0, bearing) {
  const b = bearing * Math.PI / 180;
  const e = u * Math.cos(b) + v * Math.sin(b), n = -u * Math.sin(b) + v * Math.cos(b);
  return [lat0 + n / 111320, lon0 + e / (111320 * Math.cos(lat0 * Math.PI / 180))];
}
function drawApprox() {
  if (!state.map) return;
  const p = params();
  const R = p.size[0];
  let pts = [];
  if (p.shape === "hexagon") for (let k = 0; k < 6; k++) pts.push([R * Math.cos(k * Math.PI / 3), R * Math.sin(k * Math.PI / 3)]);
  else if (p.shape === "circle") for (let k = 0; k < 64; k++) pts.push([R / 2 * Math.cos(k * Math.PI / 32), R / 2 * Math.sin(k * Math.PI / 32)]);
  else { const a = p.size[0] / 2, b = p.size[1] / 2; pts = [[-a, -b], [a, -b], [a, b], [-a, b]]; }
  const bearing = p.rotation === "auto" ? 0 : p.rotation;
  const ll = pts.map(([u, v]) => localToLatLon(u, v, p.lat, p.lon, bearing));
  if (approx) approx.setLatLngs(ll);
  else approx = window.L.polygon(ll, { color: "#8C6420", weight: 2, fillOpacity: 0.08, dashArray: "5 5", interactive: false }).addTo(state.map);
}
function requestPlan() {
  if (!state.ready) return;
  state.planId += 1;
  state.worker.postMessage({ cmd: "plan", id: state.planId, params: params() });
}
function drawPlan() {
  if (!state.map || !state.plan) return;
  const L = window.L;
  if (exact) state.map.removeLayer(exact);
  if (studLayer) state.map.removeLayer(studLayer);
  exact = L.polygon(state.plan.outline, { color: "#8C6420", weight: 2, fill: false, interactive: false }).addTo(state.map);
  studLayer = L.polygon(state.plan.stud_rings, { color: "#3F6E5A", weight: 1.2, fillOpacity: 0.12, interactive: false }).addTo(state.map);
  if (approx) { state.map.removeLayer(approx); approx = null; }
  showPlanInfo();
}
function showPlanInfo() {
  const p = state.plan;
  if (!p) return;
  const n = p.base_studs;
  let s = t().studs(p.studs[0], p.studs[1], n) + " · " + t().cm(p.size_cm[0].toFixed(1), p.size_cm[1].toFixed(1));
  if (p.nrw_mb != null) s += " · " + t().nrwMb(Math.round(p.nrw_mb));
  if (params().rotation === "auto") s += " · " + t().autoNote;
  $("planInfo").textContent = s;
  $("planInfo").classList.toggle("warn", n > WARN_STUDS);
  if (n > LIMIT_STUDS) $("planInfo").textContent += " – " + t().tooBig(n);
  else if (n > WARN_STUDS) $("planInfo").textContent += " – " + t().slow(n);
}

// ------------------------------------------------------------------ compute
$("go").addEventListener("click", () => {
  if (!state.ready) return;
  if (state.building) { setStatus(t().busy); return; }
  if (state.plan && state.plan.base_studs > LIMIT_STUDS) { setStatus(t().tooBig(state.plan.base_studs), true); return; }
  state.building = true;
  state.stage = 2;
  $("bar").style.width = "2%";
  $("go").disabled = true;
  $("log").textContent = "";
  $("overpassHelp").hidden = true;
  state.t0 = performance.now();
  setStatus(t().working);
  state.worker.postMessage({ cmd: "build", params: params() });
});
function onResult(summary, files) {
  clearInterval(state.osmTimer);
  $("overpassHelp").hidden = true;
  state.building = false;
  $("go").disabled = false;
  $("bar").style.width = "100%";
  setStatus(t().done(((performance.now() - state.t0) / 1000).toFixed(0)));
  state.result = summary;
  state.files = files;
  showResult(summary, files, true);
}

// ------------------------------------------------------------------ result
function showResult(sm, files, fresh) {
  const L = t();
  $("result").hidden = false;
  const st = sm.stats;
  const facts = [
    [st.bricks.toLocaleString(lang), L.f.parts],
    [st.layers, L.f.layers],
    [`${(st.size_mm[0] / 10).toFixed(1)} × ${(st.size_mm[1] / 10).toFixed(1)} × ${(st.size_mm[2] / 10).toFixed(1)} cm`, L.f.size],
    [st.floating === 0 && st.groups <= 1 ? L.f.yes : `${L.f.no} (${st.floating})`, L.f.stable],
    [`${Math.max(1, sm.times.total_s - sm.times.fetch_s).toFixed(0)} s`, L.f.time],
    [`${(sm.download.bytes / 1e6).toFixed(1)} MB · ${sm.times.fetch_s.toFixed(0)} s`, L.f.data],
  ];
  $("facts").innerHTML = facts.map(([b, s]) => `<div><b>${esc(b)}</b><span>${esc(s)}</span></div>`).join("");
  const rows = sm.parts.map((p) => `<tr><td><span class="sw" style="background:${p.hex}"></span>${esc(lang === "de" ? p.colour_de : p.colour.replace(/_/g, " "))}</td>`
    + `<td>${L.plate} ${p.w} × ${p.d}</td><td>${p.ldraw}</td><td class="n">${p.count}</td></tr>`).join("");
  const total = sm.parts.reduce((a, p) => a + p.count, 0);
  $("parts").innerHTML = `<thead><tr><th>${L.th[0]}</th><th>${L.th[1]}</th><th>${L.th[2]}</th><th class="n">${L.th[3]}</th></tr></thead>`
    + `<tbody>${rows}</tbody><tfoot><tr><th colspan="3"></th><th class="n">${total}</th></tr></tfoot>`;
  // downloads
  state.urls.forEach((u) => URL.revokeObjectURL(u));
  state.urls = [];
  const name = sm.site.name || "twinbrick";
  const items = [[name + ".zip", "zip", "application/zip"], ["model.ldr", "ldr", "text/plain"], ["parts.html", "html", "text/html"],
                 ["parts.csv", "csv", "text/csv"], ["site.json", "json", "application/json"], ["site_plan.png", "png", "image/png"],
                 ["site.ply", "ply", "application/octet-stream"]];
  const out = [];
  for (const [f, key, type] of items) {
    if (!files[f]) continue;
    const url = URL.createObjectURL(new Blob([files[f]], { type }));
    state.urls.push(url);
    const save = f === "model.ldr" ? name + ".ldr" : f === "site.json" ? name + "_site.json" : f.startsWith(name) ? f : name + "_" + f;
    out.push(`<a class="btn${key === "zip" ? " primary" : ""}" href="${url}" download="${esc(save)}">${esc(L.files[key])}<small>${(files[f].byteLength / 1e6).toFixed(2)} MB</small></a>`);
    if (key === "png") $("plan").innerHTML = `<img src="${url}" alt="${esc(L.planAlt)}">`;
  }
  $("downloads").innerHTML = out.join("");
  if (fresh) {
    startViewer(sm.viewer);
    $("result").scrollIntoView({ behavior: "smooth", block: "start" });
  } else if (state.viewer) state.viewer.label();
}
function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

// ------------------------------------------------------------------ 3D view (three.js r128, from this site)
async function startViewer(data) {
  if (!window.THREE) { await loadScript("vendor/three/three.min.js"); await loadScript("vendor/three/OrbitControls.js"); }
  if (state.viewer) state.viewer.dispose();
  state.viewer = new Viewer($("viewer"), data);
}
function Viewer(el, data) {
  const THREE = window.THREE;
  const cell = data.cell, rows = data.b;
  const canvas = el.querySelector("canvas");
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setClearColor(0x000000, 0);
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(32, 1, 1, 50000);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f94, 0.72));
  const sun = new THREE.DirectionalLight(0xffffff, 0.78); sun.position.set(-0.6, 1.4, 0.9); scene.add(sun);
  const fill = new THREE.DirectionalLight(0xffffff, 0.22); fill.position.set(0.8, 0.4, -1); scene.add(fill);
  const mat = new THREE.MeshLambertMaterial();
  const cols = data.colours.map((c) => new THREE.Color(c.hex));
  const occ = new Set(); const key = (l, i, j) => l * 1e8 + i * 1e4 + j;
  rows.forEach((r) => { for (let x = 0; x < r[3]; x++) for (let y = 0; y < r[4]; y++) occ.add(key(r[0], r[1] + x, r[2] + y)); });
  const gap = 0.12;
  const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3();
  const boxes = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), mat, Math.max(1, rows.length));
  rows.forEach((r, n) => {
    const [l, i, j, w, d] = r;
    s.set(w * cell[0] - gap, cell[2] - gap * 0.6, d * cell[1] - gap);
    p.set((i + w / 2) * cell[0], (l + 0.5) * cell[2], -(j + d / 2) * cell[1]);
    m4.compose(p, q, s); boxes.setMatrixAt(n, m4); boxes.setColorAt(n, cols[r[7]]);
  });
  scene.add(boxes);
  const studs = [];                                  // a stud where the cell above is empty (or not built yet)
  rows.forEach((r) => {
    for (let x = 0; x < r[3]; x++) for (let y = 0; y < r[4]; y++) {
      const i = r[1] + x, j = r[2] + y;
      studs.push([r[0], i, j, occ.has(key(r[0] + 1, i, j)) ? r[0] + 1 : Infinity, r[7]]);
    }
  });
  const studMesh = new THREE.InstancedMesh(new THREE.CylinderGeometry(2.4, 2.4, 1.7, 12), mat, Math.max(1, studs.length));
  scene.add(studMesh);
  const maxLayer = rows.length ? rows[rows.length - 1][0] : 0;
  let shown = maxLayer;
  function upTo(N) {
    shown = N;
    let c = 0; while (c < rows.length && rows[c][0] <= N) c++;
    boxes.count = c;
    let k = 0;
    for (const st of studs) {
      if (st[0] <= N && !(st[3] <= N)) {
        p.set((st[1] + 0.5) * cell[0], (st[0] + 1) * cell[2] + 0.85, -(st[2] + 0.5) * cell[1]); s.set(1, 1, 1);
        m4.compose(p, q, s); studMesh.setMatrixAt(k, m4); studMesh.setColorAt(k, cols[st[4]]); k++;
      }
    }
    studMesh.count = k; studMesh.instanceMatrix.needsUpdate = true;
    if (studMesh.instanceColor) studMesh.instanceColor.needsUpdate = true;
    label(); draw();
  }
  let xmax = 0, zmin = 0;
  rows.forEach((r) => { xmax = Math.max(xmax, (r[1] + r[3]) * cell[0]); zmin = Math.min(zmin, -(r[2] + r[4]) * cell[1]); });
  const centre = new THREE.Vector3(xmax / 2, (maxLayer + 1) * cell[2] * 0.35, zmin / 2);
  const radius = Math.hypot(xmax, -zmin, (maxLayer + 1) * cell[2]) * 0.5;
  const controls = new THREE.OrbitControls(camera, canvas);
  controls.enableDamping = false;
  function view(kind) {
    const v = THREE.MathUtils.degToRad(camera.fov / 2), h = Math.atan(Math.tan(v) * camera.aspect);
    const dist = radius / Math.sin(Math.min(v, h)) * (kind === "top" ? 0.85 : 0.66);   // fits portrait screens too
    const dir = kind === "top" ? new THREE.Vector3(0.0001, 1, 0.0001) : new THREE.Vector3(0.62, 0.62, 0.78);
    camera.position.copy(centre).addScaledVector(dir.normalize(), dist);
    controls.target.copy(centre); controls.update(); draw();
  }
  function size() { const w = el.clientWidth, h = el.clientHeight; if (!w || !h) return; renderer.setSize(w, h, false);
                    camera.aspect = w / h; camera.updateProjectionMatrix(); draw(); }
  let pending = false;
  function draw() { if (pending) return; pending = true; requestAnimationFrame(() => { pending = false; renderer.render(scene, camera); }); }
  controls.addEventListener("change", draw);
  const ro = new ResizeObserver(size); ro.observe(el);
  const slider = $("layer");
  function label() { $("layLabel").textContent = t().layer(shown + 1, maxLayer + 1); }
  slider.max = maxLayer; slider.value = maxLayer;
  slider.oninput = () => upTo(+slider.value);
  $("vIso").onclick = () => view("iso");
  $("vTop").onclick = () => view("top");
  let playing = 0;
  $("play").onclick = () => {
    clearTimeout(playing);
    let N = 0;
    const step = () => { slider.value = N; upTo(N); if (N++ < maxLayer) playing = setTimeout(step, Math.max(30, 2400 / (maxLayer + 1))); };
    step();
  };
  size(); upTo(maxLayer); view("iso");
  this.label = label;
  this.dispose = () => { clearTimeout(playing); ro.disconnect(); controls.dispose(); renderer.dispose(); };
  this.info = () => ({ bricks: rows.length, studs: studMesh.count, layers: maxLayer + 1, shown });
}

applyLang(lang);
window.twinbrickPage = { state, params, setCentre };     // for tests
})();
