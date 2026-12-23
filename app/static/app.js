const COLORS = { ontime: "#38e0b0", late: "#ffc247", verylate: "#ff5f57", unknown: "#8794a6" };
const PHASES = {
  finishing: "Kończy trasę",
  waiting: "Czeka na odjazd",
  unknown: "Brak danych o spóźnieniu",
  running: "Brak danych o spóźnieniu",
};
const KINDS = { tram: "Tramwaj", bus: "Autobus" };
const LABEL_ZOOM = 12.8;
const TRAIL_POINTS = 7;
const INK = "#0b0f16";
const FONT = 'Bahnschrift, "DIN Alternate", "Roboto Condensed", system-ui, sans-serif';

const $ = (id) => document.getElementById(id);
const clock = new Intl.DateTimeFormat("pl", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Warsaw" });
const number = new Intl.NumberFormat("pl");
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const narrow = matchMedia("(max-width: 760px)");

const vehicles = new Map();
let pollMs = 10_000;
let selectedId = null;
let filter = { line: "", type: "all" };


const level = (delay) =>
  delay === null ? "unknown" : delay < 120 ? "ontime" : delay <= 300 ? "late" : "verylate";

function delayText(delay) {
  const minutes = Math.round(delay / 60);
  if (minutes > 0) return `+${minutes} min`;
  return minutes < 0 ? `${-minutes} min przed czasem` : "na czas";
}

function plural(count, one, few, many) {
  if (count === 1) return one;
  const tens = count % 100;
  const ones = count % 10;
  return ones >= 2 && ones <= 4 && (tens < 12 || tens > 14) ? few : many;
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

const matches = (v) =>
  (filter.type === "all" || v.type === filter.type) &&
  (!filter.line || v.line.toLowerCase() === filter.line);

function showStatus(text, problem = false) {
  $("status").textContent = text;
  $("status").classList.toggle("problem", problem);
}

const map = new maplibregl.Map({
  container: "map",
  style: "https://tiles.openfreemap.org/styles/dark",
  center: [19.945, 50.058],
  zoom: narrow.matches ? 11.4 : 12.4,
  minZoom: 9.5,
  maxZoom: 17.5,
  attributionControl: { compact: true },
  hash: "map",
});
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
map.touchZoomRotate.disableRotation();

const MAP_COLORS = {
  background: "#0b0f16", water: "#14273a", waterway: "#14273a", landuse_residential: "#0d121a",
  landcover_wood: "#101b1c", landuse_park: "#101b1c", building: "#111722",
  highway_path: "#1a222e", highway_minor: "#1c2531", highway_major_inner: "#2a3543",
  highway_major_subtle: "#2a3543", highway_motorway_inner: "#2a3543", highway_motorway_subtle: "#2a3543",
  railway_transit: "#3a4657", railway: "#222c39",
};
const MAP_LABELS = { place_suburb: "#8593a6", place_other: "#8593a6", highway_name_other: "#66748a", water_name: "#5d83a6" };
map.on("style.load", () => {
  const paint = { background: "background-color", fill: "fill-color", line: "line-color" };
  for (const [id, color] of Object.entries(MAP_COLORS)) {
    const layer = map.getLayer(id);
    if (layer) map.setPaintProperty(id, paint[layer.type], color);
  }
  for (const [id, color] of Object.entries(MAP_LABELS)) {
    if (map.getLayer(id)) map.setPaintProperty(id, "text-color", color);
  }
});

const EMPTY = { type: "FeatureCollection", features: [] };
map.on("load", () => {
  map.addSource("route", { type: "geojson", data: EMPTY });
  map.addLayer({
    id: "route", type: "line", source: "route",
    layout: { "line-cap": "round", "line-join": "round" },
    paint: { "line-color": "#ffffff", "line-width": 4, "line-opacity": 0.55 },
  });
  if (selectedId) loadDetails(false);
});

function showRoute(shape) {
  map.getSource("route")?.setData(
    shape?.length ? { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: shape } } : EMPTY,
  );
}

const canvas = element("canvas");
canvas.id = "vehicles";
map.getCanvasContainer().append(canvas);
const pen = canvas.getContext("2d");
let size = { width: 0, height: 0 };

function resize() {
  const { clientWidth: width, clientHeight: height } = map.getContainer();
  const ratio = Math.min(devicePixelRatio || 1, 2);
  size = { width, height };
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  pen.setTransform(ratio, 0, 0, ratio, 0, 0);
}
map.on("resize", resize);
resize();

function positionAt(v, now) {
  const t = calm.matches ? 1 : Math.min((now - v.movedAt) / pollMs, 1);
  return [v.from[0] + (v.to[0] - v.from[0]) * t, v.from[1] + (v.to[1] - v.from[1]) * t];
}

function drawTrail(v, head, color) {
  if (!v.trail.length) return;
  pen.strokeStyle = color;
  pen.lineWidth = 2;
  pen.lineCap = "round";
  const points = [...v.trail.map((p) => map.project(p)), head];
  for (let i = 1; i < points.length; i++) {
    pen.globalAlpha = (0.5 * i) / points.length;
    pen.beginPath();
    pen.moveTo(points[i - 1].x, points[i - 1].y);
    pen.lineTo(points[i].x, points[i].y);
    pen.stroke();
  }
}

function drawArrow(v, x, y, distance, color) {
  if (v.bearing === null) return;
  pen.save();
  pen.translate(x, y);
  pen.rotate((v.bearing * Math.PI) / 180);
  pen.fillStyle = color;
  pen.beginPath();
  pen.moveTo(0, -distance - 6);
  pen.lineTo(4.5, -distance);
  pen.lineTo(-4.5, -distance);
  pen.fill();
  pen.restore();
}

function drawVehicle(v, { x, y }, zoom) {
  const color = COLORS[level(v.delay)];
  const chosen = v.id === selectedId;
  const faded = selectedId && !chosen;

  pen.globalAlpha = 1;
  if (!faded) drawTrail(v, { x, y }, color);
  pen.globalAlpha = faded ? 0.3 : 1;

  if (zoom < LABEL_ZOOM && !chosen) {
    const radius = v.type === "tram" ? 4.5 : 3.2;
    pen.fillStyle = color;
    pen.beginPath();
    pen.arc(x, y, radius, 0, Math.PI * 2);
    pen.fill();
    return;
  }

  const height = chosen ? 26 : 20;
  pen.font = `700 ${chosen ? 17 : 13}px ${FONT}`;
  const width = Math.max(pen.measureText(v.line).width + 12, height + 4);
  drawArrow(v, x, y, Math.max(width, height) / 2 + 2, color);
  pen.beginPath();
  pen.roundRect(x - width / 2, y - height / 2, width, height, 6);
  pen.fillStyle = v.type === "tram" ? color : INK;
  pen.fill();
  pen.lineWidth = chosen ? 3 : 1.5;
  pen.strokeStyle = chosen ? "#ffffff" : v.type === "tram" ? INK : color;
  pen.stroke();
  pen.fillStyle = v.type === "tram" ? INK : color;
  pen.textAlign = "center";
  pen.textBaseline = "middle";
  pen.fillText(v.line, x, y + 1);
}

function draw() {
  const now = performance.now();
  const zoom = map.getZoom();
  pen.clearRect(0, 0, size.width, size.height);
  let chosen = null;
  for (const v of vehicles.values()) {
    v.screen = null;
    if (!matches(v) && v.id !== selectedId) continue;
    const point = map.project(positionAt(v, now));
    if (point.x < -40 || point.y < -40 || point.x > size.width + 40 || point.y > size.height + 40) continue;
    v.screen = point;
    if (v.id === selectedId) chosen = v;
    else drawVehicle(v, point, zoom);
  }
  if (chosen) drawVehicle(chosen, chosen.screen, zoom);
  pen.globalAlpha = 1;
}

let lastFrame = 0;
let mapMoved = true;
map.on("move", () => (mapMoved = true));
function frame(now) {
  if (mapMoved || now - lastFrame > 32) {
    draw();
    lastFrame = now;
    mapMoved = false;
  }
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

function vehicleNear({ x, y }) {
  let best = null;
  let distance = 20;
  for (const v of vehicles.values()) {
    if (!v.screen) continue;
    const d = Math.hypot(v.screen.x - x, v.screen.y - y);
    if (d < distance) [best, distance] = [v, d];
  }
  return best;
}
map.on("click", (event) => select(vehicleNear(event.point)?.id ?? null));
map.on("mousemove", (event) => {
  map.getCanvas().style.cursor = vehicleNear(event.point) ? "pointer" : "";
});

function renderPanel() {
  const visible = [...vehicles.values()].filter(matches);
  const known = visible.filter((v) => v.delay !== null);
  const counts = { ontime: 0, late: 0, verylate: 0 };
  for (const v of known) counts[level(v.delay)]++;
  for (const [name, count] of Object.entries(counts)) {
    const segment = document.querySelector(`.bar [data-level=${name}]`);
    segment.style.flexGrow = count;
    segment.hidden = known.length > 0 && !count;
    document.querySelector(`dl [data-level=${name}] dd`).textContent = number.format(count);
  }

  const rest = visible.length - known.length;
  $("unknown").textContent = rest
    ? `Szare (${number.format(rest)}): przed odjazdem, na końcu trasy lub bez pewnych danych.`
    : "";

  const late = known.filter((v) => v.delay >= 120).sort((a, b) => b.delay - a.delay).slice(0, 5);
  $("ranking").replaceChildren(
    ...late.map((v) => {
      const button = element("button");
      button.type = "button";
      button.dataset.level = level(v.delay);
      button.append(element("span", "line", v.line), element("span", "to", v.headsign), element("span", "by", delayText(v.delay)));
      button.addEventListener("click", () => select(v.id, true));
      const item = element("li");
      item.append(button);
      return item;
    }),
  );
  if (!late.length) {
    const text = visible.length ? "Nikt nie jest spóźniony ponad 2 minuty." : "Brak takich pojazdów w trasie.";
    $("ranking").append(element("li", "empty", text));
  }
}

function select(id, fly = false) {
  selectedId = id;
  $("details").hidden = !id;
  showRoute(null);
  if (id) loadDetails(true, fly);
}

async function loadDetails(fresh, fly = false) {
  const id = selectedId;
  if (fresh) {
    const v = vehicles.get(id);
    renderHeading(v);
    $("d-stops").replaceChildren();
    if (fly) {
      map.flyTo({
        center: v.to, zoom: Math.max(map.getZoom(), 14),
        padding: narrow.matches ? { bottom: innerHeight * 0.4, top: 140 } : { left: 320, right: 320 },
        animate: !calm.matches,
      });
    }
  }
  try {
    const response = await fetch(`/api/vehicles/${encodeURIComponent(id)}`);
    if (id !== selectedId) return;
    if (response.status === 404) return select(null);
    if (!response.ok) throw new Error(response.status);
    const details = await response.json();
    renderHeading(details);
    renderStops(details.stops, details.phase !== "unknown");
    showRoute(details.shape);
  } catch {
    if (id === selectedId && fresh) $("d-stops").replaceChildren(element("li", "", "Nie udało się pobrać przystanków."));
  }
}

function renderHeading(v) {
  $("details").dataset.level = level(v.delay);
  $("d-line").textContent = v.line;
  $("d-kind").textContent = `${KINDS[v.type]} ${v.label}`;
  $("d-headsign").textContent = v.headsign;
  $("d-note").textContent =
    v.phase === "unknown"
      ? "Dane o przyjeździe nie zgadzają się z położeniem pojazdu, dlatego widać tylko godziny z rozkładu."
      : v.type === "tram"
      ? "Godziny podaje ZTP. Dla tramwajów zakłada, że spóźnienie do końca trasy się nie zmieni."
      : "Godziny podaje ZTP.";
  $("d-delay").textContent =
    v.delay === null ? PHASES[v.phase] : level(v.delay) === "ontime" && v.delay > -60 ? "Na czas" : delayText(v.delay);
}

function renderStops(stops, trusted) {
  $("d-stops").replaceChildren(
    ...stops.slice(0, 8).map((stop) => {
      const item = element("li");
      const time = element("time");
      const planned = clock.format(stop.scheduled * 1000);
      const announced = clock.format(((trusted && stop.announced) || stop.scheduled) * 1000);
      if (planned !== announced) time.append(element("s", "", planned));
      time.append(announced);
      item.append(element("span", "", stop.name), time);
      return item;
    }),
  );
  if (!stops.length) $("d-stops").append(element("li", "", "Koniec trasy"));
}

$("close").addEventListener("click", () => select(null));
addEventListener("keydown", (event) => event.key === "Escape" && select(null));
document.querySelector(".filters").addEventListener("input", (event) => {
  const form = event.currentTarget;
  filter = { line: $("line").value.trim().toLowerCase(), type: form.elements.type.value };
  renderPanel();
});
document.querySelector(".filters").addEventListener("submit", (event) => event.preventDefault());

function update(list) {
  const now = performance.now();
  const present = new Set();
  for (const item of list) {
    present.add(item.id);
    const to = [item.lon, item.lat];
    const old = vehicles.get(item.id);
    if (!old) {
      vehicles.set(item.id, { ...item, from: to, to, movedAt: now, trail: [] });
      continue;
    }
    const from = positionAt(old, now);
    const jumped = Math.hypot((to[0] - from[0]) * 0.64, to[1] - from[1]) > 0.008;
    const moved = to[0] !== old.to[0] || to[1] !== old.to[1];
    const trail = jumped ? [] : moved ? [...old.trail, from].slice(-TRAIL_POINTS) : old.trail.slice(1);
    vehicles.set(item.id, { ...item, from: jumped ? to : from, to, movedAt: now, trail });
  }
  for (const id of vehicles.keys()) if (!present.has(id)) vehicles.delete(id);
  if (selectedId && !vehicles.has(selectedId)) select(null);
}

function renderStatus(data) {
  const count = data.vehicles.length;
  if (!data.ready) return showStatus("Wczytuję rozkład jazdy, to może chwilę potrwać…");
  if (Date.now() / 1000 - data.updated > 120) {
    return showStatus(`ZTP nie wysyła nowych danych od ${clock.format(data.updated * 1000)}`, true);
  }
  if (!count) return showStatus("Teraz żaden pojazd nie wysyła pozycji");
  showStatus(`${number.format(count)} ${plural(count, "pojazd", "pojazdy", "pojazdów")} w trasie`);
}

let timer;
let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  let wait = pollMs;
  if (!document.hidden) {
    try {
      const response = await fetch("/api/vehicles");
      if (!response.ok) throw new Error(response.status);
      const data = await response.json();
      pollMs = data.poll_seconds * 1000;
      wait = data.ready ? pollMs : 2000;
      update(data.vehicles);
      renderStatus(data);
      renderPanel();
      const { rows, since } = data.history;
      $("history").textContent = rows
        ? `Zebrano ${number.format(rows)} ${plural(rows, "pomiar", "pomiary", "pomiarów")} od ${new Date(since * 1000).toLocaleDateString("pl")}.`
        : "";
      if (selectedId) loadDetails(false);
    } catch {
      showStatus("Brak połączenia z serwerem, próbuję ponownie…", true);
      wait = 5000;
    }
  }
  polling = false;
  timer = setTimeout(poll, wait);
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  clearTimeout(timer);
  poll();
});
poll();
