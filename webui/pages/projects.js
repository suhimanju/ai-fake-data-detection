/* Pages: Projects
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- projects */
async function pageProjects(el, rest) {
  if (rest[0]) return pageProject(el, rest[0]);
  el.innerHTML = `<div class="spread"><input id="p-q" placeholder="Search projects by name, description or tag" style="flex:1;max-width:420px">
    <button class="btn primary" id="p-new">+ New project</button></div><div class="grid g3" id="p-list" style="margin-top:16px"></div>`;
  const load = guard(async () => {
    const ps = await api("/projects?q=" + encodeURIComponent($("#p-q").value));
    $("#p-list").innerHTML = ps.length ? ps.map((p) => `<a class="card" href="#/projects/${p.id}" style="color:inherit;text-decoration:none">
      <div class="spread"><b>${esc(p.name)}</b>${pill(p.data_type)}</div><p class="muted small" style="min-height:2.8em">${esc(p.description || "No description")}</p>
      <div class="row small">${pill(p.n_files + " files")} ${pill((p.size_mb || 0) + " MB")} ${pill(p.n_runs + " runs")} ${(p.tags || []).map((t) => pill("#" + t, "accent")).join(" ")}</div>
      <div class="muted small" style="margin-top:8px">Updated ${esc(p.updated)} · by ${esc(p.owner)}</div></a>`).join("")
      : `<div class="card empty" style="grid-column:1/-1">No projects yet. A project collects the files you want checked (for example the hackathon test set), runs the predictions and keeps the reports together.</div>`;
  });
  let t; $("#p-q").oninput = () => { clearTimeout(t); t = setTimeout(load, 250); };
  $("#p-new").onclick = () => modal(`<h2>New project</h2><div class="stack">
      <label>Name<input id="np-name" placeholder="Hackathon test set" maxlength="80"></label>
      <label>Description<textarea id="np-desc" rows="3" placeholder="What is checked and why"></textarea></label>
      <div class="field-row"><label>Type of data<select id="np-type">${opts(TYPES, "auto")}</select></label>
      <label>Tags (comma separated)<input id="np-tags" placeholder="hackathon, videos"></label></div>
      <div class="row end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="np-ok">Create</button></div></div>`,
    (m) => { $("#np-ok", m).onclick = guard(async () => {
      const p = await api("/projects", { method: "POST", body: { name: $("#np-name", m).value, description: $("#np-desc", m).value,
        data_type: $("#np-type", m).value, tags: $("#np-tags", m).value.split(",") } });
      closeModal(); location.hash = `#/projects/${p.id}`; }); });
  load();
}

async function pageProject(el, pid) {
  const p = await api(`/projects/${pid}`);
  $("#page-title").textContent = "Project: " + p.name;
  el.innerHTML = `<div class="card"><div class="spread"><div><h2 style="margin:0">${esc(p.name)}</h2><div class="muted small">${esc(p.description || "")}</div></div>
      <div class="row">${pill(p.data_type)} ${(p.tags || []).map((t) => pill("#" + t, "accent")).join(" ")}
      <button class="btn sm" id="pj-edit">Edit</button><button class="btn sm danger" id="pj-del">Delete</button></div></div></div>
    <div class="grid g2">
      <div class="card"><h2>1. Add files to check</h2><div id="pj-drop"></div>
        <details id="pj-other" style="margin-top:12px"><summary>Other ways: copy a dataset, or a path on this computer</summary>
          <div class="row" style="margin-top:10px"><select id="pj-ds"></select><button class="btn sm" id="pj-cpds">Copy the dataset into this project</button></div>
          ${can("datasets.import") ? `<div class="row" style="margin-top:10px"><input id="pj-path" placeholder="C:\\Users\\you\\Downloads\\test_videos  or  /home/you/test.zip" style="flex:1">
          <button class="btn sm" id="pj-inspect">Inspect</button><button class="btn sm" id="pj-import">Import</button></div><div id="pj-ins" class="small"></div>` : ""}
        </details><div id="pj-kaggle"></div>
        <div class="tbl-wrap" style="margin-top:12px" id="pj-files"></div></div>
      <div class="card"><h2>2. Run predictions and export reports</h2>
        <p class="muted small">Scores every file (ZIPs are unpacked), writes <b>predictions.csv</b> and exports the report in the formats you choose.</p>
        <label style="margin-bottom:6px">Report formats</label>${chips("pj-fmt", FORMATS, prefFormats())}
        <div class="row end" style="margin-top:14px"><button class="btn primary" id="pj-run">Run predictions</button></div>
        <div id="pj-job" style="margin-top:14px"></div></div>
    </div>
    <div class="card"><h2>Runs</h2><div id="pj-runs"></div></div>
    <div class="card"><h2>Reports of this project</h2><div id="pj-reps"></div></div>`;
  const refresh = guard(async () => {
    const q = await api(`/projects/${pid}`);
    $("#pj-files").innerHTML = q.files.length ? `<table><tr><th>File</th><th>Type</th><th class="num">Size</th><th></th></tr>${q.files.map((f) =>
      `<tr><td>${esc(f.name)}</td><td>${esc(f.type || "")}</td><td class="num">${f.size_mb} MB</td><td><button class="btn sm ghost danger" data-rm="${esc(f.name)}">✕</button></td></tr>`).join("")}</table>`
      : `<div class="empty">No files yet</div>`;
    $$("[data-rm]", el).forEach((b) => b.onclick = guard(async () => { await api(`/projects/${pid}/files/${encodeURIComponent(b.dataset.rm)}`, { method: "DELETE" }); refresh(); }));
    $("#pj-runs").innerHTML = q.runs.length ? `<table><tr><th>Run</th><th>Status</th><th>Files</th><th>Verdicts</th><th>Checks</th><th></th></tr>${q.runs.map((r) =>
      `<tr><td class="small">${esc(r.created)}<div class="muted">${esc(r.run_id)}</div></td><td>${pill(r.status, STATUS[r.status])}</td><td>${r.n_files ?? "–"}</td>
      <td class="small" data-sort="${aiCount(r.verdict_counts)}">${verdictList(r.verdict_counts)}</td>
      <td>${r.all_checks_passed === true ? pill("passed", "ok") : r.all_checks_passed === false ? pill("failed", "bad") : "–"}</td>
      <td><button class="btn sm" data-csv="${r.run_id}" ${r.status !== "succeeded" ? "disabled" : ""}>predictions.csv</button> ${act("Log", "#/jobs/" + r.run_id, "doc")}</td></tr>`).join("")}</table>`
      : `<div class="empty">No runs yet</div>`;
    $$("[data-csv]", el).forEach((b) => b.onclick = () => download(`${API}/predictions/${b.dataset.csv}/files/predictions.csv`, "predictions.csv"));
    $("#pj-reps").innerHTML = q.reports.length ? q.reports.map(reportRow).join("") : `<div class="empty">No reports yet</div>`;
    bindReportButtons($("#pj-reps"));
  });
  dropZone($("#pj-drop"), { target: "project", project_id: pid }, refresh, "", askLarge);
  api("/datasets?purpose=test").then((l) => { $("#pj-ds").innerHTML = l.map((d) => `<option value="${esc(d.id)}">${esc(d.name)}</option>`).join("") || "<option value=''>(no test datasets yet)</option>"; });
  $("#pj-cpds").onclick = guard(async () => { if (!$("#pj-ds").value) throw new Error("create a dataset first"); const r = await api(`/projects/${pid}/import`, { method: "POST", body: { source: "dataset", dataset: $("#pj-ds").value } }); toast(`Added ${r.added.length} files`, "ok"); refresh(); });
  if (can("datasets.import")) {
    attachBrowse($("#pj-path"), { files: true });
    kaggleBox($("#pj-kaggle"), { start: (body) => api(`/projects/${pid}/kaggle`, { method: "POST", body: { ref: body.ref, all_files: body.all_files, max_per_class: body.max_per_class } }), onDone: refresh });
    $("#pj-inspect").onclick = guard(async () => { $("#pj-ins").innerHTML = inspectHtml(await api("/datasets/inspect", { method: "POST", body: { path: $("#pj-path").value, labelled: false } })); });
    $("#pj-import").onclick = guard(async () => {
      const j = await api(`/projects/${pid}/import`, { method: "POST", body: { source: "path", path: $("#pj-path").value } });
      followJob(j.id, $("#pj-job"), refresh); });
  }
  $("#pj-run").onclick = guard(async () => {
    const f = checkedVals(el, "pj-fmt"); localStorage.setItem("aivd_formats", JSON.stringify(f));
    const j = await api(`/projects/${pid}/runs`, { method: "POST", body: { report_formats: f } });
    followJob(j.id, $("#pj-job"), (done) => { refresh(); if (done.status === "succeeded" && f.length) toast("The reports are being exported - they appear below in a moment", "ok"); setTimeout(refresh, 6000); setTimeout(refresh, 15000); });
  });
  $("#pj-del").onclick = () => modal(`<h2>Delete this project?</h2><p>Its files and runs are deleted. Exported reports are kept.</p>
    <div class="row end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="pd-ok">Delete</button></div>`,
    (m) => $("#pd-ok", m).onclick = guard(async () => { await api(`/projects/${pid}`, { method: "DELETE" }); closeModal(); location.hash = "#/projects"; }));
  $("#pj-edit").onclick = () => modal(`<h2>Edit project</h2><div class="stack"><label>Name<input id="ep-name" value="${esc(p.name)}"></label>
    <label>Description<textarea id="ep-desc" rows="3">${esc(p.description)}</textarea></label><label>Tags<input id="ep-tags" value="${esc((p.tags || []).join(", "))}"></label>
    <div class="row end"><button class="btn" data-close>Cancel</button><button class="btn primary" id="ep-ok">Save</button></div></div>`,
    (m) => $("#ep-ok", m).onclick = guard(async () => { await api(`/projects/${pid}`, { method: "PATCH", body: { name: $("#ep-name", m).value,
      description: $("#ep-desc", m).value, tags: $("#ep-tags", m).value.split(",").map((t) => t.trim()).filter(Boolean) } }); closeModal(); route(); }));
  refresh();
}

function inspectHtml(i) {
  return `<div class="card" style="margin-top:10px;padding:12px"><b>${esc(i.kind)}</b>: ${esc(i.path)} · ${i.total_mb} MB ·
    ${Object.entries(i.files_by_type).map(([k, v]) => pill(`${v} ${k}`, "info")).join(" ") || pill("no supported files", "bad")}
    ${i.labels ? `<div style="margin-top:6px">Labels found: ${Object.entries(i.labels).map(([k, v]) => pill(`${k} ${v}`, k.endsWith("unknown") ? "warn" : "ok")).join(" ")} · layout ${pill(i.layout, i.layout === "labelled" ? "ok" : "warn")}</div>` : ""}
    ${i.zips.length ? `<div class="muted">ZIPs: ${i.zips.map((z) => esc(z.zip)).join(", ")}</div>` : ""}
    ${i.tips.map((t) => `<div class="muted">Tip: ${esc(t)}</div>`).join("")}</div>`;
}

