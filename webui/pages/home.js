/* Page: Home
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
async function pageDashboard(el) {
  const [dets, ds, jobs, reps, projs] = await Promise.all([api("/detectors"), api("/datasets"), api("/jobs?limit=8"),
    api("/reports?limit=5"), api("/projects?limit=5")]);
  const trained = dets.filter((d) => d.trained);
  const labelled = ds.some((d) => Object.values(d.counts || {}).some((c) => c.real && c.fake));
  const steps = [
    ["Add labelled training data (a dataset with real and AI-generated files)", labelled, "#/datasets"],
    ["Train a detector", trained.length > 0, "#/train"],
    ["Read the validation results", trained.length > 0, "#/results"],
    ["Test new files and export the reports", reps.length > 0, "#/test"],
    ["Download predictions.csv and the reports", reps.some((r) => r.status === "ready"), "#/reports"],
  ];
  el.innerHTML = `
  <div class="grid g4">
    <div class="card stat"><span>Detectors trained</span><b>${trained.length} / ${dets.length}</b><span>${trained.map((d) => d.data_type).join(", ") || "none yet"}</span></div>
    <div class="card stat"><span>Datasets</span><b>${ds.length}</b><span>${ds.reduce((a, d) => a + d.n_files, 0)} files in total</span></div>
    <div class="card stat"><span>Projects</span><b>${projs.length}</b><span>${projs[0] ? esc(projs[0].name) : "optional: group test runs"}</span></div>
    <a class="card stat linkcard" href="#/jobs" title="Open the Jobs page"><span>Jobs running</span><b>${jobs.filter((j) => ["queued", "running"].includes(j.status)).length}</b><span>${jobs[0] ? esc(jobs[0].kind) + " " + jobs[0].status : "idle"}</span></a>
  </div>
  <div class="grid g2" style="margin-top:14px">
    <div class="card"><h2>Checklist</h2><div class="steps">${steps.map(([t, ok, href], i) =>
      `<div class="step ${ok ? "done" : ""}"><span class="n">${ok ? "✓" : i + 1}</span><span>${t}</span>${act("Open", href, "open")}</div>`).join("")}</div></div>
    <div class="card"><h2>Detectors</h2>${dets.map((d) => `<div class="spread" style="padding:6px 0;border-bottom:1px solid var(--line)">
      <div><b>${esc(DT.find((x) => x[0] === d.data_type)?.[1] || d.data_type)}</b> ${d.trained ? pill("trained", "ok") : pill("not trained")}
      ${d.note ? pill("test run only", "warn") : ""}</div>
      <div class="muted small">${d.trained ? `AUC ${fmt(d.auc)} · accuracy ${pct(d.accuracy)} · ${d.n_files} files · ${esc(d.pretrained_model || "no pretrained model")}` : ""}</div></div>`).join("")}</div>
  </div>
  <div class="grid g2" style="margin-top:14px">
    <div class="card"><div class="spread"><h2>Recent reports</h2><a href="#/reports">All reports →</a></div>${reps.length ? reps.map(reportRow).join("") : `<div class="empty">No reports yet</div>`}</div>
    <div class="card"><div class="spread"><h2>Recent jobs</h2><a href="#/jobs">All jobs →</a></div>${jobTable(jobs)}</div>
  </div>`;
  bindReportButtons(el);
}

