/* Page: Test
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- test: score datasets or uploaded files and export the reports */
async function pageTest(el) {
  const [projs] = await Promise.all([api("/projects?limit=200"), limits()]);
  let dt = "auto", all = [];
  const sel = new Set();
  el.innerHTML = `<div class="grid g2 tight"><div class="stack">
      <div class="card"><h2>1. What kind of data?</h2>${seg("p-dt", [["auto", "All types"], ...DT], "auto")}</div>
      <div class="card"><div class="spread"><h2>2. Data to test</h2><button class="btn sm" id="p-new">+ New dataset</button></div>
        <p class="muted small">Only datasets tagged <b>test</b> are listed. Tick one or more, or upload new files below. Files do not need labels.</p>
        <div id="p-list"></div>
        <details style="margin-top:12px" open><summary>Upload files, ZIPs or a folder to test</summary><div style="margin-top:10px" id="p-addbox"></div></details></div>
      <div class="card"><h2>3. Reports</h2><div class="stack">${chips("p-fmt", FORMATS, prefFormats())}
        <label>Keep with a project (optional)<select id="p-proj"><option value="">No project</option>${projs.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select></label>
        <p class="muted small">Every format contains the full report: summary, method, results, evidence and appendices. predictions.csv (filename,p_fake) is always created.</p></div></div>
    </div><div class="stack">
      <div class="card"><h2>Run</h2><div id="p-note" class="small muted" style="margin-bottom:10px">Choose at least one dataset.</div>
        <div class="row end"><button class="btn primary" id="p-go" disabled>Run predictions</button></div></div>
      <div class="card"><h2>Progress and results</h2><div id="p-job"><div class="empty">Nothing started yet.</div></div><div id="p-out"></div></div>
    </div></div>`;
  const note = () => {
    const chosen = all.filter((d) => sel.has(d.id)), n = chosen.reduce((a, d) => a + d.n_files, 0);
    $("#p-go").disabled = !sel.size;
    $("#p-note").innerHTML = sel.size ? `${sel.size} dataset(s), ${n} files. If a file was also used for training, the report says so (those scores look better than they should).` : "Choose at least one dataset.";
  };
  const load = guard(async () => {
    all = await api("/datasets?purpose=test" + (dt === "auto" ? "" : "&data_type=" + dt));
    if (!document.body.contains(el)) return;
    datasetPicker($("#p-list"), all, dt === "auto" ? "video" : dt, sel, note, true);
    if (dt === "auto") $$(".dsrow", $("#p-list")).forEach((row, i) => { const d = all[i], c = d.counts || {};
      $(".small", row).innerHTML = Object.entries(c).map(([m, v]) => pill(`${v.real + v.fake + v.unlabelled} ${m}`, "info")).join(" ") || pill("empty"); });
    addDataBox($("#p-addbox"), () => dt === "auto" ? "auto" : dt, all, (async () => { setTimeout(load, 700); }), "test");
    note();
  });
  $$("input[name=p-dt]", el).forEach((r) => r.onchange = () => { dt = r.value; sel.clear(); load(); });
  $("#p-new").onclick = () => newDatasetModal(dt === "auto" ? "auto" : dt, load, "test");
  $("#p-go").onclick = guard(async () => {
    const f = checkedVals(el, "p-fmt"); localStorage.setItem("aivd_formats", JSON.stringify(f));
    $("#p-go").disabled = true;
    const body = { source: "datasets", datasets: [...sel], report_formats: f, data_types: dt === "auto" ? [] : [dt] };
    if ($("#p-proj").value) body.project_id = $("#p-proj").value;
    const j = await api("/predictions", { method: "POST", body });
    followJob(j.id, $("#p-job"), async (done) => {
      $("#p-go").disabled = false;
      if (done.status !== "succeeded") return;
      $("#p-out").innerHTML = `<div class="row" style="margin-top:12px"><button class="btn primary" id="p-csv">Download predictions.csv</button><a class="btn" href="#/reports">All reports</a></div>
        <div id="p-rep" class="muted small" style="margin-top:8px">Exporting the reports…</div>`;
      $("#p-csv").onclick = () => download(`${API}/predictions/${done.id}/files/predictions.csv`, "predictions.csv");
      $("#p-res")?.remove(); el.insertAdjacentHTML("beforeend", `<div id="p-res" style="margin-top:16px"><h2>Results</h2><div id="p-resb"></div></div>`);
      runDashboard($("#p-resb"), done.id, { compact: true });
      const rid = (await api(`/jobs/${done.id}`)).result?.report_id;
      if (!rid) { $("#p-rep").textContent = ""; return; }
      for (let k = 0; k < 150; k++) {
        const r = await api(`/reports/${rid}`);
        if (r.status !== "generating") { $("#p-rep").innerHTML = reportRow(r); bindReportButtons($("#p-rep")); break; }
        await new Promise((res) => setTimeout(res, 2000));
      }
    });
  });
  load();
}

