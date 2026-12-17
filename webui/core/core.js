/* Core: API calls, helpers, resumable uploads, drop zone, job follower
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
/* AI Fake Data Detection - Team Phoenix: browser client of the REST API (no frameworks, no build step).
   Every action calls the documented API under /api/v1 with the login token. */
"use strict";
let refreshBusy = null;
const API = "/api/v1";
const S = { token: sessionStorage.getItem("aivd_token"), user: null, info: null, timers: [] };
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (x, d = 3) => (x === null || x === undefined || x === "" || Number.isNaN(+x)) ? "–" : (+x).toFixed(d);
const pct = (x) => (x === null || x === undefined) ? "–" : (100 * x).toFixed(1) + "%";
const mb = (b) => b >= 1e9 ? (b / 1e9).toFixed(2) + " GB" : (b / 1e6).toFixed(1) + " MB";
const TYPES = [["auto", "Auto-detect"], ["video", "Video"], ["image", "Image"], ["audio", "Audio"], ["text", "Text"]];
const FORMATS = [["pdf", "PDF"], ["docx", "Word"], ["pptx", "PowerPoint"], ["xlsx", "Excel"], ["csv", "CSV"]];
const VCLASS = { "Likely AI-generated": "bad", "Uncertain": "warn", "Likely real": "ok" };
const STATUS = { succeeded: "ok", failed: "bad", cancelled: "", running: "info", queued: "warn", ready: "ok", generating: "info" };

/* ------------------------------------------------------------------ API helpers */
const _inflight = new Map(), _cache = new Map();          // identical GETs at the same moment share one request; short memory
const NOCACHE = /^\/(jobs|uploads|auth)/;
async function api(path, opts = {}) {
  const get = (opts.method || "GET") === "GET" && !opts.raw;
  if (!get) _cache.clear();                                  // anything that changes data forgets the memory
  else {
    const hit = _cache.get(path);
    if (hit && Date.now() - hit.t < 2500) return structuredClone(hit.v);
    if (_inflight.has(path)) return _inflight.get(path).then((v) => structuredClone(v));
    const p = apiCall(path, opts).then((v) => { if (!NOCACHE.test(path)) _cache.set(path, { t: Date.now(), v }); return v; }).finally(() => _inflight.delete(path));
    _inflight.set(path, p);
    return p.then((v) => structuredClone(v));
  }
  return apiCall(path, opts);
}
async function apiCall(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (S.token) headers.Authorization = "Bearer " + S.token;
  let body = opts.body;
  if (body && !(body instanceof FormData) && !(body instanceof Blob) && typeof body !== "string") {
    headers["Content-Type"] = "application/json"; body = JSON.stringify(body);
  }
  let r;
  for (let attempt = 0; ; attempt++) {           // "too many requests": wait as the server asks, then try again
    try { r = await fetch(API + path, { method: opts.method || "GET", headers, body }); }
    catch { throw new Error("Cannot reach the server. Check that the app is still running and your connection is working, then try again."); }
    if (r.status !== 429 || attempt >= 3) break;
    await new Promise((res) => setTimeout(res, 1000 * Math.min(15, +r.headers.get("Retry-After") || 2)));
  }
  if (r.status === 401 && path !== "/auth/login") { logout(false); throw new Error("Your session has ended. Please sign in again."); }
  if (opts.raw) { if (!r.ok) throw await apiError(r); return r; }
  if (!r.ok) throw await apiError(r);
  return r.status === 204 ? null : r.json();
}
async function errText(r) {
  try { const j = await r.json(); return Array.isArray(j.detail) ? j.detail.map((d) => d.msg).join("; ") : (j.detail || r.statusText); }
  catch { return r.statusText || ("The server answered with an error (" + r.status + ")"); }
}
/* An error that keeps the HTTP status, so a screen can word it ("not allowed", "not found"...) */
async function apiError(r) {
  const e = new Error(await errText(r)); e.status = r.status;
  if (r.status === 403 && !/role|admin|permission|password|switched off/i.test(e.message)) e.message = "Not allowed: " + e.message;
  if (r.status >= 500 && /^(Internal Server Error|The server answered)/.test(e.message)) e.message = "Something went wrong on the server. Try again; if it keeps happening, check the server log.";
  return e;
}
async function blobUrl(url) {
  const r = await fetch(url, { headers: { Authorization: "Bearer " + S.token } });
  if (!r.ok) throw new Error(await errText(r));
  return URL.createObjectURL(await r.blob());
}
async function download(url, name) {
  try {
    const u = await blobUrl(url); const a = document.createElement("a");
    a.href = u; a.download = name || url.split("/").pop(); document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(u), 4000); toast(`Downloaded ${a.download}`, "ok");
  } catch (e) { toast(e.message, "bad"); }
}
function toast(msg, kind = "") {
  const t = document.createElement("div"); t.className = "toast " + kind; t.setAttribute("role", kind === "bad" ? "alert" : "status");
  const ic = { ok: "✓", bad: "!", warn: "!" }[kind] || "i";
  t.innerHTML = `<span class="toast-ic">${ic}</span><span class="toast-tx"></span><button type="button" class="toast-x" aria-label="Dismiss">×</button>`;
  $(".toast-tx", t).textContent = msg; $(".toast-x", t).onclick = () => t.remove();
  const box = $("#toasts"); while (box.children.length >= 4) box.firstChild.remove();       // never a wall of messages
  box.append(t); setTimeout(() => t.remove(), kind === "bad" || kind === "warn" ? 9000 : 4000);
}
function modal(html, onReady) {
  $("#modal-body").innerHTML = html; $("#modal").classList.remove("hidden");
  $$("[data-close]", $("#modal")).forEach((b) => b.onclick = closeModal);
  if (typeof applyPerms === "function") applyPerms($("#modal-body"));
  if (onReady) onReady($("#modal-body"));
}
function closeModal() { delete $("#modal").dataset.locked; $("#modal").classList.add("hidden"); $("#modal-body").innerHTML = ""; }
/* guard(fn): the click handler every button uses. While it works the button shows a spinner and ignores further clicks
   (no double submissions); when it fails the person is told why, in words. */
const guard = (fn) => { const born = S.routeId;    // a page you already left can no longer find its boxes: say nothing then
  return async (...a) => {
    const ev = a[0], btn = ev && ev.currentTarget instanceof HTMLElement ? ev.currentTarget : (ev && ev.target && ev.target.closest ? ev.target.closest("button") : null);
    if (btn && btn.dataset.busy) return;
    if (btn && btn.tagName === "BUTTON") { btn.dataset.busy = "1"; btn.classList.add("busy"); btn.setAttribute("aria-busy", "true"); }
    try { await fn(...a); } catch (e) {
      if (e instanceof TypeError && born !== S.routeId && /of null|of undefined/.test(e.message)) { console.warn("ignored (page left):", e.message); return; }
      toast(e.message || "That did not work. Please try again.", "bad");
    } finally { if (btn && btn.dataset.busy) { delete btn.dataset.busy; btn.classList.remove("busy"); btn.removeAttribute("aria-busy"); } }
  }; };
window.addEventListener("unhandledrejection", (e) => { const m = e.reason && e.reason.message; if (m && !/of null|of undefined/.test(m) && S.user) { toast(m, "bad"); e.preventDefault(); } });
const gone = (mine) => mine !== S.routeId;       // true once the user has moved to another page
const isAdmin = () => S.user && S.user.role === "admin";
const opts = (list, sel) => list.map(([v, l]) => `<option value="${esc(v)}" ${v === sel ? "selected" : ""}>${esc(l)}</option>`).join("");
const chips = (name, list, checked) => `<div class="chips">${list.map(([v, l]) =>
  `<label class="chip"><input type="checkbox" name="${name}" value="${v}" ${checked.includes(v) ? "checked" : ""}><span>${l}</span></label>`).join("")}</div>`;
const checkedVals = (el, name) => $$(`input[name="${name}"]:checked`, el).map((i) => i.value);
const seg = (name, list, sel) => `<div class="seg">${list.map(([v, l], i) =>
  `<input type="radio" id="${name}-${i}" name="${name}" value="${v}" ${v === sel ? "checked" : ""}><label for="${name}-${i}">${l}</label>`).join("")}</div>`;
const pill = (text, kind) => `<span class="pill ${kind || ""}">${esc(text)}</span>`;
const verdictPill = (v) => pill(v, VCLASS[v]);
const VORDER = ["Likely AI-generated", "Uncertain", "Likely real"];
/* verdict counts as an aligned list (pill, number) and the number to sort that cell by (how many are AI) */
const verdictList = (vc) => { const ks = VORDER.filter((k) => vc && vc[k]); return ks.length ? `<div class="vlist">${ks.map((k) => `${verdictPill(k)}<b class="vn">${vc[k]}</b>`).join("")}</div>` : "–"; };
const aiCount = (vc) => (vc && vc["Likely AI-generated"]) || 0;
const prefFormats = () => JSON.parse(localStorage.getItem("aivd_formats") || "null") || (S.info?.report_formats || ["pdf", "docx", "xlsx", "csv"]);

/* ------------------------------------------------------------------ resumable chunked upload (up to 20 GB) */
async function uploadFile(file, target, onProgress) {
  const key = `aivd_up_${target.target}_${target.task || target.project_id}_${file.name}_${file.size}_${file.lastModified}`;
  let up = null;
  const saved = localStorage.getItem(key);
  if (saved) { try { up = await api(`/uploads/${saved}`); if (up.status !== "uploading") up = null; } catch { up = null; } }
  if (!up) {
    up = await api("/uploads", { method: "POST", body: { filename: file.name, size: file.size, ...target } });
    localStorage.setItem(key, up.id);
  }
  // first pass: every chunk not received yet; then ask the server what is still missing (resume / retries)
  let missing = [];
  if (up.received_chunks) { const st = await api(`/uploads/${up.id}`); missing = st.missing_chunks; }
  else { for (let i = 0; i < up.total_chunks; i++) missing.push(i); }
  let done = up.received_chunks || 0;
  const send = async (i) => {
    const blob = file.slice(i * up.chunk_size, Math.min(file.size, (i + 1) * up.chunk_size));
    let waits = 0;
    for (let attempt = 1; attempt <= 4; attempt++) {
      try {
        const r = await fetch(`${API}/uploads/${up.id}/chunks/${i}`, { method: "PUT", body: blob,
          headers: { Authorization: "Bearer " + S.token, "Content-Type": "application/octet-stream" } });
        if (r.status === 429 && waits++ < 20) { await new Promise((res) => setTimeout(res, 1000 * Math.min(15, +r.headers.get("Retry-After") || 2))); attempt--; continue; }
        if (!r.ok) throw new Error(await errText(r));
        done++; onProgress && onProgress(Math.min(1, done / up.total_chunks)); return;
      } catch (e) { if (attempt === 4) throw e; await new Promise((res) => setTimeout(res, 1000 * attempt)); }
    }
  };
  for (let round = 0; round < 50 && missing.length; round++) {
    const queue = [...missing];
    await Promise.all(Array.from({ length: Math.min(3, queue.length) }, async () => { while (queue.length) await send(queue.shift()); }));
    const st = await api(`/uploads/${up.id}`);
    missing = st.missing_chunks; done = st.received_chunks;
  }
  const res = await api(`/uploads/${up.id}/complete?sort_now=${target.sort_now === false ? "false" : "true"}&background=true${target.max_per_class ? "&max_per_class=" + target.max_per_class : ""}`, { method: "POST" });
  localStorage.removeItem(key);
  return res;
}

/* drop zone: files, a folder or ZIPs; calls uploadFile for each with a progress row */
function dropZone(el, target, onDone, accept = "", confirm = null) {
  el.innerHTML = `<div class="drop"><div><b>Drop files, ZIPs or a folder here</b></div>
    <div class="small">Up to ${S.info?.uploads?.max_upload_gb || 20} GB per file · uploads resume if the connection drops</div>
    <div class="row"><label class="btn sm">Choose files<input type="file" multiple hidden accept="${accept}"></label>
    <label class="btn sm">Choose a folder<input type="file" webkitdirectory multiple hidden></label></div></div>
    <div class="uploads"></div>`;
  const drop = $(".drop", el), list = $(".uploads", el);
  const run = async (files) => {
    files = files.filter((f) => f.size > 0 && !f.name.startsWith("."));
    if (!files.length) return;
    let cap = null;
    if (confirm) { files = await confirm(files); if (!files || !files.length) return; cap = files.maxPerClass || null; }
    let ok = 0, failed = 0, sortJob = null;
    const many = files.length > 40;               // many files: one summary row instead of a row per file (keeps the page fast)
    let sum = null;
    if (many) { sum = document.createElement("div"); sum.className = "up-item";
      sum.innerHTML = `<span>${files.length} files <span class="muted">${mb(files.reduce((x, f) => x + f.size, 0))}</span></span><div class="bar"><i style="width:0"></i></div><span class="small">0 of ${files.length}</span>`;
      list.prepend(sum); }
    const tick = () => { if (!sum) return; $("i", sum).style.width = (100 * (ok + failed) / files.length).toFixed(1) + "%";
      $(".small", sum).textContent = `${ok} of ${files.length}${failed ? ` · ${failed} failed` : ""}`; };
    const one = async (f, n) => {
      const rel = (f.webkitRelativePath || f._rel || "").split("/").slice(0, -1).join("/");
      let row = null;
      if (!many) { row = document.createElement("div"); row.className = "up-item";
        row.innerHTML = `<span>${esc((rel ? rel + "/" : "") + f.name)} <span class="muted">${mb(f.size)}</span></span><div class="bar"><i style="width:0"></i></div><span class="small">0%</span>`;
        list.prepend(row); }
      try {
        const tg = typeof target === "function" ? await target() : target;
        const res = await uploadFile(f, { ...tg, relative_path: rel || null, sort_now: n === files.length - 1, max_per_class: cap }, (p) => {
          if (row) { $("i", row).style.width = (100 * p).toFixed(1) + "%"; $(".small", row).textContent = (100 * p).toFixed(0) + "%"; } });
        if (row) $(".small", row).innerHTML = pill("done", "ok");
        ok++;
        if (res?.result?.sort_job) sortJob = res.result.sort_job;
      } catch (e) { failed++; if (row) $(".small", row).innerHTML = pill("failed", "bad");
        if (failed <= 3) toast(`${f.name}: ${e.message}`, "bad"); }
      tick();
    };
    // all files but the last are sent a few at a time; the last one goes alone at the end and starts the sorting
    const rest = files.slice(0, -1).map((f, n) => [f, n]);
    await Promise.all(Array.from({ length: Math.min(4, rest.length) }, async () => { while (rest.length) { const [f, n] = rest.shift(); await one(f, n); } }));
    await one(files[files.length - 1], files.length - 1);
    toast(`${ok} of ${files.length} files uploaded`, ok === files.length ? "ok" : "bad");
    if (sortJob) {            // the server now unpacks ZIPs and labels the files; show its progress here
      const box = document.createElement("div"); box.className = "card"; box.style.marginTop = "10px";
      box.innerHTML = `<b>Unpacking and labelling on the server</b><div class="small muted">ZIPs are extracted automatically; labels come from folder names, a labels file, file names or the ZIP name${cap ? `; keeping at most ${cap} files per class` : ""}.</div><div class="jobbox"></div>`;
      el.appendChild(box);
      return followJob(sortJob, $(".jobbox", box), () => onDone && onDone());
    }
    onDone && onDone();
  };
  $$("input[type=file]", el).forEach((i) => i.onchange = () => run([...i.files]));
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = async (e) => {
    e.preventDefault(); drop.classList.remove("over");
    const items = [...(e.dataTransfer.items || [])].map((it) => it.webkitGetAsEntry && it.webkitGetAsEntry()).filter(Boolean);
    if (!items.length) return run([...e.dataTransfer.files]);
    const files = [];
    const walk = async (entry, path) => {
      if (entry.isFile) { const f = await new Promise((r, j) => entry.file(r, j)); f._rel = path + f.name; files.push(f); }
      else if (entry.isDirectory) {
        const rd = entry.createReader(); let batch;
        do { batch = await new Promise((r) => rd.readEntries(r)); for (const c of batch) await walk(c, path + entry.name + "/"); } while (batch.length);
      }
    };
    for (const it of items) await walk(it, "");
    run(files);
  };
}

/* ------------------------------------------------------------------ jobs */
function fmtDur(sec) {
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return sec + " s";
  const m = Math.floor(sec / 60), r = sec % 60;
  if (m < 60) return m + " min" + (r ? " " + String(r).padStart(2, "0") + " s" : "");
  const h = Math.floor(m / 60); return h + " h " + String(m % 60).padStart(2, "0") + " min";
}
/* Percentage and time left, worked out from how fast the job has moved so far (smoothed, so the number does not jump). */
function makeEta() {
  let t0 = null, p0 = 0, last = null;
  return (j) => {
    const p = j.progress || 0, now = Date.now() / 1000;
    if (j.status !== "running") { t0 = null; last = null; return null; }
    if (t0 === null || p < p0) { t0 = now; p0 = p; last = null; return null; }
    if (p - p0 < 0.01 || now - t0 < 4) return last;
    const eta = (now - t0) * (1 - p) / (p - p0);
    last = last === null ? eta : last * 0.7 + eta * 0.3;
    return last;
  };
}
async function followJob(jobId, el, onFinish) {
  let offset = 0;
  const eta = makeEta(), started = Date.now();
  el.innerHTML = `<div class="jhead"><div class="jpct"><b id="jpct">0%</b></div><div class="grow"><div class="row"><b id="jstep">Starting…</b> <span id="jstat"></span></div>
      <div class="muted small" id="jtime">Waiting to start…</div></div>
    <div class="row">${location.hash.startsWith("#/jobs") ? "" : `<a class="btn sm ghost" href="#/jobs/${jobId}" title="Open this job in the Jobs page">Open in Jobs ↗</a>`}<button class="btn sm danger" id="jcancel">Cancel</button></div></div>
    <div class="bar big live" style="margin:10px 0"><i id="jbar" style="width:0"></i></div>
    <details><summary>Log</summary><div class="log" id="jlog"></div></details>`;
  $("#jcancel", el).onclick = guard(async () => { await api(`/jobs/${jobId}/cancel`, { method: "POST" }); toast("Cancelled"); });
  const tick = async () => {
    try {
      const j = await api(`/jobs/${jobId}`);
      const lg = await api(`/jobs/${jobId}/log?offset=${offset}`);
      offset = lg.offset;
      if (lg.text) { const box = $("#jlog", el); if (!box) return; box.textContent += lg.text; box.scrollTop = box.scrollHeight; }
      if (!$("#jbar", el)) return;
      const pct = 100 * (j.progress || 0), e = eta(j), done = ["succeeded", "failed", "cancelled"].includes(j.status);
      $("#jbar", el).style.width = (done && j.status === "succeeded" ? 100 : pct).toFixed(1) + "%";
      $("#jpct", el).textContent = (done && j.status === "succeeded" ? 100 : Math.floor(pct)) + "%";
      $("#jstep", el).textContent = j.step || j.kind;
      $("#jstat", el).innerHTML = pill(STATUS_LABEL ? (STATUS_LABEL[j.status] || j.status) : j.status, STATUS[j.status]);
      $("#jtime", el).textContent = j.status === "queued" ? "Waiting in line…" : done ? (j.status === "succeeded" ? "Finished" : j.status === "failed" ? "Stopped with an error" : "Cancelled")
        : `${fmtDur((Date.now() - started) / 1000)} elapsed · ${e === null ? "working out the time left…" : "about " + fmtDur(e) + " left"}`;
      $("#jbar", el).parentElement.classList.toggle("live", j.status === "running");
      if (done) {
        $("#jcancel", el).remove();
        if (j.status === "failed") toast(`Job failed: ${(j.error || "").slice(0, 300)}`, "bad");
        else if (j.status === "succeeded") toast("Finished", "ok");
        onFinish && onFinish(j); return;
      }
      S.timers.push(setTimeout(tick, document.hidden ? 6000 : 2000));
    } catch (e) { toast(e.message, "bad"); }
  };
  tick(); refreshBusy && refreshBusy();
}

