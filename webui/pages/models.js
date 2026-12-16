/* Page: Pretrained models
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- pretrained models */
async function pageModels(el, rest) {
  const dt = rest[0] || "";
  const m = await api("/models" + (dt ? `?data_type=${dt}` : ""));
  el.innerHTML = `<div class="spread"><div class="row"><label>Data type<select id="m-dt"><option value="">All</option>${opts(TYPES.slice(1), dt)}</select></label></div>
      <span class="muted small">Local copies are kept in ${esc(m.store_folder)} and work without internet. Download says “unauthenticated”? <a href="#/settings">Add a token in Settings → Model access</a>.</span></div>
    <div class="card" style="margin-top:12px"><div class="spread"><div><b>Recommended free models</b>
      <div class="small muted">${m.auto.models.map((id) => `${esc(id)} ${m.auto.missing.includes(id) ? pill("missing", "warn") : pill("on this computer", "ok")}`).join(" · ")}<br>
      ${m.auto.enabled ? "Missing models are downloaded automatically when the app starts and the first time training needs them." : "Automatic download is switched off (configs/models.json → auto_download)."}</div></div>
      ${isAdmin() && m.auto.missing.length ? `<button class="btn primary" id="m-auto">Download all recommended (${m.auto.missing.length})</button>` : ""}</div></div>
    <div class="grid g2" style="margin-top:12px">${m.models.map((x) => `<div class="card"><div class="spread"><b>${esc(x.label)}</b>
        ${x.problem ? pill("needs repair", "bad") + `<div class="small" style="color:var(--bad)">${esc(x.problem)}</div>` : ""}${x.downloaded ? pill("local copy · offline", "ok") : x.in_huggingface_cache ? pill("in Hugging Face cache", "info") : pill("online only")}</div>
      <div class="muted small" style="margin:6px 0">${esc(x.id)} · <code>${esc(x.repo)}</code> · ~${x.approx_size_mb || "?"} MB · for ${x.data_types.join(", ")}
        ${Object.entries(m.default).filter(([, v]) => v === x.id).map(([k]) => pill("default for " + k, "accent")).join(" ")}</div>
      <div class="muted small">${esc(x.lecture || "")}</div>
      ${isAdmin() ? `<div class="row" style="margin-top:10px"><button class="btn sm primary" data-dl="${x.id}">${x.downloaded ? "Update from internet" : "Download"}</button>
        ${x.in_huggingface_cache && !x.downloaded ? `<button class="btn sm" data-cache="${x.id}">Copy from cache</button>` : ""}
        <button class="btn sm" data-imp="${x.id}">Import a folder…</button>
        ${x.downloaded ? `<button class="btn sm danger" data-del="${x.id}">Delete local copy</button>` : ""}
        ${x.custom ? `<button class="btn sm danger" data-rmm="${x.id}">Remove</button>` : ""}</div>` : ""}</div>`).join("")}</div>
    <div class="card" id="m-job-card"><h2>Model jobs</h2><div id="m-job" class="muted small">Downloads and imports run in the background; follow them here.</div></div>
    ${isAdmin() ? `<div class="card"><h2>Add another Hugging Face model</h2><div class="field-row">
      <label>Id<input id="c-id" placeholder="clip-vit-b32-laion"></label><label>Hugging Face repo<input id="c-repo" placeholder="laion/CLIP-ViT-B-32-laion2B-s34B-b79K"></label>
      <label>Family<select id="c-fam">${opts([["clip", "CLIP (video, image)"], ["wav2vec2", "wav2vec 2.0 (audio)"], ["gpt2", "GPT-2 (text)"]], "clip")}</select></label>
      <label>Label<input id="c-label" placeholder="CLIP ViT-B/32 (LAION)"></label><button class="btn primary" id="c-add">Add</button></div></div>` : ""}`;
  $("#m-dt").onchange = (e) => location.hash = "#/models/" + e.target.value;
  const after = () => setTimeout(route, 600);
  if ($("#m-auto")) $("#m-auto").onclick = guard(async () => followJob((await api("/models/auto-download", { method: "POST" })).id, $("#m-job"), after));
  api("/jobs?limit=5").then((js) => { const r = js.find((j) => j.kind === "model_download" && ["queued", "running"].includes(j.status)); if (r && !$("#m-job").dataset.f) { $("#m-job").dataset.f = 1; followJob(r.id, $("#m-job"), after); } }).catch(() => {});
  $$("[data-dl]", el).forEach((b) => b.onclick = guard(async () => followJob((await api(`/models/${b.dataset.dl}/download${b.textContent.startsWith("Update") ? "?force=true" : ""}`, { method: "POST" })).id, $("#m-job"), after)));
  $$("[data-cache]", el).forEach((b) => b.onclick = guard(async () => followJob((await api(`/models/${b.dataset.cache}/import`, { method: "POST", body: {} })).id, $("#m-job"), after)));
  $$("[data-imp]", el).forEach((b) => b.onclick = () => modal(`<h2>Import ${esc(b.dataset.imp)} from a folder</h2>
      <p class="muted small">A folder on this computer with config.json and the weights (*.safetensors), e.g. copied from a USB stick. Leave empty to copy it from the Hugging Face cache.</p>
      <label>Folder<input id="mi-f" placeholder="D:\\models\\clip-vit-base-patch32"></label>
      <div class="row end" style="margin-top:12px"><button class="btn" data-close>Cancel</button><button class="btn primary" id="mi-ok">Import</button></div>`,
    (m) => $("#mi-ok", m).onclick = guard(async () => { const j = await api(`/models/${b.dataset.imp}/import`, { method: "POST", body: { folder: $("#mi-f", m).value || null } }); closeModal(); followJob(j.id, $("#m-job"), after); })));
  $$("[data-del]", el).forEach((b) => b.onclick = guard(async () => { await api(`/models/${b.dataset.del}/local`, { method: "DELETE" }); route(); }));
  $$("[data-rmm]", el).forEach((b) => b.onclick = guard(async () => { await api(`/models/${b.dataset.rmm}`, { method: "DELETE" }); route(); }));
  if (isAdmin()) $("#c-add").onclick = guard(async () => {
    const fam = $("#c-fam").value; const types = { clip: ["video", "image"], wav2vec2: ["audio"], gpt2: ["text"] }[fam];
    await api("/models", { method: "POST", body: { id: $("#c-id").value, repo: $("#c-repo").value, family: fam, label: $("#c-label").value || $("#c-id").value, data_types: types } });
    toast("Model added", "ok"); route(); });
}


