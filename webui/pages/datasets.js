/* Pages: Datasets
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- datasets */
async function pageDatasets(el, rest) {
  if (rest[0]) return pageDataset(el, rest[0]);
  const list = await api("/datasets");
  el.innerHTML = `<div class="spread"><p class="muted small" style="margin:0">A dataset is a named set of files, tagged as <b>train</b> data (to train a detector) or <b>test</b> data (to check files). Each page only offers the right ones.</p><div class="row">${can("datasets.import") ? `<button class="btn" id="d-kg">Download from Kaggle</button>` : ""}${can("datasets.write") ? `<button class="btn primary" id="d-new">+ New dataset</button>` : ""}</div></div>
    <div class="card" style="margin-top:12px"><div class="tbl-wrap"><table><tr><th>Name</th><th>Use</th><th>Type</th><th class="num">Files</th><th>Labels</th><th>Updated</th><th>Owner</th></tr>
    ${list.map((d) => `<tr><td><a href="#/datasets/${esc(d.id)}"><b>${esc(d.name)}</b></a><div class="muted small">${esc(d.id)}</div></td><td>${purposeCell(d)}</td><td>${esc(d.data_type)}</td><td class="num">${d.n_files}</td>
      <td class="small" data-sort="${Object.values(d.counts || {}).reduce((a, c) => a + c.real + c.fake + c.unlabelled, 0)}">${Object.entries(d.counts || {}).map(([m, c]) => `${esc(m)}: ${pill(c.real + " real", "ok")} ${pill(c.fake + " AI", "bad")}${c.unlabelled ? " " + pill(c.unlabelled + " unlabelled", "info") : ""}`).join("<br>") || pill("not sorted yet", "warn")}</td>
      <td class="small">${esc(d.updated || "")}</td><td class="small">${esc(d.owner || "")}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">No datasets yet. Create one, then add your files.</td></tr>`}</table></div></div>`;
  $("#d-new").onclick = () => newDatasetModal("auto", (d) => location.hash = `#/datasets/${d.id}`);
  const kg = $("#d-kg"); if (kg) kg.onclick = () => kaggleDatasetModal();
  $$("select[data-tag]", el).forEach((s) => s.onchange = guard(async () => { await api(`/datasets/${s.dataset.tag}`, { method: "PATCH", body: { purpose: s.value } }); toast("Tag saved", "ok"); route(); }));
}
async function pageDataset(el, id) {
  const d = await api(`/datasets/${id}`), mine = can("datasets.write") && (can("data.all_owners") || d.owner === S.user.username);
  $("#page-title").textContent = "Dataset: " + d.name;
  el.innerHTML = `<div class="card" style="margin-bottom:12px"><div class="spread"><div><h2 style="margin:0">${esc(d.name)}</h2><div class="muted small">${esc(d.id)} · ${purposeCell(d, true)} · ${esc(d.description || "no description")} · owner ${esc(d.owner || "")}</div></div>
      <div class="row"><a class="btn sm act" href="#/datasets">${ico("back")}<span>All datasets</span></a>${mine ? `<button class="btn sm" id="d-sort">Sort again</button><button class="btn sm" id="d-rebuild" title="Throw the sorted copy away and sort again from the raw files, for example after adding labels.csv">Rebuild</button><button class="btn sm danger" id="d-del">Delete</button>` : ""}</div></div></div>
    <div class="grid g2 tight"><div class="stack">
      <div class="card"><h2>Add data</h2>${mine ? `<div id="d-drop"></div>${can("datasets.import") ? `<details style="margin-top:12px"><summary>Or use a path on the server computer</summary>
        <div class="row" style="margin-top:10px"><input id="d-path" placeholder="C:\\Users\\you\\Downloads\\train_part_1.zip   or   /home/you/data" style="flex:1"><button class="btn sm" id="d-inspect">Inspect</button><button class="btn sm primary" id="d-import">Import</button></div><div id="d-ins" class="small"></div>
</details><div id="d-kaggle"></div>` : ""}` : `<div class="empty">You can look at this dataset but not change it. Only its owner (with a role that may create datasets) or an admin can add data.</div>`}
        <div id="d-job" style="margin-top:12px"></div></div>
      <div class="card"><h2>Raw files (${d.raw_files_count ?? d.raw_files.length}, ${d.raw_total_mb} MB)</h2>${(d.raw_files_count || 0) > d.raw_files.length ? `<p class="small muted">Showing the first ${d.raw_files.length}.</p>` : ""}<div class="tbl-wrap"><table>${d.raw_files.map((f) => `<tr><td>${esc(f.name)}</td><td class="num">${f.size_mb} MB</td><td class="small">${esc(f.modified)}</td>
        <td>${mine ? `<button class="btn sm ghost danger" data-rm="${esc(f.name)}">✕</button>` : ""}</td></tr>`).join("") || `<tr><td class="empty">No files</td></tr>`}</table></div></div></div>
    <div class="stack"><div class="card"><div class="spread"><h2 style="margin:0">Sorted data</h2>${mine ? `<label style="flex-direction:row;align-items:center;gap:8px">Use as<select id="sd-p" class="mini">${opts([["train", "Train data"], ["test", "Test data"], ...(d.purpose === "untagged" ? [["untagged", "Not tagged yet"]] : [])], d.purpose)}</select></label>` : ""}</div><div style="height:8px"></div>
      <p class="small muted">${d.sorted ? `Last sorted ${esc(d.sorted_at)} · ${pill(d.status || "", d.status === "ok" ? "ok" : "warn")}${d.duplicates_skipped ? " · " + d.duplicates_skipped + " duplicates skipped" : ""}` : "Not sorted yet. Sorting happens automatically after an upload."}</p>
      <div class="tbl-wrap sorted"><table class="sorted"><tr><th>Type</th><th class="num">Real</th><th class="num">AI</th><th class="num">Unlabelled</th><th>Use</th></tr>
      ${Object.entries(d.counts || {}).map(([m, c]) => `<tr><td>${esc(m)}</td><td class="num">${c.real}</td><td class="num">${c.fake}</td><td class="num">${c.unlabelled}</td>
        <td>${usageOf(d, c)}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">Nothing sorted yet</td></tr>`}</table></div>
      ${(d.warnings || []).length ? `<div style="margin-top:10px">${d.warnings.slice(0, 8).map((w) => `<div class="small" style="color:var(--warn)">⚠ ${esc(w)}</div>`).join("")}</div>` : ""}
      <div class="row" style="margin-top:14px">${d.purpose !== "test" ? `<a class="btn sm primary" href="#/train">Train with it</a>` : ""}${d.purpose !== "train" ? `<a class="btn sm" href="#/test">Test it</a>` : ""}</div></div>
      ${mine ? `<div class="card"><h2>Details</h2><div class="stack"><label>Name<input id="e-n" value="${esc(d.name)}"></label><label>Description<input id="e-d" value="${esc(d.description || "")}"></label>
    <label>Tag<select id="e-p">${opts([["train", "Train data"], ["test", "Test data"], ...(d.purpose === "untagged" ? [["untagged", "Not tagged yet"]] : [])], d.purpose)}</select></label><div class="row end"><button class="btn sm primary" id="e-ok">Save</button></div></div></div>` : ""}</div></div>`;
  if (d.sorted) { $("#d-audit-box")?.remove(); el.insertAdjacentHTML("beforeend", `<div class="card" id="d-audit-box" style="margin-top:14px"></div>`); guard(() => auditDatasetCard($("#d-audit-box"), id))(); }
  if (!mine) return;
  dropZone($("#d-drop"), { target: "dataset", task: id }, () => setTimeout(route, 600), "", askLarge);
  const sorter = (rebuild) => guard(async () => { const j = await api(`/datasets/${id}/sort?wait=false${rebuild ? "&rebuild=true" : ""}`, { method: "POST" }); followJob(j.id, $("#d-job"), () => setTimeout(route, 800)); });
  $("#d-sort").onclick = sorter(false); $("#d-rebuild").onclick = sorter(true);
  const sdp = $("#sd-p"); if (sdp) sdp.onchange = guard(async () => { if (sdp.value === "untagged") return; await api(`/datasets/${id}`, { method: "PATCH", body: { purpose: sdp.value } }); toast("Use saved", "ok"); route(); });
  $("#e-ok").onclick = guard(async () => { await api(`/datasets/${id}`, { method: "PATCH", body: { name: $("#e-n").value, description: $("#e-d").value, ...($("#e-p").value === "untagged" ? {} : { purpose: $("#e-p").value }) } }); toast("Saved", "ok"); route(); });
  $("#d-del").onclick = () => modal(`<h2>Delete “${esc(d.name)}”?</h2><p>All its files are deleted. Trained detectors are kept.</p><div class="row end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="dd-ok">Delete</button></div>`,
    (m) => $("#dd-ok", m).onclick = guard(async () => { await api(`/datasets/${id}`, { method: "DELETE" }); closeModal(); location.hash = "#/datasets"; }));
  $$("[data-rm]", el).forEach((b) => b.onclick = guard(async () => { await api(`/datasets/${id}/files/${encodeURIComponent(b.dataset.rm)}`, { method: "DELETE" }); route(); }));
  if (can("datasets.import")) {
    attachBrowse($("#d-path"), { files: true });
    $("#d-inspect").onclick = guard(async () => { $("#d-ins").innerHTML = inspectHtml(await api("/datasets/inspect", { method: "POST", body: { path: $("#d-path").value, labelled: true } })); });
    kaggleBox($("#d-kaggle"), { start: (body) => api(`/datasets/${id}/kaggle`, { method: "POST", body }), onDone: () => setTimeout(route, 800) });
    $("#d-import").onclick = guard(async () => { const body = await askImportScope($("#d-path").value, true); if (!body) return;
      const j = await api(`/datasets/${id}/import`, { method: "POST", body });
      if (j.params?.large_folder) toast(j.params.large_folder.message, "warn"); followJob(j.id, $("#d-job"), () => setTimeout(route, 800)); });
  }
}


/* Datasets page: "Download from Kaggle" without opening a dataset first: name it, tag it, then the shared Kaggle box does the rest. */
function kaggleDatasetModal() {
  modal(`<h2>Download from Kaggle</h2><div class="stack">
    <label>Name of the new dataset<input id="kd-n" placeholder="e.g. Kaggle deepfake images" maxlength="80"></label>
    <div><label style="margin-bottom:6px">What is this data for?</label>${seg("kd-p", [["train", "Train data (to train a detector)"], ["test", "Test data (to check files)"]], "train")}</div>
    <div id="kd-box"></div><div class="row end"><button class="btn" data-close>Close</button></div></div>`,
    (m) => kaggleBox($("#kd-box", m), { open: true, onDone: () => { closeModal(); route(); },
      start: async (body) => { const d = await api("/datasets", { method: "POST", body: { name: $("#kd-n", m).value.trim() || `Kaggle ${new Date().toLocaleString()}`, data_type: "auto", purpose: $("input[name=kd-p]:checked", m).value } });
        return api(`/datasets/${d.id}/kaggle`, { method: "POST", body }); } }));
}
