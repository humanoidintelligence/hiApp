// hiApp front end: plain ES module, no build step.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
// Degrees with one decimal and a sign slot: U+2212 for minus, a figure space (U+2007, digit
// wide) otherwise, so the digits stay put as the value crosses zero.
const deg = (r) => {
  if (r == null || !Number.isFinite(r)) return "—";
  const a = (Math.abs(r) * 180 / Math.PI).toFixed(1);
  return (r < 0 && +a !== 0 ? "\u2212" : "\u2007") + a + "°";
};

const S = {
  configs: [], session: null, obs: null, status: null, events: [],
  selJoint: null, history: [], dragging: new Set(), page: "connect", user: null,
  lastMsg: null, stalled: false,  // performance.now() of the last WebSocket message
  ovActive: "3d", ovTiles: null,  // overview stage: key of the source on the stage; tile cache
};

// ------------------------------------------------------------------ API

async function api(path, opts = {}) {
  const r = await fetch(path, {
    method: opts.method || "GET",
    headers: { "content-type": "application/json" },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  // Logged out (the session ran out, or an admin removed the account): back to the login page.
  if (r.status === 401 && !path.startsWith("/api/auth/")) showLogin();
  if (!r.ok) {
    // The server sends English `detail` plus a machine-readable `code` and `args` to translate.
    const err = new Error(data.detail || r.statusText);
    err.code = data.code; err.args = data.args || {}; err.status = r.status;
    throw err;
  }
  return data;
}

// ------------------------------------------------------------------ language and theme

const t = window.t, hasT = window.hasT;
// A server error in the current language, or the server's English text for unknown codes.
const errText = (e) => (e && e.code && hasT("err." + e.code) ? t("err." + e.code, e.args) : e.message);
// An alert in the current language; the kind is the part of the key before ":".
const alertText = (a) => {
  const k = "alert." + String(a.key || "").split(":")[0];
  return a.args && hasT(k) ? t(k, a.args) : a.text;
};
const kindLabel = (k) => (hasT("kind." + k) ? t("kind." + k) : k);
const SEP = () => t("common.sep");
// The picker's name for the session's config: a plugin config (hiWBC's g1_sonic) is built
// from its file, and `config` is that path; `config_name` is what the user picked.
const cfgName = (s) => s.config_name || s.config;

// Dates and times in the UI language, not the browser's.
const locale = () => (window.getLang() === "zh" ? "zh-CN" : "en");

// The language / theme buttons: one pair in the top bar, one on the login page.
const TOGGLES = [["#btn-lang", "#btn-theme"], ["#login-lang", "#login-theme"]];
function setToggle(b, text, title) {
  b.textContent = text; b.title = title; b.setAttribute("aria-label", title);
}
function renderToggles() {
  const dark = window.getTheme() === "dark", k = dark ? "theme.to_light" : "theme.to_dark";
  for (const [lang, theme] of TOGGLES) {
    setToggle($(lang), t("lang.toggle"), t("lang.title"));
    setToggle($(theme), dark ? "☀" : "☾", t(k));
  }
}
for (const [lang, theme] of TOGGLES) {
  $(lang).addEventListener("click", () => window.setLang(window.getLang() === "zh" ? "en" : "zh"));
  $(theme).addEventListener("click", () => window.setTheme(window.getTheme() === "dark" ? "light" : "dark"));
}

function toast(msg, err = false) {
  const el = document.createElement("div");
  el.className = "toast" + (err ? " err" : "");
  el.textContent = msg;
  $("#toasts").append(el);
  setTimeout(() => el.remove(), err ? 6000 : 2500);
}

async function act(path, body, okMsg) {
  try {
    const r = await api(path, { method: "POST", body: body || {} });
    if (okMsg) toast(okMsg);
    return r;
  } catch (e) { toast(errText(e), true); throw e; }
}

// ------------------------------------------------------------------ navigation

// Pages that work without a robot connected; the rest need a session.
const NO_ROBOT_PAGES = ["connect", "users", "data"];

function go(page) {
  if (!S.session && !NO_ROBOT_PAGES.includes(page)) page = "connect";
  if (page === "users" && !(S.user && S.user.admin)) page = "connect";
  S.page = page;
  if (location.hash.slice(1) !== page) history.replaceState(null, "", location.pathname + location.search + "#" + page);
  $$("[data-page]").forEach((a) => a.classList.toggle("active", a.dataset.page === page));
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + page));
  if (page === "cameras") renderCams();
  if (page === "users") loadUsers();
  if (page === "overview") updateOverview();
  if (page === "info") renderMonitor();
  if (page === "motion") { renderMotion(); if (!motionP) loadMotion(); }
  if (page === "data") loadDatasets();
  // The joints UI lives in the home page's info card; its own page (the route still works with
  // the nav item hidden) takes it back while it shows.
  if (page === "overview" || page === "joints") {
    const body = $("#joints-body");
    if (body) (page === "joints" ? $("#page-joints") : $("#ov-jhost")).append(body);
    updateJoints();
  }
  sync3d();
}
$$("[data-page]").forEach((a) => a.addEventListener("click", () => {
  if (!a.classList.contains("disabled")) go(a.dataset.page);
}));
// An edited address or a #page link routes too. go() itself writes the hash with replaceState,
// which fires no hashchange, so this does not loop; S.page skips a hash already shown.
window.addEventListener("hashchange", () => {
  const want = location.hash.slice(1);
  if (S.started && want && want !== S.page && $("#page-" + want)) go(want);
});

// ------------------------------------------------------------------ connect page

let kindFilter = "";
async function loadConfigs() {
  S.configs = await api("/api/configs");
  renderConfigs();
}
// Search text: lower case, with space, "_" and "-" alike ("h1 inspire" finds unitree_h1_inspire).
const searchNorm = (x) => String(x || "").toLowerCase().replace(/[\s_-]+/g, " ").trim();
// A config matches when every word of the query is in its name, robot id ("unitree-g1") or kind
// (as shown, and the raw "humanoid" / "arm").
function configMatches(c, q) {
  if (!q) return true;
  const hay = searchNorm([c.name, c.robot, c.kind, kindLabel(c.kind)].join(" "));
  return q.split(" ").every((w) => hay.includes(w));
}
function renderConfigs() {
  const q = searchNorm($("#config-search").value);
  const box = $("#config-cards");
  box.innerHTML = "";
  for (const c of S.configs) {
    if (!configMatches(c, q)) continue;
    if (kindFilter && c.kind !== kindFilter) continue;
    const card = document.createElement("div");
    card.className = "card";
    const glyph = c.kind === "humanoid" ? "🤖" : c.kind === "arm" ? "🦾" : "⚙️";
    card.innerHTML = `
      <div class="glyph">${glyph}</div>
      <div class="name">${c.name.replaceAll("_", "_<wbr>")}</div>
      <div class="meta">${c.error ? `<span class="tag bad">${t("connect.cant_load")}</span>` : `
        ${c.missing ? `<span class="tag bad" title="${esc(c.missing)}">${t("connect.no_model")}</span>` : ""}
        <span class="tag">${kindLabel(c.kind)}</span>
        <span class="tag">${t("connect.n_joints", { n: c.dofs })}</span>
        ${c.cameras.length ? `<span class="tag">${t("connect.n_cameras", { n: c.cameras.length })}</span>` : ""}
        ${c.end_effectors.length ? `<span class="tag">${t("connect.n_ees", { n: c.end_effectors.length })}</span>` : ""}
        ${(c.layers || []).includes("wbc") ? `<span class="tag" title="${t("connect.wbc_title")}">${t("connect.wbc")}</span>` : ""}
        ${c.motion && c.motion.length ? `<span class="tag" title="${esc(c.motion.join(", "))}">${t("connect.motion_n", { n: c.motion.length })}</span>` : ""}
        ${c.sim ? `<span class="tag simtag">MuJoCo</span>` : ""}`}
      </div>`;
    if (!c.error) card.addEventListener("click", () => openConnect(c));
    else card.title = c.error;
    box.append(card);
  }
  if (!box.children.length) box.innerHTML = `<div class="empty">${t("connect.none")}</div>`;
}
$("#config-search").addEventListener("input", renderConfigs);
$$("#kind-filter button").forEach((b) => b.addEventListener("click", () => {
  $$("#kind-filter button").forEach((x) => x.classList.toggle("on", x === b));
  kindFilter = b.dataset.kind; renderConfigs();
}));

function openConnect(c, page = "overview") {
  const dlg = $("#dlg-connect");
  $("#dc-title").textContent = c.name;
  $("#dc-sub").textContent = t("dc.sub", { robot: c.robot, n: c.dofs }) + " · "
    + t(c.sim ? "dc.mujoco" : "dc.toy");
  $("#dc-sub").title = c.sim ? "" : t("sim.toy_why", { why: c.sim_why || "—" });
  const last = JSON.parse(localStorage.getItem("hiapp.last." + c.name) || "{}");
  // A config with its own sim: section is a simulator only; others may also open the real
  // robot. "Sim" is MuJoCo when every body has an MJCF, else hiRobot's kinematic toy body.
  $$("#dc-modes input").forEach((i) => {
    i.checked = i.value === (c.sim_only ? "sim" : last.mode || "sim");
    i.closest("label").classList.toggle("disabled", c.sim_only && i.value !== "sim");
    i.disabled = c.sim_only && i.value !== "sim";
  });
  // Say why the real-robot options are greyed out, and which config opens the real one.
  const real = c.sim_only ? c.name.replace(/_mujoco(_.*)?$/, "") : "";
  $("#dc-note").textContent = !c.sim_only ? ""
    : S.configs.some((x) => x.name === real && !x.sim_only) ? t("dc.sim_only_real", { real })
      : t("dc.sim_only");
  // A *_mujoco preset whose model file is not installed: say how to put it in place, no Connect.
  $("#dc-missing").hidden = !c.missing;
  $("#dc-missing").textContent = c.missing ? t("dc.no_model", { why: c.missing }) : "";
  $("#dc-ok").disabled = !!c.missing;
  $("#dc-real input[name=nic]").value = last.nic || "";
  const sync = () => $("#dc-real").classList.toggle("show",
    $("#dc-modes input:checked").value !== "sim");
  $$("#dc-modes input").forEach((i) => (i.onchange = sync)); sync();
  dlg.onclose = async () => {
    if (dlg.returnValue !== "ok") return;
    const mode = $("#dc-modes input:checked").value;
    const nic = $("#dc-real input[name=nic]").value.trim();
    localStorage.setItem("hiapp.last." + c.name, JSON.stringify({ mode, nic }));
    const overrides = mode !== "sim" && nic
      ? { body: { driver: { network_interface: nic } } } : {};
    await connectConfig(c.name, mode, overrides, page);
  };
  dlg.showModal();
}
// Connect to the picker config `name`, then open `page`.
async function connectConfig(name, mode, overrides, page = "overview") {
  toast(t("toast.connecting", { name }));
  try {
    S.session = await api("/api/session", { method: "POST", body: { config: name, mode, overrides } });
    onSession(); go(page);
  } catch (e) { toast(errText(e), true); if (S.page === "motion") renderMotion(); }
}

// ------------------------------------------------------------------ confirm dialog

function confirmReal(title, body) {
  if (!S.session || S.session.mode === "sim") return Promise.resolve(true);
  return new Promise((res) => {
    const dlg = $("#dlg-confirm");
    $("#cf-title").textContent = title; $("#cf-body").textContent = body;
    $("#cf-check").checked = false; $("#cf-ok").disabled = true;
    $("#cf-check").onchange = () => ($("#cf-ok").disabled = !$("#cf-check").checked);
    dlg.onclose = () => res(dlg.returnValue === "ok");
    dlg.showModal();
  });
}

// ------------------------------------------------------------------ session chrome

function onSession() {
  const s = S.session;
  document.body.classList.toggle("has-session", !!s);
  $$(".sidenav a.needs-session").forEach((a) => a.classList.toggle("disabled", !s));
  $("#robot-pill").classList.toggle("live", !!s);
  $("#robot-name").textContent = s ? cfgName(s) : t("top.not_connected");
  const tag = $("#mode-tag");
  tag.className = "mode-tag" + (s ? " " + s.mode : "");
  // The backend part is its own span so a phone can drop it and keep room for the name.
  tag.textContent = s ? t("mode." + s.mode) : "";
  if (s && s.sim_backend) {
    const be = document.createElement("span");
    be.className = "mode-be";
    be.textContent = " · " + t("sim." + s.sim_backend);
    tag.append(be);
  }
  tag.title = s && s.sim_backend === "toy" ? t("sim.toy_why", { why: s.sim_error || "—" }) : "";
  $("#topbar").className = "topbar" + (s ? " mode-" + s.mode : "");
  $("#btn-claim").classList.toggle("show", !!s && s.mode !== "view");
  // Reset needs control, which a read-only connection never gets.
  $("#mi-reset").hidden = !s || s.mode === "view";
  // Phone: the connect page shows the current robot with a disconnect button.
  $("#connect-current").innerHTML = s
    ? `<span class="mode-tag ${s.mode}">${tag.textContent}</span><b title="${esc(s.config)}">${esc(cfgName(s))}</b>
       <button class="btn small" id="btn-disconnect2">${t("connect.disconnect_short")}</button>` : "";
  if (s) $("#btn-disconnect2").addEventListener("click", disconnect);
  S.history = []; S.selJoint = null;
  $("#horizon-g").removeAttribute("transform");
  // The status bar's robot name otherwise waits for the next stream frame (none after a disconnect).
  $("#sb-conn").textContent = "● " + (s ? cfgName(s) : t("top.not_connected"));
  resetModel3d();
  if (s) { renderOverview(); buildJoints(); renderSkills(); }
  S.motion = null; motionNav(); loadMotion();
}

async function disconnect() {
  await api("/api/session", { method: "DELETE" });
  S.session = null; S.obs = null; onSession(); go("connect");
}
// Robot pill: no robot -> the picker; with a robot -> a menu (switch robot / reset /
// disconnect), on a phone as well as on a desktop.
const closeMenu = () => $("#connect-wrap").classList.remove("open");
$("#robot-pill").addEventListener("click", (e) => {
  e.stopPropagation();
  if (!S.session) { go("connect"); return; }
  $("#connect-wrap").classList.toggle("open");
});
$("#mi-switch").addEventListener("click", () => { closeMenu(); go("connect"); });
$("#mi-disconnect").addEventListener("click", async () => {
  closeMenu();
  if (S.session.mode !== "sim" && !confirm(t("connect.confirm_disconnect"))) return;
  await disconnect();
});
document.addEventListener("click", (e) => { if (!e.target.closest("#connect-wrap")) closeMenu(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });
// Fold the joint chart (used on a phone, where it sits above the list).
$("#chart-head").addEventListener("click", () => $(".chart-panel").classList.toggle("folded"));

$("#btn-claim").addEventListener("click", async () => {
  if (S.obs && S.obs.control) { await act("/api/release", {}, t("toast.released")); return; }
  if (!(await confirmReal(t("cf.claim_title"), t("cf.claim_body")))) return;
  await act("/api/claim", {}, t("toast.claimed"));
});

async function estop() {
  try { await api("/api/estop", { method: "POST" }); } catch (e) { toast(errText(e), true); }
}
$("#btn-estop").addEventListener("click", estop);
document.addEventListener("keydown", (e) => {
  if (e.code === "Space" && !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)
      && S.session) { e.preventDefault(); estop(); }
});
const doReset = async () => {
  if (!(await confirmReal(t("ov.reset"), t("cf.reset_body")))) return;
  await act("/api/reset", {}, t("toast.reset"));
};
$("#mi-reset").addEventListener("click", () => { closeMenu(); doReset(); });
$("#btn-veil-reset").addEventListener("click", doReset);
$("#btn-hold").addEventListener("click", () => act("/api/hold", {}, t("toast.hold")));

// ------------------------------------------------------------------ overview

// textOnly: a language switch; leave the camera streams open.
function renderOverview(textOnly = false) {
  const s = S.session;
  const modes = s.action_modes.join(" · ") || "—";
  // A narrow panel cuts long values with an ellipsis; the title keeps the full text.
  const v = (x) => `<b title="${esc(x)}">${x}</b>`;
  $("#ov-facts").innerHTML = `<h3>${t("nav.robot")}</h3><div class="kv">
    <span>${t("ov.config")}</span>${v(esc(cfgName(s)))}
    <span>${t("ov.kind")}</span>${v(kindLabel(s.kind) + (s.floating_base ? t("ov.floating") : ""))}
    <span>${t("nav.joints")}</span>${v(s.joints.length)}
    <span>${t("ov.control_hz")}</span>${v(`${s.control_hz} Hz`)}
    <span>${t("ov.action_modes")}</span>${v(modes)}
    <span>${t("ov.ees")}</span>${v(s.end_effectors.join(SEP()) || "—")}
    <span>${t("ov.driver")}</span>${v(s.simulated ? t("ov.driver_sim") : t("ov.driver_real"))}</div>`;
  renderOvAttitude();
  if (textOnly) { relabelOvTiles(); return; }
  buildOvTiles();
  renderStage();
}

// The overview media region is a Zoom-style stage + rail. Each source (the 3D model, keyed
// "3d", and one per camera, keyed "cam:<name>") is a tile element built once and cached, so a
// swap moves the existing node — the 3D canvas and the MJPEG <img> streams survive the move
// instead of restarting. buildOvTiles (re)builds the cache when the source set changes;
// renderStage lays the active tile on the stage and the rest in the rail.
const el = (tag, cls) => { const e = document.createElement(tag); if (cls) e.className = cls; return e; };
const mk = (tag, text, cls) => { const e = el(tag, cls); e.textContent = text; return e; };
// An RGB-D camera adds a second source, keyed "depth:<name>", next to its colour one.
function tileKeys() {
  const s = S.session;
  S.ovDepth = s ? depthCams(s) : new Set();
  return ["3d", ...(s ? s.cameras : []).flatMap((c) =>
    S.ovDepth.has(c) ? [`cam:${c}`, `depth:${c}`] : [`cam:${c}`])];
}
function buildOvTiles() {
  const keys = tileKeys();
  const have = S.ovTiles && [...S.ovTiles.keys()].join("|") === keys.join("|");
  if (have) return;  // same sources: keep the tiles (and their live streams)
  const tiles = new Map();
  // 3D tile: the host app.js/sync3d look up by #ov-3d; the viewer canvas attaches into .m3d-host.
  const d3 = el("div", "ov-tile m3d"); d3.id = "ov-3d";
  d3.append(el("div", "m3d-host"));
  tiles.set("3d", { key: "3d", name: t("m3d.title"), el: d3 });
  for (const c of (S.session ? S.session.cameras : [])) {
    const tile = el("div", "ov-tile");
    tile.append(camView(c));
    tiles.set(`cam:${c}`, { key: `cam:${c}`, name: c, el: tile });
    if (S.ovDepth.has(c)) {  // an RGB-D camera: its depth view right after the colour one
      const dt = el("div", "ov-tile");
      dt.append(camView(c, true));
      tiles.set(`depth:${c}`, { key: `depth:${c}`, cam: c, name: t("ov.depth_of", { c }), el: dt });
    }
  }
  S.ovTiles = tiles;
  if (!tiles.has(S.ovActive)) S.ovActive = "3d";
}
// Active tile -> stage; the others -> rail as clickable thumbnails (in tile order). Nodes are
// moved, not recreated. The 3D tile shows the live viewer wherever it sits; sync3d finds it.
function renderStage() {
  const stage = $("#ov-stage"), rail = $("#ov-rail");
  if (!S.ovTiles || !stage) return;
  const active = S.ovTiles.get(S.ovActive) || S.ovTiles.get("3d");
  // Caption over the stage names the source and, for 3D, how to drive it, ending in the 3D
  // view's reset-view button (on the home page it lives here, not over the scene's corner).
  const cap = el("div", "ov-stage-cap");
  cap.append(mk("b", active.name));
  if (active.key === "3d") {
    const rb = el("button", "ov-cap-reset"); rb.type = "button";
    rb.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.6" fill="currentColor" stroke="none"/></svg>`;
    rb.append(mk("span", t("m3d.reset")));
    rb.addEventListener("click", () => { if (M3.viewer) M3.viewer.reset(); });
    cap.append(mk("span", t("m3d.hint"), "muted"), rb);
  }
  // A depth view on the stage: its colour scale and nearest / farthest reading in the caption.
  if (active.cam) cap.insertAdjacentHTML("beforeend", depthBar(active.cam));
  // Mark a camera on the stage: a framed image, clear of the floating panels. The 3D scene is
  // the default full-bleed layer.
  stage.classList.toggle("cam", active.key !== "3d");
  stage.replaceChildren(active.el, cap);
  const thumbs = [];
  for (const [key, tile] of S.ovTiles) {
    if (key === active.key) continue;
    const th = el("button", "ov-thumb"); th.type = "button";
    th.title = tile.name; th.setAttribute("aria-label", tile.name);
    th.append(tile.el, mk("span", tile.name, "ov-thumb-cap"));
    th.addEventListener("click", () => { S.ovActive = key; renderStage(); });
    thumbs.push(th);
  }
  rail.replaceChildren(...thumbs);
  rail.classList.toggle("empty", thumbs.length === 0);
  sync3d();
  startDepthPoll();
}
// Language switch: refresh the captions without rebuilding tiles (keeps streams and the canvas).
function relabelOvTiles() {
  if (!S.ovTiles) return;
  const d3 = S.ovTiles.get("3d"); if (d3) d3.name = t("m3d.title");
  for (const tile of S.ovTiles.values()) if (tile.cam) tile.name = t("ov.depth_of", { c: tile.cam });
  renderStage();
}

// Joint groups in body order, head to feet (the Joints UI's cards follow it).
const GROUP_ORDER = ["head", "left arm", "right arm", "arm", "left hand", "right hand", "hand",
  "waist", "left leg", "right leg", "leg", "left wheel", "right wheel", "wheel", "joints"];
const groupRank = (g) => {
  // A part-prefixed group ("arm_a left arm") ranks by its limb, after the plain ones.
  const i = GROUP_ORDER.indexOf(g);
  if (i >= 0) return i;
  const j = GROUP_ORDER.findIndex((x) => g.endsWith(" " + x));
  return GROUP_ORDER.length + (j < 0 ? GROUP_ORDER.length : j);
};
// The info card's base attitude: roll / pitch / yaw beside the horizon. Built once;
// updateOverview fills the values. A fixed base never tilts, so its horizon would be a constant
// level ball: it is hidden and only "Fixed base" shows. The horizon starts level for each robot
// (the previous one's last tilt would linger until the first frame).
function renderOvAttitude() {
  const rpy = ["ov.roll", "ov.pitch", "ov.yaw"];
  const free = !!S.session.floating_base;
  $(".ov-info .attitude").classList.toggle("fixed", !free);
  $("#ov-rpy").innerHTML = free
    ? rpy.map((k, n) => `<span>${t(k)}</span><b class="num" data-k="${n}">—</b>`).join("")
    : `<span class="muted">${t("ov.fixed_base")}</span>`;
}

function updateOverview() {
  const o = S.obs; if (!o) return;
  // A fixed base keeps its level (hidden) horizon; frames still in flight from the previous
  // robot would otherwise tilt it again.
  const r = S.session && S.session.floating_base ? o.base_rpy : null;
  if (r) {
    $$("#ov-rpy b[data-k]").forEach((b) => { b.textContent = deg(r[+b.dataset.k]); });
    $("#horizon-g").setAttribute("transform",
      `rotate(${(-r[0] * 180 / Math.PI).toFixed(1)}) translate(0 ${(r[1] * 180 / Math.PI * 1.2).toFixed(1)})`);
  }
}

// Health reads out in the top bar (battery, max temperature, robot state). Battery and
// temperature always show, "—" when the robot does not report them (e.g. a sim). Joint faults
// are not shown on their own: they fold into the state, which turns red and names the faulty
// joints. The whole group is hidden without a session via body.has-session.
function updateHealth() {
  const st = S.status; if (!st) return;
  const b = st.battery;
  const soc = b && b.soc != null ? Math.round(b.soc * (b.soc <= 1 ? 100 : 1)) + "%" : t("common.na");
  $("#tbh-battery").querySelector("b").textContent = soc;
  $("#tbh-temp").querySelector("b").textContent =
    st.max_joint_temperature != null ? st.max_joint_temperature.toFixed(0) + " °C" : t("common.na");
  const faults = Object.keys(st.joint_faults || {});
  const bad = !!st.fault || faults.length > 0;
  const state = st.fault ? st.fault
    : faults.length ? t("h.joint_faults") + " " + faults.join(SEP())
    : t("common.ok");
  const el = $("#tbh-state");
  el.querySelector("b").textContent = state;
  el.classList.toggle("bad", bad);
  // Below desktop width the chips show only their icon, so the title carries the value.
  for (const [id, key] of [["#tbh-battery", "h.battery"], ["#tbh-temp", "h.max_temp"],
                           ["#tbh-state", "h.robot_state"]]) {
    const chip = $(id);
    chip.title = t(key) + ": " + chip.querySelector("b").textContent;
  }
}

// ------------------------------------------------------------------ joints

// Joint groups, name -> joint indices in joint order ("left arm", "waist", "arm", ...).
// First the part: the smallest non-root range in s.parts holding the joint, else a "prefix/"
// in its name (ALOHA "left/elbow"). Then the limb from the name. The side comes from the part
// ("left", "right") before the name ("left_"), so ALOHA's "right/left_finger" stays right.
// A fixed-base arm robot is all arm: each arm (with its gripper) is one group, since its joint
// names ("waist", "joint1") say nothing about limbs. With several parts, one that names no side
// prefixes its groups ("arm_a arm").
// The side a joint name gives: "left_" / "right_" in front, "_l" / "_r" at the end (EngineAI's
// J00_HIP_PITCH_L), or a bare "l" / "r" before a digit or "w" (Beni's L1, LW). base is lower case.
function nameSide(base) {
  const m = /^(left|right)_/.exec(base) || /_(left|right)$/.exec(base);
  if (m) return m[1];
  const c = (/_([lr])$/.exec(base) || /^([lr])(?:\d+|w)$/.exec(base) || [])[1];
  return c === "l" ? "left" : c === "r" ? "right" : "";
}
function groupsOf(s) {
  const fixedArm = s.kind === "arm" && !s.floating_base;
  const parts = Object.entries(s.parts || {}).filter(([p]) => p && p !== "(root)")
    .map(([p, v]) => [p, v.joints || [0, 0]]);
  const partOf = (i, n) => {
    let best = null;
    for (const [p, [a, b]] of parts) {
      if (i >= a && i < b && (!best || b - a < best[1])) best = [p, b - a];
    }
    if (best) return best[0];
    const k = n.lastIndexOf("/");
    return k > 0 ? n.slice(0, k) : "";
  };
  const nparts = new Set(s.joints.map((j, i) => partOf(i, j.name))).size;
  const groups = new Map();
  s.joints.forEach((j, i) => {
    const n = j.name, part = partOf(i, n);
    const base = n.slice(n.lastIndexOf("/") + 1).toLowerCase();
    const segs = part.toLowerCase().split(/[/_]/);
    const pside = segs.find((x) => x === "left" || x === "right") || "";
    const side = pside || nameSide(base);
    let limb;
    if (fixedArm) limb = "arm";
    else if (/hand|finger|thumb|index|middle|ring|pinky|gripper/.test(base)) limb = "hand";
    // A wheel turns without limit (Beni's LW / RW): its own card, apart from the leg.
    else if (/wheel/.test(base) || (s.floating_base && !j.limit && /^[lr]w$/.test(base))) limb = "wheel";
    else if (/hip|knee|ankle|thigh|shin/.test(base)) limb = "leg";
    // Bare side + number (Beni's L1 hip, L2 knee): a leg of a floating-base robot.
    else if (s.floating_base && /^[lr]\d+$/.test(base)) limb = "leg";
    else if (/shoulder|elbow|wrist|arm/.test(base)) limb = "arm";
    else if (/waist|torso|lumbar/.test(base)) limb = "waist";
    else if (/head|neck|gimbal/.test(base)) limb = "head";
    else limb = "joints";
    // Waist and head have no side.
    let g = side && limb !== "waist" && limb !== "head" ? `${side} ${limb}` : limb;
    if (part && !pside && nparts > 1) g = `${part.replace(/\//g, " ")} ${g}`;
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(i);
  });
  return groups;
}
// Group names from groupsOf ("left arm", "waist", ...) as group.left_arm, group.waist, ...
const groupLabel = (g) => { const k = "group." + g.replace(/ /g, "_"); return hasT(k) ? t(k) : g; };

// A joint's name inside its group: drops the part prefix ("left/") and side prefix ("left_")
// the group already names, a trailing "_joint" and a leading limb word the group repeats
// ("hand" in Left hand), then shows words with spaces, in Chinese through jt.w_<word>.
// "left_hip_pitch_joint" in "left leg" -> "hip pitch" (zh: jt.w_hip + jt.w_pitch). The raw name stays elsewhere.
function shortJointName(name, group = "") {
  const raw = String(name), g = String(group || "").toLowerCase();
  const side = (/^(left|right)\b/.exec(g) || [])[1];
  let n = raw, partSide = false;
  const slash = n.lastIndexOf("/");
  if (slash >= 0) {
    const pre = n.slice(0, slash).toLowerCase().replace(/[_/]/g, " ");
    partSide = !!side && pre.split(" ").includes(side);
    n = partSide || g.includes(pre) ? n.slice(slash + 1) : n.replace(/\//g, "_");
  }
  // Inside a part that names the side, a side word in the joint's own name is local to the part
  // (ALOHA's gripper is "left/left_finger" and "right/left_finger"): drop it too, so both read
  // "finger". Otherwise only the group's own side is dropped.
  if (side) {
    const sides = partSide ? "(left|right)" : side, c = partSide ? "[lr]" : side[0];
    n = n.replace(new RegExp(`^${sides}_`, "i"), "").replace(new RegExp(`_(${sides}|${c})$`, "i"), "");
  }
  // A leading index (EngineAI's "J00_"), a trailing "_joint"; "joint1" reads "joint 1".
  n = n.replace(/^j\d+_/i, "").replace(/_joint$/i, "").replace(/([a-z]{2,})(\d+)$/i, "$1_$2");
  let words = n.split(/[_\s]+/).filter(Boolean);
  const limb = g.split(" ").pop();
  if (words.length > 1 && words[0].toLowerCase() === limb) words = words.slice(1);
  if (!words.length) return raw;
  const zh = window.getLang() === "zh";
  let out = "", prevT = false;
  for (const w of words) {
    const k = `jt.w_${w.toLowerCase()}`, tr = hasT(k);
    const text = tr ? t(k) : w;
    out += out && !(zh && tr && prevT) ? " " + text : text;
    prevT = tr;
  }
  return out;
}

// Number with a sign slot (U+2212 minus, U+2007 figure space), so columns don't shift.
const signed = (v, d) => {
  const a = Math.abs(v).toFixed(d);
  return (v < 0 && +a !== 0 ? "−" : " ") + a;
};

// Joints page: one card per group (head to feet, GROUP_ORDER), each row on one line: short
// name, slider, measured position, target, velocity. Groups without a side span the row, so
// left and right limbs sit side by side in a two-column grid.
function buildJoints() {
  const s = S.session; const box = $("#joint-groups"); box.innerHTML = "";
  const groups = [...groupsOf(s)].sort((a, b) => groupRank(a[0]) - groupRank(b[0]));
  for (const [g, idx] of groups) {
    // Collapsed by default (2026-11-28 user): the group titles fit on one screen; open what you need.
    const det = document.createElement("details"); det.className = "jgroup"; det.dataset.group = g;
    const side = /^(left|right)\b/.exec(g); if (side) det.dataset.side = side[1];
    const gk = "group." + g.replace(/ /g, "_");
    det.innerHTML = `<summary><span class="caret" aria-hidden="true">▸</span><b${hasT(gk) ? ` data-i18n="${gk}"` : ""}>${esc(groupLabel(g))}</b><span
      class="sep" aria-hidden="true">·</span><span class="n">${idx.length}</span></summary>
      <div class="jhead"><span></span><span class="jh-track"></span><span class="num" data-i18n="jt.col_pos">${t("jt.col_pos")}</span><span
        class="num" data-i18n="jt.col_tgt">${t("jt.col_tgt")}</span><span class="num vel" data-i18n="jt.col_vel">${t("jt.col_vel")}</span></div>`;
    for (const i of idx) {
      const j = s.joints[i];
      const vlim = (s.velocity_joints || {})[j.name];
      if (vlim) { det.append(wheelRow(j, i, g, vlim)); continue; }
      const [lo, hi] = j.limit || [-Math.PI, Math.PI];
      const row = document.createElement("div"); row.className = "jrow"; row.dataset.i = i;
      row.dataset.name = j.name;
      row.innerHTML = `
        <span class="jn" title="${esc(j.name)}">${esc(shortJointName(j.name, g))}</span>
        <div class="track"><div class="bar"></div><div class="meas"></div>
          <input type="range" min="${lo}" max="${hi}" step="0.001" value="0" data-control aria-label="${esc(j.name)}">
          ${j.limit ? "" : `<span class="unknown" data-i18n-title="jt.no_limit" title="${t("jt.no_limit")}">?</span>`}</div>
        <span class="num pos">—</span><span class="num tgt muted">—</span><span class="num vel muted">—</span>`;
      const rng = $("input", row);
      rng.addEventListener("pointerdown", () => S.dragging.add(i));
      rng.addEventListener("pointerup", () => S.dragging.delete(i));
      rng.addEventListener("pointercancel", () => S.dragging.delete(i));
      rng.addEventListener("input", () => sendTarget(j.name, +rng.value));
      row.addEventListener("click", (e) => { if (e.target !== rng) selectJoint(i); });
      det.append(row);
    }
    box.append(det);
  }
  $("#joint-search").value = new URLSearchParams(location.search).get("q") || "";
  filterJoints();
  if (S.selJoint == null || S.selJoint >= s.joints.length) {
    const firstArm = s.joints.findIndex((j) => /elbow/.test(j.name));
    selectJoint(firstArm >= 0 ? firstArm : 0);
  }
}
// Row names are localized words: refresh them when the language changes.
window.addEventListener("hiapp:lang", () => {
  $$(".jgroup").forEach((det) => $$(".jrow", det).forEach((r) => {
    $(".jn", r).textContent = shortJointName(r.dataset.name, det.dataset.group);
  }));
});

// A velocity-driven joint (a wheel, session.velocity_joints): the slider is rad/s within
// ±limit, repeated to /api/joint_velocity every 0.1 s while held (the server drops it after
// 0.3 s, so a closed tab stops the wheel), and back to 0 on release.
const wheelHeld = {}; let wheelTimer = null;
function wheelRow(j, i, g, lim) {
  const row = document.createElement("div"); row.className = "jrow wheel"; row.dataset.i = i;
  row.dataset.name = j.name; row.dataset.vlim = lim;
  row.innerHTML = `
    <span class="jn" title="${esc(j.name)}">${esc(shortJointName(j.name, g))}</span>
    <div class="track" title="${esc(t("jt.wheel", { lim }))}"><div class="bar"></div><div class="meas"></div>
      <input type="range" min="${-lim}" max="${lim}" step="0.01" value="0" data-control aria-label="${esc(j.name)} rad/s"></div>
    <span class="num pos">—</span><span class="num tgt muted">—</span><span class="num vel muted">—</span>`;
  const rng = $("input", row);
  const release = () => {
    if (!(j.name in wheelHeld)) return;
    rng.value = 0; wheelHeld[j.name] = 0; wheelSend();
    delete wheelHeld[j.name];
    if (!Object.keys(wheelHeld).length) { clearInterval(wheelTimer); wheelTimer = null; }
  };
  rng.addEventListener("pointerdown", () => {
    wheelHeld[j.name] = +rng.value;
    if (!wheelTimer) wheelTimer = setInterval(wheelSend, 100);
  });
  rng.addEventListener("input", () => { if (j.name in wheelHeld) wheelHeld[j.name] = +rng.value; });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture", "blur"]) rng.addEventListener(ev, release);
  row.addEventListener("click", (e) => { if (e.target !== rng) selectJoint(i); });
  return row;
}
async function wheelSend() {
  if (!Object.keys(wheelHeld).length) return;
  try { await api("/api/joint_velocity", { method: "POST", body: { velocities: { ...wheelHeld } } }); }
  catch (e) {
    for (const k in wheelHeld) delete wheelHeld[k];
    clearInterval(wheelTimer); wheelTimer = null; toast(errText(e), true);
  }
}

// Throttle slider targets to ~25 Hz per joint; the server rate-limits motion anyway.
const pending = {}; let flushT = null;
function sendTarget(name, v) {
  pending[name] = v;
  if (flushT) return;
  flushT = setTimeout(async () => {
    const targets = { ...pending }; for (const k in pending) delete pending[k]; flushT = null;
    try { await api("/api/targets", { method: "POST", body: { targets } }); }
    catch (e) { toast(errText(e), true); }
  }, 40);
}

function filterJoints() {
  const q = $("#joint-search").value.toLowerCase();
  // Matches the raw name (left_hip_pitch_joint) and the shown short name, in either language.
  const hit = (r) => !q || (r.dataset.name || "").toLowerCase().replace(/_/g, " ").includes(q.replace(/_/g, " "))
    || $(".jn", r).textContent.toLowerCase().includes(q);
  $$(".jrow").forEach((r) => (r.style.display = hit(r) ? "" : "none"));
  $$(".jgroup").forEach((g) => {
    const any = $$(".jrow", g).some((r) => r.style.display !== "none");
    g.style.display = any ? "" : "none";
    // A search opens the groups it found something in, since they start collapsed.
    if (q && any) g.open = true;
  });
}
$("#joint-search").addEventListener("input", filterJoints);
$("#btn-align").addEventListener("click", () => act("/api/align", {}, t("toast.aligned")));
$("#btn-zero").addEventListener("click", async () => {
  if (!(await confirmReal(t("jt.zero"), t("cf.zero_body")))) return;
  const targets = {}, vj = S.session.velocity_joints || {};
  for (const j of S.session.joints) {
    if (vj[j.name]) continue;   // a wheel has no position to zero
    const [lo, hi] = j.limit || [-1, 1]; targets[j.name] = Math.min(Math.max(0, lo), hi);
  }
  act("/api/targets", { targets }, t("toast.zeroed"));
});

// ------------------------------------------------------------------ walking
// A whole-body-controlled robot (session.walking) walks instead of taking joint targets.
// While a key or pad button is held, [vx, vy, wz] (body frame) goes to /api/velocity every
// 0.1 s, as a fraction (the speed slider) of the robot's velocity_limits; the server drops a
// command older than 0.3 s, so a closed tab stops the walk. Letting go sends zeros, which the
// server turns into one hold(): the controller's own "stand".
const WALK_KEYS = { w: [0, 1], s: [0, -1], a: [1, 1], d: [1, -1], q: [2, 1], e: [2, -1] };
const walkHeld = new Set(); let walkTimer = null;
function walkVector() {
  const s = S.session, f = +$("#walk-speed").value, v = [0, 0, 0];
  for (const k of walkHeld) { const [axis, sign] = WALK_KEYS[k]; v[axis] += sign; }
  // velocity_limits is per axis [min, max]. The speed fraction c runs from the slowest the
  // robot walks that way (0, or min when min > 0, e.g. PM01's vx 0.4) up to max; backward
  // the same from min(max, 0) down to min.
  return v.map((x, i) => { const c = Math.max(-1, Math.min(1, x)) * f, [lo, hi] = s.velocity_limits[i];
    if (c > 0) { if (hi <= 0) return 0; const b = Math.max(lo, 0); return b + c * (hi - b); }
    if (c < 0) { if (lo >= 0) return 0; const b = Math.min(hi, 0); return b + c * (b - lo); }
    return 0; });
}
async function walkSend() {
  try { await api("/api/velocity", { method: "POST", body: { velocity: walkVector() } }); }
  catch (e) { walkHeld.clear(); walkStop(); toast(errText(e), true); }
}
function walkStart(k) {
  const s = S.session, o = S.obs;
  if (!s || !s.walking || !(o && o.control) || o.estopped || walkHeld.has(k)) return;
  walkHeld.add(k); $$(`[data-walk="${k}"]`).forEach((b) => b.classList.add("on"));
  walkSend();
  if (!walkTimer) walkTimer = setInterval(walkSend, 100);
}
function walkEnd(k) {
  if (!walkHeld.delete(k)) return;
  $$(`[data-walk="${k}"]`).forEach((b) => b.classList.remove("on"));
  if (walkHeld.size) walkSend(); else walkStop();
}
function walkStop() {
  clearInterval(walkTimer); walkTimer = null;
  $$("[data-walk]").forEach((b) => b.classList.remove("on"));
  if (S.session && S.session.walking && S.obs && S.obs.control) {
    api("/api/velocity", { method: "POST", body: { velocity: [0, 0, 0] } }).catch(() => {});
  }
}
const typing = (e) => /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && e.target.type !== "range";
document.addEventListener("keydown", (e) => {
  const k = e.key.toLowerCase();
  if (!(k in WALK_KEYS) || typing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
  if (!S.session || !S.session.walking) return;
  e.preventDefault(); walkStart(k);
});
document.addEventListener("keyup", (e) => walkEnd(e.key.toLowerCase()));
window.addEventListener("blur", () => { walkHeld.clear(); walkStop(); });
$$("[data-walk]").forEach((b) => {
  const k = b.dataset.walk;
  b.addEventListener("pointerdown", (e) => { e.preventDefault(); b.setPointerCapture(e.pointerId); walkStart(k); });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) b.addEventListener(ev, () => walkEnd(k));
});

function selectJoint(i) {
  S.selJoint = i; S.history = [];
  $$(".jrow").forEach((r) => r.classList.toggle("sel", +r.dataset.i === i));
  $("#chart-name").textContent = S.session.joints[i].name;
}

function updateJoints() {
  const o = S.obs, s = S.session; if (!o || !o.joint_pos) return;
  for (const row of $$(".jrow")) {
    const i = +row.dataset.i, j = s.joints[i];
    if (row.dataset.vlim) { updateWheel(row, i, j); continue; }
    const [lo, hi] = j.limit || [-Math.PI, Math.PI];
    const q = o.joint_pos[i];
    const frac = q == null ? 0 : (q - lo) / (hi - lo);
    $(".meas", row).style.left = `calc(${(Math.min(Math.max(frac, 0), 1) * 100).toFixed(2)}% - 1px)`;
    $(".meas", row).classList.toggle("out", frac < 0 || frac > 1);
    $(".pos", row).textContent = q == null ? "—" : signed(q, 3);
    const tgt = o.target ? o.target[i] : null;
    $(".tgt", row).textContent = tgt == null ? "—" : signed(tgt, 3);
    const v = o.joint_vel ? o.joint_vel[i] : null;
    $(".vel", row).textContent = v == null ? "—" : signed(v, 2);
    const rng = $("input", row);
    if (!S.dragging.has(i) && tgt != null) rng.value = tgt;
    else if (!S.dragging.has(i) && q != null && !o.control) rng.value = q;
  }
  if (S.selJoint != null) {
    S.history.push([o.joint_pos[S.selJoint], o.target ? o.target[S.selJoint] : null]);
    if (S.history.length > 200) S.history.shift();
    drawChart();
  }
}

// A wheel row: the marker is the measured velocity on the ±limit track; target is the command.
function updateWheel(row, i, j) {
  const o = S.obs, lim = +row.dataset.vlim;
  const q = o.joint_pos[i], v = o.joint_vel ? o.joint_vel[i] : null;
  const cmd = o.joint_velocity_cmd ? o.joint_velocity_cmd[j.name] : null;
  const frac = v == null ? 0.5 : (v + lim) / (2 * lim);
  $(".meas", row).style.left = `calc(${(Math.min(Math.max(frac, 0), 1) * 100).toFixed(2)}% - 1px)`;
  $(".meas", row).classList.toggle("out", frac < 0 || frac > 1);
  $(".pos", row).textContent = q == null ? "—" : signed(q, 2);
  $(".tgt", row).textContent = cmd == null ? "—" : signed(cmd, 2);
  $(".vel", row).textContent = v == null ? "—" : signed(v, 2);
}

function drawChart() {
  // Backing store = CSS box x devicePixelRatio; draw in CSS pixels. Hidden (folded): skip.
  const c = $("#chart"), g = c.getContext("2d"), dpr = window.devicePixelRatio || 1;
  const W = c.clientWidth, H = c.clientHeight; if (!W || !H) return;
  const bw = Math.round(W * dpr), bh = Math.round(H * dpr);
  if (c.width !== bw || c.height !== bh) { c.width = bw; c.height = bh; }
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, W, H);
  const vals = S.history.flat().filter((v) => v != null);
  if (!vals.length) return;
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi - lo < 0.05) { lo -= 0.05; hi += 0.05; }
  const y = (v) => H - 14 - ((v - lo) / (hi - lo)) * (H - 28);
  const col = chartColors();
  g.strokeStyle = col.grid; g.lineWidth = 1;
  for (let k = 0; k <= 4; k++) { const yy = 14 + k * (H - 28) / 4; g.beginPath(); g.moveTo(0, yy); g.lineTo(W, yy); g.stroke(); }
  g.fillStyle = col.text; g.font = "11px sans-serif";
  g.fillText(hi.toFixed(3), 4, 11); g.fillText(lo.toFixed(3), 4, H - 2);
  const line = (k, color, dash) => {
    g.strokeStyle = color; g.lineWidth = 2; g.setLineDash(dash); g.beginPath();
    let started = false;
    S.history.forEach((p, n) => {
      if (p[k] == null) return;
      const x = (n / 199) * W;
      started ? g.lineTo(x, y(p[k])) : g.moveTo(x, y(p[k])); started = true;
    });
    g.stroke(); g.setLineDash([]);
  };
  line(1, col.target, [5, 4]); line(0, col.actual, []);
}
// Chart colours come from the theme (app.css); these are the dark theme's values.
function chartColors() {
  const cs = getComputedStyle(document.documentElement);
  const v = (name, dflt) => cs.getPropertyValue(name).trim() || dflt;
  return { grid: v("--chart-grid", "#2a313b"), text: v("--chart-text", "#8b95a3"),
    target: v("--chart-target", "#f0a33a"), actual: v("--chart-actual", "#4f8cff") };
}

// ------------------------------------------------------------------ cameras

// A camera's MJPEG view, used by the home tiles and the Cameras page. Until the <img> shows a
// frame it carries .nofeed and a "no frames yet" note with the reason: the simple sim renders no
// cameras; otherwise it waits for the first frame. The server answers 204 for a camera that has
// never given an image (an <img> error), so the view asks again with a backoff while it is in
// the page. session.cameras_with_frames picks the note when the server reports it.
// depth: the camera's depth image in false colour (/api/cameras/<c>/depth.mjpg) instead.
function camView(c, depth = false) {
  const v = el("div", "camview nofeed");
  const img = el("img"); img.alt = depth ? `${c} depth` : c;
  const note = el("div", "cam-wait");
  const s0 = S.session;
  const list = s0 && (depth ? s0.cameras_with_depth : s0.cameras_with_frames);
  const seen = Array.isArray(list) ? list.includes(c) : null;
  const why = !seen && s0 && s0.sim_backend === "toy" ? "ov.no_frames_toy" : "ov.no_frames_wait";
  note.append(mk("b", t("ov.no_frames")), mk("span", t(why)));
  note.children[0].dataset.i18n = "ov.no_frames"; note.children[1].dataset.i18n = why;
  v.append(img, note);
  let tries = 0, timer = null, wasIn = false;
  // Dropped: the session changed, or the view was in the page and has left it (re-rendered).
  const dropped = () => {
    if (v.isConnected) wasIn = true;
    return S.session !== s0 || (wasIn && !v.isConnected);
  };
  const ok = () => { v.classList.remove("nofeed"); clearTimeout(timer); };
  const path = `/api/cameras/${encodeURIComponent(c)}${depth ? "/depth" : ""}.mjpg`;
  const load = () => { img.src = `${path}?t=${Date.now()}`; };
  img.addEventListener("load", ok);
  img.addEventListener("error", () => {
    v.classList.add("nofeed");
    clearTimeout(timer);
    if (!dropped()) timer = setTimeout(load, Math.min(1000 * 2 ** tries++, 10000));
  });
  // A multipart stream may not fire load in every browser: a decoded frame also counts.
  const poll = setInterval(() => {
    if (img.naturalWidth > 0) ok();
    if (img.naturalWidth > 0 || dropped()) clearInterval(poll);
  }, 500);
  load();
  return v;
}

// Cameras with depth: declared RGB-D, or seen giving a depth image.
function depthCams(s) {
  return new Set([...(s.depth_cameras || []), ...(s.cameras_with_depth || [])]);
}

// Under a depth view: the colour scale (near..far, the server's turbo colours) and the
// nearest / farthest reading in the latest image, from /api/cameras/<c>/depth once a second.
function depthBar(c) {
  return `<div class="depth-bar" data-depth="${esc(c)}">
    <div class="depth-scale"><span class="depth-near">—</span><i></i><span class="depth-far">—</span></div>
    <div class="depth-read muted"><span data-i18n="cam.depth_none">${t("cam.depth_none")}</span></div></div>`;
}

// Polls while a readout is on the visible page (the Cameras page, or a depth view on the home
// stage); stops by itself once none is.
let depthTimer = null;
const shownDepthBars = () => S.session
  ? $$(".depth-bar[data-depth]").filter((b) => b.isConnected && b.closest(".page.active")) : [];
function startDepthPoll() {
  if (depthTimer || !shownDepthBars().length) return;
  depthTimer = setInterval(pollDepth, 1000); pollDepth();
}
async function pollDepth() {
  const bars = shownDepthBars();
  if (!bars.length) { clearInterval(depthTimer); depthTimer = null; return; }
  for (const bar of bars) {
    let r;
    try { r = await api(`/api/cameras/${encodeURIComponent(bar.dataset.depth)}/depth`); }
    catch { continue; }  // no depth image yet (404), or the server is away: keep the last
    const m = (x) => `${x.toFixed(2)} m`;
    $(".depth-near", bar).textContent = m(r.near);
    $(".depth-far", bar).textContent = m(r.far);
    $(".depth-read", bar).textContent = r.min == null ? t("cam.depth_none")
      : t("cam.depth_range", { min: m(r.min), max: m(r.max), valid: Math.round(r.valid * 100) });
  }
}

function renderCams() {
  const s = S.session; const box = $("#cams");
  const rgbd = depthCams(s);
  box.innerHTML = s.cameras.length ? s.cameras.map((c) => rgbd.has(c) ? `
    <div class="cam panel rgbd" data-cam="${esc(c)}">
    <div class="cam-pair"><div class="cam-col" data-view="color"></div>
      <div class="cam-col" data-view="depth">${depthBar(c)}</div></div>
    <div class="cap"><b>${esc(c)}</b><span class="muted" data-i18n="cam.rgbd">${t("cam.rgbd")}</span></div></div>` : `
    <div class="cam panel" data-cam="${esc(c)}">
    <div class="cap"><b>${esc(c)}</b><span class="muted">MJPEG</span></div></div>`).join("")
    : `<div class="empty" data-i18n="cam.none">${t("cam.none")}</div>`;
  $$(".cam[data-cam]", box).forEach((tile) => {
    const c = tile.dataset.cam;
    const views = rgbd.has(c)
      ? [[$("[data-view=color]", tile), camView(c)], [$("[data-view=depth]", tile), camView(c, true)]]
      : [[tile, camView(c)]];
    for (const [host, v] of views) {
      host.prepend(v);
      v.addEventListener("click", () => tile.classList.toggle("big"));
    }
  });
  box.insertAdjacentHTML("beforeend", m3dTile());
  sync3d();
  startDepthPoll();
}

// ------------------------------------------------------------------ 3D model view
//
// The robot's MJCF drawn with three.js (vendored, imported on first use), posed by the
// server from the latest observation (/api/model/pose). One viewer: its canvas moves to the
// visible host (the Cameras tile or the Overview panel), so meshes load once.
//
// A failed request (the server restarting, no session yet, the network) is not "no model":
// the view says why and asks again (1 s, 2 s, ... 10 s) while it is visible. Only a
// browser without WebGL stops it for good.

const POSE_HZ = 15;
const RETRY_MS = [1000, 2000, 4000, 8000, 10000];
const M3 = { info: null, infoP: null, viewer: null, viewerP: null, polling: false,
  failed: null, error: null, tries: 0, retryT: null, retryMs: 0 };

const m3dTile = () => `<div class="cam panel m3d" id="cam-3d"><div class="m3d-host"></div>
  <div class="cap"><b data-i18n="m3d.title">${t("m3d.title")}</b><span class="muted" data-i18n="m3d.hint">${t("m3d.hint")}</span></div></div>`;

function resetModel3d() {
  M3.polling = false;
  clearTimeout(M3.retryT);
  if (M3.viewer) M3.viewer.dispose();
  M3.info = M3.infoP = M3.viewer = M3.viewerP = M3.failed = M3.error = M3.retryT = null;
  M3.tries = 0;
}

// Ask /api/model again (the stream is back after a restart, the model changed); the viewer
// stays if the model key is the same.
function refetchModel3d() {
  M3.polling = false;
  clearTimeout(M3.retryT);
  M3.info = M3.infoP = M3.error = M3.retryT = null; M3.tries = 0;
  sync3d();
}

// A request failed: say why, and try again after a growing wait.
function model3dFailed(e) {
  M3.error = e; M3.info = M3.infoP = null;
  M3.retryMs = RETRY_MS[Math.min(M3.tries, RETRY_MS.length - 1)]; M3.tries++;
  clearTimeout(M3.retryT);
  M3.retryT = setTimeout(() => { M3.retryT = null; sync3d(); }, M3.retryMs);
  sync3d();
}

function loadModelInfo() {
  if (M3.infoP) return;
  const p = M3.infoP = api("/api/model").then((info) => {
    if (M3.infoP !== p) return;
    if (M3.viewer && (!info.available || info.key !== M3.viewer.key)) {  // another model now
      M3.polling = false; M3.viewer.dispose(); M3.viewer = null;
    }
    M3.info = info; M3.error = null; M3.tries = 0; sync3d();
  }, (e) => { if (M3.infoP === p) model3dFailed(e); });
}

function buildViewer(info) {
  const p = M3.viewerP = makeViewer(info).then((v) => {
    if (M3.viewerP !== p || (M3.info && M3.info.key !== v.key)) {  // the session or model changed
      v.dispose();
      if (M3.viewerP === p) { M3.viewerP = null; sync3d(); }
      return;
    }
    M3.viewerP = null; M3.viewer = v; sync3d();
  }, (e) => {
    if (M3.viewerP !== p) return;
    M3.viewerP = null; console.error("3D view:", e);
    if (e.webgl) { M3.failed = e; sync3d(); } else model3dFailed(e);  // a mesh request: ask again
  });
}

// "Reason: file not found (missing_file)", the server's code translated where known.
function m3dReason(info) {
  const code = info.reason || "unknown", k = "m3d.why_" + code;
  return hasT(k) ? t("m3d.reason", { why: t(k), code }) : t("m3d.reason_raw", { code });
}
const m3dErrText = (e) => {
  const msg = errText(e) || "";
  return e.status ? `HTTP ${e.status}${msg && msg !== String(e.status) ? " · " + msg : ""}` : msg;
};

// A message in the view's slot: [class, text] lines, the first one the main one.
function m3dMsg(slot, lines) {
  M3.polling = false;
  const html = `<div class="m3d-msg muted">${lines.filter((l) => l[1]).map(([c, s]) =>
    `<span class="${c}">${esc(s)}</span>`).join("")}</div>`;
  if (slot.dataset.msg !== html) { slot.innerHTML = html; slot.dataset.msg = html; }
}
// Show the viewer in the visible host and poll poses while it is visible; else stop polling.
function sync3d() {
  if (!S.session) return;
  const host = S.page === "cameras" ? $("#cam-3d") : S.page === "overview" ? $("#ov-3d") : null;
  if (!host) { M3.polling = false; return; }
  const slot = $(".m3d-host", host);
  if (M3.failed) { m3dMsg(slot, [["", t("m3d.failed")]]); return; }
  const info = M3.info;
  if (!info) {
    if (M3.error) {
      m3dMsg(slot, [["", t("m3d.error", { why: m3dErrText(M3.error) })],
        ["m3d-why", t("m3d.retry", { s: Math.round(M3.retryMs / 1000) })]]);
      if (!M3.retryT) loadModelInfo();  // the wait is over and the view is visible
      return;
    }
    loadModelInfo();
    if (!M3.viewer) { m3dMsg(slot, [["", t("m3d.loading")]]); return; }
    M3.polling = false; delete slot.dataset.msg; M3.viewer.attach(slot);  // keep the last pose shown
    return;
  }
  // No model: the panel stays and says why.
  if (!info.available) {
    m3dMsg(slot, [["", t("m3d.none")], ["m3d-why", m3dReason(info)], ["m3d-why m3d-detail", info.detail]]);
    return;
  }
  if (!M3.viewer) {
    m3dMsg(slot, [["", t("m3d.loading")]]);
    if (!M3.viewerP) buildViewer(info);
    return;
  }
  delete slot.dataset.msg;
  M3.viewer.attach(slot);
  if (!document.hidden && !M3.polling) { M3.polling = true; pollPose(M3.viewer); }
  if (document.hidden) M3.polling = false;
}
document.addEventListener("visibilitychange", sync3d);
window.addEventListener("hiapp:theme", () => { if (M3.viewer) M3.viewer.theme(); });

// One loop at a time: a new one (after the view was hidden and shown) ends the old one.
async function pollPose(v) {
  const gen = M3.gen = (M3.gen || 0) + 1;
  const live = () => M3.polling && M3.viewer === v && M3.gen === gen;
  while (live()) {
    const t0 = performance.now();
    let wait = 1000 / POSE_HZ;
    try {
      const r = await api("/api/model/pose");
      if (!live()) return;
      if (r.key !== v.key) { refetchModel3d(); return; }  // another model now
      v.pose(r.pose);
    } catch (e) {
      if (!live()) return;
      if (e.status === 404) { refetchModel3d(); return; }  // no model now: /api/model says why
      wait = 1000;  // the server restarting, a dropped request: try again soon
    }
    await new Promise((res) => setTimeout(res, Math.max(0, wait - (performance.now() - t0))));
  }
}
// MuJoCo is z-up with [w, x, y, z] quaternions; the scene keeps z up (camera.up) and converts.
// Errors: a failed mesh request rejects with `status`; no WebGL rejects with `webgl` set.
async function makeViewer(info) {
  const THREE = await import("three");
  const { OrbitControls } = await import("/static/vendor/three/addons/controls/OrbitControls.js");
  const used = [...new Set(info.geoms.filter((g) => g.type === "mesh").map((g) => g.mesh))];
  const meshes = new Map();
  const fetchMesh = async (i) => {
    const r = await fetch(`/api/model/mesh/${i}?k=${encodeURIComponent(info.key)}`);
    if (!r.ok) { const e = new Error(`mesh ${i}`); e.status = r.status; throw e; }
    const buf = await r.arrayBuffer(), h = new DataView(buf);
    const nv = h.getUint32(0, true), nf = h.getUint32(4, true);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(buf, 8, nv * 3), 3));
    geo.setIndex(new THREE.BufferAttribute(new Uint32Array(buf, 8 + nv * 12, nf * 3), 1));
    geo.computeVertexNormals();
    meshes.set(i, geo);
  };
  try {
    for (let k = 0; k < used.length; k += 6) await Promise.all(used.slice(k, k + 6).map(fetchMesh));
  } catch (e) { meshes.forEach((g) => g.dispose()); throw e; }

  let renderer;
  try { renderer = new THREE.WebGLRenderer({ antialias: true }); } catch (e) {
    meshes.forEach((g) => g.dispose()); e.webgl = true; throw e;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const canvas = renderer.domElement; canvas.className = "m3d-canvas";
  // The canvas and its "reset view" button move together between the hosts.
  const wrap = document.createElement("div"); wrap.className = "m3d-view";
  const btn = document.createElement("button");
  btn.type = "button"; btn.className = "m3d-reset";
  btn.dataset.i18nTitle = btn.dataset.i18nAriaLabel = "m3d.reset";
  btn.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="2.6" fill="currentColor" stroke="none"/></svg>`;
  const label = () => { btn.title = t("m3d.reset"); btn.setAttribute("aria-label", t("m3d.reset")); };
  wrap.append(canvas, btn);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, 4 / 3, 0.02, 100);
  camera.up.set(0, 0, 1);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x445566, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(2, -3, 4); scene.add(sun);
  const axes = new THREE.AxesHelper(0.15);  // world x (red), y (green), z (blue) at the origin
  axes.material.depthTest = false; axes.renderOrder = 1; scene.add(axes);
  let grid = null, floor = { size: 4, cx: 0, cy: 0 };

  const geometry = (g) => {
    const [a, b, c] = g.size;
    switch (g.type) {
      case "mesh": return meshes.get(g.mesh);
      case "box": return new THREE.BoxGeometry(2 * a, 2 * b, 2 * c);
      case "sphere": return new THREE.SphereGeometry(a, 24, 16);
      case "ellipsoid": return new THREE.SphereGeometry(1, 24, 16).scale(a, b, c);
      case "capsule": return new THREE.CapsuleGeometry(a, 2 * b, 8, 16).rotateX(Math.PI / 2);
      case "cylinder": return new THREE.CylinderGeometry(a, a, 2 * b, 24).rotateX(Math.PI / 2);
      case "plane": return new THREE.PlaneGeometry(2 * (a || 1), 2 * (b || 1));
      default: return null;
    }
  };
  const bodies = info.bodies.map(() => { const o = new THREE.Group(); scene.add(o); return o; });
  for (const g of info.geoms) {
    const geo = geometry(g); if (!geo) continue;
    const [r, gr, b, al] = g.rgba;
    const mat = new THREE.MeshStandardMaterial({ color: new THREE.Color(r, gr, b), roughness: 0.65,
      metalness: 0.05, transparent: al < 1, opacity: al, side: g.type === "plane" ? THREE.DoubleSide : THREE.FrontSide });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.position.set(...g.pos);
    mesh.quaternion.set(g.quat[1], g.quat[2], g.quat[3], g.quat[0]);
    bodies[g.body].add(mesh);
  }

  const controls = new OrbitControls(camera, canvas);
  let queued = false;
  const render = () => {
    if (queued) return; queued = true;
    requestAnimationFrame(() => { queued = false; renderer.render(scene, camera); });
  };
  controls.addEventListener("change", render);

  const resize = () => {
    const w = canvas.clientWidth, h = canvas.clientHeight; if (!w || !h) return;
    renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); render();
  };
  const ro = new ResizeObserver(resize);

  // Colours from the theme (app.css): the camera tiles' background, the lines' colours.
  // The floor grid: 0.1 m cells under the robot, about 1.5 times its footprint (at least 1 m).
  const buildGrid = () => {
    const cs = getComputedStyle(document.documentElement);
    const v = (n, d) => cs.getPropertyValue(n).trim() || d;
    if (grid) { scene.remove(grid); grid.geometry.dispose(); grid.material.dispose(); }
    const n = Math.round(floor.size / 0.1);
    grid = new THREE.GridHelper(floor.size, n, new THREE.Color(v("--line-strong", "#3a4350")),
      new THREE.Color(v("--line", "#2a313b")));
    grid.rotation.x = Math.PI / 2;  // GridHelper lies in x-z; the floor here is x-y
    grid.position.set(floor.cx, floor.cy, 0);
    scene.add(grid);
  };
  const theme = () => {
    const cs = getComputedStyle(document.documentElement);
    scene.background = new THREE.Color(cs.getPropertyValue("--media-bg").trim() || "#000");
    buildGrid(); render();
  };
  theme();

  let framed = false;
  const frame = () => {  // look at the whole robot from its front-left; size the floor to it
    const box = new THREE.Box3();
    bodies.forEach((o) => box.expandByObject(o));
    if (box.isEmpty()) return;
    const c = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3());
    const r = size.length() / 2;
    const d = r / Math.sin((camera.fov * Math.PI / 180) / 2) * 1.05;
    controls.target.copy(c);
    camera.position.copy(c).add(new THREE.Vector3(0.75, 0.55, 0.3).normalize().multiplyScalar(d));
    controls.update(); framed = true;
    // An even number of 0.1 m cells, centred on a 0.1 m line, so the lines meet the origin.
    floor = { size: Math.max(1, Math.ceil(1.5 * Math.max(size.x, size.y) / 0.2) * 0.2),
      cx: Math.round(c.x * 10) / 10, cy: Math.round(c.y * 10) / 10 };
    buildGrid(); render();
  };
  btn.addEventListener("click", frame);
  label();

  return {
    key: info.key,
    attach(slot) {
      if (wrap.parentElement === slot) return;
      ro.disconnect(); slot.replaceChildren(wrap); ro.observe(canvas); label(); resize();
    },
    pose(rows) {
      rows.forEach((p, k) => {
        const o = bodies[k]; if (!o || !p) return;
        o.position.set(p[0], p[1], p[2]); o.quaternion.set(p[4], p[5], p[6], p[3]);
      });
      if (!framed) frame();
      render();
    },
    theme,
    label,
    reset: frame,
    dispose() {
      ro.disconnect(); controls.dispose(); wrap.remove();
      scene.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
      renderer.dispose();
    },
  };
}

// ------------------------------------------------------------------ skills

function fieldFor(name, sch, req) {
  const label = `${name}${req ? " *" : ""}`;
  const desc = sch.description ? `<small class="muted">${sch.description}</small>` : "";
  if (sch.enum) return `<label class="field">${label}<select name="${name}">${sch.enum.map((v) => `<option>${v}</option>`).join("")}</select>${desc}</label>`;
  if (sch.type === "boolean") return `<label class="field check"><input type="checkbox" name="${name}"> ${label}${desc}</label>`;
  const type = sch.type === "number" || sch.type === "integer" ? "number" : "text";
  const attrs = [sch.minimum != null ? `min="${sch.minimum}"` : "", sch.maximum != null ? `max="${sch.maximum}"` : "",
    sch.type === "integer" ? `step="1"` : type === "number" ? `step="any"` : "",
    sch.default != null ? `value="${sch.default}"` : ""].join(" ");
  return `<label class="field">${label}<input type="${type}" name="${name}" ${attrs}>${desc}</label>`;
}

// A skill's output box -> the error it ended with, so a language switch can redraw the text.
const skillErr = new WeakMap();
function renderSkills() {
  const s = S.session, box = $("#skills");
  if (!s.skills.length) {
    box.innerHTML = `<div class="empty">${t("skill.none")}<br><span class="muted">${t("skill.none_hint")}</span></div>`;
    return;
  }
  box.innerHTML = "";
  for (const k of s.skills) {
    const props = (k.parameters && k.parameters.properties) || {};
    const req = new Set((k.parameters && k.parameters.required) || []);
    const card = document.createElement("form"); card.className = "skill panel";
    card.innerHTML = `<h2>${k.name}</h2><p>${k.description}</p>
      ${k.requires.length ? `<div class="req">${k.requires.map((r) => `<span class="tag" data-req="${esc(r)}">${t("skill.requires", { req: r })}</span>`).join("")}</div>` : ""}
      ${k.duration_s ? `<small class="muted" data-dur="${k.duration_s}">${t("skill.duration", { s: k.duration_s })}</small>` : ""}
      ${Object.entries(props).map(([n, sch]) => fieldFor(n, sch, req.has(n))).join("")}
      <div class="row"><button class="btn primary" data-control data-i18n="skill.run">${t("skill.run")}</button>
      <button type="button" class="btn stop" data-i18n="skill.stop">${t("skill.stop")}</button></div><pre class="out"></pre>`;
    card.addEventListener("submit", async (e) => {
      e.preventDefault();
      const args = {};
      for (const [n, sch] of Object.entries(props)) {
        const el = card.elements[n]; if (!el) continue;
        if (sch.type === "boolean") args[n] = el.checked;
        else if (el.value === "") continue;
        else args[n] = sch.type === "number" || sch.type === "integer" ? +el.value : el.value;
      }
      if (!(await confirmReal(t("skill.run_title", { name: k.name }), k.description))) return;
      const out = $(".out", card); out.textContent = t("skill.running"); out.dataset.running = "1";
      skillErr.delete(out);
      try { const r = await act(`/api/skills/${k.name}`, { args }); out.textContent = JSON.stringify(r.result, null, 1); }
      catch (err) { skillErr.set(out, err); out.textContent = errText(err); }
      finally { delete out.dataset.running; }
    });
    $(".stop", card).addEventListener("click", () => api("/api/skills", { method: "DELETE" }).then(() => toast(t("toast.skill_stopped"))));
    box.append(card);
  }
}

// ------------------------------------------------------------------ motion control page

// GET /api/motion for the current session (null: not fetched yet, or the server has no such
// route). Each fetch bumps motionSeq, so an answer that arrives for an older session is dropped.
let motionSeq = 0, motionP = null;
S.motion = null;

// Card title: a short name for the hiWBC profile.
function motionName(o) {
  if (o.id === "none") return t("motion.none_title");
  const p = o.profile || o.id;
  if (p.startsWith("sonic/")) return "SONIC";
  if (p.startsWith("unitree_loco/")) return "Unitree LSTM";
  if (p.startsWith("engineai_loco/")) return "EngineAI Loco";
  if (p.startsWith("roboparty_loco/")) return "RoboParty Loco";
  if (p.startsWith("beni_loco/")) return "Beni Loco";
  return p;
}
// "-0.8…1.0", or "±0.5" for a symmetric range; U+2212 for minus.
function motionRange(lo, hi) {
  const f = (v) => (v < 0 ? "\u2212" : "") + Math.abs(v).toFixed(1);
  return Math.abs(lo + hi) < 1e-9 ? "±" + f(hi) : f(lo) + "…" + f(hi);
}
function motionLimits(v) {
  if (!Array.isArray(v) || v.length < 3) return t("common.unknown");
  return ["vx", "vy", "wz"].map((k, i) => `${k} ${motionRange(+v[i][0], +v[i][1])}`).join(" · ");
}
// A joint count, worded "all N" when the list covers the whole robot.
function motionCount(names, allKey, nKey) {
  if (!Array.isArray(names)) return t("common.unknown");
  if (!names.length) return t("common.none");
  const dofs = S.session ? S.session.joints.length : 0;
  return t(names.length === dofs ? allKey : nKey, { n: names.length });
}
function motionFiles(m) {
  if (m == null) return `<span class="muted">${t("common.unknown")}</span>`;
  if (!m.length) return `<span class="okc">${t("motion.files_ok")}</span>`;
  const file = esc(String(m[0]).split(/[\\/]/).pop());
  const text = m.length === 1 ? t("motion.files_missing", { file })
    : t("motion.files_missing_n", { file, n: m.length - 1 });
  return `<span class="warnc" title="${esc(m.join("\n"))}">${text}</span>`;
}

function motionCard(o, m) {
  const cur = o.id === m.active, none = o.id === "none";
  const rows = [
    [t("motion.drives"), none ? "—" : esc(motionCount(o.joint_names, "motion.all_joints", "motion.n_joints"))],
    [t("motion.free"), esc(motionCount(o.free_joints, "motion.all_joints", "motion.n_joints"))],
  ];
  if (!none) rows.push([t("motion.limits"), esc(motionLimits(o.velocity_limits))],
    [t("motion.files"), motionFiles(o.missing_files)]);
  if (o.model_missing) {
    rows.push([t("motion.model"), `<span class="warnc" title="${esc(o.model_missing)}">${t("connect.no_model")}</span>`]);
  }
  rows.push([t("motion.config"), esc(none ? m.base || "—" : o.id)]);
  const btn = cur ? `<button class="btn" disabled>${t("motion.in_use")}</button>`
    : `<button class="btn primary" data-motion="${esc(o.id)}"${m.switchable && !o.model_missing ? "" : " disabled"}>${t("motion.switch")}</button>`;
  return `<div class="panel motion-card${cur ? " cur" : ""}">
    <h3>${esc(motionName(o))}${cur ? `<span class="tag">${t("motion.current")}</span>` : ""}</h3>
    <p class="muted">${none ? t(S.session && !S.session.floating_base ? "motion.none_desc_fixed"
      : "motion.none_desc") : esc(o.description || "")}</p>
    <div class="kv">${rows.map(([k, v]) => `<span class="k">${k}</span><span>${v}</span>`).join("")}</div>
    ${btn}</div>`;
}

// The nav item shows for a robot that has motion controls, or whose sibling config has them.
function motionNav() {
  const m = S.motion, s = S.session;
  const on = !!s && !!m && ((s.motion != null && !!m.base) || !!m.sibling);
  $$('.sidenav a[data-page="motion"]').forEach((a) => a.classList.toggle("motion-off", !on));
}

function loadMotion() {
  const seq = ++motionSeq;
  motionP = (async () => {
    let m = null;
    if (S.session) { try { m = await api("/api/motion"); } catch (e) { m = null; } }
    if (seq !== motionSeq) return;
    motionP = null; S.motion = m; motionNav();
    if (S.page === "motion") renderMotion();
  })();
}

function renderMotion() {
  const m = S.motion, box = $("#motion-cards"), banners = $("#motion-banners");
  $("#motion-sub").textContent = m && m.base ? t("motion.sub", { base: m.base }) : "";
  banners.innerHTML = "";
  box.innerHTML = m && m.options && m.options.length ? m.options.map((o) => motionCard(o, m)).join("")
    : `<div class="empty">${t(m ? "motion.empty" : "motion.loading")}</div>`;
  if (!m) return;
  if (m.sibling) {
    banners.insertAdjacentHTML("beforeend", `<div class="warn motion-banner"><span>${t("motion.hung")}</span>
      <button class="btn primary small" id="btn-motion-sibling" title="${esc(m.sibling)}">${t("motion.to_sibling")}</button></div>`);
    // A real robot needs its network interface: open the picker's dialog for the sibling.
    $("#btn-motion-sibling").addEventListener("click", (e) => {
      const c = S.configs.find((x) => x.name === m.sibling);
      if (S.session.mode !== "sim" && c) { openConnect(c, "motion"); return; }
      e.currentTarget.disabled = true; e.currentTarget.textContent = t("motion.switching");
      connectConfig(m.sibling, S.session.mode, {}, "motion");
    });
  }
  if (!m.switchable && m.reason === "real") {
    banners.insertAdjacentHTML("beforeend", `<div class="warn motion-banner"><span>${t("motion.real")}</span></div>`);
  }
  $$("[data-motion]", box).forEach((b) => b.addEventListener("click", () => switchMotion(b)));
}

async function switchMotion(b) {
  if (!confirm(t("motion.confirm"))) return;
  $$("#motion-cards [data-motion]").forEach((x) => (x.disabled = true));
  b.textContent = t("motion.switching");
  try {
    S.session = await api("/api/motion", { method: "POST", body: { id: b.dataset.motion } });
    onSession(); go("motion");
  } catch (e) { toast(errText(e), true); renderMotion(); }
}

// ------------------------------------------------------------------ audit log

const evLabel = (k) => (hasT("ev." + k) ? t("ev." + k) : k);
function updateLog() {
  const a = S.status && S.status.audit;
  $("#audit-counts").innerHTML = `<h3>${t("log.counts")}</h3><div class="kv">
    <span>${t("log.accepted")}</span><b>${a ? a.accepted : "—"}</b><span>${t("log.refused")}</span><b class="${a && a.refused ? "bad" : ""}">${a ? a.refused : "—"}</b>
    <span>${t("log.holder")}</span><b>${a && a.holder ? a.holder : t("common.none")}</b>
    <span>${t("log.last_refusal")}</span><b class="wrap">${a && a.last_refusal ? a.last_refusal : "—"}</b></div>`;
  $("#events").innerHTML = S.events.slice().reverse().slice(0, 200).map((e) => `
    <tr class="ev-${e.kind}"><td>${new Date(e.t * 1000).toLocaleTimeString(locale())}</td><td>${evLabel(e.kind)}</td>
    <td>${e.lease || t("log.direct")}${e.priority ? ` <small class="muted">${e.priority}</small>` : ""}</td>
    <td>${e.call || ""}</td><td>${e.detail || ""}</td></tr>`).join("")
    || `<tr><td colspan="5" class="muted">${t("log.empty")}</td></tr>`;
}

// ------------------------------------------------------------------ monitor

// Display thresholds only (colours); the alerts themselves come from the server.
const TEMP_YELLOW = 60, TEMP_RED = 70, TEMP_TOP = 8;
const nr = () => `<span class="muted">${t("mon.not_reported")}</span>`;
const isNum = (v) => typeof v === "number" && Number.isFinite(v);
const fmt = (v, d = 1, unit = "") =>
  (isNum(v) ? `<span class="tnum">${v.toFixed(d)}</span>${unit ? " " + unit : ""}` : nr());
// Milliseconds as an integer string; the unit sits outside the number box.
const ms = (s) => (isNum(s) ? String(Math.round(s * 1000)) : "—");
let monShowAll = false;

// Seconds since the last WebSocket message, or null before the first one / while logged out.
const wsAge = () => (S.lastMsg == null ? null : (performance.now() - S.lastMsg) / 1000);
const wsStalled = () => { const a = wsAge(); return a != null && a > 1; };

function renderMonitor() { updateMonLink(); updateMonCtl(); updateMonStatus(); renderAlerts(); }

// A translated string split around its {arg}: [text before, text after], escaped. Lets a
// number sit in its own fixed-width box inside a sentence such as "Last message {s} s ago".
const around = (key, arg) => {
  const s = t(key), m = "{" + arg + "}", i = s.indexOf(m);
  return i < 0 ? [esc(s) + " ", ""] : [esc(s.slice(0, i)), esc(s.slice(i + m.length))];
};
// A right-aligned number box with a fixed width in digits (w4 / w5 / w8); units go outside it.
const nbox = (w, cls = "") => `<span class="mon-n w${w}${cls ? " " + cls : ""}">—</span>`;

function updateMonWs() {
  const el = $("#mon-ws"); if (!el) return;
  const a = wsAge(), v = a == null ? "—" : a.toFixed(2), n = $(".mon-n", el);
  if (n.textContent !== v) n.textContent = v;
  el.className = wsStalled() ? "bad" : "";
}

// The Link section is built once per language and source list, then only has its texts and
// classes updated: it refreshes with every observation (~20 times a second).
const MON_LINK = { key: null, rows: {} };
function buildMonLink(names) {
  const [wsA, wsB] = around("mon.last_msg", "s"), [agoA, agoB] = around("mon.ago", "age");
  const row = (n) => `<tr data-src="${esc(n)}"><td class="mon-name" title="${esc(n)}">${esc(n)}</td>
    <td class="num">${nbox(5, "age")}<span class="u">ms</span></td><td class="num">${nbox(5, "hz")}</td>
    <td class="num">${nbox(8, "seq")}</td><td class="num"><span class="lim">${nbox(5)}<span class="u">ms</span></span><span
      class="muted nolim">${t("mon.no_limit")}</span></td></tr>`;
  $("#mon-link-body").innerHTML = `<div class="kv mon-kv">
    <span>${t("mon.ws")}</span><b id="mon-ws">${wsA}${nbox(5)}${wsB}</b>
    <span>${t("mon.loop")}</span><b id="mon-loop">${nbox(5, "hz")} / ${nbox(4, "chz")}<span class="u">Hz</span></b>
    <span>${t("mon.obs")}</span><b id="mon-obs"><span class="has">${agoA}${nbox(5)}<span class="u">ms</span>${agoB}</span><span
      class="none">${nr()}</span></b>
    <span class="mon-err">${t("mon.loop_error")}</span><b class="bad wrap mon-err" id="mon-err"></b></div>
    <h4>${t("mon.sources")}</h4>${names.length ? `<div class="scroll-x"><table class="events mon-table">
      <colgroup><col><col class="c-age"><col class="c-hz"><col class="c-seq"><col class="c-lim"></colgroup>
      <thead><tr><th>${t("mon.src_name")}</th><th class="num">${t("mon.src_age")}</th>
      <th class="num">${t("mon.src_hz")}</th><th class="num">${t("mon.src_seq")}</th>
      <th class="num">${t("mon.src_limit")}</th></tr></thead>
      <tbody>${names.map(row).join("")}</tbody></table></div>` : nr()}`;
  MON_LINK.rows = {};
  for (const tr of $$("#mon-link-body tr[data-src]")) MON_LINK.rows[tr.dataset.src] = tr;
}

function updateMonLink() {
  const o = S.obs, st = S.status || {}, body = $("#mon-link-body");
  if (!o) {
    MON_LINK.key = null;
    body.innerHTML = `<div class="muted">${t("mon.no_obs")}</div>`; return;
  }
  const src = o.sources || {}, rate = st.sources || {}, lim = st.limits || {};
  const names = Object.keys(src).sort();
  const key = window.getLang() + "|" + names.join("\n");
  if (key !== MON_LINK.key || !$("#mon-ws", body)) { buildMonLink(names); MON_LINK.key = key; }
  const set = (e, v) => { if (e.textContent !== v) e.textContent = v; };
  const cls = (e, c) => { if (e.className !== c) e.className = c; };

  const hz = o.loop_hz, chz = o.control_hz, loop = $("#mon-loop", body);
  cls(loop, isNum(hz) && isNum(chz) ? (hz < chz * 0.5 ? "bad" : hz < chz * 0.8 ? "warnc" : "") : "");
  set($(".hz", loop), isNum(hz) ? hz.toFixed(1) : "—");
  set($(".chz", loop), isNum(chz) ? String(Math.round(chz)) : "—");
  const obs = $("#mon-obs", body), known = isNum(o.obs_age);
  $(".has", obs).hidden = !known; $(".none", obs).hidden = known;
  if (known) set($(".mon-n", obs), ms(o.obs_age));
  $$(".mon-err", body).forEach((e) => (e.hidden = !o.error));
  set($("#mon-err", body), o.error ? String(o.error) : "");

  const stopped = new Set((st.alerts || []).filter((a) => a.key.startsWith("stopped:")).map((a) => a.key.slice(8)));
  for (const n of names) {
    const tr = MON_LINK.rows[n]; if (!tr) continue;
    const s = src[n], r = rate[n] || {}, l = lim[n];
    cls(tr, stopped.has(n) ? "bad" : isNum(l) && isNum(s.age) && s.age > l ? "warnc" : "");
    set($(".age", tr), ms(s.age));
    set($(".hz", tr), isNum(r.hz) ? r.hz.toFixed(1) : "—");
    set($(".seq", tr), s.seq == null ? "—" : String(s.seq));
    $(".lim", tr).hidden = !isNum(l); $(".nolim", tr).hidden = isNum(l);
    if (isNum(l)) set($(".lim .mon-n", tr), ms(l));
  }
  updateMonWs();
}

function tempRows(entries) {
  return entries.map(([n, c]) => {
    const known = isNum(c);
    const cls = !known ? "" : c > TEMP_RED ? "bad" : c > TEMP_YELLOW ? "warnc" : "okc";
    const frac = known ? Math.min(Math.max((c - 20) / (TEMP_RED + 10 - 20), 0), 1) : 0;
    return `<div class="trow ${cls}"><span class="tn" title="${esc(n)}">${esc(n)}</span>
      <div class="tbar"><i style="width:${(frac * 100).toFixed(1)}%"></i></div>
      <span class="num">${known ? c.toFixed(0) + " °C" : `<span class="muted">${t("common.unknown")}</span>`}</span></div>`;
  }).join("");
}

function updateMonStatus() {
  const st = S.status;
  if (!st) { $("#mon-health-body").innerHTML = $("#mon-safety-body").innerHTML = `<div class="muted">${t("mon.waiting")}</div>`; return; }
  const NR = nr(), sep = SEP();
  // Health.
  const b = st.battery;
  const bat = b ? `<div class="kv">
    <span>${t("h.battery")}</span><b>${fmt(b.soc, 0, "%")}</b><span>${t("mon.voltage")}</span><b>${fmt(b.voltage, 1, "V")}</b>
    <span>${t("mon.current")}</span><b>${fmt(b.current, 1, "A")}</b><span>${t("mon.temperature")}</span><b>${fmt(b.temperature, 0, "°C")}</b>
    <span>${t("ov.health")}</span><b>${fmt(b.health, 0, "%")}</b><span>${t("mon.cycles")}</span><b>${isNum(b.cycles) ? b.cycles : NR}</b></div>` : NR;
  const jt = st.joint_temperature;
  let joints = NR;
  if (jt && Object.keys(jt).length) {
    const all = Object.entries(jt).sort((x, y) => (isNum(y[1]) ? y[1] : -Infinity) - (isNum(x[1]) ? x[1] : -Infinity));
    const shown = monShowAll ? all : all.slice(0, TEMP_TOP);
    joints = tempRows(shown) + (all.length > TEMP_TOP ? `<button class="btn small" id="mon-temp-all">${
      monShowAll ? t("mon.hottest_only") : t("mon.show_all", { n: all.length })}</button>` : "");
  }
  const bt = st.board_temperature;
  const boards = bt && Object.keys(bt).length
    ? tempRows(Object.entries(bt).sort((x, y) => (y[1] ?? -Infinity) - (x[1] ?? -Infinity))) : NR;
  const jf = Object.entries(st.joint_faults || {});
  $("#mon-health-body").innerHTML = `<h4>${t("mon.battery")}</h4>${bat}
    <h4>${t("mon.joint_temp")} <span class="muted">${t("mon.hottest_first")}</span></h4><div class="temps">${joints}</div>
    <h4>${t("mon.board_temp")}</h4><div class="temps">${boards}</div>
    <div class="kv mon-gap"><span>${t("h.joint_faults")}</span><b class="${jf.length ? "bad wrap" : ""}">${jf.length
      ? jf.map(([n, c]) => `${esc(n)} 0x${Number(c).toString(16).toUpperCase()}`).join(sep) : t("common.none")}</b>
    <span>${t("mon.robot_fault")}</span><b class="${st.fault ? "bad wrap" : ""}">${st.fault ? esc(st.fault) : t("common.none")}</b></div>`;
  const tb = $("#mon-temp-all");
  if (tb) tb.addEventListener("click", () => { monShowAll = !monShowAll; updateMonStatus(); });

  // Safety and control (the 20 Hz part, #mon-ctl, is filled by updateMonCtl).
  const a = st.audit, safety = st.safety || {};
  const holders = a && a.holders ? Object.entries(a.holders) : [];
  const lr = a && a.last_refusal;
  const byLease = a && a.by_lease ? Object.entries(a.by_lease) : [];
  const c = st.command;
  const clip = isNum(c && c.clip_time)
    ? c.clip_time.toFixed(1) + (isNum(c.clip_duration) ? " / " + c.clip_duration.toFixed(1) : "") : "";
  const cmd = !c ? "—" : [c.mode, c.done == null ? "" : c.done ? t("mon.done") : t("mon.in_progress"),
    c.goal ? t("mon.goal", { goal: c.goal.map((v) => (+v).toFixed(2)).join(", ") }) : "",
    clip ? t("mon.clip", { t: clip }) : ""]
    .filter(Boolean).map(esc).join(" · ");
  const sc = safety.sim_check;
  const sim = sc ? `<div class="kv">
    <span>${t("mon.checked")}</span><b>${esc(String(sc.checked ?? "—"))}</b><span>${t("mon.rejected")}</span><b class="${sc.rejected ? "warnc" : ""}">${esc(String(sc.rejected ?? "—"))}</b>
    <span>${t("mon.errors")}</span><b class="${sc.errors ? "warnc" : ""}">${esc(String(sc.errors ?? "—"))}</b><span>${t("mon.skipped")}</span><b>${esc(String(sc.skipped ?? "—"))}</b>
    <span>${t("mon.failures_in_row")}</span><b class="${sc.failures_in_row ? "bad" : ""}">${esc(String(sc.failures_in_row ?? "—"))}</b>
    <span>p99</span><b>${isNum(sc.p99_ms) ? sc.p99_ms.toFixed(1) + " ms" : "—"}</b>
    <span>${t("mon.ee_mismatch")}</span><b>${esc(String(sc.ee_mismatch ?? "—"))}</b>
    <span>${t("mon.ee_error")}</span><b>${isNum(sc.ee_error_m) ? (sc.ee_error_m * 1000).toFixed(1) + " mm" : "—"}</b>
    <span>${t("mon.last_reason")}</span><b class="wrap">${sc.last_reason ? esc(sc.last_reason) : "—"}</b></div>`
    : `<span class="muted">${t("mon.no_sim_check")}</span>`;
  $("#mon-safety-body").innerHTML = `<div class="mon-cols">
    <div><div class="kv" id="mon-ctl"></div><div class="kv">
      <span>${t("mon.holders")}</span><b class="wrap">${!a ? NR : holders.length
        ? holders.map(([p, n]) => `${esc(n)} <span class="muted">${p ? esc(p) : t("mon.whole_body")}</span>`).join(sep)
        : a.holder ? esc(a.holder) : t("common.none")}</b>
      <span>${t("nav.skills")}</span><b>${st.skill_running == null ? NR : st.skill_running ? t("mon.skill_running") : t("mon.skill_idle")}</b>
      <span>${t("mon.command")}</span><b class="wrap">${cmd}</b></div></div>
    <div><h4>${t("mon.arbiter")}</h4>${a ? `<div class="kv">
      <span>${t("mon.accepted")}</span><b>${esc(String(a.accepted ?? "—"))}</b><span>${t("mon.rejected")}</span><b class="${a.refused ? "warnc" : ""}">${esc(String(a.refused ?? "—"))}</b>
      <span>${t("mon.last_refusal")}</span><b class="wrap">${lr ? `${esc(lr.lease || t("log.direct"))} ${esc(lr.call || "")} "${esc(lr.reason || "")}"` : "—"}</b>
      ${byLease.length ? `<span>${t("mon.by_lease")}</span><b class="wrap">${byLease.map(([n, v]) =>
        `${esc(n)} <span class="muted">${Object.entries(v).map(([k, x]) => `${esc(k)} ${esc(String(x))}`).join(" ")}</span>`).join("<br>")}</b>` : ""}
      </div>` : NR}</div>
    <div><h4>${t("mon.sim_check")}</h4>${sim}</div></div>`;
  updateMonCtl();
  updateMonObsExtra();
  // Vendor data.
  const ex = st.extra;
  $("#mon-extra").textContent = ex && Object.keys(ex).length ? JSON.stringify(ex, null, 2) : t("mon.not_reported");
}

// Observation.extra (numbers and small arrays the robot reports each tick, e.g. Beni's
// head_angular_velocity), labelled by key; hidden for a robot that reports none.
function updateMonObsExtra() {
  const box = $("#mon-obs-extra"); if (!box) return;
  const ex = (S.obs && S.obs.extra) || {}, keys = Object.keys(ex).sort();
  box.hidden = !keys.length;
  if (!keys.length) return;
  const fmt = (v) => (v == null ? "—" : typeof v === "boolean" ? String(v) : signed(+v, 3));
  $("#mon-obs-extra-body").innerHTML = `<div class="kv">${keys.map((k) => {
    const v = ex[k];
    return `<span>${esc(k)}</span><b class="wrap mono">${Array.isArray(v) ? v.map(fmt).join(" ") : fmt(v)}</b>`;
  }).join("")}</div>`;
}

function updateMonCtl() {
  const el = $("#mon-ctl"); if (!el) return;
  const o = S.obs || {}, s = S.session;
  const ctl = s && s.mode === "view" ? t("ctl.view") : o.control ? t("lease.held")
    : o.lease_note ? t("ctl.taken_note", { note: esc(o.lease_note) }) : t("lease.none");
  el.innerHTML = `<span>${t("estop.label")}</span><b class="${o.estopped ? "bad" : ""}">${o.estopped ? t("veil.title") : t("common.no")}</b>
    <span>${t("lease.short")}</span><b class="wrap ${!o.control && o.lease_note ? "warnc" : ""}">${ctl}</b>`;
}

// Alert bar (monitor page) and the alert count (status bar, monitor tab).
function renderAlerts() {
  const list = (S.session && S.status && S.status.alerts) || [];
  const red = list.filter((a) => a.level === "red"), yellow = list.filter((a) => a.level !== "red");
  const stall = wsStalled();
  const nRed = red.length + (stall ? 1 : 0), n = nRed + yellow.length;
  const sb = $("#sb-alerts");
  sb.classList.toggle("show", !!S.session && n > 0);
  sb.classList.toggle("red", nRed > 0);
  sb.innerHTML = `<span class="adot"></span>${n}`;
  sb.title = t("sb.alerts_count", { red: nRed, yellow: yellow.length });
  const nav = $('.sidenav a[data-page="info"]');
  if (n && S.session) { nav.dataset.alerts = n; nav.classList.toggle("alert-red", nRed > 0); }
  else { delete nav.dataset.alerts; nav.classList.remove("alert-red"); }
  if (S.page !== "info") return;
  const line = (a) => `<a class="al ${a.level === "red" ? "red" : "yellow"}" data-section="${esc(a.section || "")}">
    <span class="adot"></span>${esc(alertText(a))}</a>`;
  const lines = (stall ? `<a class="al red" data-section="link"><span class="adot"></span>${t("ws.stalled", { s: wsAge().toFixed(1) })}</a>` : "")
    + [...red, ...yellow].map(line).join("");
  const box = $("#mon-alerts");
  box.classList.toggle("ok", !n); box.classList.toggle("red", nRed > 0);
  box.innerHTML = n ? `<div class="al-counts"><span class="al red"><span class="adot"></span>${t("mon.red", { n: nRed })}</span>
    <span class="al yellow"><span class="adot"></span>${t("mon.yellow", { n: yellow.length })}</span></div><div class="al-list">${lines}</div>`
    : `<span class="al green"><span class="adot"></span>${t("common.ok")}</span>`;
  $$("a[data-section]", box).forEach((el) => el.addEventListener("click", () => {
    const sec = $("#mon-" + el.dataset.section); if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
}
$("#sb-alerts").addEventListener("click", () => go("info"));

// Client watchdog: the server pushes at 20 Hz, so > 1 s without a message means the data stopped.
setInterval(() => {
  const stall = wsStalled();
  $("#sb-stall").textContent = stall ? t("ws.stalled", { s: wsAge().toFixed(1) }) : "";
  if (stall !== S.stalled || stall) {
    S.stalled = stall;
    document.body.classList.toggle("ws-stall", stall);
    renderAlerts();
  }
  if (S.page === "info") updateMonWs();
}, 250);

// ------------------------------------------------------------------ live stream

function updateChrome() {
  const o = S.obs, s = S.session;
  const held = !!(o && o.control);
  $("#btn-claim").classList.toggle("held", held);
  const taken = !held && !!(o && o.lease_note);
  $("#btn-claim").classList.toggle("taken", taken);
  $("#lease-text").textContent = held ? t("lease.held") : taken ? t("lease.taken") : t("lease.none");
  $("#btn-claim").setAttribute("aria-checked", held ? "true" : "false");
  $("#btn-claim").title = held ? t("lease.click_release") : t("lease.click_claim");
  $$("[data-control]").forEach((el) => (el.disabled = !held || (o && o.estopped)));
  const walking = !!(s && s.walking);
  $("#jt-hint").textContent = !s ? "" : s.mode === "view" ? t("jt.hint_view")
    : walking ? (s.direct_joints.length ? t("jt.hint_wbc_free", { n: s.direct_joints.length, speed: s.max_speed })
      : t("jt.hint_wbc"))
    : held ? t("jt.hint_held", { speed: s.max_speed }) : t("jt.hint_none");
  $("#walk").hidden = !walking || s.mode === "view";
  // Under whole-body control only the free joints (direct_joints) take slider targets.
  if (walking) {
    const free = new Set(s.direct_joints);
    $$(".jrow").forEach((r) => {
      const rng = $("input", r); const own = !free.has(r.dataset.name);
      r.classList.toggle("wbc-owned", own);
      if (own) rng.disabled = true;
    });
    $("#btn-zero").disabled = true;
    // A direction the robot does not walk (a 0 limit, e.g. EngineAI's no backward step).
    $$("[data-walk]").forEach((b) => {
      const [axis, sign] = WALK_KEYS[b.dataset.walk], [lo, hi] = s.velocity_limits[axis];
      const off = (sign > 0 ? hi : -lo) <= 0;
      if (off) b.disabled = true;
      b.title = off ? t("walk.cannot") : t(b.dataset.i18nTitle);
    });
  }
  $("#walk-v").textContent = o && o.velocity ? o.velocity.map((x) => signed(x, 2)).join(" ") : "—";
  document.body.classList.toggle("estopped", !!(o && o.estopped));
  $("#estop-veil").classList.toggle("show", !!(o && o.estopped));
  $("#sb-conn").textContent = "● " + (s ? cfgName(s) : t("top.not_connected"));
  $("#sb-hz").textContent = o && o.loop_hz ? t("sb.loop", { hz: o.loop_hz }) : "";
  $("#sb-lat").textContent = o && isNum(o.obs_age) ? t("sb.obs_age", { ms: Math.round(o.obs_age * 1000) }) : "";
  $("#sb-error").textContent = o && o.error ? o.error : "";
  $("#sb-error").title = o && o.error ? o.error : "";
  document.body.classList.toggle("has-error", !!(o && o.error));
}

let ws = null;
function connectStream() {
  if (ws && ws.readyState <= 1) return;  // already open or opening (after a second login)
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/stream`);
  // Back after being down (the server restarted): ask for the 3D model again.
  ws.onopen = () => { if (S.wsDown && S.session) refetchModel3d(); };
  ws.onmessage = (m) => {
    S.lastMsg = performance.now(); S.wsDown = false;
    const d = JSON.parse(m.data);
    if (d.type === "idle") {
      // A page that needs no robot (Data) stays open; the others go back to the picker.
      if (S.session) { S.session = null; onSession(); go(NO_ROBOT_PAGES.includes(S.page) ? S.page : "connect"); }
      return;
    }
    if (d.type === "status") {
      S.status = d; S.events.push(...d.events); if (S.events.length > 1000) S.events.splice(0, S.events.length - 1000);
      updateHealth(); if (S.page === "log") updateLog();
      if (S.page === "info") updateMonStatus();
      renderAlerts();
      return;
    }
    S.obs = d; updateChrome();
    if (S.page === "overview") updateOverview();
    if (S.page === "info") { updateMonLink(); updateMonCtl(); updateMonObsExtra(); }
    // Joints updates on its own page, or when its UI is shown on the home stage.
    if (S.page === "joints" || S.page === "overview") updateJoints();
  };
  ws.onclose = (e) => {
    if (e.code === 4401) { S.lastMsg = null; showLogin(); return; }  // logged out: the login form starts it again
    S.wsDown = true;
    $("#sb-conn").textContent = "● " + t("sb.reconnecting"); setTimeout(connectStream, 1000);
  };
}

// ------------------------------------------------------------------ accounts

let loginTab = "login", firstAccount = false;
function showLogin() {
  document.body.classList.add("need-login");
  setLoginTab(firstAccount ? "register" : loginTab);
}
function setLoginTab(tab) {
  loginTab = tab;
  $$("#login-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
  const reg = tab === "register";
  $("#login").classList.toggle("first", reg && firstAccount);
  $("#login-submit").textContent = reg ? t("login.register") : t("login.login");
  $("#login-password").autocomplete = reg ? "new-password" : "current-password";
  loginHint = [!reg ? "login.hint_login" : firstAccount ? "login.hint_first" : "login.hint_register"];
  loginErr = null;
  renderLoginText();
}
// The login hint and error are kept as keys / errors so a language switch can redraw them.
let loginHint = ["login.hint_login"], loginErr = null;
function renderLoginText() {
  $("#login-hint").textContent = t(loginHint[0], loginHint[1]);
  $("#login-err").textContent = loginErr ? errText(loginErr) : "";
}
$$("#login-tabs button").forEach((b) => b.addEventListener("click", () => setLoginTab(b.dataset.tab)));
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = $("#login-name").value.trim(), password = $("#login-password").value;
  const btn = $("#login-submit");
  btn.disabled = true; loginErr = null; renderLoginText();
  try {
    if (loginTab === "register") {
      const u = await api("/api/auth/register",
        { method: "POST", body: { name, password, setup_code: $("#login-setup").value.trim() } });
      if (!u.approved) {
        firstAccount = false; setLoginTab("login");
        loginHint = ["login.registered", { name: u.name }]; renderLoginText();
        return;
      }
      firstAccount = false;
    }
    S.user = await api("/api/auth/login", { method: "POST", body: { name, password } });
    $("#login-password").value = "";
    document.body.classList.remove("need-login");
    onUser();
    await enter();
  } catch (err) {
    loginErr = err; renderLoginText();
  } finally { btn.disabled = false; }
});

function onUser() {
  const u = S.user;
  document.body.classList.toggle("admin", !!(u && u.admin));
  $("#user-name").textContent = u ? u.name : "";
  $("#account-name").textContent = u ? u.name + (u.admin ? t("users.admin_suffix") : "") : "";
}
async function logout() {
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  location.reload();
}
const closeUserMenu = () => $("#user-wrap").classList.remove("open");
$("#btn-user").addEventListener("click", (e) => { e.stopPropagation(); $("#user-wrap").classList.toggle("open"); });
document.addEventListener("click", (e) => { if (!e.target.closest("#user-wrap")) closeUserMenu(); });
$("#mi-users").addEventListener("click", () => { closeUserMenu(); go("users"); });
$("#mi-logout").addEventListener("click", () => { closeUserMenu(); logout(); });
$("#btn-users2").addEventListener("click", () => go("users"));
$("#btn-logout2").addEventListener("click", logout);

const esc = (t) => String(t).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
async function loadUsers() {
  let list;
  try { list = await api("/api/auth/users"); } catch (e) { toast(errText(e), true); return; }
  S.users = list; renderUsers();
}
function renderUsers() {
  const list = S.users || [];
  $("#users").innerHTML = list.map((u) => `<tr>
    <td><b>${esc(u.name)}</b></td><td>${u.admin ? t("users.admin") : t("users.user")}</td>
    <td>${u.approved ? t("users.approved") : `<span class="tag-wait">${t("users.waiting")}</span>`}</td>
    <td class="col-time">${new Date(u.created * 1000).toLocaleString(locale())}</td>
    <td><div class="users-actions">
      ${u.approved ? "" : `<button class="btn small primary" data-approve="${esc(u.name)}">${t("users.approve")}</button>`}
      ${u.name === S.user.name ? "" : `<button class="btn small" data-remove="${esc(u.name)}">${t("users.remove")}</button>`}
    </div></td></tr>`).join("");
  $$("[data-approve]").forEach((b) => b.addEventListener("click", async () => {
    await act(`/api/auth/users/${encodeURIComponent(b.dataset.approve)}/approve`, {}, t("toast.approved"));
    loadUsers();
  }));
  $$("[data-remove]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(t("users.confirm_remove", { name: b.dataset.remove }))) return;
    try { await api(`/api/auth/users/${encodeURIComponent(b.dataset.remove)}`, { method: "DELETE" }); }
    catch (e) { toast(errText(e), true); return; }
    toast(t("toast.removed")); loadUsers();
  }));
}

// ------------------------------------------------------------------ data (recorded datasets)

// Works without a robot. GET /api/datasets: {configured, viz, datasets: [{name, frames, fps,
// robot_type, task, episodes, qc: {counts, episodes}}]}.
const QC_KEYS = { PASS: "qc.pass", FAIL: "qc.fail", UNREVIEWED: "qc.unreviewed" };
const DATA = { list: null, configured: true, viz: false, open: null, error: null };

async function fetchDatasets() {
  return api("/api/datasets");
}

// One row per dataset into tbody; a click on a loadable row calls onPick(dataset).
// Shared by the pages that list recordings (the Data page; a replay page later).
function renderDatasetRows(tbody, list, { selected = null, onPick = null } = {}) {
  tbody.innerHTML = list.map((d, i) => {
    if (d.error) {
      return `<tr class="ds-bad"><td><b>${esc(d.name)}</b></td><td colspan="3">
        <span class="tag bad">${t("data.cant_read")}</span></td></tr>`;
    }
    const secs = d.frames != null && d.fps ? (d.frames / d.fps).toFixed(1) : null;
    const qc = Object.entries((d.qc && d.qc.counts) || {}).filter(([, n]) => n > 0)
      .map(([v, n]) => `<span class="qc qc-${v.toLowerCase()}">${t(QC_KEYS[v] || "qc.unreviewed")}`
        + `${d.episodes > 1 ? " ×" + n : ""}</span>`).join(" ");
    return `<tr data-ds="${i}" class="${d.name === selected ? "on" : ""}">
      <td><b>${esc(d.name)}</b>${d.task ? `<div class="muted">${esc(d.task)}</div>` : ""}</td>
      <td>${esc(d.robot_type || "—")}</td>
      <td class="num">${d.frames != null ? esc(d.frames) : "—"}${secs ? `<div class="muted">${secs} s · ${esc(d.fps)} fps</div>` : ""}</td>
      <td>${qc || "—"}</td></tr>`;
  }).join("");
  if (onPick) {
    $$("tr[data-ds]", tbody).forEach((tr) => tr.addEventListener("click", () => onPick(list[+tr.dataset.ds])));
  }
}

async function loadDatasets() {
  try {
    const r = await fetchDatasets();
    Object.assign(DATA, { list: r.datasets, configured: r.configured, viz: r.viz, error: null });
  } catch (e) {
    DATA.error = e;
  }
  // The newest recording opens by itself the first time the page is shown.
  if (!DATA.open && DATA.viz && DATA.list) {
    const first = DATA.list.find((d) => !d.error);
    if (first) DATA.open = first.name;
  }
  renderDatasets();
}

const vizUrl = (name) => `/viz/local/${encodeURIComponent(name)}/episode_0?__theme=${window.getTheme()}`;

function renderDatasets() {
  const list = DATA.list || [];
  $("#data-count").textContent = DATA.list ? t("data.count", { n: list.length }) : "";
  renderDatasetRows($("#datasets"), list, { selected: DATA.open, onPick: (d) => openDataset(d.name) });
  const empty = $("#data-empty");
  empty.textContent = DATA.error ? errText(DATA.error)
    : !DATA.configured ? t("data.no_root") : !list.length ? t("data.none") : "";
  empty.hidden = !empty.textContent;
  const frame = $("#data-frame"), note = $("#data-frame-empty");
  const url = DATA.open && DATA.viz ? vizUrl(DATA.open) : null;
  $(".data-view").classList.toggle("off", !url);
  $("#data-open-name").textContent = DATA.open || "";
  $("#data-newtab").href = url || "#";
  note.textContent = !DATA.viz ? t("data.no_viz") : !url ? t("data.pick") : "";
  note.hidden = !note.textContent;
  // Load only on a change: setting the same src again would reload the visualizer.
  const want = url ? url.replace(/\?.*$/, "") : "";
  if (frame.dataset.ds !== want) {
    frame.dataset.ds = want;
    if (url) frame.src = url; else frame.removeAttribute("src");
  }
}

function openDataset(name) {
  DATA.open = name;
  renderDatasets();
}
$("#btn-data-reload").addEventListener("click", loadDatasets);

// The visualizer is same-origin: follow hiApp's theme without reloading it.
function themeDataFrame() {
  try {
    const doc = $("#data-frame").contentDocument;
    if (doc && doc.documentElement) doc.documentElement.classList.toggle("dark", window.getTheme() === "dark");
  } catch (e) { /* not loaded yet */ }
}

// ------------------------------------------------------------------ language and theme switches

// Redraw everything built at render time; static markup is refilled by applyI18n.
function onLang() {
  applyI18n(); renderToggles();
  if (S.configs.length) renderConfigs();
  onSessionText(); onUser(); updateChrome(); updateHealth();
  if (S.wsDown) $("#sb-conn").textContent = "● " + t("sb.reconnecting");
  if (S.session) {
    renderOverview(true); updateOverview();
    if (M3.viewer) M3.viewer.label();
    sync3d();  // the 3D view's message, if it shows one
    // Skill cards keep the parameters typed into them: only their texts change.
    if (!S.session.skills.length) renderSkills();
    $$("#skills [data-req]").forEach((el) => (el.textContent = t("skill.requires", { req: el.dataset.req })));
    $$("#skills [data-dur]").forEach((el) => (el.textContent = t("skill.duration", { s: el.dataset.dur })));
    $$("#skills .out").forEach((el) => {
      if (el.dataset.running) el.textContent = t("skill.running");
      else if (skillErr.has(el)) el.textContent = errText(skillErr.get(el));
    });
  }
  if (S.page === "log") updateLog();
  if (S.page === "motion") renderMotion();
  if (S.page === "info") renderMonitor(); else renderAlerts();
  if (S.page === "users" && S.users) renderUsers();
  if (DATA.list || DATA.error) renderDatasets();
  if (document.body.classList.contains("need-login")) {
    $("#login-submit").textContent = loginTab === "register" ? t("login.register") : t("login.login");
    renderLoginText();
  }
}
// The parts of onSession() that are text, without its side effects (rebuilding joints, history).
function onSessionText() {
  const s = S.session;
  $("#robot-name").textContent = s ? cfgName(s) : t("top.not_connected");
  $("#mode-tag").textContent = s ? t("mode." + s.mode) : "";
  const d = $("#btn-disconnect2"); if (d) d.textContent = t("connect.disconnect_short");
  const m = $("#connect-current .mode-tag"); if (m && s) m.textContent = t("mode." + s.mode);
  if (S.selJoint == null) $("#chart-name").textContent = t("jt.pick");
}
window.addEventListener("hiapp:lang", onLang);
window.addEventListener("hiapp:theme", () => {
  renderToggles(); if (S.page === "joints" || S.page === "overview") drawChart();
  themeDataFrame();
});
onLang();

// ------------------------------------------------------------------ start

async function enter() {
  await loadConfigs();
  const s = await api("/api/session");
  const want = location.hash.slice(1);
  if (s.connected) { S.session = s; onSession(); go(want || "overview"); }
  else { onSession(); go(NO_ROBOT_PAGES.includes(want) ? want : "connect"); }
  S.started = true;  // hashchange routes from here on (before, the login page is up)
  connectStream();
}

(async function start() {
  // Old links carried ?token=; logins replaced it, so drop it from the address bar.
  const q = new URLSearchParams(location.search);
  if (q.has("token")) {
    q.delete("token");
    history.replaceState(null, "", location.pathname + (q.size ? "?" + q : "") + location.hash);
  }
  const me = await api("/api/auth/me");
  document.body.classList.toggle("accounts", me.required);
  if (me.required && !me.user) { firstAccount = !!me.first; showLogin(); return; }
  S.user = me.user; onUser();
  await enter();
})();
