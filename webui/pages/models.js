/* Page: Pretrained models
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- pretrained models */
async function pageModels(el, rest) {
  const dt = rest[0] || "";
  const m = await api("/models" + (dt ? `?data_type=${dt}` : ""));
  const fam = await api("/models/families").catch(() => ({ families: [], plugins: [] }));
  const famOpts = fam.families.map((f) => [f.id, `${f.label} (${f.data_types.join(", ")})`]);
  const famTypes = Object.fromEntries(fam.families.map((f) => [f.id, f.data_types]));
  el.innerHTML = `<div class="spread"><div class="row"><label>Data type<select id="m-dt"><option value="">All</option>${opts(TYPES.slice(1), dt)}</select></label></div>
      <span class="muted small">Local copies are kept in ${esc(m.store_folder)} and work without internet. Download says “unauthenticated”? <a href="#/settings">Add a token in Settings → Model access</a>.</span></div>
    <div class="card" style="margin-top:12px"><div class="spread"><div><b>Recommended free models</b>
      <div class="small muted">${m.auto.models.map((id) => `${esc(id)} ${m.auto.missing.includes(id) ? pill("missing", "warn") : pill("on this computer", "ok")}`).join(" · ")}<br>
      ${m.auto.enabled ? "Missing models are downloaded automatically when the app starts and the first time training needs them." : "Automatic download is switched off (configs/models.json → auto_download)."}</div></div>
      ${can("models.manage") && m.auto.missing.length ? `<button class="btn primary" id="m-auto">Download all recommended (${m.auto.missing.length})</button>` : ""}</div></div>
    <div class="grid g2" style="margin-top:12px">${m.models.map((x) => `<div class="card"><div class="spread"><b>${esc(x.label)}</b>
        ${x.problem ? pill("needs repair", "bad") + `<div class="small" style="color:var(--bad)">${esc(x.problem)}</div>` : ""}${x.local_dir ? pill("your folder · offline", "ok") : x.downloaded ? pill("local copy · offline", "ok") : x.in_huggingface_cache ? pill("in Hugging Face cache", "info") : pill("online only")}</div>
      <div class="muted small" style="margin:6px 0">${esc(x.id)} · ${x.local_dir ? `<code title="used where it is">${esc(x.local_dir)}</code>` : `<code>${esc(x.repo)}</code>`} · ~${x.approx_size_mb || Math.round(x.local_size_mb) || "?"} MB · for ${x.data_types.join(", ")}
        ${Object.entries(m.default).filter(([, v]) => v === x.id).map(([k]) => pill("default for " + k, "accent")).join(" ")}</div>
      <div class="small">${pill("family: " + (x.family_label || x.family), "info")}</div>
      <div class="muted small">${esc(x.lecture || "")}</div>${x.used_by && x.used_by.length ? `<div class="small">${pill("used by trained " + x.used_by.join(", "), "info")}</div>` : ""}
      ${can("models.manage") ? `<div class="row" style="margin-top:10px">${x.repo ? `<button class="btn sm primary" data-dl="${x.id}">${x.downloaded ? "Update from internet" : "Download"}</button>` : ""}
        ${x.in_huggingface_cache && !x.downloaded ? `<button class="btn sm" data-cache="${x.id}">Copy from cache</button>` : ""}
        ${x.local_dir ? "" : `<button class="btn sm" data-imp="${x.id}">Import a folder…</button>`}
        ${(x.downloaded || x.in_huggingface_cache) && !x.local_dir ? `<button class="btn sm danger" data-del="${x.id}">Delete downloaded copy</button>` : ""}
        ${x.custom ? `<button class="btn sm danger" data-rmm="${x.id}">Remove</button>` : ""}</div>` : ""}</div>`).join("")}</div>
    <div class="card" id="m-job-card" style="margin-top:12px"><h2>Model jobs</h2><div id="m-job" class="muted small">Downloads and imports run in the background; follow them here.</div></div>
    ${can("models.manage") ? `<div class="card" style="margin-top:12px"><div class="spread"><div><h2>Use a model that is already on this computer</h2>
      <div class="muted small">Point to a folder you downloaded (it holds config.json and model.safetensors), or to a folder that contains several. The model is added to the list and works offline. The folder is used where it is: nothing is copied, changed or deleted.</div></div>
      <button class="btn primary" id="lm-open">Add local model…</button></div></div>
    <div class="card" style="margin-top:12px"><h2>Add another Hugging Face model</h2><div class="field-row">
      <label>Id<input id="c-id" placeholder="clip-vit-b32-laion"></label><label>Hugging Face repo<input id="c-repo" placeholder="laion/CLIP-ViT-B-32-laion2B-s34B-b79K"></label>
      <label>Family<select id="c-fam">${opts(famOpts, "clip")}</select></label>
      <label>Label<input id="c-label" placeholder="CLIP ViT-B/32 (LAION)"></label><button class="btn primary" id="c-add">Add</button></div></div>
    <div class="card" style="margin-top:12px"><h2>Model families</h2>
      <div class="muted small">A family says what kind of model it is and what the app does with it. Every image family (CLIP, ResNet, ViT …) gives a frozen fingerprint of each frame; each model is loaded with the class its own config.json names. Add a family for another kind of model; built-in families and families still used by a model cannot be removed.</div>
      <div class="tbl-wrap" style="margin-top:8px"><table><tr><th>Family</th><th>Used for</th><th>Data types</th><th>Recognised model types</th><th>Models</th><th></th></tr>
      ${fam.families.map((f) => `<tr><td><b>${esc(f.label)}</b> <span class="muted small">${esc(f.id)}</span></td><td class="small">${esc(f.plugin_label)}</td><td class="small">${esc(f.data_types.join(", "))}</td>
        <td class="small"><code>${esc((f.model_types || []).join(", ") || "-")}</code></td><td class="small">${esc(f.models.join(", ") || "-")}</td>
        <td>${f.builtin ? pill("built-in") : f.models.length ? pill("in use", "info") : `<button class="btn sm danger" data-rmf="${esc(f.id)}">Remove</button>`}</td></tr>`).join("")}</table></div>
      <div class="field-row" style="margin-top:10px">
        <label>Id<input id="f-id" placeholder="siglip"></label><label>Name<input id="f-label" placeholder="SigLIP"></label>
        <label>Used for<select id="f-plugin">${opts(fam.plugins.map((p) => [p.id, `${p.label} (${p.data_types.join(", ")})`]), "clip_embedding")}</select></label>
        <label>Model types (config.json)<input id="f-types" placeholder="siglip, siglip_vision_model"></label>
        <button class="btn primary" id="f-add">Add family</button></div></div>` : ""}`;
  $("#m-dt").onchange = (e) => location.hash = "#/models/" + e.target.value;
  const after = () => setTimeout(route, 600);
  if ($("#m-auto")) $("#m-auto").onclick = guard(async () => followJob((await api("/models/auto-download", { method: "POST" })).id, $("#m-job"), after));
  api("/jobs?limit=5").then((js) => { const r = js.find((j) => j.kind === "model_download" && ["queued", "running"].includes(j.status)); if (r && !$("#m-job").dataset.f) { $("#m-job").dataset.f = 1; followJob(r.id, $("#m-job"), after); } }).catch(() => {});
  $$("[data-dl]", el).forEach((b) => b.onclick = guard(async () => followJob((await api(`/models/${b.dataset.dl}/download${b.textContent.startsWith("Update") ? "?force=true" : ""}`, { method: "POST" })).id, $("#m-job"), after)));
  $$("[data-cache]", el).forEach((b) => b.onclick = guard(async () => followJob((await api(`/models/${b.dataset.cache}/import`, { method: "POST", body: {} })).id, $("#m-job"), after)));
  $$("[data-imp]", el).forEach((b) => b.onclick = () => modal(`<h2>Import ${esc(b.dataset.imp)} from a folder</h2>
      <p class="muted small">A folder on this computer with config.json and the weights (*.safetensors), e.g. copied from a USB stick. Leave empty to copy it from the Hugging Face cache.</p>
      <label>Folder<div class="row"><input id="mi-f" class="grow" placeholder="D:\\models\\clip-vit-base-patch32"></div></label>
      <div class="row end" style="margin-top:12px"><button class="btn" data-close>Cancel</button><button class="btn primary" id="mi-ok">Import</button></div>`,
    (m) => { attachBrowse($("#mi-f", m), { marker: "config.json", badge: "model" }); $("#mi-ok", m).onclick = guard(async () => { const j = await api(`/models/${b.dataset.imp}/import`, { method: "POST", body: { folder: $("#mi-f", m).value || null } }); closeModal(); followJob(j.id, $("#m-job"), after); }); }));
  $$("[data-del]", el).forEach((b) => b.onclick = () => { const x = m.models.find((y) => y.id === b.dataset.del);
    modal(`<h2>Delete ${esc(x.label)}?</h2>
      <p class="small">This removes the downloaded or imported copy (${Math.round(x.local_size_mb)} MB) from this app's model store. You can download it again later.</p>
      ${x.used_by.length ? `<p class="small" style="color:var(--bad)"><b>Warning:</b> the trained ${esc(x.used_by.join(", "))} detector was made with this model and needs it to score new files. Deleting it will stop those predictions until you download the model again.</p>` : ""}
      ${x.in_huggingface_cache ? `<label class="chk small"><input type="checkbox" id="md-cache"> Also delete the copy in the Hugging Face cache on this computer</label>` : ""}
      <div class="row end" style="margin-top:12px"><button class="btn" data-close>Cancel</button><button class="btn danger" id="md-ok">Delete</button></div>`,
      (mm) => $("#md-ok", mm).onclick = guard(async () => { const r = await api(`/models/${x.id}/local?force=true${$("#md-cache", mm) && $("#md-cache", mm).checked ? "&include_cache=true" : ""}`, { method: "DELETE" });
        closeModal(); toast(r.message, "ok"); route(); })); });
  $$("[data-rmm]", el).forEach((b) => b.onclick = guard(async () => { await api(`/models/${b.dataset.rmm}`, { method: "DELETE" }); route(); }));
  if (can("models.manage")) $("#lm-open").onclick = () => modal(`<h2>Add a model from this computer</h2>
      <p class="muted small">Browse to the folder that holds the model (it has config.json and model.safetensors), or to a folder that contains several. It is read on the computer that runs the app (in Docker: a mounted folder).</p>
      <div class="row"><input id="lm-f" class="grow" placeholder="Click Browse, or type a path"><button class="btn sm" id="lm-scan">Check</button></div>
      <div id="lm-found" style="margin-top:10px"></div>
      <div id="lm-form" hidden class="stack" style="margin-top:10px">
        <div class="field-row"><label>Id<input id="lm-id"></label><label>Name in the list<input id="lm-label"></label>
          <label>Kind<select id="lm-fam">${opts(famOpts, "clip")}</select></label></div>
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
      attachBrowse($("#lm-f", m), { marker: "config.json", badge: "model", onPick: () => check() });
      $("#lm-scan", m).onclick = check;
      $("#lm-ok", m).onclick = guard(async () => {
        await api("/models/local", { method: "POST", body: { folder: pick.folder, id: $("#lm-id", m).value || null, label: $("#lm-label", m).value || null,
          family: $("#lm-fam", m).value, mode: $("#lm-copy", m).checked ? "copy" : "link", default: $("#lm-def", m).checked } });
        closeModal(); toast("Model added to the list", "ok"); route(); });
    });
  if (can("models.manage")) $("#c-add").onclick = guard(async () => {
    const f = $("#c-fam").value; const types = famTypes[f];
    await api("/models", { method: "POST", body: { id: $("#c-id").value, repo: $("#c-repo").value, family: f, label: $("#c-label").value || $("#c-id").value, data_types: types } });
    toast("Model added", "ok"); route(); });
  if (can("models.manage")) $("#f-add").onclick = guard(async () => {
    await api("/models/families", { method: "POST", body: { id: $("#f-id").value, label: $("#f-label").value || $("#f-id").value,
      plugin: $("#f-plugin").value, model_types: $("#f-types").value.split(",").map((t) => t.trim()).filter(Boolean) } });
    toast("Family added", "ok"); route(); });
  $$("[data-rmf]", el).forEach((b) => b.onclick = guard(async () => { const r = await api(`/models/families/${b.dataset.rmf}`, { method: "DELETE" }); toast(r.message, "ok"); route(); }));
}


