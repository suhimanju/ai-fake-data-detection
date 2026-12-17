/* Page: Reports
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- reports (stored by date) */
function reportRow(r) {
  return `<div class="spread" style="padding:10px 0;border-bottom:1px solid var(--line)"><div><b>${esc(r.title)}</b>
    <div class="muted small">${esc(r.created)} · ${r.project_name ? "project " + esc(r.project_name) + " · " : ""}${r.n_files ?? "?"} files · ${pill(STATUS_LABEL[r.status] || sentence(r.status), STATUS[r.status])}</div></div>
    <div class="row">${(r.files || []).map((f) =>
      `<button class="btn sm" data-dl="${esc(f.url)}" data-name="${esc(f.name)}">${esc(f.name.includes(".") ? f.name.split(".").pop().toUpperCase() : f.name)}</button>`).join("")}</div></div>`;
}
function bindReportButtons(el) { $$("[data-dl]", el).forEach((b) => b.onclick = () => download(b.dataset.dl, b.dataset.name)); }

/* Reports: one row per finished prediction run. Every format is either a download button or a "make it" button. */
const EXT_OF = { pdf: "pdf", docx: "docx", pptx: "pptx", xlsx: "xlsx", csv: "csv" };
async function pageReports(el) {
  const [runs, reps] = await Promise.all([api("/predictions?limit=200"), api("/reports?limit=500")]);
  const done = runs.filter((r) => r.status === "succeeded");
  const files = {};                                           // run id -> format -> {url, name}
  reps.forEach((r) => (r.files || []).forEach((f) => { const ext = (f.name.split(".").pop() || "").toLowerCase();
    if (EXT_OF[ext] && r.run_id) (files[r.run_id] = files[r.run_id] || {})[ext] = { url: f.url, name: f.name }; }));
  el.innerHTML = `<div class="card"><div class="spread"><div><h2 style="margin:0">Reports of your prediction runs</h2>
      <p class="muted small" style="margin:4px 0 0">Pick a run, then download a format or make the ones that are missing. Every format holds the full report.</p></div>
      <input id="r-q" type="search" placeholder="Search by run, dataset or date" style="max-width:280px"></div></div>
    <div id="r-job" class="card hidden"></div><div class="card" id="r-list" style="padding:0"></div>`;
  const draw = () => {
    const q = $("#r-q").value.trim().toLowerCase();
    const list = done.filter((r) => !q || `${r.run_id} ${(r.datasets || []).join(" ")} ${r.source || ""} ${r.created}`.toLowerCase().includes(q));
    $("#r-list").innerHTML = list.length ? `<table class="reports"><thead><tr><th>Run</th><th>Results</th><th class="nosort">Reports</th><th></th></tr></thead><tbody>${list.map((r) => {
      const have = files[r.run_id] || {}, vc = r.verdict_counts || {}, missing = FORMATS.filter(([k]) => !have[k]).map(([k]) => k);
      return `<tr><td data-sort="${esc(r.created)}"><b>${esc(r.created)}</b><div class="muted small">${esc((r.datasets || []).join(", ") || r.source || "Run")} · ${r.n_files ?? "?"} files · ${esc(r.user || "")}</div><div class="muted small">${esc(r.run_id)}</div></td>
        <td class="small" data-sort="${aiCount(vc)}">${verdictList(vc)}</td>
        <td><div class="row" style="flex-wrap:wrap">${FORMATS.map(([k, l]) => have[k]
          ? `<button class="btn sm" data-dl="${esc(have[k].url)}" data-name="${esc(have[k].name)}" title="Download ${l}">⬇ ${l}</button>`
          : `<button class="btn sm ghost" data-make="${esc(r.run_id)}|${k}" title="Make the ${l} report">+ ${l}</button>`).join("")}
</div></td>
        <td class="end">${missing.length > 1 ? `<button class="btn sm primary" data-make="${esc(r.run_id)}|${missing.join(",")}">Make all</button>` : ""} <a class="btn sm ghost" href="#/results/runs/${esc(r.run_id)}">Open results</a></td></tr>`; }).join("")}</tbody></table>`
      : `<div class="empty" style="padding:28px">No finished prediction runs${q ? " match" : " yet"}. Run predictions on the Test page, then come back for the reports.</div>`;
    bindReportButtons($("#r-list"));
    $$("[data-make]", $("#r-list")).forEach((b) => b.onclick = guard(async () => {
      const [run, fm] = b.dataset.make.split("|");
      const r = await api("/reports", { method: "POST", body: { run_id: run, formats: fm.split(",") } });
      const box = $("#r-job"); box.classList.remove("hidden"); box.scrollIntoView({ block: "nearest" });
      followJob(r.job_id, box, async () => { const [x, y] = await Promise.all([api("/predictions?limit=200"), api("/reports?limit=500")]);
        done.length = 0; done.push(...x.filter((q) => q.status === "succeeded")); Object.keys(files).forEach((k) => delete files[k]);
        y.forEach((rep) => (rep.files || []).forEach((f) => { const ext = (f.name.split(".").pop() || "").toLowerCase(); if (EXT_OF[ext] && rep.run_id) (files[rep.run_id] = files[rep.run_id] || {})[ext] = { url: f.url, name: f.name }; }));
        draw(); });
    }));
  };
  $("#r-q").oninput = draw; draw();
}

/* train / test tag of a dataset: a pill, plus (for the owner or an admin, in the list) a small selector to change it */
/* what the sorted files of one data type can be used for, read from the dataset's own tag (not guessed) */
function usageOf(d, c) {
  const labelled = c.real && c.fake, any = c.real || c.fake || c.unlabelled;
  if (!any) return "";
  if (d.purpose === "test") return pill("Testing", "ok");
  if (d.purpose === "train") return labelled ? pill("Training", "info") : pill("Needs real + AI", "warn");
  return labelled ? pill("Not tagged", "warn") : pill("Not tagged", "warn");
}
function purposeCell(d, pillOnly) {
  const label = { train: ["Train data", "info"], test: ["Test data", "ok"], untagged: ["Not tagged", "warn"] }[d.purpose || "untagged"];
  if (pillOnly || !(can("reports.write") && (can("data.all_owners") || d.owner === S.user.username))) return pill(label[0], label[1]);
  return `<select data-tag="${esc(d.id)}" class="mini" aria-label="Tag">${opts([["train", "Train data"], ["test", "Test data"], ...(d.purpose === "untagged" ? [["untagged", "Not tagged"]] : [])], d.purpose)}</select>`;
}
