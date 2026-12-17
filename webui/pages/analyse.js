/* Page: Analyse one file
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- analyse one file */
async function pageAnalyse(el) {
  el.innerHTML = `<div class="grid g2">
    <div class="card"><h2>1. Choose the file</h2>
      <div class="field-row"><label>Type of data<select id="a-type">${opts(TYPES, "auto")}</select></label>
      <label class="switch" style="padding-bottom:8px"><input type="checkbox" id="a-heat" checked><span></span> Heatmap (slower)</label></div>
      <div class="drop" id="a-drop" style="margin-top:12px"><b>Drop a video, picture, audio or text file</b>
        <div class="row"><label class="btn sm">Choose a file<input type="file" id="a-file" hidden></label></div></div>
      <div id="a-prev" style="margin-top:12px"></div>
      <div class="row end" style="margin-top:12px"><button class="btn primary" id="a-go" disabled>Analyse</button></div>
    </div>
    <div class="card" id="a-res"><h2>2. Result</h2><div class="empty">The verdict and the evidence appear here.</div></div>
  </div>
  <div class="card" id="a-hist"></div>`;
  let file = null;
  const pick = (f) => {
    file = f; $("#a-go").disabled = !f;
    const u = URL.createObjectURL(f), t = f.type || "";
    $("#a-prev").innerHTML = `<div class="muted small">${esc(f.name)} · ${mb(f.size)}</div>` +
      (t.startsWith("video") ? `<video class="preview" src="${u}" controls muted></video>` : t.startsWith("image") ? `<img class="preview" src="${u}">` :
        t.startsWith("audio") ? `<audio src="${u}" controls style="width:100%"></audio>` : "");
  };
  $("#a-file").onchange = (e) => e.target.files[0] && pick(e.target.files[0]);
  const d = $("#a-drop");
  d.ondragover = (e) => { e.preventDefault(); d.classList.add("over"); }; d.ondragleave = () => d.classList.remove("over");
  d.ondrop = (e) => { e.preventDefault(); d.classList.remove("over"); e.dataTransfer.files[0] && pick(e.dataTransfer.files[0]); };
  $("#a-go").onclick = guard(async () => {
    const fd = new FormData(); fd.append("file", file); fd.append("data_type", $("#a-type").value); fd.append("heatmap", $("#a-heat").checked);
    $("#a-go").disabled = true; $("#a-res").innerHTML = `<h2>2. Result</h2><div class="empty">Measuring the evidence… (videos take 10–60 s)</div>`;
    try { const r = await api("/analyses", { method: "POST", body: fd }); showAnalysis(r, $("#a-res")); loadHistory(); }
    finally { $("#a-go").disabled = false; }
  });
  const loadHistory = guard(async () => {
    const h = await api("/analyses?limit=10");
    $("#a-hist").innerHTML = `<h2>Recent analyses</h2>` + (h.length ? `<div class="tbl-wrap scroll-x"><table><tr><th>File</th><th>Type</th><th>p_fake</th><th>Verdict</th><th>When</th></tr>${h.map((x) =>
      `<tr><td><a href="#" data-a="${x.analysis_id}">${esc(x.filename)}</a></td><td>${esc(x.data_type)}</td><td>${fmt(x.p_fake, 2)}</td><td>${verdictPill(x.verdict)}</td><td class="small">${esc(x.created)}</td></tr>`).join("")}</table></div>` : `<div class="empty">None yet</div>`);
    $$("[data-a]", $("#a-hist")).forEach((a) => a.onclick = guard(async (e) => { e.preventDefault(); showAnalysis(await api(`/analyses/${a.dataset.a}`), $("#a-res")); }));
  });
  loadHistory();
}

async function showAnalysis(r, el) {
  el.innerHTML = `<h2>2. Result: ${esc(r.filename)}</h2><div id="a-insp"></div>`;
  inspector($("#a-insp", el), { ...r, thresholds: { real_below: r.thresholds.likely_real_below, ai_above: r.thresholds.likely_ai_above },
    summary: r.summary && r.summary.length ? r.summary : r.evidence, images: r.image_urls });
}

