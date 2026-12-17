/* Shared dataset helpers: pickers, large-data prompts, add-data box
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- shared: datasets, large-data prompt, data adding */
const DT = [["video", "Video"], ["image", "Image"], ["audio", "Audio"], ["text", "Text"]];
async function limits() { if (!S.lim) S.lim = await api("/system/limits"); return S.lim; }
function labelOf(path) {          // real / fake / other, from folder and file names
  const toks = path.toLowerCase().split(/[^a-z0-9]+/).filter(Boolean), L = S.lim || { real_aliases: [], fake_aliases: [] };
  if (toks.some((t) => L.fake_aliases.includes(t))) return "fake";
  if (toks.some((t) => L.real_aliases.includes(t))) return "real";
  return "other";
}
function sampleFiles(files, n) {  // n per class, keeps label files; balanced when real/fake can be read from names
  const keep = files.filter((f) => /\.(csv|json|txt)$/i.test(f.name) && /label|meta|manifest/i.test(f.name));
  const groups = { real: [], fake: [], other: [] };
  files.filter((f) => !keep.includes(f)).forEach((f) => groups[labelOf((f.webkitRelativePath || f._rel || "") + "/" + f.name)].push(f));
  const pick = (a) => a.map((x) => [Math.random(), x]).sort((p, q) => p[0] - q[0]).slice(0, n).map((p) => p[1]);
  return [...keep, ...pick(groups.real), ...pick(groups.fake), ...pick(groups.other)];
}
/* compressed files the backend unpacks by itself (zip, tar, tar.gz/.tgz, tar.bz2, tar.xz, single .gz/.bz2/.xz), also inside each other */
const ARCHIVE_RE = /\.(zip|tar|tgz|tbz2?|txz|tar\.(gz|bz2|xz)|gz|bz2|xz)$/i;
function askLarge(files) {        // resolves to the files to upload (all or a sample) or null (cancel)
  return new Promise(async (resolve) => {
    const L = await limits(), total = files.reduce((a, f) => a + f.size, 0);
    const bigZip = files.some((f) => ARCHIVE_RE.test(f.name) && f.size / 1e6 > L.zip_prompt_mb);
    if (!bigZip && files.length <= L.large_dataset_files && total / 1e9 <= L.large_dataset_gb) return resolve(files);
    const isFolder = files.some((f) => !ARCHIVE_RE.test(f.name) && (f.webkitRelativePath || f._rel));
    modal(`<h2>⚠ ${bigZip ? "This is a large archive" : isFolder ? "This is a large folder" : "This is a large dataset"}</h2>
      <p>You chose <b>${files.length}</b> file${files.length === 1 ? "" : "s"} (<b>${mb(total)}</b>). Uploading, unpacking and measuring everything can take a long time. Choose how much to import:</p>
      <div class="choice-grid">
        <div class="choice"><b>Full import</b><span class="small muted">Everything you chose (${files.length} files).</span><button class="btn primary wide" id="lg-all">Full import</button></div>
        <div class="choice"><b>Partial import</b><span class="small muted">Only some files, picked at random from each class.</span>
          <label class="inline-n"><input type="number" id="lg-n" min="1" value="${L.partial_default_per_class}"> files per class</label>
          <button class="btn wide" id="lg-part">Partial import</button></div></div>
      <p class="muted small" style="margin-top:12px">${bigZip ? "An archive is uploaded whole, then only the chosen files are extracted (chosen from the ZIP's index, so the rest is never unpacked). " : ""}Labels come from folder names, a labels.csv / labels.json, file names or the ZIP's name (train_real.zip). You can add more later.</p>
      <div class="row end" style="margin-top:10px"><button class="btn ghost" data-close id="lg-x">Cancel</button></div>`,
      (m) => {
        let done = false; const fin = (v) => { if (done) return; done = true; closeModal(); resolve(v); };
        $("#lg-all", m).onclick = () => fin(files);
        $("#lg-part", m).onclick = () => {
          const n = Math.max(1, +$("#lg-n", m).value || 1), zips = files.filter((f) => ARCHIVE_RE.test(f.name));
          const out = [...zips, ...sampleFiles(files.filter((f) => !zips.includes(f)), n)];
          out.maxPerClass = n; fin(out);
        };
        $("#lg-x", m).onclick = () => fin(null);
        $("#modal").addEventListener("click", () => fin(null), { once: true });
      });
  });
}
const countsOf = (d, dt) => d.counts?.[dt] || { real: 0, fake: 0, unlabelled: 0 };
function dsStatus(d, dt) {
  const c = countsOf(d, dt);
  if (!d.sorted) return pill("not sorted yet", "warn");
  if (c.real && c.fake) return pill("ready to train", "ok");
  if (c.unlabelled && !c.real && !c.fake) return pill("test only (no labels)", "info");
  if (c.real || c.fake) return pill("one class only", "warn");
  return pill("no " + dt + " files", "");
}
async function newDatasetModal(dt, after, purpose) {
  modal(`<h2>New dataset</h2><div class="stack"><label>Name<input id="nd-n" placeholder="Hackathon videos" maxlength="80"></label>
    <div class="field-row"><label>Data type<select id="nd-t">${opts([["auto", "Mixed / detect from files"], ...DT], dt || "auto")}</select></label></div>
    <div><label style="margin-bottom:6px">What is this data for?</label>${seg("nd-p", [["train", "Train data (to train a detector)"], ["test", "Test data (to check files)"]], purpose || "train")}</div>
    <label>Description (optional)<input id="nd-d"></label>
    <div class="row end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="nd-ok">Create</button></div></div>`,
    (m) => $("#nd-ok", m).onclick = guard(async () => {
      const d = await api("/datasets", { method: "POST", body: { name: $("#nd-n", m).value, data_type: $("#nd-t", m).value, description: $("#nd-d", m).value, purpose: $("input[name=nd-p]:checked", m).value } });
      closeModal(); toast(`Dataset “${d.name}” created`, "ok"); after && after(d); }));
}
/* "Add data" box: choose a dataset (or make one), then drop files/archives (zip, tar, tar.gz...)/folders; big sets prompt full or partial */
function addDataBox(el, getType, datasets, onDone, purpose = "train") {
  el.innerHTML = `<div class="row" style="margin-bottom:8px"><label style="flex:1">Add to dataset<select id="ad-ds">${datasets.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("")}<option value="__new">+ New dataset</option></select></label>
    <label id="ad-nl" style="flex:1" class="${datasets.length ? "hidden" : ""}">Name of the new dataset<input id="ad-nn" placeholder="e.g. Hackathon training videos"></label></div>
    <div id="ad-drop"></div>
    <div id="ad-kaggle"></div>`;
  const sel = $("#ad-ds", el);
  sel.onchange = () => $("#ad-nl", el).classList.toggle("hidden", sel.value !== "__new");
  if (!datasets.length) sel.value = "__new";
  let creating = null;
  const targetId = async () => {
    if (sel.value !== "__new") return sel.value;
    if (!creating) creating = api("/datasets", { method: "POST", body: { name: $("#ad-nn", el).value.trim() || `Upload ${new Date().toLocaleString()}`, data_type: getType() || "auto", purpose } })
      .then((d) => { const o = document.createElement("option"); o.value = d.id; o.textContent = d.name; sel.insertBefore(o, sel.lastElementChild); sel.value = d.id; $("#ad-nl", el).classList.add("hidden"); return d; })
      .finally(() => { creating = null; });
    return (await creating).id;
  };
  dropZone($("#ad-drop", el), async () => ({ target: "dataset", task: await targetId() }), onDone, "", askLarge);
  kaggleBox($("#ad-kaggle", el), { start: async (body) => api(`/datasets/${await targetId()}/kaggle`, { method: "POST", body }), onDone });
}
/* A path on the server computer: if it is a big ZIP (or a big folder with the automatic partial set switched off), ask
   "everything or a partial set" before importing. Resolves to the body to send, or null when cancelled. */
async function askImportScope(path, labelled = true) {
  const L = await limits();
  const i = await api("/datasets/inspect", { method: "POST", body: { path, labelled } });
  const n = Object.values(i.files_by_type || {}).reduce((a, b) => a + b, 0);
  const bigZip = i.zips.some((z) => z.size_mb > L.zip_prompt_mb);
  const large = bigZip || n > L.large_dataset_files || i.total_mb / 1000 > L.large_dataset_gb;
  if (!large) return { path };
  return new Promise((resolve) => {
    modal(`<h2>⚠ ${i.kind === "zip" ? "This is a large archive" : i.kind === "folder" ? "This is a large folder" : "This is a large dataset"}</h2>
      <p><b>${n}</b> files (<b>${i.total_mb} MB</b>). Importing everything can take a long time. Choose how much to import:</p>
      <div class="choice-grid">
        <div class="choice"><b>Full import</b><span class="small muted">Everything (${n} files).</span><button class="btn primary wide" id="is-all">Full import</button></div>
        <div class="choice"><b>Partial import</b><span class="small muted">Only some files, picked at random from each class.</span>
          <label class="inline-n"><input type="number" id="is-n" min="1" value="${L.partial_default_per_class}"> files per class</label>
          <button class="btn wide" id="is-part">Partial import</button></div></div>
      <p class="muted small" style="margin-top:12px">For a partial import only the chosen files are copied or taken out of the ZIP, so the rest is never unpacked. You can add more later.</p>
      <div class="row end" style="margin-top:10px"><button class="btn ghost" id="is-x">Cancel</button></div>`,
      (m) => {
        let done = false; const fin = (v) => { if (done) return; done = true; closeModal(); resolve(v); };
        $("#is-all", m).onclick = () => fin({ path, all_files: true });
        $("#is-part", m).onclick = () => fin({ path, max_per_class: Math.max(1, +$("#is-n", m).value || 1) });
        $("#is-x", m).onclick = () => fin(null);
        $("#modal").addEventListener("click", () => fin(null), { once: true });
      });
  });
}
/* The one Kaggle box used on every page where data can be added (Train, Test, Datasets, Projects, the new-dataset window).
   Shows whether the server has its Kaggle sign-in (set once as an environment variable, like the Hugging Face token), then
   Check / Download. start(body) must start the right import and return the job; onDone() refreshes the page. Admins only. */
function kaggleBox(el, { start, onDone, open = false }) {
  if (!el || !can("datasets.import")) return;
  el.innerHTML = `<details class="plain-det kg" ${open ? "open" : ""} style="margin-top:12px"><summary>Or download a dataset from Kaggle</summary>
    <div class="kg-state" style="margin-top:8px"></div>
    <div class="row" style="margin-top:8px"><input class="kg-ref" placeholder="owner/name   or   https://www.kaggle.com/datasets/owner/name" style="flex:1" aria-label="Kaggle dataset">
      <button class="btn sm" data-kg="check">Check</button><button class="btn sm primary" data-kg="get">Download</button></div>
    <div class="kg-info small" style="margin-top:6px"></div><div class="kg-job" style="margin-top:8px"></div></details>`;
  const ref = $(".kg-ref", el), info = $(".kg-info", el), st = $(".kg-state", el);
  const showState = guard(async () => {
    const k = await api("/datasets/kaggle/status");
    st.innerHTML = k.configured
      ? `<div class="note ok"><span class="ic">✓</span><span>Kaggle sign-in found (${esc(k.source)} · ${esc(k.masked || "")}). <a href="#/settings">Settings → Data access</a></span></div>`
      : `<a href="#/settings" class="note warn"><span class="ic">!</span><span>No Kaggle sign-in on the server. Set the environment variable <b>${esc(k.env[0])}</b> (or ${esc(k.env[1])}), restart the app, then try again. See docs/KAGGLE.md.</span></a>`;
  });
  $("details", el).addEventListener("toggle", (e) => { if (e.target.open) showState(); });
  if (open) showState();
  $('[data-kg="check"]', el).onclick = guard(async () => { info.innerHTML = kaggleInfoHtml(await kaggleCheck(ref.value)); });
  $('[data-kg="get"]', el).onclick = guard(async () => {
    const body = await askKaggleScope(ref.value); if (!body) return;
    const j = await start(body);
    followJob(j.id, $(".kg-job", el), () => onDone && onDone());
  });
}
/* Kaggle: ask Kaggle about the dataset first, then the same "full or partial" choice as for a big ZIP. Resolves to the body or null. */
async function kaggleCheck(ref) {
  if (!ref.trim()) throw new Error("Type the Kaggle dataset first, for example zillow/zecon");
  return api("/datasets/kaggle/check", { method: "POST", body: { ref } });
}
function kaggleInfoHtml(i) {
  return `<div class="note ok"><span class="ic">✓</span><span><b>${esc(i.title)}</b> · ${i.size_bytes ? (i.size_bytes < 1e6 ? "under 1 MB" : Math.round(i.size_bytes / 1e6) + " MB") : "size not given"} · licence: ${esc(i.license || "not stated")}</span></div>`;
}
async function askKaggleScope(ref) {
  const i = await kaggleCheck(ref);
  const L = await limits();
  return new Promise((resolve) => {
    modal(`<h2>Download from Kaggle</h2>${kaggleInfoHtml(i)}
      <p class="small muted" style="margin-top:8px">Kaggle datasets have their own licence and some need their rules accepted once on kaggle.com. The whole file is downloaded either way; a partial import only adds some files per class.</p>
      <div class="choice-grid">
        <div class="choice"><b>Full import</b><span class="small muted">Add everything in the download.</span><button class="btn primary wide" id="kg-all">Full import</button></div>
        <div class="choice"><b>Partial import</b><span class="small muted">Only some files, picked at random from each class.</span>
          <label class="inline-n"><input type="number" id="kg-n" min="1" value="${L.partial_default_per_class}"> files per class</label>
          <button class="btn wide" id="kg-part">Partial import</button></div></div>
      <div class="row end" style="margin-top:10px"><button class="btn ghost" id="kg-x">Cancel</button></div>`,
      (m) => {
        let done = false; const fin = (v) => { if (done) return; done = true; closeModal(); resolve(v); };
        $("#kg-all", m).onclick = () => fin({ ref, all_files: true });
        $("#kg-part", m).onclick = () => fin({ ref, max_per_class: Math.max(1, +$("#kg-n", m).value || 1) });
        $("#kg-x", m).onclick = () => fin(null);
        $("#modal").addEventListener("click", () => fin(null), { once: true });
      });
  });
}
function checksHtml(pf) {
  const ic = { ok: "✓", info: "i", warn: "!", error: "✕" }, cl = { ok: "ok", info: "info", warn: "warn", error: "bad" };
  return `<div class="checks">${pf.checks.map((c) => `<div class="chk ${cl[c.level]}"><span class="ic">${ic[c.level] || "•"}</span><div><b>${esc(c.title)}</b>
    ${c.detail ? `<div class="small muted">${esc(c.detail)}</div>` : ""}${c.fix ? `<div class="small">→ ${esc(c.fix)}</div>` : ""}</div></div>`).join("")}</div>`;
}
function datasetPicker(box, list, dt, sel, onChange, forTest = false) {   // forTest: no "ready to train" tag
  box.innerHTML = list.length ? list.map((d) => { const c = countsOf(d, dt);
    return `<label class="dsrow"><input type="checkbox" value="${esc(d.id)}" ${sel.has(d.id) ? "checked" : ""}>
      <span class="grow"><b>${esc(d.name)}</b> <span class="muted small">${esc(d.id)}</span> ${d.purpose === "untagged" ? pill("not tagged", "warn") : ""}</span>
      <span class="small">${pill(c.real + " real", c.real ? "ok" : "")} ${pill(c.fake + " AI", c.fake ? "bad" : "")} ${c.unlabelled ? pill(c.unlabelled + " unlabelled", "info") : ""}</span> ${forTest ? "" : dsStatus(d, dt)}</label>`; }).join("")
    : `<div class="empty">No dataset with ${esc(dt)} files yet. Add data below.</div>`;
  $$("input", box).forEach((i) => i.onchange = () => { i.checked ? sel.add(i.value) : sel.delete(i.value); onChange(); });
}

