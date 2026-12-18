/* In-app results: training dashboard, prediction runs, and the evidence inspector.
   Everything is drawn here from the API (JSON + a few evidence pictures): nothing needs a report download.
   Loaded before app.js; uses its helpers (api, $, esc, fmt, pill, ...) when a page is opened. */
"use strict";

/* ---------------------------------------------------------------- small chart helpers (plain SVG) */
const C_AI = "#c0392b", C_REAL = "#1e8449", C_UNC = "#d68910", C_BLUE = "#2e6ad1";
const vcolour = (v) => ({ "Likely AI-generated": C_AI, "Uncertain": C_UNC, "Likely real": C_REAL }[v] || "#888");
const kpi = (label, value, sub = "", cls = "") => `<div class="card kpi ${cls}"><span class="k-l">${esc(label)}</span><b>${value}</b><span class="k-s">${sub}</span></div>`;

function histSvg(bins, thr) {                // score histogram with the verdict bands behind it
  const W = 460, H = 150, pad = 22, bw = (W - 2 * pad) / bins.length, mx = Math.max(1, ...bins.map((b) => b.count));
  const x = (p) => pad + p * (W - 2 * pad);
  let s = `<svg viewBox="0 0 ${W} ${H}" class="chart" role="img" aria-label="Histogram of AI probabilities">
    <rect x="${x(0)}" y="8" width="${x(thr.real_below) - x(0)}" height="${H - 36}" fill="${C_REAL}" opacity=".08"/>
    <rect x="${x(thr.real_below)}" y="8" width="${x(thr.ai_above) - x(thr.real_below)}" height="${H - 36}" fill="${C_UNC}" opacity=".10"/>
    <rect x="${x(thr.ai_above)}" y="8" width="${x(1) - x(thr.ai_above)}" height="${H - 36}" fill="${C_AI}" opacity=".08"/>`;
  bins.forEach((b, i) => {
    const h = (H - 40) * b.count / mx, mid = (b.from + b.to) / 2;
    const col = mid < thr.real_below ? C_REAL : mid > thr.ai_above ? C_AI : C_UNC;
    s += `<rect x="${pad + i * bw + 2}" y="${H - 28 - h}" width="${bw - 4}" height="${h}" rx="3" fill="${col}"><title>${b.from.toFixed(1)}–${b.to.toFixed(1)}: ${b.count} files</title></rect>`;
    if (b.count) s += `<text x="${pad + i * bw + bw / 2}" y="${H - 31 - h}" text-anchor="middle" font-size="10" fill="currentColor">${b.count}</text>`;
  });
  s += `<line x1="${pad}" x2="${W - pad}" y1="${H - 28}" y2="${H - 28}" stroke="currentColor" opacity=".3"/>`;
  [0, .25, .5, .75, 1].forEach((p) => { s += `<text x="${x(p)}" y="${H - 12}" text-anchor="middle" font-size="10" fill="currentColor" opacity=".7">${p}</text>`; });
  return s + `</svg>`;
}

function stackBar(vc, total) {               // one horizontal bar split by verdict
  const order = ["Likely AI-generated", "Uncertain", "Likely real"];
  return `<div class="stackbar">${order.map((k) => vc[k] ? `<i style="width:${100 * vc[k] / total}%;background:${vcolour(k)}" title="${esc(k)}: ${vc[k]}">${vc[k]}</i>` : "").join("")}</div>
    <div class="legend">${order.map((k) => `<span><i style="background:${vcolour(k)}"></i>${esc(k)} <b>${vc[k] || 0}</b></span>`).join("")}</div>`;
}

function curveSvg(scores, thr, peak) {       // temporal suspicion curve over the sampled frames
  if (!scores || !scores.length) return `<div class="empty">No per-frame scores for this file type.</div>`;
  const W = 520, H = 170, L = 34, R = 10, T = 10, B = 26, n = scores.length;
  const x = (i) => L + (n === 1 ? (W - L - R) / 2 : i * (W - L - R) / (n - 1)), y = (p) => T + (1 - p) * (H - T - B);
  const pts = scores.map((p, i) => `${x(i).toFixed(1)},${y(p).toFixed(1)}`).join(" ");
  let s = `<svg viewBox="0 0 ${W} ${H}" class="chart" role="img" aria-label="AI score of each sampled frame">
    <rect x="${L}" y="${y(1)}" width="${W - L - R}" height="${y(thr.ai_above) - y(1)}" fill="${C_AI}" opacity=".08"/>
    <rect x="${L}" y="${y(thr.ai_above)}" width="${W - L - R}" height="${y(thr.real_below) - y(thr.ai_above)}" fill="${C_UNC}" opacity=".10"/>
    <rect x="${L}" y="${y(thr.real_below)}" width="${W - L - R}" height="${y(0) - y(thr.real_below)}" fill="${C_REAL}" opacity=".08"/>`;
  [0, .5, 1].forEach((p) => { s += `<text x="${L - 6}" y="${y(p) + 3}" text-anchor="end" font-size="10" fill="currentColor" opacity=".7">${p}</text>`; });
  s += `<polyline points="${pts}" fill="none" stroke="${C_BLUE}" stroke-width="2"/>`;
  scores.forEach((p, i) => { s += `<circle cx="${x(i)}" cy="${y(p)}" r="${i + 1 === peak ? 5 : 3}" fill="${i + 1 === peak ? C_AI : C_BLUE}"><title>frame ${i + 1}: ${p.toFixed(3)}</title></circle>`; });
  const step = Math.max(1, Math.ceil(n / 12));
  scores.forEach((_, i) => { if (i % step === 0 || i + 1 === peak) s += `<text x="${x(i)}" y="${H - 8}" text-anchor="middle" font-size="10" fill="currentColor" opacity=".7">${i + 1}</text>`; });
  return s + `</svg>`;
}

function driverBars(signals, max = 8) {      // local SHAP drivers: red towards AI, green towards real
  const sg = (signals || []).slice(0, max), m = Math.max(1e-9, ...sg.map((x) => Math.abs(x.shap)));
  if (!sg.length) return `<div class="empty">No measurements.</div>`;
  return `<div class="drivers">${sg.map((x) => `<div class="drv" title="${esc(x.meaning || "")}">
      <span class="d-n">${esc(x.label)}<small>${esc(x.group || "")} · value ${(+x.value).toPrecision(4)}</small></span>
      <span class="d-b"><i style="width:${100 * Math.abs(x.shap) / m}%;background:${x.shap > 0 ? C_AI : C_REAL}"></i></span>
      <span class="d-v" style="color:${x.shap > 0 ? C_AI : C_REAL}">${x.shap > 0 ? "+" : ""}${(+x.shap).toFixed(4)}</span></div>`).join("")}</div>
    <div class="legend small"><span><i style="background:${C_AI}"></i>pushes towards AI</span><span><i style="background:${C_REAL}"></i>pushes towards real</span></div>`;
}

function loadImg(img, url) {                  // pictures need the login token, so fetch them first
  blobUrl(url).then((u) => { img.src = u; }).catch(() => { img.alt = "picture not available"; });
}

/* ---------------------------------------------------------------- the evidence inspector (one file) */
/* d = { filename, verdict, p_fake, p_forensic, p_embedding, thresholds, peak_frame, peak_p, frame_scores, signals, summary,
         top_frames:[{rank, frame, p_frame, url}], images:{name:url}, warnings, model } */
function inspector(el, d) {
  const thr = d.thresholds || { real_below: 0.35, ai_above: 0.65 };
  const cls = { "Likely AI-generated": "v-ai", "Uncertain": "v-unc", "Likely real": "v-real" }[d.verdict] || "";
  const topDriver = (d.signals || [])[0];
  el.innerHTML = `<div class="insp">
    <div class="grid g4">
      ${kpi("Ensemble p_fake", `<span style="color:${vcolour(d.verdict)}">${fmt(d.p_fake, 3)}</span>`,
        `forensic ${fmt(d.p_forensic, 2)}${d.p_embedding != null ? ` · pretrained ${fmt(d.p_embedding, 2)}` : ""}`)}
      ${kpi("Verdict tier", `<span class="verdict ${cls}" style="font-size:19px">${esc(d.verdict)}</span>`, `&lt; ${thr.real_below} real · &gt; ${thr.ai_above} AI`)}
      ${kpi("Peak suspicion frame", d.peak_frame ? `#${d.peak_frame} <small class="muted">/ ${(d.frame_scores || []).length}</small>` : "–",
        d.peak_p != null ? `p_frame ${fmt(d.peak_p, 3)}` : "no frames for this type")}
      ${kpi("Top forensic driver", topDriver ? `<span style="font-size:15px;color:${topDriver.shap > 0 ? C_AI : C_REAL}">${esc(topDriver.label)}</span>` : "–",
        topDriver ? `SHAP ${topDriver.shap > 0 ? "+" : ""}${(+topDriver.shap).toFixed(4)}` : "")}
    </div>
    <div class="gauge" style="margin:14px 0 4px"><i style="left:${(100 * (d.p_fake ?? 0)).toFixed(1)}%"></i></div>
    <div class="spread small muted"><span>likely real</span><span>uncertain</span><span>likely AI</span></div>
    <div class="card" style="margin-top:12px"><h3 class="cap">Grounded evidence summary</h3>
      <ul class="sumlist">${(d.summary || []).map((x) => `<li>${esc(x)}</li>`).join("") || "<li class='muted'>No summary available.</li>"}</ul>
      ${(d.warnings || []).length ? `<p class="small muted">Warnings: ${esc(d.warnings.join("; "))}</p>` : ""}</div>
    <div class="card" id="i-tf" style="margin-top:12px"></div>
    <div class="grid g2" style="margin-top:12px">
      <div class="card"><h3 class="cap">Temporal suspicion curve${d.frame_scores?.length ? ` (frames 1–${d.frame_scores.length})` : ""}</h3>${curveSvg(d.frame_scores, thr, d.peak_frame)}</div>
      <div class="card"><h3 class="cap">Local SHAP forensic drivers</h3>${driverBars(d.signals)}</div></div>
    <div class="imgs" id="i-extra" style="margin-top:12px"></div></div>`;
  const tf = $("#i-tf", el);
  const frames = d.top_frames || [];
  if (frames.length) {
    tf.innerHTML = `<h3 class="cap">Top suspicious frames – heatmaps (red regions drove the AI score)</h3><div class="imgs frames3">${frames.map((f, i) =>
      `<figure><img alt="heatmap of frame ${f.frame}"><figcaption>Frame #${f.frame} · p_frame ${fmt(f.p_frame, 3)}</figcaption></figure>`).join("")}</div>`;
    $$("img", tf).forEach((im, i) => loadImg(im, frames[i].url));
  } else if (d.images?.heatmap) {
    tf.innerHTML = `<h3 class="cap">Heatmap of the most suspicious frame</h3><div class="imgs frames3"><figure><img alt="heatmap"><figcaption>red regions drove the AI score</figcaption></figure></div>`;
    loadImg($("img", tf), d.images.heatmap);
  } else tf.remove();
  const extra = { frames: "Sampled frames with their AI score", audio: "Waveform and spectrogram", snapshot: "Full evidence snapshot" };
  for (const [k, cap] of Object.entries(extra)) if (d.images?.[k]) {
    const f = document.createElement("figure"); f.innerHTML = `<img alt="${cap}"><figcaption>${cap}</figcaption>`; $("#i-extra", el).append(f); loadImg($("img", f), d.images[k]);
  }
}

/* ---------------------------------------------------------------- training dashboard (screenshot: stages, KPIs, leaderboard, log, charts) */
async function trainingDashboard(el, dt, dets) {
  let d;
  try { d = await api(`/detectors/${dt}/dashboard?log_lines=120`); }
  catch (e) { el.innerHTML = `<div class="card empty">No ${esc(dt)} detector yet. ${can("train.run") ? `<a href="#/train">Train one</a>` : "Ask an admin to train one."}</div>`; return; }
  const k = d.kpis, ch = d.charts;
  const titles = { roc: "ROC curves (out-of-fold)", confusion: "Confusion matrix", score_histogram: "Score separation", model_comparison: "Algorithm comparison",
    calibration: "Reliability curve (calibration)", cost_curve: "Error cost by threshold (missed fake costs more)",
    feature_importance: "Global forensic importance (SHAP)", embedding_map: "Embedding map (PCA + K-Means)" };
  const cm = d.confusion;
  el.innerHTML = `${d.note ? `<div class="card warnbox">⚠ ${esc(d.note)}</div>` : ""}
    <div class="card hero"><div class="spread"><div><h2 style="margin:0">One-click training result · ${esc(dt)}</h2>
      <div class="muted small">Trained ${esc(d.trained_at)} · ${k.n_files} files · pretrained model: ${esc(d.pretrained_model?.id || "none")}</div></div>
      ${can("train.run") ? `<a class="btn primary" href="#/train">Train again</a>` : ""}</div></div>
    <div class="stages">${d.stages.map((s) => `<div class="stage ${s.ok ? "ok" : "off"}"><span class="s-n">STAGE ${String(s.n).padStart(2, "0")}</span><b>${esc(s.title)}</b><span class="s-d">${s.ok ? "✓ " : "– "}${esc(s.detail)}</span></div>`).join("")}</div>
    <div class="grid g4" style="margin-top:14px">
      ${kpi("Blend ROC-AUC (out-of-fold)", fmt(k.AUC, 4), `${k.n_files} validated files`, "big")}
      ${kpi("F1-score (@0.50)", fmt(k.F1, 4), `accuracy ${pct(k.Accuracy)}`, "big")}
      ${kpi("Brier calibration", fmt(k.Brier, 4), `log loss ${fmt(k.LogLoss, 3)} · uncertain ${pct(k.uncertain_share || 0)}`, "big")}
      ${kpi("Saved checkpoints", `${k.checkpoints.length} <small class="muted">files</small>`, `forensic weight ${k.weight_forensic}`, "big")}
    </div>
    ${d.advice?.length ? `<div class="card" style="margin-top:14px"><h3 class="cap">What these results mean</h3>${d.advice.map((a) => `<div class="chk ${a.level === "warn" ? "warn" : a.level === "error" ? "bad" : "ok"}"><span class="ic">${a.level === "warn" ? "!" : a.level === "error" ? "✕" : "✓"}</span><div><b>${esc(a.title)}</b><div class="small muted">${esc(a.detail || "")}</div></div></div>`).join("")}</div>` : ""}
    <div class="grid g2 tight" style="margin-top:14px">
      <div class="card"><h3 class="cap">Model progression leaderboard</h3><div class="tbl-wrap"><table class="lb"><tr><th>Model</th><th class="num">ROC-AUC</th><th class="num">F1</th><th class="num">Precision</th><th class="num">Recall</th><th class="num">Log loss</th><th class="num">Brier</th></tr>
        ${d.leaderboard.map((r) => `<tr class="${r.final ? "final" : ""}"><td>${esc(r.model)}</td><td class="num">${fmt(r.AUC, 4)}</td><td class="num">${fmt(r.F1, 4)}</td><td class="num">${fmt(r.Precision, 4)}</td><td class="num">${fmt(r["Recall (TPR)"], 4)}</td><td class="num">${fmt(r.LogLoss, 4)}</td><td class="num">${fmt(r.Brier, 4)}</td></tr>`).join("")}</table></div>
        <h3 class="cap" style="margin-top:16px">Algorithms tried (cross-validated)</h3><div class="tbl-wrap"><table><tr><th>Branch</th><th>Algorithm</th><th class="num">AUC</th><th class="num">Log loss</th><th class="num">Accuracy</th><th></th></tr>
        ${d.algorithms.map((c) => `<tr><td>${esc(c.branch)}</td><td>${esc(c.model)}</td><td class="num">${fmt(c.AUC)}</td><td class="num">${fmt(c.LogLoss)}</td><td class="num">${fmt(c.Accuracy)}</td><td>${c.selected ? pill("selected", "ok") : ""}</td></tr>`).join("")}</table></div></div>
      <div class="card"><h3 class="cap">Training telemetry log <span class="live">● recorded</span></h3><pre class="log telemetry">${esc(d.training_log || "The log of the training job is no longer available.")}</pre></div></div>
    <div class="grid g3" style="margin-top:14px">
      <div class="card"><h3 class="cap">ROC curves</h3><img class="chartimg" data-c="roc" alt="ROC curves"></div>
      <div class="card"><h3 class="cap">Confusion matrix (threshold 0.50)</h3>
        ${cm.TP != null ? `<div class="cmx"><div></div><div class="h">pred. real</div><div class="h">pred. AI</div><div class="h v">actual real</div><div class="c ok">${cm.TN}</div><div class="c bad">${cm.FP}</div><div class="h v">actual AI</div><div class="c bad">${cm.FN}</div><div class="c ok">${cm.TP}</div></div>` : ""}
        <img class="chartimg" data-c="confusion" alt="Confusion matrix" style="margin-top:8px"></div>
      <div class="card"><h3 class="cap">Global forensic SHAP <span class="muted small">(explains the forensic branch only)</span></h3>${d.importance.length ? `<div class="drivers">${(() => { const m = Math.max(...d.importance.map((x) => x.mean_abs_shap)); return d.importance.slice(0, 12).map((x) => `<div class="drv"><span class="d-n">${esc(x.label)}<small>${esc(x.group)}</small></span><span class="d-b"><i style="width:${100 * x.mean_abs_shap / m}%;background:${C_BLUE}"></i></span><span class="d-v">${(+x.mean_abs_shap).toFixed(3)}</span></div>`).join(""); })()}</div>` : `<img class="chartimg" data-c="feature_importance" alt="SHAP">`}</div></div>
    <details class="card" style="margin-top:14px"><summary><b>More charts</b></summary><div class="imgs" id="more-ch" style="margin-top:10px">${ch.filter((c) => !["roc", "confusion"].includes(c)).map((c) => `<figure><img data-c="${c}" alt="${esc(titles[c] || c)}"><figcaption>${esc(titles[c] || c)}</figcaption></figure>`).join("")}</div></details>
    <details class="card" style="margin-top:14px"><summary><b>Threshold table</b> – what each cut-off would do</summary><div class="tbl-wrap"><table><tr><th class="num">Threshold</th><th class="num">Accuracy</th><th class="num">Precision</th><th class="num">Recall</th><th class="num">Specificity</th><th class="num">F1</th><th class="num">FP</th><th class="num">FN</th></tr>
      ${d.thresholds.map((r) => `<tr><td class="num">${r.threshold}</td><td class="num">${fmt(r.Accuracy)}</td><td class="num">${fmt(r.Precision)}</td><td class="num">${fmt(r["Recall (TPR)"])}</td><td class="num">${fmt(r["Specificity (TNR)"])}</td><td class="num">${fmt(r.F1)}</td><td class="num">${r.FP}</td><td class="num">${r.FN}</td></tr>`).join("")}</table></div></details>`;
  $$("img[data-c]", el).forEach((im) => loadImg(im, `${API}/detectors/${dt}/charts/${im.dataset.c}`));
  const lg = $(".telemetry", el); if (lg) lg.scrollTop = lg.scrollHeight;
}

/* ---------------------------------------------------------------- prediction runs */
async function runsList(el) {
  const runs = await api("/predictions?limit=60");
  el.innerHTML = `<div class="card"><div class="spread"><h2>Prediction runs</h2><span class="muted small">Click a run to see its results here – no download needed.</span></div>
    ${runs.length ? `<div class="tbl-wrap"><table><tr><th>Run</th><th>When</th><th>Source</th><th class="num">Files</th><th>Verdicts</th><th>Status</th><th></th></tr>
    ${runs.map((r) => { const vc = r.verdict_counts || {}, n = r.n_files || 0;
      return `<tr><td><a class="nowrap" href="#/results/runs/${esc(r.run_id)}">${esc(r.run_id)}</a><div class="muted small">by ${esc(r.user)}</div></td><td class="small nowrap">${esc(r.created)}</td><td>${esc(r.source || "")}</td><td class="num">${n || "–"}</td>
      <td style="min-width:170px" data-sort="${n ? aiCount(vc) / n : ""}">${n ? `<div class="stackbar mini">${["Likely AI-generated", "Uncertain", "Likely real"].map((k) => vc[k] ? `<i style="width:${100 * vc[k] / n}%;background:${vcolour(k)}" title="${esc(k)}: ${vc[k]}"></i>` : "").join("")}</div>` : ""}</td>
      <td>${pill(STATUS_LABEL[r.status] || sentence(r.status), STATUS[r.status])}</td><td class="nowrap end">${act("Open", "#/results/runs/" + esc(r.run_id), "open")} ${S.user.role !== "viewer" && !["queued", "running"].includes(r.status) ? `<button class="btn sm ghost danger" data-rm="${esc(r.run_id)}">Delete</button>` : ""}</td></tr>`; }).join("")}</table></div>`
      : `<div class="empty">No predictions yet. Run one on the <a href="#/test">Test</a> page.</div>`}</div>`;
  $$("[data-rm]", el).forEach((b) => b.onclick = () => modal(`<h2>Delete run ${esc(b.dataset.rm)}?</h2><p>Its results and snapshots are deleted from the app (exported reports are kept). Your original files are not touched.</p>
    <div class="row end"><button class="btn" data-close>Cancel</button><button class="btn danger" id="rm-ok">Delete</button></div>`,
    (m) => $("#rm-ok", m).onclick = guard(async () => { await api(`/assets/runs/${b.dataset.rm}`, { method: "DELETE" }); closeModal(); toast("Run deleted", "ok"); route(); })));
}

async function runDashboard(el, runId, opts = {}) {
  let a;
  try { a = await api(`/predictions/${runId}/analysis`); }
  catch (e) { el.innerHTML = `<div class="card error">${esc(e.message)}</div>`; return; }
  const n = a.n_files, vc = a.verdicts, thr = a.thresholds;
  const lab = a.labelled_eval, ov = a.overlap_with_training;
  const models = Object.entries(a.models);
  el.innerHTML = `${opts.compact ? "" : `<div class="row" style="margin-bottom:12px"><a class="btn sm act" href="#/results/runs">${ico("back")}<span>All runs</span></a></div>`}
    <div class="grid g4">
      ${kpi("Files scored", n, `${Object.entries(a.by_type).map(([m, v]) => `${v.n} ${m}`).join(" · ")}`)}
      ${kpi("Likely AI-generated", `<span style="color:${C_AI}">${vc["Likely AI-generated"] || 0}</span>`, `${pct((vc["Likely AI-generated"] || 0) / n)} of files`)}
      ${kpi("Uncertain", `<span style="color:${C_UNC}">${vc["Uncertain"] || 0}</span>`, `${thr.real_below}–${thr.ai_above}: needs a person`)}
      ${kpi("Likely real", `<span style="color:${C_REAL}">${vc["Likely real"] || 0}</span>`, `mean p_fake ${fmt(a.mean_p, 3)}`)}
    </div>
    ${ov?.n ? `<div class="card warnbox" style="margin-top:12px">⚠ ${ov.n} of ${n} files were also used for training, so their scores look better than they are. Test on files the model has not seen.</div>` : ""}
    ${lab ? `<div class="card" style="margin-top:12px"><h3 class="cap">Check against known labels (${lab.n} files, ${esc(lab.used)})</h3>
      <div class="grid g4"><div class="stat"><span>Accuracy</span><b>${pct(lab.Accuracy)}</b></div><div class="stat"><span>AUC</span><b>${fmt(lab.AUC, 3)}</b></div><div class="stat"><span>F1</span><b>${fmt(lab.F1, 3)}</b></div>
      <div class="stat"><span>AI found / missed</span><b>${lab.TP} / ${lab.FN}</b><span>real passed / flagged ${lab.TN} / ${lab.FP}</span></div></div></div>` : ""}
    <div class="grid g2 tight" style="margin-top:12px">
      <div class="card"><h3 class="cap">Verdict split</h3>${stackBar(vc, n)}
        <h3 class="cap" style="margin-top:16px">Score distribution</h3>${histSvg(a.histogram, thr)}</div>
      <div class="card"><h3 class="cap">How the files were checked</h3>
        <div class="tbl-wrap"><table><tr><th>Type</th><th>Models</th><th class="num">AUC</th><th class="num">Acc.</th><th class="num">Trained on</th></tr>
        ${models.map(([m, v]) => `<tr><td>${esc(m)}</td><td class="small">${esc(v.forensic)}${v.embedding ? " + " + esc(v.embedding) : ""}</td><td class="num">${fmt(v.AUC, 3)}</td><td class="num">${pct(v.Accuracy)}</td><td class="num">${v.n_train} files</td></tr>`).join("") || `<tr><td colspan="5" class="empty">No model details.</td></tr>`}</table></div>
        <div class="row" style="margin-top:10px;flex-wrap:wrap">${Object.entries(a.checks || {}).map(([k, ok]) => pill((ok ? "✓ " : "✕ ") + k, ok ? "ok" : "bad")).join("")}</div>
        ${a.not_scored?.length ? `<p class="small" style="color:var(--bad)">Not scored: ${esc(a.not_scored.slice(0, 5).join(", "))}${a.not_scored.length > 5 ? "…" : ""}</p>` : ""}
        <p class="small muted" style="margin-top:8px">${a.seconds ? `Scored in ${a.seconds} s. ` : ""}Source: ${esc(a.source || "")}${a.datasets?.length ? " · datasets: " + esc(a.datasets.join(", ")) : ""}</p>
        <div class="row" style="margin-top:8px"><button class="btn sm" id="r-csv">Download predictions.csv</button>${opts.compact ? `<a class="btn sm" href="#/results/runs/${esc(runId)}">Open full results</a>` : ""}<a class="btn sm" href="#/reports">Reports (PDF, Word, Excel…)</a></div></div></div>
    ${a.evidence_for.length ? `<div class="card" style="margin-top:12px"><div class="spread" style="flex-wrap:wrap;gap:8px"><h3 class="cap" style="margin:0">Prediction snapshots <span class="muted" style="text-transform:none">(most suspicious frame with heatmap; click to inspect)</span></h3>
      <select id="g-v"><option value="">All verdicts</option><option>Likely AI-generated</option><option>Uncertain</option><option>Likely real</option></select></div><div class="gallery" id="g-box"></div></div>` : ""}
    <div class="card" style="margin-top:12px"><div class="spread" style="flex-wrap:wrap;gap:8px"><h3 class="cap" style="margin:0">Predictions</h3>
      <div class="row"><input id="r-q" placeholder="Search file name" style="width:180px"><select id="r-v"><option value="">All verdicts</option><option>Likely AI-generated</option><option>Uncertain</option><option>Likely real</option></select>
      ${Object.keys(a.by_type).length > 1 ? `<select id="r-t"><option value="">All types</option>${Object.keys(a.by_type).map((m) => `<option>${esc(m)}</option>`).join("")}</select>` : ""}
      <select id="r-s"><option value="p_fake|1">Highest probability first</option><option value="p_fake|0">Lowest probability first</option><option value="filename|0">File name</option></select></div></div>
      <div class="tbl-wrap"><table id="r-tab"></table></div><div class="row end small" id="r-pg" style="margin-top:8px"></div></div>
    <div id="r-insp" class="card hidden" style="margin-top:12px"></div>`;
  $("#r-csv", el).onclick = () => download(`${API}/predictions/${runId}/files/predictions.csv`, "predictions.csv");
  const gal = guard(async () => {
    const g = await api(`/predictions/${runId}/gallery?limit=24${$("#g-v", el)?.value ? "&verdict=" + encodeURIComponent($("#g-v", el).value) : ""}`);
    $("#g-box", el).innerHTML = g.items.map((x, i) => `<figure class="gcard" data-f="${esc(x.filename)}" style="border-color:${vcolour(x.verdict)}"><img alt="heatmap of ${esc(x.filename)}">
      <figcaption><b>${fmt(x.p_fake, 2)}</b> ${esc(x.verdict || "")}<br><span class="muted small">${esc(x.filename)}${x.peak_frame ? " · frame " + x.peak_frame : ""}</span></figcaption></figure>`).join("") || `<div class="empty">No snapshots for this filter.</div>`;
    $$("#g-box img", el).forEach((im, i) => loadImg(im, g.items[i].url));
    $$("#g-box .gcard", el).forEach((f) => f.onclick = () => openEvidence(runId, f.dataset.f, el));
  });
  if ($("#g-box", el)) { gal(); $("#g-v", el).onchange = gal; }
  const st = { off: 0, lim: 25, total: 0 };
  const load = guard(async () => {
    const [sort, desc] = $("#r-s", el).value.split("|");
    const qs = new URLSearchParams({ sort, desc: desc === "1", limit: st.lim, offset: st.off });
    if ($("#r-v", el).value) qs.set("verdict", $("#r-v", el).value);
    if ($("#r-t", el)?.value) qs.set("data_type", $("#r-t", el).value);
    if ($("#r-q", el).value) qs.set("q", $("#r-q", el).value);
    const r = await api(`/predictions/${runId}/items?${qs}`); st.total = r.total;
    $("#r-tab", el).innerHTML = `<tr><th>File</th><th>Type</th><th class="num">p_fake</th><th style="width:140px"></th><th>Verdict</th><th class="num">Forensic</th><th class="num">Pretrained</th><th></th></tr>` +
      (r.items.map((x) => `<tr class="rowlink" data-f="${esc(x.filename)}"><td>${esc(x.filename)}${x.seen_in_training ? ` ${pill("seen in training", "warn")}` : ""}${x.note ? `<div class="small muted">${esc(x.note)}</div>` : ""}</td><td>${esc(x.type)}</td>
        <td class="num"><b>${fmt(x.p_fake, 3)}</b></td><td><div class="mbar"><i style="width:${100 * x.p_fake}%;background:${vcolour(x.verdict)}"></i></div></td><td>${verdictPill(x.verdict)}</td>
        <td class="num">${fmt(x.p_forensic, 2)}</td><td class="num">${fmt(x.p_embedding, 2)}</td><td>${a.evidence_for.includes(x.filename) ? `<button class="btn sm">Inspect</button>` : `<span class="muted small">no evidence page</span>`}</td></tr>`).join("") || `<tr><td colspan="8" class="empty">No file matches.</td></tr>`);
    $("#r-pg", el).innerHTML = `<span>${st.total ? st.off + 1 : 0}–${Math.min(st.total, st.off + st.lim)} of ${st.total}</span><button class="btn sm" id="r-prev" ${st.off ? "" : "disabled"}>‹</button><button class="btn sm" id="r-next" ${st.off + st.lim < st.total ? "" : "disabled"}>›</button>`;
    $("#r-prev", el).onclick = () => { st.off = Math.max(0, st.off - st.lim); load(); };
    $("#r-next", el).onclick = () => { st.off += st.lim; load(); };
    $$("tr.rowlink", el).forEach((tr) => { if (a.evidence_for.includes(tr.dataset.f)) tr.onclick = () => openEvidence(runId, tr.dataset.f, el); });
  });
  ["r-v", "r-t", "r-s"].forEach((id) => { const c = $("#" + id, el); if (c) c.onchange = () => { st.off = 0; load(); }; });
  let tm; $("#r-q", el).oninput = () => { clearTimeout(tm); tm = setTimeout(() => { st.off = 0; load(); }, 300); };
  load();
}

async function openEvidence(runId, filename, root) {
  const box = $("#r-insp", root);
  box.classList.remove("hidden"); box.innerHTML = `<div class="empty">Loading evidence…</div>`; box.scrollIntoView({ behavior: "smooth", block: "nearest" });
  const r = await api(`/predictions/${runId}/evidence?filename=${encodeURIComponent(filename)}`);
  const e = r.evidence || {}, row = r.row, s = await api("/info").catch(() => ({}));
  const thr = s.verdict ? { real_below: s.verdict.likely_real_below, ai_above: s.verdict.likely_ai_above } : { real_below: 0.35, ai_above: 0.65 };
  box.innerHTML = `<div class="spread"><h2 style="margin:0">${esc(filename)}</h2><button class="btn sm" id="i-close">Close</button></div><div id="i-body" style="margin-top:12px"></div>`;
  $("#i-close", box).onclick = () => box.classList.add("hidden");
  inspector($("#i-body", box), { filename, verdict: row.verdict, p_fake: row.p_fake, p_forensic: row.p_forensic, p_embedding: row.p_embedding, thresholds: thr,
    peak_frame: e.peak_frame, peak_p: e.peak_p, frame_scores: e.frame_scores, signals: e.signals, summary: e.summary, warnings: row.note ? [row.note] : [],
    top_frames: r.top_frames?.length ? r.top_frames : r.urls?.heat ? [{ rank: 1, frame: e.peak_frame, p_frame: e.peak_p, url: r.urls.heat }] : [], images: { snapshot: r.urls?.snapshot } });
}

/* ---------------------------------------------------------------- the Results page: tabs for training and predictions */
async function pageResults(el, rest) {
  const tab = rest[0] === "runs" ? "runs" : "training";
  el.innerHTML = `<div class="tabs"><button data-t="training" class="${tab === "training" ? "active" : ""}">Training results</button>
    <button data-t="runs" class="${tab === "runs" ? "active" : ""}">Predictions</button></div><div id="res-body"></div>`;
  $$(".tabs button", el).forEach((b) => b.onclick = () => { location.hash = b.dataset.t === "runs" ? "#/results/runs" : "#/results"; });
  const body = $("#res-body", el);
  if (tab === "runs") return rest[1] ? runDashboard(body, rest[1]) : runsList(body);
  const dets = await api("/detectors");
  const dt = rest[0] || (dets.find((d) => d.trained) || dets[0]).data_type;
  body.innerHTML = `<div class="row" style="margin-bottom:12px"><label>Data type<select id="rs-dt">${opts(dets.map((d) => [d.data_type, d.data_type + (d.trained ? "" : " (not trained)")]), dt)}</select></label></div><div id="rs"></div>`;
  $("#rs-dt", body).onchange = (e) => location.hash = "#/results/" + e.target.value;
  await trainingDashboard($("#rs", body), dt, dets);
}
