// ChocTurret web UI. Talks to the Python server over one WebSocket (/ws): state in, commands out.
"use strict";

const $ = (id) => document.getElementById(id);
const COLOURS = ["#ff8a00", "#0a96f0", "#9b4dff", "#17a05d"];
const BONES = [[11, 12], [11, 13], [13, 15], [12, 14], [14, 16], [11, 23], [12, 24], [23, 24]];
const JOINTS = [11, 12, 13, 14, 15, 16];
const RADAR_RANGE = 4.5;

let ws = null, S = null, connected = false;
let view = "colour";
let lastSeq = 0;
let flash = null;                 // {text, cls, until}
let fireConfirmUntil = 0;
let settingsTouched = 0;

const _html = new WeakMap();
function setHTML(el, html) { if (_html.get(el) !== html) { el.innerHTML = html; _html.set(el, html); return true; } return false; }
const errors = new Map();         // shown in a red bar at the top, so problems are visible
function reportError(where, e) {
  const msg = `${where}: ${e && e.message ? e.message : e}`;
  if (!errors.has(msg)) { errors.set(msg, Date.now()); console.error(where, e); }
  const bar = $("errBar");
  bar.textContent = "Page error (please screenshot this):\n" + [...errors.keys()].slice(-5).join("\n");
  bar.classList.remove("hidden");
}
window.addEventListener("error", (ev) => reportError("script", ev.error || ev.message));
const colourOf = (id) => COLOURS[(id - 1) % COLOURS.length];
const fmt = (v, d = 1, unit = "") => (v === null || v === undefined || Number.isNaN(v)) ? "–" : `${Number(v).toFixed(d)}${unit}`;
const signed = (v, d = 1, unit = "°") => (v === null || v === undefined) ? "–" : `${v >= 0 ? "+" : ""}${Number(v).toFixed(d)}${unit}`;

// ------------------------------------------------------------------ sounds (synthesised in the browser)
const Sound = {
  ctx: null, on: false,
  enable() {
    if (!this.ctx) this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    this.ctx.resume();
    this.on = true;
  },
  tone(t0, dur, f0, f1, type = "square", vol = 0.12) {
    const c = this.ctx, o = c.createOscillator(), g = c.createGain();
    o.type = type;
    o.frequency.setValueAtTime(f0, t0);
    o.frequency.exponentialRampToValueAtTime(f1, t0 + dur);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(vol, t0 + 0.008);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    o.connect(g).connect(c.destination);
    o.start(t0); o.stop(t0 + dur + 0.02);
  },
  noise(t0, dur, vol = 0.25, f0 = 3000, f1 = 300) {
    const c = this.ctx, n = Math.floor(c.sampleRate * dur);
    const buf = c.createBuffer(1, n, c.sampleRate), d = buf.getChannelData(0);
    for (let i = 0; i < n; i++) d[i] = Math.random() * 2 - 1;
    const src = c.createBufferSource(), f = c.createBiquadFilter(), g = c.createGain();
    src.buffer = buf; f.type = "lowpass";
    f.frequency.setValueAtTime(f0, t0); f.frequency.exponentialRampToValueAtTime(f1, t0 + dur);
    g.gain.setValueAtTime(vol, t0); g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    src.connect(f).connect(g).connect(c.destination);
    src.start(t0);
  },
  files: {}, last: {}, voice: null,
  async load() {
    try {
      const r = await fetch("/api/sounds", { cache: "no-store" });
      const d = await r.json();
      this.files = Object.fromEntries(Object.entries(d).map(([k, v]) => [k, v.files]));
      renderSoundList(d);
    } catch (e) { reportError("loading sound files", e); }
  },
  playFile(name) {
    const list = this.files[name] || [];
    if (!list.length) return false;
    let pick = list[Math.floor(Math.random() * list.length)];
    if (list.length > 1 && pick === this.last[name]) pick = list[(list.indexOf(pick) + 1) % list.length];
    this.last[name] = pick;
    if (name !== "tick" && this.voice) { this.voice.pause(); }      // one voice line at a time
    const a = new Audio(pick);
    a.play().catch((e) => reportError(`playing ${pick}`, e));
    if (name !== "tick") this.voice = a;
    return true;
  },
  play(name) {
    if (!this.on || !this.ctx || !name) return;
    if (this.playFile(name)) return;
    if (name === "lost") name = "cancel";                              // beep fallbacks
    const t = this.ctx.currentTime + 0.01;
    switch (name) {
      case "wave":            // turret-style bright double chirp: countdown starting
        this.tone(t, 0.09, 1250, 1650, "square", 0.08);
        this.tone(t + 0.15, 0.09, 1250, 1650, "square", 0.08);
        break;
      case "acquired":        // someone spotted: one rising chirp
        this.tone(t, 0.12, 900, 1500, "square", 0.06);
        break;
      case "tick": this.tone(t, 0.07, 980, 980, "sine", 0.2); break;
      case "fire":
        this.tone(t, 0.25, 160, 45, "sine", 0.5);
        this.noise(t, 0.35, 0.3, 4000, 200);
        break;
      case "cancel": this.tone(t, 0.45, 900, 260, "triangle", 0.25); break;
      case "arm": this.tone(t, 0.08, 700, 700, "square", 0.06); this.tone(t + 0.1, 0.12, 1050, 1050, "square", 0.06); break;
      case "disarm": this.tone(t, 0.08, 1050, 1050, "square", 0.06); this.tone(t + 0.1, 0.12, 700, 700, "square", 0.06); break;
      case "snap": this.noise(t, 0.06, 0.35, 6000, 2000); break;
      case "error": this.tone(t, 0.12, 220, 200, "sawtooth", 0.08); this.tone(t + 0.17, 0.12, 220, 200, "sawtooth", 0.08); break;
    }
  },
};
$("soundBtn").onclick = () => {
  if (Sound.on) { Sound.on = false; } else { Sound.enable(); Sound.play("tick"); }
  $("soundBtn").textContent = Sound.on ? "SOUND ON" : "SOUND OFF";
  $("soundBtn").classList.toggle("on", Sound.on);
};

function renderSoundList(d) {
  const rows = Object.entries(d).map(([ev, v]) =>
    `<div class="k" title="${v.description}">${ev}</div><div class="v">${v.files.length ? `${v.files.length} file${v.files.length > 1 ? "s" : ""}` : `<span class="muted">beep</span>`}</div>`);
  setHTML($("soundList"), rows.join(""));
}
$("reloadSounds").onclick = () => Sound.load();

// ------------------------------------------------------------------ connection
function send(obj) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj)); }

function setStreams() {
  const t = Date.now();
  $("vidColour").src = `/stream/colour.mjpg?t=${t}`;
  if (view !== "colour") $("vidDepth").src = `/stream/depth.mjpg?t=${t}`;
}

function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => { connected = true; $("conn").className = "conn ok"; setStreams(); Sound.load(); };
  ws.onclose = () => {
    connected = false; $("conn").className = "conn bad";
    $("statePill").textContent = "OFFLINE"; $("statePill").className = "state-pill";
    $("videoMsg").textContent = "Not connected to the turret (retrying…)";
    $("videoMsg").classList.remove("hidden");
    setTimeout(connect, 2000);
  };
  ws.onmessage = (e) => {
    let m;
    try { m = JSON.parse(e.data); } catch (err) { reportError("bad data from server", err); return; }
    if (m.type === "bye") { $("videoMsg").textContent = "Server shut down."; return; }
    S = m.state;
    try { if (m.events) m.events.forEach(onEvent); } catch (err) { reportError("events", err); }
    try { if (m.shots) renderShots(m.shots); } catch (err) { reportError("shot log", err); }
    try { render(); } catch (err) { reportError("panels", err); }
  };
}

function onEvent(ev) {
  if (ev.seq <= lastSeq) return;
  const fresh = lastSeq > 0 && Date.now() / 1000 - ev.t < 3;
  lastSeq = ev.seq;
  addLog(ev);
  if (!fresh) return;
  if (ev.sound) Sound.play(ev.sound);
  if (ev.kind === "fire") flash = { text: "FIRE", cls: "fire", until: performance.now() + 900 };
  if (ev.kind === "cancel") flash = { text: "CANCELLED", cls: "cancel", until: performance.now() + 1100 };
}

function addLog(ev) {
  const box = $("eventLog");
  const row = document.createElement("div");
  row.className = `ev ${ev.kind}`;
  const t = new Date(ev.t * 1000).toTimeString().slice(0, 8);
  row.innerHTML = `<span class="t">${t}</span><span></span>`;
  row.lastChild.textContent = ev.kind === "tick" ? `countdown ${ev.text}` : ev.text;
  box.prepend(row);
  while (box.children.length > 150) box.lastChild.remove();
}

// ------------------------------------------------------------------ controls
$("armToggle").onchange = (e) => send({ cmd: "arm", on: e.target.checked });
$("modeSeg").onclick = (e) => { const m = e.target.dataset.mode; if (m) send({ cmd: "mode", mode: m }); };
$("viewSeg").onclick = (e) => {
  const v = e.target.dataset.view; if (!v) return;
  view = v;
  [...$("viewSeg").children].forEach((b) => b.classList.toggle("on", b.dataset.view === v));
  const d = $("vidDepth");
  if (v === "colour") { d.classList.add("hidden"); d.removeAttribute("src"); }
  else { d.classList.remove("hidden"); if (!d.src) d.src = `/stream/depth.mjpg?t=${Date.now()}`; }
  $("vidColour").classList.toggle("hidden", v === "depth");
  $("videoWrap").classList.toggle("blend", v === "blend");
};
$("snapBtn").onclick = () => send({ cmd: "snapshot" });
$("webcamBtn").onclick = () => {
  const on = !$("webcamBtn").classList.contains("on");
  send({ cmd: "webcam", on });
  $("webcamBtn").classList.toggle("on", on);
  $("webcamBox").classList.toggle("hidden", !on);
  if (on) $("vidWebcam").src = `/stream/webcam.mjpg?t=${Date.now()}`; else $("vidWebcam").removeAttribute("src");
};
$("fireBtn").onclick = () => {
  if (performance.now() < fireConfirmUntil) { send({ cmd: "fire" }); fireConfirmUntil = 0; }
  else fireConfirmUntil = performance.now() + 3000;
  render();
};
$("cancelBtn").onclick = () => send({ cmd: "cancel" });
$("clearTarget").onclick = () => send({ cmd: "clear_target" });
$("tiltSlider").oninput = (e) => { $("tiltVal").textContent = `${e.target.value}°`; };
$("tiltSlider").onchange = (e) => send({ cmd: "kinect_tilt", deg: Number(e.target.value) });
$("tiltZero").onclick = () => { $("tiltSlider").value = 0; $("tiltVal").textContent = "0°"; send({ cmd: "kinect_tilt", deg: 0 }); };
function settingInput(id, key, label, unit) {
  $(id).oninput = (e) => { $(label).textContent = `${e.target.value} ${unit}`; settingsTouched = performance.now(); };
  $(id).onchange = (e) => { send({ cmd: "settings", values: { [key]: Number(e.target.value) } }); settingsTouched = performance.now(); };
}
settingInput("setCountdown", "countdown_s", "cdVal", "s");
settingInput("setCooldown", "cooldown_s", "coolVal", "s");
settingInput("setCap", "speed_cap_ms", "capVal", "m/s");
$("shutdownBtn").onclick = () => {
  if (confirm("Shut down the ChocTurret server? The Kinect is released cleanly. Restart it from VS Code or the terminal.")) send({ cmd: "shutdown" });
};

// manual aiming: click a person (near their head/body) or any point with a depth reading
$("overlay").addEventListener("click", (e) => {
  if (!S || S.ctrl.mode !== "manual") return;
  const r = e.currentTarget.getBoundingClientRect();
  const fit = videoFit(r.width, r.height);
  const u = (e.clientX - r.left - fit.ox) / fit.s, v = (e.clientY - r.top - fit.oy) / fit.s;
  if (u < 0 || v < 0 || u >= S.img_w || v >= S.img_h) return;
  let best = null, bestD = 55;
  for (const p of S.people) {
    const pts = [];
    if (p.mouth) pts.push([p.mouth[0], p.mouth[1]]);
    for (const i of [0, 11, 12, 23, 24]) { const l = p.lm[i]; if (l && l[2] >= 0.5) pts.push([l[0] * S.img_w, l[1] * S.img_h]); }
    for (const [x, y] of pts) { const d = Math.hypot(x - u, y - v); if (d < bestD) { bestD = d; best = p.id; } }
  }
  if (best !== null) send({ cmd: "target_person", pid: best });
  else send({ cmd: "target_point", u: Math.round(u), v: Math.round(v) });
});

// ------------------------------------------------------------------ theme (dark by default, remembered per browser)
let T = {};
function readTheme() {
  const cs = getComputedStyle(document.documentElement), v = (n) => cs.getPropertyValue(n).trim();
  T = { ink: v("--cv-ink"), text: v("--cv-text"), grid: v("--cv-grid"), grid2: v("--cv-grid2"), axis: v("--cv-axis"),
        labelBg: v("--cv-label-bg"), fov: v("--cv-fov"), turret: v("--cv-turret"), dim: v("--cv-dim") };
}
function setTheme(name) {
  document.documentElement.dataset.theme = name;
  try { localStorage.setItem("chocturret-theme", name); } catch (e) { /* private mode etc.: just don't remember */ }
  $("themeBtn").textContent = name === "dark" ? "LIGHT MODE" : "DARK MODE";
  readTheme();
}
$("themeBtn").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
setTheme(document.documentElement.dataset.theme || "dark");

// ------------------------------------------------------------------ canvases
function fitCanvas(c) {
  const dpr = window.devicePixelRatio || 1, r = c.getBoundingClientRect();
  const w = Math.round(r.width * dpr), h = Math.round(r.height * dpr);
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  return [g, r.width, r.height];
}
function videoFit(cw, ch) {           // same maths as object-fit: contain
  const iw = S ? S.img_w : 640, ih = S ? S.img_h : 480;
  const s = Math.min(cw / iw, ch / ih);
  return { s, ox: (cw - iw * s) / 2, oy: (ch - ih * s) / 2 };
}
function label(g, text, x, y, bg, fg = "#fff", size = 12) {
  g.font = `700 ${size}px -apple-system, Segoe UI, sans-serif`;
  const w = g.measureText(text).width + 10;
  g.fillStyle = bg; g.beginPath();
  if (g.roundRect) g.roundRect(x, y - size - 4, w, size + 8, 5); else g.rect(x, y - size - 4, w, size + 8);
  g.fill();
  g.fillStyle = fg; g.fillText(text, x + 5, y);
  return w;
}
function reticle(g, x, y, r, colour, t, spin) {
  g.save(); g.translate(x, y); g.rotate(spin ? t * 1.5 : 0);
  g.strokeStyle = colour; g.lineWidth = 2.5;
  g.beginPath(); g.arc(0, 0, r, 0, Math.PI * 2); g.stroke();
  for (let k = 0; k < 4; k++) {
    g.rotate(Math.PI / 2);
    g.beginPath(); g.moveTo(r - 5, 0); g.lineTo(r + 8, 0); g.stroke();
  }
  g.restore();
}

function drawOverlay() {
  const [g, W, H] = fitCanvas($("overlay"));
  g.clearRect(0, 0, W, H);
  if (!S || !S.people) return;
  const f = videoFit(W, H), X = (u) => f.ox + u * f.s, Y = (v) => f.oy + v * f.s;
  const t = performance.now() / 1000;
  const ctrl = S.ctrl, aim = S.aim;
  const showSkel = $("ovSkel").checked, showTraj = $("ovTraj").checked, showLabels = $("ovLabels").checked;

  for (const p of S.people) {
    const col = colourOf(p.id), lm = p.lm;
    const P = (i) => [X(lm[i][0] * S.img_w), Y(lm[i][1] * S.img_h)];
    const vis = (i) => lm[i] && lm[i][2] >= 0.5;
    if (showSkel) {
      g.strokeStyle = col; g.lineWidth = 3.5; g.lineCap = "round";
      for (const [a, b] of BONES) if (vis(a) && vis(b)) { g.beginPath(); g.moveTo(...P(a)); g.lineTo(...P(b)); g.stroke(); }
      g.fillStyle = col;
      for (const i of JOINTS) if (vis(i)) { const [x, y] = P(i); g.beginPath(); g.arc(x, y, 4.5, 0, 7); g.fill(); }
      if (vis(15)) { const [x, y] = P(15); label(g, "L", x + 8, y + 5, col, "#fff", 11); }
    }
    if (p.mouth) {
      const [x, y] = [X(p.mouth[0]), Y(p.mouth[1])];
      g.strokeStyle = "#fff"; g.lineWidth = 2; g.beginPath(); g.arc(x, y, 6, 0, 7); g.stroke();
    }
    if (showLabels && vis(11) && vis(12)) {
      const [x1, y1] = P(11), [x2, y2] = P(12);
      const txt = `P${p.id}` + (p.dist ? `  ${p.dist.toFixed(2)} m` : "");
      label(g, txt, Math.min(x1, x2), Math.min(y1, y2) + 34, col);
    }
    if (p.cancelling || p.waving) {
      const hx = vis(0) ? P(0)[0] : W / 2, hy = vis(0) ? P(0)[1] - 34 : 40;
      g.textAlign = "center";
      label(g, p.cancelling ? "CANCEL" : "WAVE!", hx - 30, hy, p.cancelling ? "#3a3f44" : "#17a05d", "#fff", 15);
      g.textAlign = "left";
    }
  }

  // trajectory + target
  if (aim && showTraj && aim.path_px && aim.path_px.length > 1) {
    g.save();
    g.strokeStyle = aim.ok ? "rgba(255,138,0,.95)" : "rgba(200,200,200,.8)";
    g.lineWidth = 3; g.setLineDash([10, 7]); g.lineDashOffset = -t * 30;
    g.beginPath(); aim.path_px.forEach(([u, v], i) => i ? g.lineTo(X(u), Y(v)) : g.moveTo(X(u), Y(v))); g.stroke();
    g.restore();
  }
  let tx = null, ty = null;
  const tp = aim && S.people.find((p) => p.id === aim.pid);
  if (tp && tp.mouth) { tx = X(tp.mouth[0]); ty = Y(tp.mouth[1]); }
  else if (S.manual && S.manual.u !== null && S.manual.u !== undefined) { tx = X(S.manual.u); ty = Y(S.manual.v); }
  if (tx !== null) {
    const seq = ["ACQUIRED", "COUNTDOWN", "FIRING"].includes(ctrl.state);
    const colour = seq ? "#e5232b" : (aim && aim.ok ? "#ff8a00" : "#bbbbbb");
    const r = seq ? 22 + 4 * Math.sin(t * 10) : 20;
    reticle(g, tx, ty, r, colour, t, seq);
    if (showLabels && aim) {
      const txt = aim.ok || (aim.path && aim.path.length) ? `${aim.speed.toFixed(2)} m/s · ${aim.flight.toFixed(2)} s` : "no shot";
      g.font = "700 12px -apple-system, Segoe UI, sans-serif";
      const lw = g.measureText(txt).width + 10;
      label(g, txt, tx + r + 10 + lw > W ? tx - r - 10 - lw : tx + r + 10, ty + 5, "rgba(20,22,25,.8)");
    }
  }
}

function drawRadar() {
  const [g, W, H] = fitCanvas($("radar"));
  g.clearRect(0, 0, W, H);
  if (!S) return;
  const ox = W / 2, oy = H - 26, sc = (H - 46) / RADAR_RANGE;
  const P = (x, z) => [ox + x * sc, oy - z * sc];
  const half = (S.turret_geom.hfov / 2) * Math.PI / 180;
  // field of view wedge
  g.fillStyle = T.fov;
  g.beginPath(); g.moveTo(ox, oy);
  g.arc(ox, oy, RADAR_RANGE * sc, -Math.PI / 2 - half, -Math.PI / 2 + half); g.closePath(); g.fill();
  // rings + spokes
  g.strokeStyle = T.grid; g.lineWidth = 1; g.font = "11px ui-monospace, Menlo, monospace"; g.fillStyle = T.text;
  for (let m = 1; m <= 4; m++) {
    g.beginPath(); g.arc(ox, oy, m * sc, Math.PI, 2 * Math.PI); g.stroke();
    g.fillText(`${m} m`, ox + 4, oy - m * sc - 3);
  }
  for (const d of [-60, -30, 0, 30, 60]) {
    const a = d * Math.PI / 180;
    g.setLineDash(d === 0 ? [] : [3, 5]);
    g.beginPath(); g.moveTo(ox, oy); g.lineTo(ox + Math.sin(a) * RADAR_RANGE * sc, oy - Math.cos(a) * RADAR_RANGE * sc); g.stroke();
    if (d) g.fillText(`${d > 0 ? "+" : ""}${d}°`, ox + Math.sin(a) * 4.1 * sc - 12, oy - Math.cos(a) * 4.1 * sc);
  }
  g.setLineDash([]);
  // Kinect + turret
  g.fillStyle = T.ink; g.fillRect(ox - 16, oy + 2, 32, 7);
  const [tx, tz] = [S.turret_geom.pivot[0], S.turret_geom.pivot[2]];
  const [px, py] = P(tx, tz);
  const pan = (S.turret.pan || 0) * Math.PI / 180;
  // aim line from the turret
  if (S.aim) {
    const a = S.aim.pan * Math.PI / 180, len = (S.aim.horiz || 1) * sc;
    g.strokeStyle = S.aim.ok ? "#ff8a00" : T.dim; g.lineWidth = 2.5; g.setLineDash([8, 5]);
    g.beginPath(); g.moveTo(px, py); g.lineTo(px + Math.sin(a) * len, py - Math.cos(a) * len); g.stroke(); g.setLineDash([]);
  }
  g.save(); g.translate(px, py); g.rotate(pan);
  g.fillStyle = T.turret; g.strokeStyle = T.ink; g.lineWidth = 1.5;
  g.beginPath(); g.moveTo(0, -13); g.lineTo(8, 7); g.lineTo(-8, 7); g.closePath(); g.fill(); g.stroke();
  g.fillStyle = "#e5232b"; g.beginPath(); g.arc(0, -3, 2.5, 0, 7); g.fill();
  g.restore();
  // people
  for (const p of S.people) {
    if (!p.pos) continue;
    const col = colourOf(p.id);
    if (p.trail && p.trail.length > 1) {
      g.strokeStyle = col; g.globalAlpha = 0.35; g.lineWidth = 2;
      g.beginPath(); p.trail.forEach(([x, z], i) => { const [a, b] = P(x, z); i ? g.lineTo(a, b) : g.moveTo(a, b); }); g.stroke();
      g.globalAlpha = 1;
    }
    const [x, y] = P(p.pos[0], p.pos[2]);
    const isTarget = S.ctrl.target_pid === p.id || (S.aim && S.aim.pid === p.id);
    if (isTarget) { g.strokeStyle = S.ctrl.target_pid === p.id ? "#e5232b" : "#ff8a00"; g.lineWidth = 2.5; g.beginPath(); g.arc(x, y, 14, 0, 7); g.stroke(); }
    g.fillStyle = col; g.beginPath(); g.arc(x, y, 8, 0, 7); g.fill();
    const txt = `P${p.id}  ${p.dist.toFixed(2)} m  ${signed(p.bearing)}`;
    g.font = "700 11px -apple-system, Segoe UI, sans-serif";
    const lw = g.measureText(txt).width + 10;
    label(g, txt, x + 14 + lw > W - 4 ? x - 14 - lw : x + 14, y + 4, T.labelBg, T.ink, 11);
  }
}

function drawSide() {
  const [g, W, H] = fitCanvas($("side"));
  g.clearRect(0, 0, W, H);
  const a = S && S.aim;
  const pad = { l: 34, r: 14, t: 14, b: 26 };
  const maxR = Math.max(3, a ? a.horiz + 0.4 : 3);
  const maxH = Math.max(1.6, a ? Math.max(a.apex, a.height) + 0.35 : 1.6), minH = -0.5;
  const sc = Math.min((W - pad.l - pad.r) / maxR, (H - pad.t - pad.b) / (maxH - minH));
  const P = (r, h) => [pad.l + r * sc, H - pad.b - (h - minH) * sc];
  // grid
  g.strokeStyle = T.grid2; g.lineWidth = 1; g.fillStyle = T.text; g.font = "11px ui-monospace, Menlo, monospace";
  for (let r = 0; r <= maxR; r += 0.5) { const [x] = P(r, 0); g.beginPath(); g.moveTo(x, pad.t); g.lineTo(x, H - pad.b); g.stroke(); if (r % 1 === 0) g.fillText(`${r}`, x - 3, H - 8); }
  for (let h = Math.ceil(minH * 2) / 2; h <= maxH; h += 0.5) { const [, y] = P(0, h); g.beginPath(); g.moveTo(pad.l, y); g.lineTo(W - pad.r, y); g.stroke(); g.fillText(h.toFixed(1), 2, y + 4); }
  // Kinect lens height = 0 (desk level-ish)
  const [, y0] = P(0, 0);
  g.strokeStyle = T.axis; g.setLineDash([4, 4]); g.beginPath(); g.moveTo(pad.l, y0); g.lineTo(W - pad.r, y0); g.stroke(); g.setLineDash([]);
  g.fillText("Kinect lens height", pad.l + 4, y0 - 4);
  // turret
  const pivotH = S ? S.turret_geom.pivot[1] : 0.12;
  const [tx, ty] = P(0, pivotH);
  g.fillStyle = T.ink; g.beginPath(); g.arc(tx, ty, 6, 0, 7); g.fill();
  if (!a) {
    g.fillStyle = T.text; g.font = "13px -apple-system, sans-serif";
    g.fillText("No target", W / 2 - 30, H / 2);
    return;
  }
  // barrel
  const th = (a.tilt || 0) * Math.PI / 180;
  g.strokeStyle = T.ink; g.lineWidth = 5; g.lineCap = "round";
  g.beginPath(); g.moveTo(tx, ty); g.lineTo(tx + Math.cos(th) * 0.1 * sc * 2.2, ty - Math.sin(th) * 0.1 * sc * 2.2); g.stroke();
  // path
  if (a.path && a.path.length > 1) {
    g.strokeStyle = a.ok ? "#ff8a00" : T.dim; g.lineWidth = 3; g.lineCap = "round";
    g.beginPath(); a.path.forEach(([r, h], i) => { const [x, y] = P(r, h); i ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke();
    // apex
    let ap = a.path.reduce((m, q) => (q[1] > m[1] ? q : m), a.path[0]);
    const [ax, ay] = P(ap[0], ap[1]);
    g.fillStyle = "#ff8a00"; g.beginPath(); g.arc(ax, ay, 3.5, 0, 7); g.fill();
    g.fillStyle = T.text; g.fillText(`apex ${fmt(a.apex, 2)} m`, ax - 30, ay - 8);
  }
  // head at the target
  const [hx, hy] = P(a.horiz, a.height);
  g.strokeStyle = T.ink; g.lineWidth = 2;
  g.beginPath(); g.arc(hx + 0.04 * sc, hy - 0.06 * sc, 0.11 * sc, 0, 7); g.stroke();
  g.fillStyle = "#e5232b"; g.beginPath(); g.arc(hx, hy, 4, 0, 7); g.fill();
  // info
  g.fillStyle = T.ink; g.font = "600 12px -apple-system, sans-serif";
  const lines = a.path && a.path.length
    ? [`tilt ${fmt(a.tilt)}°   speed ${fmt(a.speed, 2)} m/s`, `flight ${fmt(a.flight, 2)} s   arrives ${fmt(a.descent, 0)}° down`]
    : [`NO SHOT: ${a.reason}`];
  if (!a.ok && a.path && a.path.length) lines.push(a.reason);
  lines.forEach((s, i) => g.fillText(s, pad.l + 8, pad.t + 14 + i * 16));
}

// ------------------------------------------------------------------ panels
function renderShots(shots) {
  const tb = $("shotTable").querySelector("tbody");
  tb.innerHTML = "";
  $("shotEmpty").classList.toggle("hidden", shots.length > 0);
  for (const s of shots.slice().reverse()) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${s.id}</td><td>${s.time.slice(11)}</td><td>${s.mode}</td><td>${s.target}</td>
      <td>${fmt(s.distance_m, 2)}</td><td>${signed(s.pan_deg)}</td><td>${fmt(s.tilt_deg)}°</td><td>${fmt(s.speed_ms, 2)}</td>
      <td>${fmt(s.flight_s, 2)}</td><td>${fmt(s.descent_deg, 0)}°</td>
      <td><button class="ob catch ${s.outcome === "catch" ? "on" : ""}">catch</button><button class="ob miss ${s.outcome === "miss" ? "on" : ""}">miss</button></td>`;
    const [bc, bm] = tr.querySelectorAll("button");
    bc.onclick = () => send({ cmd: "outcome", id: s.id, outcome: s.outcome === "catch" ? "" : "catch" });
    bm.onclick = () => send({ cmd: "outcome", id: s.id, outcome: s.outcome === "miss" ? "" : "miss" });
    tb.appendChild(tr);
  }
}

const STATE_TEXT = { IDLE: "IDLE", ACQUIRED: "TARGET ACQUIRED", COUNTDOWN: "COUNTDOWN", FIRING: "FIRE", COOLDOWN: "RELOADING", CANCELLED: "CANCELLED" };

function render() {
  if (!S || !S.ctrl) {
    if (S && S.status) { $("videoMsg").textContent = S.status; $("videoMsg").classList.remove("hidden"); }
    return;
  }
  const c = S.ctrl, a = S.aim, tur = S.turret;
  $("videoMsg").classList.toggle("hidden", S.status === "running");
  if (S.status !== "running") $("videoMsg").textContent = S.status;

  // header
  $("srcTag").textContent = S.source === "sim" ? "SIMULATION" : "KINECT";
  $("srcTag").className = `tag ${S.source === "sim" ? "sim" : "live"}`;
  const pill = $("statePill");
  pill.textContent = c.state === "COUNTDOWN" ? `COUNTDOWN ${Math.ceil(c.countdown_left)}` : STATE_TEXT[c.state] || c.state;
  pill.className = `state-pill ${c.state}`;
  $("armToggle").checked = c.armed;
  $("armLabel").textContent = c.armed ? "ARMED" : "DISARMED";
  [...$("modeSeg").children].forEach((b) => b.classList.toggle("on", b.dataset.mode === c.mode));
  const eye = $("eye");
  eye.className = "eye" + (c.state === "FIRING" ? " firing" : ["ACQUIRED", "COUNTDOWN"].includes(c.state) ? " countdown" : S.people.length ? " tracking" : "");

  // big countdown / flash on the video
  const big = $("bigCount");
  if (flash && performance.now() < flash.until) { big.textContent = flash.text; big.className = `big-count ${flash.cls}`; }
  else if (c.state === "COUNTDOWN") { big.textContent = Math.ceil(c.countdown_left); big.className = "big-count"; }
  else big.className = "big-count hidden";

  // fire control
  $("stateBig").textContent = c.state === "COUNTDOWN" ? `${STATE_TEXT[c.state]} ${Math.ceil(c.countdown_left)}` : STATE_TEXT[c.state] || c.state;
  $("stateMsg").textContent = c.message || "";
  const tgtName = a ? (a.pid !== null && a.pid !== undefined ? `P${a.pid}` : "point") : "–";
  const cells = [
    ["Target", a ? `${tgtName}${a.why ? ` <span class="muted small">(${a.why})</span>` : ""}` : "none"],
    ["Distance", a && a.target_cam ? `${Math.hypot(a.target_cam[0], a.target_cam[2]).toFixed(2)} m` : "–"],
    ["Pan", a ? signed(a.pan) : "–"],
    ["Tilt", a && a.path.length ? `${fmt(a.tilt)}°` : "–"],
    ["Speed", a && a.path.length ? `${fmt(a.speed, 2)}<span class="small"> m/s</span>` : "–"],
    ["Flight", a && a.path.length ? `${fmt(a.flight, 2)}<span class="small"> s</span>` : "–"],
  ];
  let html = cells.map(([k, v]) => `<div class="cell"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
  if (a && !a.ok) html += `<div class="cell wide bad">No shot: ${a.reason}</div>`;
  setHTML($("aimGrid"), html);

  const manual = c.mode === "manual";
  const fb = $("fireBtn");
  const confirming = performance.now() < fireConfirmUntil;
  fb.disabled = !manual || !c.armed || !a || !a.ok || !["IDLE", "CANCELLED"].includes(c.state);
  fb.textContent = !manual ? "FIRE (MANUAL ONLY)" : !c.armed ? "ARM TO FIRE" : confirming ? "CONFIRM FIRE" : "FIRE";
  fb.classList.toggle("confirm", confirming && !fb.disabled);
  $("cancelBtn").disabled = !["ACQUIRED", "COUNTDOWN"].includes(c.state);
  $("manualRow").classList.toggle("hidden", !manual);
  $("videoWrap").classList.toggle("manual", manual);
  $("manualText").textContent = S.manual
    ? (S.manual.pid ? `Aiming at P${S.manual.pid}. Click elsewhere to change.` : "Aiming at a fixed point. Click elsewhere to change.")
    : "Click a person or a point on the live view to aim.";
  $("liveHint").textContent = manual
    ? "MANUAL: click a person (or any point) to aim, then FIRE. The orange arc shows the predicted path."
    : "AUTO: wave your LEFT hand above your shoulder to call a Malteser. Both hands above your head cancels.";

  // status
  const kt = S.kinect;
  const rows = [
    ["Source", S.source === "sim" ? "simulation" : "Kinect V1"],
    ["Vision", `${fmt(S.fps, 0)} fps · pose ${fmt(S.infer_ms, 0)} ms`],
    ["Turret pan", `${signed(tur.pan)} → ${signed(tur.pan_cmd)}`],
    ["Turret tilt", `${fmt(tur.tilt)}° → ${fmt(tur.tilt_cmd)}°`],
    ["Flywheels", `${tur.rpm} / ${tur.rpm_cmd} rpm<div class="bar"><span style="width:${Math.min(100, tur.rpm / 100)}%"></span></div>`],
    ["Hardware", tur.simulated ? "simulated (no turret yet)" : "connected"],
    ["Kinect tilt", kt.tilt_available ? `${fmt(kt.tilt, 1)}° (${kt.tilt_status})` : "n/a"],
    ["Webcam", S.webcam.status],
  ];
  setHTML($("statusKv"), rows.map(([k, v]) => `<div class="k">${k}</div><div class="v">${v}</div>`).join(""));
  $("tiltSlider").disabled = !kt.tilt_available;
  $("webcamStatus").textContent = S.webcam.status;

  // settings (don't fight the user while they drag)
  if (performance.now() - settingsTouched > 1500) {
    const st = c.settings;
    $("setCountdown").value = st.countdown_s; $("cdVal").textContent = `${st.countdown_s} s`;
    $("setCooldown").value = st.cooldown_s; $("coolVal").textContent = `${st.cooldown_s} s`;
    $("setCap").value = st.speed_cap_ms; $("capVal").textContent = `${st.speed_cap_ms} m/s`;
  }

  // people
  $("peopleCount").textContent = `${S.people.length} in view`;
  const changed = setHTML($("peopleList"), S.people.length ? S.people.map((p) => {
    const isT = c.target_pid === p.id || (a && a.pid === p.id);
    const badges = (p.waving ? `<span class="badge wave">WAVE</span>` : "") + (p.cancelling ? `<span class="badge cancel">CANCEL</span>` : "") +
      (isT ? `<span class="badge tgt">TARGET</span>` : "");
    const nums = p.pos ? `${p.dist.toFixed(2)} m · ${signed(p.bearing)} · elev ${signed(p.elev)} · ${p.src}` : "no depth";
    const btn = manual ? `<button class="chip" data-aim="${p.id}">AIM</button>` : (p.waved_ago !== null && p.waved_ago < 30 ? `<span class="muted small">waved ${p.waved_ago.toFixed(0)} s ago</span>` : "");
    return `<div class="person ${isT ? "target" : ""}"><span class="dot" style="background:${colourOf(p.id)}"></span>
      <span class="pid">P${p.id}</span><span class="nums">${nums}${badges}</span>${btn}</div>`;
  }).join("") : `<div class="muted small empty">Nobody in view.</div>`);
  if (changed) $("peopleList").querySelectorAll("[data-aim]").forEach((b) => { b.onclick = () => send({ cmd: "target_person", pid: Number(b.dataset.aim) }); });
}

function frame() {
  try { drawOverlay(); } catch (err) { reportError("live view overlay", err); }
  try { drawRadar(); } catch (err) { reportError("radar", err); }
  try { drawSide(); } catch (err) { reportError("trajectory view", err); }
  if (S && S.ctrl) {           // keep the countdown/flash smooth between messages
    const big = $("bigCount");
    if (flash && performance.now() < flash.until) { big.textContent = flash.text; big.className = `big-count ${flash.cls}`; }
    else if (S.ctrl.state !== "COUNTDOWN") big.className = "big-count hidden";
  }
  requestAnimationFrame(frame);
}

connect();
requestAnimationFrame(frame);
