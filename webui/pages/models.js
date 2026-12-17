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
        ${x.problem ? pill("needs repair", "bad") + `<div class="small" style="color:var(--bad)">${esc(x.problem)}</div>` : ""}${x.local_dir ? pill("your folder · offline", "ok") : x.downloaded ? pill("local copy · offline", "ok") : x.in_huggingface_cache ? pill("in Hugging Face cache", "info") : pill("online only")}</div>
      <div class="muted small" style="margin:6px 0">${esc(x.id)} · ${x.local_dir ? `<code title="used where it is">${esc(x.local_dir)}</code>` : `<code>${esc(x.repo)}</code>`} · ~${x.approx_size_mb || Math.round(x.local_size_mb) || "?"} MB · for ${x.data_types.join(", ")}
        ${Object.entries(m.default).filter(([, v]) => v === x.id).map(([k]) => pill("default for " + k, "accent")).join(" ")}</div>
      <div class="muted small">${esc(x.lecture || "")}</div>${x.used_by && x.used_by.length ? `<div class="small">${pill("used by trained " + x.used_by.join(", "), "info")}</div>` : ""}
      ${isAdmin() ? `<div class="row" style="margin-top:10px">${x.repo ? `<button class="btn sm primary" data-dl="${x.id}">${x.downloaded ? "Update from internet" : "Download"}</button>` : ""}
        ${x.in_huggingface_cache && !x.downloaded ? `<button class="btn sm" data-cache="${x.id}">Copy from cache</button>` : ""}
        ${x.local_dir ? "" : `<button class="btn sm" data-imp="${x.id}">Import a folder…</button>`}
        ${(x.downloaded || x.in_huggingface_cache) && !x.local_dir ? `<button class="btn sm danger" data-del="${x.id}">Delete downloaded copy</button>` : ""}
        ${x.custom ? `<button class="btn sm danger" data-rmm="${x.id}">Remove</button>` : ""}</div>` : ""}</div>`).join("")}</div>
    <div class="card" id="m-job-card" style="margin-top:12px"><h2>Model jobs</h2><div id="m-job" class="muted small">Downloads and imports run in the background; follow them here.</div></div>
    ${isAdmin() ? `<div class="card" style="margin-top:12px"><div class="spread"><div><h2>Use a model that is already on this computer</h2>
      <div class="muted small">Point to a folder you downloaded (it holds config.json and model.safetensors), or to a folder that contains several. The model is added to the list and works offline. The folder is used where it is: nothing is copied, changed or deleted.</div></div>
      <button class="btn primary" id="lm-open">Add local model…</button></div></div>
    <div class="card" style="margin-top:12px"><h2>Add another Hugging Face model</h2><div class="field-row">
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
  $$("[data-del]", el).forEach((b) => b.onclick = () => { const x = m.models.find((y) => y.id === b.dataset.del);
    modal(`<h2>Delete ${esc(x.label)}?</h2>
      <p class="small">This removes the downloaded or imported copy (${Math.round(x.local_size_mb)} MB) from this app's model store. You can download it again later.</p>
      ${x.used_by.length ? `<p class="small" style="color:var(--bad)"><b>Warning:</b> the trained ${esc(x.used_by.join(", "))} detector was made with this model and needs it to score new files. Deleting it will stop those predictions until you download the model again.</p>` : ""}
      ${x.in_huggingface_cache ? `<label class="chk small"><input type="checkbox" id="md-cache"> Also delete the copy in the Hugging Face cache on this computer</label>` : ""}
      <div class="row end" style="margin-top:12px"><button class="btn" data-close>Cancel</button><button class="btn danger" id="md-ok">Delete</button></div>`,
      (mm) => $("#md-ok", mm).onclick = guard(async () => { const r = await api(`/models/${x.id}/local?force=true${$("#md-cache", mm) && $("#md-cache", mm).checked ? "&include_cache=true" : ""}`, { method: "DELETE" });
        closeModal(); toast(r.message, "ok"); route(); })); });
  $$("[data-rmm]", el).forEach((b) => b.onclick = guard(async () => { await api(`/models/${b.dataset.rmm}`, { method: "DELETE" }); route(); }));
  if (isAdmin()) $("#lm-open").onclick = () => modal(`<h2>Add a model from this computer</h2>
      <p class="muted small">Browse to the folder that holds the model (it has config.json and model.safetensors), or to a folder that contains several. It is read on the computer that runs the app (in Docker: a mounted folder).</p>
      <div class="row"><input id="lm-f" class="grow" placeholder="Click Browse, or type a path"><button class="btn" id="lm-browse">Browse…</button><button class="btn" id="lm-scan">Check</button></div>
      <div id="lm-pick" hidden class="card" style="margin-top:10px;max-height:260px;overflow:auto;padding:8px"></div>
      <div id="lm-found" style="margin-top:10px"></div>
      <div id="lm-form" hidden class="stack" style="margin-top:10px">
        <div class="field-row"><label>Id<input id="lm-id"></label><label>Name in the list<input id="lm-label"></label>
          <label>Kind<select id="lm-fam">${opts([["clip", "CLIP (video, image)"], ["wav2vec2", "wav2vec 2.0 (audio)"], ["gpt2", "GPT-2 (text)"]], "clip")}</select></label></div>
        <label class="chk"><input type="checkbox" id="lm-copy"> Copy it into the app's model store (leave off to use the folder where it is)</label>
        <label class="chk"><input type="checkbox" id="lm-def"> Use it by default for its data types</label></div>
      <div class="row end" style="margin-top:12px"><button class="btn" data-close>Cancel</button><button class="btn primary" id="lm-ok" disabled>Add to list</button></div>`,
    (m) => {
      let pick = null;
      const choose = (f) => { pick = f; $("#lm-f", m).value = f.folder; $("#lm-form", m).hidden = false; $("#lm-id", m).value = f.id || f.name; $("#lm-label", m).value = f.name + " (this computer)";
        if (f.family) $("#lm-fam", m).value = f.family; $("#lm-ok", m).disabled = !f.ok || !f.family; };
      const check = guard(async () => {
        const r = await api("/models/local/scan", { method: "POST", body: { folder: $("#lm-f", m).value } });
        $("#lm-found", m).innerHTML = r.found.length ? r.found.map((f, i) => `<div class="row" style="margin:4px 0"><button class="btn sm" data-i="${i}" ${f.registered ? "disabled" : ""}>${f.registered ? "Already added" : "Choose"}</button>
            <span class="grow small"><b>${esc(f.name)}</b> ${f.family ? pill(f.family, "info") : ""} ${f.ok && !f.problem ? pill("ready", "ok") : pill(f.problem || "not usable", "bad")} <span class="muted">${f.size_mb} MB</span></span></div>`).join("")
          : `<div class="empty">${esc(r.message)}</div>`;
        $$("[data-i]", m).forEach((b) => b.onclick = () => choose(r.found[+b.dataset.i]));
        if (r.found.length === 1 && !r.found[0].registered) choose(r.found[0]);
      });
      const show = guard(async (path) => {
        const r = await api("/models/local/browse?path=" + encodeURIComponent(path || ""));
        const box = $("#lm-pick", m); box.hidden = false;
        box.innerHTML = `<div class="row" style="margin-bottom:6px">${r.path ? `<button class="btn sm" data-go="${esc(r.parent)}">↑ Up</button>` : ""}<b class="small grow" style="overflow-wrap:anywhere">${esc(r.path || "This computer")}</b>
          ${r.is_model ? `<button class="btn sm primary" data-use="${esc(r.path)}">Use this folder</button>` : r.path ? `<button class="btn sm" data-use="${esc(r.path)}">Look inside this folder</button>` : ""}</div>` +
          (r.entries.length ? r.entries.map((e) => `<div class="row" style="padding:3px 0"><button class="btn sm ghost grow" style="text-align:left" data-go="${esc(e.path)}">📁 ${esc(e.name)}</button>
            ${e.is_model ? pill("model", "ok") + `<button class="btn sm primary" data-use="${esc(e.path)}">Select</button>` : ""}</div>`).join("") : `<div class="muted small">No sub-folders here.</div>`) +
          (r.truncated ? `<div class="muted small">Only the first 500 folders are shown. Type the path instead.</div>` : "");
        $$("[data-go]", box).forEach((b) => b.onclick = () => show(b.dataset.go));
        $$("[data-use]", box).forEach((b) => b.onclick = () => { $("#lm-f", m).value = b.dataset.use; box.hidden = true; check(); });
      });
      $("#lm-browse", m).onclick = () => show(($("#lm-f", m).value || "").trim());
      $("#lm-scan", m).onclick = check;
      $("#lm-ok", m).onclick = guard(async () => {
        await api("/models/local", { method: "POST", body: { folder: pick.folder, id: $("#lm-id", m).value || null, label: $("#lm-label", m).value || null,
          family: $("#lm-fam", m).value, mode: $("#lm-copy", m).checked ? "copy" : "link", default: $("#lm-def", m).checked } });
        closeModal(); toast("Model added to the list", "ok"); route(); });
    });
  if (isAdmin()) $("#c-add").onclick = guard(async () => {
    const fam = $("#c-fam").value; const types = { clip: ["video", "image"], wav2vec2: ["audio"], gpt2: ["text"] }[fam];
    await api("/models", { method: "POST", body: { id: $("#c-id").value, repo: $("#c-repo").value, family: fam, label: $("#c-label").value || $("#c-id").value, data_types: types } });
    toast("Model added", "ok"); route(); });
}


