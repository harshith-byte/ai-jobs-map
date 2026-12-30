import * as T from "./lib/three.js";

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
const COLOR = { ai: 0xf4532b, platform: 0xffc021, backend: 0xf3f7f9 };
const ALIAS = { munich: "münchen", cologne: "köln", nuremberg: "nürnberg", hanover: "hannover", dusseldorf: "düsseldorf", bavaria: "bayern", hesse: "hessen", saxony: "sachsen", nrw: "nordrhein-westfalen", bw: "baden-württemberg" };
const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const phone = matchMedia("(max-width: 820px)");
const num = (n) => n.toLocaleString("en-GB");

const load = async (f) => { const r = await fetch(f, { cache: "no-cache" }); if (!r.ok) throw new Error(`${f}: ${r.status}`); return r.json(); };
let data, land, history;
try {
  [data, land, history] = await Promise.all([load("data/jobs.json"), load("data/germany.json"), load("data/history.json").catch(() => [])]);
} catch (e) {
  $("sub").textContent = "The job data could not be loaded. Reload the page to try again.";
  throw e;
}

/* ---------- jobs and places ---------- */

const K = Math.cos(51.2 * Math.PI / 180), S = 10;
const toX = (lon) => (lon - 10.4) * K * S, toZ = (lat) => (51.2 - lat) * S;
const mine = new Set(data.skills.filter((s) => s.mine).map((s) => s.name));
const freshFrom = new Date(Date.parse(data.updated) - data.new_days * 864e5).toISOString().slice(0, 10);
const jobs = data.jobs;
for (const j of jobs) {
  j.skills ||= [];
  j.fresh = j.date >= freshFrom;
  j.fit = j.skills.filter((s) => mine.has(s)).length;
  j.text = [j.title, j.company, j.city, j.state, ...j.skills].join(" ").toLowerCase();
}

// Small towns join the biggest city within about 25 km, so stacks do not collide.
const places = [];
{
  const towns = new Map();
  for (const j of jobs) {
    const t = towns.get(j.city + j.state) || { name: j.city, jobs: [], x: 0, z: 0 };
    t.jobs.push(j); t.x += toX(j.lon); t.z += toZ(j.lat);
    towns.set(j.city + j.state, t);
  }
  for (const t of [...towns.values()].sort((a, b) => b.jobs.length - a.jobs.length)) {
    t.x /= t.jobs.length; t.z /= t.jobs.length;
    const near = places.find((p) => Math.hypot(p.x - t.x, p.z - t.z) < 2.2);
    if (near) near.jobs.push(...t.jobs); else places.push(t);
  }
  for (const p of places) for (const j of p.jobs) j.place = p;
}

/* ---------- filters ---------- */

const state = { q: "", tracks: new Set(), fresh: false, remote: false, english: false, place: null, skill: null, shown: 40 };

function matches(j) {
  if (state.tracks.size && !state.tracks.has(j.track)) return false;
  if (state.fresh && !j.fresh) return false;
  if (state.remote && !j.remote) return false;
  if (state.english && j.lang !== "en") return false;
  if (state.skill && !j.skills.includes(state.skill)) return false;
  return state.q.split(/\s+/).every((w) => !w || j.text.includes(ALIAS[w] || w));
}

/* ---------- 3D map ---------- */

const SIZE = 0.74, GAP = 0.86, TOP = 0.9;
let map = null;
try { map = makeMap(); } catch (e) { console.warn("3D map unavailable", e); $("sub").textContent = "The 3D map needs WebGL. The job list still works."; $("panel").classList.add("open"); }

function makeMap() {
  const canvas = $("map");
  const gl = new T.WebGLRenderer({ canvas, antialias: true, alpha: true });
  gl.setPixelRatio(Math.min(devicePixelRatio, 2));
  gl.shadowMap.enabled = true;
  gl.shadowMap.type = T.PCFShadowMap;
  const scene = new T.Scene();
  const cam = new T.PerspectiveCamera(32, 1, 1, 600);
  scene.add(new T.HemisphereLight(0xffffff, 0x9fb2c0, 2.1));
  const sun = new T.DirectionalLight(0xffffff, 2.2);
  sun.position.set(-45, 80, 30);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -55, right: 55, top: 60, bottom: -60, near: 1, far: 200 });
  sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.05;
  scene.add(sun);

  const slab = new T.MeshLambertMaterial({ color: 0x1d4560 });
  const side = new T.MeshLambertMaterial({ color: 0x143247 });
  const lines = [];
  for (const s of land) for (const poly of s.polys) {
    const pts = (ring) => ring.map(([lon, lat]) => new T.Vector2(toX(lon), -toZ(lat)));
    const shape = new T.Shape(pts(poly[0]));
    shape.holes = poly.slice(1).map((r) => new T.Path(pts(r)));
    const g = new T.ExtrudeGeometry(shape, { depth: TOP, bevelEnabled: false });
    g.rotateX(-Math.PI / 2);
    const m = new T.Mesh(g, [slab, side]);
    m.receiveShadow = true;
    scene.add(m);
    for (const ring of poly) for (let i = 1; i < ring.length; i++) {
      const [a, b] = [ring[i - 1], ring[i]];
      lines.push(toX(a[0]), TOP + 0.03, toZ(a[1]), toX(b[0]), TOP + 0.03, toZ(b[1]));
    }
  }
  const lg = new T.BufferGeometry();
  lg.setAttribute("position", new T.Float32BufferAttribute(lines, 3));
  scene.add(new T.LineSegments(lg, new T.LineBasicMaterial({ color: 0x5d8199 })));

  const blocks = new T.InstancedMesh(new T.BoxGeometry(SIZE, SIZE, SIZE), new T.MeshLambertMaterial(), Math.max(jobs.length, 1));
  blocks.castShadow = blocks.receiveShadow = true;
  blocks.frustumCulled = false;
  scene.add(blocks);

  const ctl = new T.OrbitControls(cam, canvas);
  ctl.enableDamping = !calm;
  ctl.maxPolarAngle = 1.25; ctl.minPolarAngle = 0.15;
  ctl.zoomToCursor = true;
  ctl.screenSpacePanning = false;
  ctl.mouseButtons = { LEFT: T.MOUSE.PAN, MIDDLE: T.MOUSE.DOLLY, RIGHT: T.MOUSE.ROTATE };
  ctl.touches = { ONE: T.TOUCH.PAN, TWO: T.TOUCH.DOLLY_ROTATE };

  let order = [], targets = [], start = 0, dirty = true, moving = null, w = 0, h = 0, homeDist = 1;
  const dummy = new T.Object3D(), col = new T.Color(), v = new T.Vector3();

  function setJobs(visible) {
    const by = new Map();
    for (const j of visible) by.has(j.place) ? by.get(j.place).push(j) : by.set(j.place, [j]);
    order = []; targets = [];
    for (const p of places) {
      const list = (by.get(p) || []).sort((a, b) => a.track.localeCompare(b.track));
      p.count = list.length;
      const n = Math.max(1, Math.round(Math.cbrt(list.length * 0.55)));
      list.forEach((j, i) => {
        const lv = Math.floor(i / (n * n)), c = i % (n * n);
        targets.push([p.x + (c % n - (n - 1) / 2) * GAP, TOP + SIZE / 2 + lv * GAP, p.z + (Math.floor(c / n) - (n - 1) / 2) * GAP]);
        order.push(j);
      });
      p.top = TOP + Math.ceil(list.length / (n * n)) * GAP;
    }
    blocks.count = order.length;
    order.forEach((j, i) => blocks.setColorAt(i, col.set(COLOR[j.track] ?? 0xffffff)));
    if (blocks.instanceColor) blocks.instanceColor.needsUpdate = true;
    start = performance.now();
    place(calm ? 1 : 0);
    dirty = true;
  }

  function place(t) {
    const e = 1 - Math.pow(1 - t, 3);
    targets.forEach(([x, y, z], i) => {
      dummy.position.set(x, TOP + SIZE / 2 + (y - TOP - SIZE / 2) * e, z);
      dummy.scale.setScalar(0.2 + 0.8 * e);
      dummy.updateMatrix();
      blocks.setMatrixAt(i, dummy.matrix);
    });
    blocks.instanceMatrix.needsUpdate = true;
    blocks.boundingSphere = null;
  }

  // Free area of the screen: beside the panel on desktop, above it on a phone.
  const free = () => phone.matches ? { w, h: $("panel").classList.contains("open") ? Math.max(h * 0.24, 120) : h - 150 } : { w: w - 420, h };

  function home() {
    const f = phone.matches ? { w, h: h - 150 } : free();
    const fit = Math.max(98 / f.h * h, 70 / f.w * h);
    const dist = fit / (2 * Math.tan(cam.fov * Math.PI / 360));
    ctl.target.set(0, 0, phone.matches ? -1 : -3);
    cam.position.set(0, dist * 0.86, dist * 0.56);
    ctl.minDistance = 22; ctl.maxDistance = dist * 1.5; homeDist = dist * 1.026;
  }

  // Shift the view so that the target sits in the middle of the free area.
  function frame() {
    const f = free(), open = phone.matches && $("panel").classList.contains("open");
    cam.setViewOffset(w, h, (w - f.w) / 2, phone.matches ? (h - f.h) / 2 - (open ? 35 : 40) : 0, w, h);
    cam.updateProjectionMatrix();
    dirty = true;
  }

  function resize() {
    const first = !w;
    w = innerWidth; h = innerHeight;
    gl.setSize(w, h, false);
    canvas.style.width = w + "px"; canvas.style.height = h + "px";
    cam.aspect = w / h;
    frame();
    if (first) home();
    dirty = true;
  }

  function fly(p) {
    const to = p ? new T.Vector3(p.x, 0, p.z) : null;
    const from = { t: ctl.target.clone(), c: cam.position.clone() };
    if (!to) { home(); } else {
      const off = cam.position.clone().sub(ctl.target).setLength(Math.min(cam.position.distanceTo(ctl.target), 75));
      ctl.target.copy(to); cam.position.copy(to).add(off);
    }
    const end = { t: ctl.target.clone(), c: cam.position.clone() };
    if (!calm) { ctl.target.copy(from.t); cam.position.copy(from.c); moving = { from, end, at: performance.now() }; }
    dirty = true;
  }

  const box = $("labels");
  for (const p of places) {
    p.label = el("button", { type: "button", hidden: true, onclick: () => pick(p) });
    box.append(p.label);
  }

  function drawLabels() {
    const used = [], f = free(), limit = phone.matches ? 22 : 46;
    const title = document.querySelector("header").getBoundingClientRect();
    if (!header.classList.contains("away")) used.push([0, 0, title.right, title.bottom]);
    const byCount = [...places].sort((a, b) => (b === state.place) - (a === state.place) || b.count - a.count);
    let shown = 0;
    for (const p of byCount) {
      let ok = p.count > 0 && shown < limit;
      if (ok) {
        v.set(p.x, p.top + 0.3, p.z).project(cam);
        const x = (v.x + 1) / 2 * w, y = (1 - v.y) / 2 * h;
        const lw = (p.name.length + String(p.count).length) * 7.4 + 24, box = [x - lw / 2 - 3, y - 36, x + lw / 2 + 3, y - 4];
        ok = v.z < 1 && box[0] > 0 && box[2] < f.w + 6 && box[1] > 0 && box[3] < f.h + 10
          && !used.some((u) => box[0] < u[2] && box[2] > u[0] && box[1] < u[3] && box[3] > u[1]);
        if (ok) {
          used.push(box); shown++;
          if (p.shownCount !== p.count) { p.label.replaceChildren(p.name, el("i", { textContent: num(p.count) })); p.shownCount = p.count; }
          p.label.className = p === state.place ? "on" : "";
          p.label.style.transform = `translate(${Math.round(x)}px,${Math.round(y - 33)}px) translateX(-50%)`;
        }
      }
      if (p.label.hidden === ok) p.label.hidden = !ok;
    }
  }

  let down = null;
  canvas.addEventListener("pointerdown", (e) => { down = [e.clientX, e.clientY]; moving = null; });
  canvas.addEventListener("pointerup", (e) => {
    if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 6) return;
    const ray = new T.Raycaster();
    ray.setFromCamera(new T.Vector2(e.clientX / w * 2 - 1, 1 - e.clientY / h * 2), cam);
    const hit = ray.intersectObject(blocks)[0];
    if (hit) pick(order[hit.instanceId].place);
  });
  ctl.addEventListener("change", () => { dirty = true; });
  addEventListener("resize", resize);
  document.fonts?.ready.then(() => { dirty = true; });

  const header = document.querySelector("header");
  let done = 1;
  gl.setAnimationLoop((now) => {
    const t = calm ? 1 : Math.min(1, (now - start) / 700);
    if (t < 1 || done < 1) { place(Math.max(t, 0)); done = t; dirty = true; }
    if (moving) {
      const k = Math.min(1, (now - moving.at) / 600), e = k * k * (3 - 2 * k);
      ctl.target.lerpVectors(moving.from.t, moving.end.t, e);
      cam.position.lerpVectors(moving.from.c, moving.end.c, e);
      if (k === 1) moving = null;
      dirty = true;
    }
    ctl.target.x = Math.max(-32, Math.min(32, ctl.target.x)); ctl.target.z = Math.max(-42, Math.min(42, ctl.target.z));
    ctl.update();
    if (!dirty) return;
    dirty = false;
    header.classList.toggle("away", cam.position.distanceTo(ctl.target) < homeDist * 0.88);
    gl.render(scene, cam);
    drawLabels();
  });
  resize();
  return { setJobs, fly, frame, redraw: () => { dirty = true; } };
}

/* ---------- panel ---------- */

function pick(p) {
  state.place = state.place === p ? null : p;
  state.shown = 40;
  if (state.place) openPanel(true);
  map?.fly(state.place);
  render(false);
  $("body").scrollTop = 0;
}

function openPanel(on) {
  $("panel").classList.toggle("open", on);
  $("grip").setAttribute("aria-expanded", on);
  $("grip").querySelector("b").textContent = on ? "Show map" : "Show jobs";
  map?.frame();
}

function age(date) {
  const d = Math.max(0, Math.round((Date.parse(data.updated.slice(0, 10)) - Date.parse(date)) / 864e5));
  return d === 0 ? "today" : d === 1 ? "yesterday" : `${d} days ago`;
}

function row(j) {
  const meta = [j.city];
  if (j.remote) meta.push("home office possible");
  if (j.pay) meta.push(j.pay[0] === j.pay[1] ? `€${num(j.pay[0])}` : `€${num(j.pay[0])} to €${num(j.pay[1])}`);
  if (j.lang === "en") meta.push("ad in English");
  if (j.german) meta.push(`German ${j.german}`);
  const a = el("a", { href: j.url, target: "_blank", rel: "noopener noreferrer" },
    el("span", { className: `sw ${j.track}` }), el("strong", { textContent: j.title }),
    el("p", { textContent: j.company }),
    el("p", {}, meta.join(", "), " · ", el("span", { className: j.fresh ? "new" : "", textContent: age(j.date) })));
  if (j.skills.length) a.append(el("p", { className: "sk", textContent: j.skills.slice(0, 8).join(", ") }));
  return el("li", {}, a);
}

let current = [];
function render(rebuild = true) {
  const visible = jobs.filter(matches);
  if (rebuild) map?.setJobs(visible);
  current = state.place ? visible.filter((j) => j.place === state.place) : visible;
  current.sort((a, b) => b.fresh - a.fresh || b.fit - a.fit || b.date.localeCompare(a.date));

  const n = current.length;
  $("where").textContent = `${num(n)} ${n === 1 ? "job" : "jobs"} ${state.place ? "around " + state.place.name : "in Germany"}`;
  $("back").hidden = !state.place;

  const count = new Map();
  for (const j of current) for (const s of j.skills) count.set(s, (count.get(s) || 0) + 1);
  const top = [...count].sort((a, b) => b[1] - a[1]).slice(0, 14);
  if (state.skill && !top.some(([s]) => s === state.skill)) top.push([state.skill, count.get(state.skill) || 0]);
  $("bars").replaceChildren(...top.map(([s, c]) => {
    const bar = el("span", { className: "bar" });
    bar.style.width = `${Math.max(2, c / (top[0][1] || 1) * 100)}%`;
    const b = el("button", { type: "button", className: mine.has(s) ? "mine" : "", onclick: () => { state.skill = state.skill === s ? null : s; update(); } },
      el("span", { textContent: s + (state.skill === s ? " ✕" : "") }), bar, el("b", { textContent: num(c) }));
    b.setAttribute("aria-pressed", state.skill === s);
    return b;
  }));
  const read = current.filter((j) => j.read).length;
  $("note").textContent = `Dark bars are in the highlighted stack. Full text read for ${num(read)} of ${num(n)} ads; the others count by title only.`;
  $("skills").hidden = !top.length;

  list();
  for (const b of $("tracks").children) b.setAttribute("aria-pressed", state.tracks.has(b.dataset.track));
  for (const b of $("flags").children) b.setAttribute("aria-pressed", state[b.dataset.flag]);
  map?.redraw();
}

function list() {
  $("list").replaceChildren(...current.slice(0, state.shown).map(row));
  if (!current.length) $("list").append(el("li", { className: "empty", textContent: "No jobs match. Remove a filter or search for something else." }));
  $("more").hidden = current.length <= state.shown;
}

function update() {
  state.shown = 40;
  if (state.place && !jobs.some((j) => j.place === state.place && matches(j))) { state.place = null; map?.fly(null); }
  render();
}

for (const t of data.tracks) {
  const n = jobs.filter((j) => j.track === t.id).length;
  const b = el("button", { type: "button", onclick: () => { state.tracks.has(t.id) ? state.tracks.delete(t.id) : state.tracks.add(t.id); update(); } },
    el("span", { className: `sw ${t.id}` }), `${t.name} ${num(n)}`);
  b.dataset.track = t.id;
  $("tracks").append(b);
}
for (const b of $("flags").children) b.onclick = () => { state[b.dataset.flag] = !state[b.dataset.flag]; update(); };
let wait;
$("q").addEventListener("input", (e) => { clearTimeout(wait); wait = setTimeout(() => { state.q = e.target.value.trim().toLowerCase(); update(); }, 180); });
$("back").onclick = () => pick(state.place);
$("more").onclick = () => { state.shown += 60; list(); };
$("grip").onclick = () => openPanel(!$("panel").classList.contains("open"));

const fresh = jobs.filter((j) => j.fresh).length;
$("total").textContent = num(jobs.length);
$("sub").textContent += ` ${num(fresh)} posted in the last ${data.new_days} days.`;
const week = [...history].reverse().find((h) => Date.parse(data.updated.slice(0, 10)) - Date.parse(h.date) >= 7 * 864e5);
const diff = week ? jobs.length - week.total : 0;
$("stamp").textContent = `Updated ${new Date(data.updated).toLocaleString("en-GB", { dateStyle: "long", timeStyle: "short" })}.`
  + (week ? ` ${diff === 0 ? "Same number as" : num(Math.abs(diff)) + (diff > 0 ? " more than" : " fewer than")} a week before.` : "");
$("skills").open = !phone.matches && jobs.filter((j) => j.read).length > jobs.length / 2;
render();
