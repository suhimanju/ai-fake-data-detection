/* Assets and cleanup: everything the app keeps on disk, with sizes and delete buttons.
   Only the app's own copies are removed. Originals on your computer are never touched. */
"use strict";

const ASSET_KINDS = [
  ["datasets", "Datasets", "Uploaded files, extracted copy and sorted copy of a dataset"],
  ["runs", "Prediction runs", "Results, snapshots and evidence of one prediction"],
  ["reports", "Reports", "Exported PDF, Word, PowerPoint, Excel and CSV files"],
  ["analyses", "Analysed files", "Single-file analyses and their pictures"],
  ["detectors", "Trained detectors", "The trained model of a data type (admin)"],
  ["models", "Downloaded models", "CLIP, wav2vec 2.0, GPT-2 ... in model_store (admin)"],
  ["jobs", "Job history", "Finished jobs and their logs"],
];

const M = (v) => v == null ? `<span class="muted sk-num">measuring…</span>` : `${esc(v)} MB`;

function assetRows(kind, items) {
  const del = (id, label, k = kind) => `<button class="btn sm danger" data-del="${k}|${esc(id)}|${esc(label)}">Delete</button>`;
  if (!items.length) return `<tr><td class="empty" colspan="5">Nothing here.</td></tr>`;
  if (kind === "datasets") return `<tr><th>Dataset</th><th class="num">Files</th><th class="num">Uploaded</th><th class="num">Extracted</th><th class="num">Sorted</th><th></th></tr>` +
    items.map((d) => `<tr><td>${esc(d.name)}<div class="muted small">${esc(d.id)}${d.owner ? " · " + esc(d.owner) : ""}</div></td><td class="num">${d.n_files}</td>
      <td class="num">${M(d.raw_mb)}</td><td class="num">${M(d.extracted_mb)} ${d.can && d.extracted_mb ? `<button class="btn sm ghost" data-del="dataset-extracted|${esc(d.id)}|extracted copy of ${esc(d.name)}">clear</button>` : ""}</td>
      <td class="num">${M(d.sorted_mb)} ${d.can && d.sorted_mb ? `<button class="btn sm ghost" data-del="dataset-sorted|${esc(d.id)}|sorted copy of ${esc(d.name)}">clear</button>` : ""}</td>
      <td>${d.can ? del(d.id, d.name) : ""}</td></tr>`).join("");
  if (kind === "runs") return `<tr><th>Run</th><th>Status</th><th class="num">Files</th><th class="num">Size</th><th></th></tr>` +
    items.map((r) => `<tr><td><a href="#/results/runs/${esc(r.id)}">${esc(r.id)}</a><div class="muted small">${esc(r.created)} · ${esc(r.user)}</div></td><td>${pill(r.status, STATUS[r.status])}</td><td class="num">${r.n_files ?? "–"}</td><td class="num">${M(r.mb)}</td><td>${r.can ? del(r.id, "run " + r.id) : ""}</td></tr>`).join("");
  if (kind === "reports") return `<tr><th>Report</th><th class="num">Size</th><th></th></tr>` +
    items.map((r) => `<tr><td>${esc(r.title || r.id)}<div class="muted small">${esc(r.created || "")} · ${esc(r.user || "")}</div></td><td class="num">${M(r.mb)}</td><td>${r.can ? del(r.id, "report " + (r.title || r.id)) : ""}</td></tr>`).join("");
  if (kind === "analyses") return `<tr><th>File</th><th>Verdict</th><th class="num">Size</th><th></th></tr>` +
    items.map((r) => `<tr><td>${esc(r.filename || r.id)}<div class="muted small">${esc(r.created || "")}</div></td><td>${r.verdict ? verdictPill(r.verdict) : ""}</td><td class="num">${M(r.mb)}</td><td>${del(r.id, "analysis " + (r.filename || r.id))}</td></tr>`).join("");
  if (kind === "detectors") return `<tr><th>Data type</th><th class="num">Size</th><th></th></tr>` +
    items.map((r) => `<tr><td>${esc(r.id)}</td><td class="num">${M(r.mb)}</td><td>${r.can ? del(r.id, r.id + " detector") : ""}</td></tr>`).join("");
  if (kind === "models") return `<tr><th>Model</th><th class="num">Size</th><th></th></tr>` +
    items.map((r) => `<tr><td>${esc(r.label)}${r.problem ? `<div class="small" style="color:var(--bad)">${esc(r.problem)}</div>` : ""}</td><td class="num">${M(r.mb)}</td><td>${r.can ? del(r.id, r.label) : ""}</td></tr>`).join("");
  return `<tr><th>Job</th><th>Status</th><th class="num">Log</th><th></th></tr>` +
    items.map((r) => `<tr><td><a href="#/jobs/${esc(r.id)}">${esc(r.kind)}</a><div class="muted small">${esc(r.id)} · ${esc(r.created)}</div></td><td>${pill(r.status, STATUS[r.status])}</td><td class="num">${M(r.mb)}</td><td>${r.can ? del(r.id, "job " + r.id) : ""}</td></tr>`).join("");
}

async function pageAssets(el, rest) {
  const kind = rest[0] && ASSET_KINDS.some((k) => k[0] === rest[0]) ? rest[0] : "datasets";
  let a = await api("/assets");
  const total = (k) => { const v = (a[k] || []).map((x) => x.mb ?? (x.raw_mb == null || x.extracted_mb == null || x.sorted_mb == null ? null : x.raw_mb + x.extracted_mb + x.sorted_mb));
    return v.some((x) => x == null) ? "measuring…" : `${v.reduce((s, x) => s + x, 0).toFixed(0)} MB`; };
  const draw = () => {
    const t = a.temp, tmp = (v) => v == null ? "…" : v;
    el.innerHTML = `<div class="card"><h2>Assets and cleanup</h2>
      <p class="small muted">Delete what you no longer need to free disk space. <b>Only the app's own copies are removed.</b> Files you imported are copies; the originals on your computer are never touched, and the app never deletes outside its own folders.</p>
      <div class="grid g4">${ASSET_KINDS.slice(0, 4).map(([k, l]) => kpi(l, `${(a[k] || []).length}`, total(k))).join("")}</div>
      ${can("settings.manage") ? `<div class="row" style="margin-top:12px;flex-wrap:wrap"><span class="small">Temporary data: <b>${tmp(t.extracted_mb)} MB</b> extracted ZIP copies, <b>${tmp(t.partial_uploads_mb)} MB</b> half-finished uploads.</span>
        <button class="btn sm" id="as-clean" ${t.extracted_mb == null || t.partial_uploads_mb == null ? "disabled" : ""}>Clean temporary data</button></div>` : ""}</div>
      <div class="tabs" style="margin-top:14px">${ASSET_KINDS.map(([k, l]) => `<button data-k="${k}" class="${k === kind ? "active" : ""}">${l} (${(a[k] || []).length})</button>`).join("")}</div>
      <div class="card"><p class="small muted">${esc(ASSET_KINDS.find((k) => k[0] === kind)[2])}</p><div class="tbl-wrap"><table>${assetRows(kind, (a[kind] || []).slice(0, 300))}</table></div>
      ${(a[kind] || []).length > 300 ? `<p class="small muted">Showing the newest 300 of ${(a[kind] || []).length}.</p>` : ""}</div>`;
    $$(".tabs button", el).forEach((b) => b.onclick = () => { location.hash = "#/assets/" + b.dataset.k; });
    $$("[data-del]", el).forEach((b) => b.onclick = () => {
      const [k, id, label] = b.dataset.del.split("|");
      modal(`<h2>Delete ${esc(label)}?</h2><p>This removes the app's own copy and cannot be undone. Originals on your computer are not touched.</p>
        <p class="error" id="as-err"></p>
        <div class="row end"><button class="btn" data-close>Cancel</button><button class="btn danger" id="as-ok">Delete</button></div>`,
        (m) => $("#as-ok", m).onclick = async (ev) => {
          const btn = ev.currentTarget; btn.disabled = true; btn.textContent = "Deleting…"; $("#as-err", m).textContent = "";
          try { const r = await api(`/assets/${k}/${encodeURIComponent(id)}`, { method: "DELETE" }); closeModal(); toast(r.message, "ok"); route(); }
          catch (e) { $("#as-err", m).textContent = e.message; btn.disabled = false; btn.textContent = "Delete"; }   // the reason stays in the dialog, where it is seen
        });
    });
    const c = $("#as-clean", el);
    if (c) c.onclick = () => modal(`<h2>Clean temporary data?</h2><p>Deletes extracted copies of ZIP files and half-finished uploads (${(t.extracted_mb + t.partial_uploads_mb).toFixed(0)} MB). Uploaded ZIPs, sorted data, results and models are kept.</p>
      <p class="error" id="cl-err"></p><div class="row end"><button class="btn" data-close>Cancel</button><button class="btn danger" id="cl-ok">Clean</button></div>`,
      (m) => $("#cl-ok", m).onclick = async () => { try { const r = await api("/assets/clean-temp", { method: "POST" }); closeModal(); toast(r.message, "ok"); route(); } catch (e) { $("#cl-err", m).textContent = e.message; } });
  };
  draw();                                                    // the page is usable at once; sizes fill in as they are measured
  const poll = async () => {
    if (!el.isConnected || !a.pending) return;
    await new Promise((r) => S.timers.push(setTimeout(r, 1200)));
    if (!el.isConnected) return;
    try { a = await api("/assets"); if (el.isConnected && $("#modal").classList.contains("hidden")) draw(); } catch { return; }
    poll();
  };
  poll();
}
