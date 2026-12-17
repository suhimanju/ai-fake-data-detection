/* Page: Jobs (and the job table used by Home)
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* time left for a running job in a list, from how long it has run and how far it is (rough: the queue wait is included) */
function rowEta(j) {
  const t0 = Date.parse((j.created || "").replace(" ", "T")); if (!t0) return "";
  const el = (Date.now() - t0) / 1000; return "about " + fmtDur(el * (1 - j.progress) / j.progress) + " left";
}
/* names people read: one place for every job kind and status, written in sentence case */
const JOB_LABEL = { prediction: "Prediction run", training: "Training", data_sort: "Sorting data", data_import: "Data import", kaggle_import: "Kaggle download",
  model_download: "Model download", model_import: "Model import", report_export: "Report export", robustness: "Robustness check" };
const STATUS_LABEL = { queued: "Waiting", running: "Running", succeeded: "Finished", failed: "Failed", cancelled: "Cancelled" };
const jobName = (k) => JOB_LABEL[k] || (k ? k.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()) : "Job");
const TYPE_NAME = { video: "Video", image: "Image", audio: "Audio", text: "Text", mixed: "Mixed" };
const typePill = (j) => (j && j.data_type ? `<span class="pill type t-${esc(j.data_type)}" title="Data type of this job">${TYPE_NAME[j.data_type] || esc(sentence(j.data_type))}</span>` : "");
const sentence = (s) => (s ? String(s).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()) : "");
function ago(ts) {                         // "2026-12-16 22:11:38" -> "3 min ago"
  const d = new Date(String(ts || "").replace(" ", "T")); if (isNaN(d)) return esc(ts || "");
  const s = Math.max(0, (Date.now() - d) / 1000);
  return s < 60 ? "just now" : s < 3600 ? Math.floor(s / 60) + " min ago" : s < 86400 ? Math.floor(s / 3600) + " h ago" : d.toLocaleDateString();
}
function took(j) {
  const a = new Date(String(j.started || j.created || "").replace(" ", "T")), b = j.finished ? new Date(j.finished.replace(" ", "T")) : new Date();
  if (isNaN(a)) return ""; const s = Math.max(0, Math.round((b - a) / 1000));
  return s < 60 ? s + " s" : s < 3600 ? Math.floor(s / 60) + " min " + (s % 60) + " s" : Math.floor(s / 3600) + " h " + Math.floor((s % 3600) / 60) + " min";
}
function jobWhat(j) {                       // one line: what the job works on
  const p = j.params || {}, ds = p.datasets || (p.dataset ? [p.dataset] : []);
  return [ds.length ? ds.join(", ") : (p.source_label || ""), p.model_id || p.pretrained_model || "", j.kind === "report_export" ? (p.run_id || "") : ""].filter(Boolean).join(" · ");
}
function jobTable(jobs, full) {
  if (!jobs.length) return `<div class="empty">No jobs yet.</div>`;
  const open = (j) => `#/jobs/${j.id}`;
  return `<table class="jobs"><thead><tr><th>Job</th><th>Status</th><th>Progress</th><th>Started</th>${full ? "<th>Took</th><th>By</th>" : ""}<th></th></tr></thead><tbody>${jobs.map((j) => {
    const pct = Math.round(100 * (j.progress || 0)), live = ["queued", "running"].includes(j.status);
    return `<tr class="clickrow" data-href="${open(j)}"><td><a href="${open(j)}"><b>${esc(jobName(j.kind))}</b></a> ${typePill(j)}<div class="muted small">${esc(jobWhat(j)) || esc(j.id)}</div></td>
    <td>${pill(STATUS_LABEL[j.status] || sentence(j.status), STATUS[j.status])}</td>
    <td class="prog"><div class="bar ${j.status === "failed" ? "bad" : ""}"><i style="width:${pct}%"></i></div><div class="muted small">${j.status === "queued" ? esc(j.step || "Waiting in line") : `${pct}%${j.step && live ? " · " + esc(j.step) : ""}${j.status === "running" && j.progress > 0.03 && j.created ? " · " + rowEta(j) : ""}`}</div></td>
    <td class="small" title="${esc(j.created)}">${ago(j.created)}</td>${full ? `<td class="small">${took(j)}</td><td class="small">${esc(j.user || "")}</td>` : ""}
    <td class="end">${live ? act("Watch", open(j), "eye", "live primary") : act("Details", open(j), "list")}</td></tr>`; }).join("")}</tbody></table>`;
}
document.addEventListener("click", (e) => { const r = e.target.closest("tr.clickrow"); if (r && !e.target.closest("a,button,select,input")) location.hash = r.dataset.href; });

/* ---------- jobs */
const LANES = { training: ["Training", "training, robustness check"], prediction: ["Predictions", "predictions, project runs"], light: ["Quick jobs", "sorting, imports, downloads, exports"] };
async function pageJobs(el, rest) {
  if (rest[0]) {
    const j = await api(`/jobs/${rest[0]}`);
    el.innerHTML = `<div class="card"><div class="spread"><div><h2 style="margin:0">${esc(jobName(j.kind))} ${typePill(j)}</h2><div class="muted small">${esc(jobWhat(j))}${jobWhat(j) ? " · " : ""}${esc(j.id)} · by ${esc(j.user)} · started ${esc(j.created)}</div></div><a class="btn sm" href="#/jobs">← All jobs</a></div>
      <details class="small" style="margin:8px 0"><summary>Settings of this job</summary><pre class="small">${esc(JSON.stringify(j.params, null, 2))}</pre></details><div id="jj" style="margin-top:8px"></div></div>`;
    return followJob(j.id, $("#jj"));
  }
  let shown = 30;
  el.innerHTML = `<div class="grid g3" id="lanes"></div><div class="card" style="margin-top:14px"><div class="row" style="margin-bottom:8px">
    <select id="j-st"><option value="">All jobs</option><option value="running">Running</option><option value="queued">Waiting</option><option value="failed">Failed</option><option value="succeeded">Finished</option><option value="cancelled">Cancelled</option></select>
    <span class="muted small" id="j-note">Jobs run side by side in three lanes, so a long training does not hold up a prediction or a download.</span></div>
    <div class="tbl-wrap" id="j-tbl"></div><div class="row" style="justify-content:center;margin-top:8px"><button class="btn sm hidden" id="j-more">Show more</button></div></div>`;
  const draw = async () => {
    if (!$("#j-tbl", el)) return false;
    const [jobs, q] = await Promise.all([api(`/jobs?limit=${shown + 1}${$("#j-st", el).value ? "&status=" + $("#j-st", el).value : ""}`), api("/jobs/queue")]);
    $("#lanes", el).innerHTML = Object.entries(LANES).map(([k, [l, d]]) => { const s = q[k]; return `<div class="card kpi"><span class="k-l">${l} lane</span>
      <b>${s.running} / ${s.size} <small class="muted">running</small></b><span class="k-s">${s.queued ? pill(s.queued + " waiting", "warn") : "nothing waiting"} · ${esc(d)}</span></div>`; }).join("");
    $("#j-tbl", el).innerHTML = jobTable(jobs.slice(0, shown), true);
    $("#j-more", el).classList.toggle("hidden", jobs.length <= shown);
    return jobs.some((j) => ["queued", "running"].includes(j.status));
  };
  const loop = async () => { try { const busy = await draw(); if (busy || document.hidden) S.timers.push(setTimeout(loop, document.hidden ? 8000 : 3000)); } catch { /* the page was left */ } };
  $("#j-st", el).onchange = () => { shown = 30; draw(); };
  $("#j-more", el).onclick = () => { shown += 50; draw(); };
  await draw(); S.timers.push(setTimeout(loop, 3000));
}

