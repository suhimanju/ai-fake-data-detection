/* Page: Settings (model access, training guidance)
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- settings: model access + training guidance */
async function modelAccessCard(el) {
  const a = await api("/models/access");
  const scopes = a.scopes;
  el.innerHTML = `<h2>Model access (downloading pretrained models)</h2>
    <p class="small muted">If a download says <b>unauthenticated</b>, <b>401</b>, <b>403</b> or <b>rate limit</b>, add a free Hugging Face token (type “Read”) from huggingface.co/settings/tokens. A token set as an <b>environment variable</b> wins over one saved here, which wins over one in configs/model_access.json. Tokens are never shown again after saving.</p>
    <table><tr><th>For</th><th>Status</th><th>New token</th><th>Environment variable name</th></tr>${scopes.map((s) => `<tr><td>${esc(s.label)}</td>
      <td>${s.token_set ? pill("set · " + s.source + " · " + s.masked, "ok") : pill("not set", "warn")}</td>
      <td><input type="password" data-tok="${s.scope}" placeholder="hf_… (empty = keep)" autocomplete="off" style="width:100%"></td>
      <td><input data-env="${s.scope}" value="${esc(s.token_env)}" placeholder="HF_TOKEN" style="width:130px"></td></tr>`).join("")}</table>
    <details style="margin:10px 0"><summary>Network settings</summary><div class="field-row" style="margin-top:8px">
      <label>Mirror / endpoint<input id="ma-ep" value="${esc(a.endpoint || "")}" placeholder="https://huggingface.co"></label>
      <label>Web proxy<input id="ma-px" value="${esc(a.proxy || "")}" placeholder="http://proxy:8080"></label>
      <label>Time-out (seconds)<input type="number" id="ma-to" min="5" max="600" value="${a.timeout_seconds}"></label></div></details>
    <div class="row"><button class="btn primary" id="ma-save">Save</button>
      <select id="ma-model" style="max-width:240px"><option value="">Test sign-in only</option></select><button class="btn" id="ma-test">Test</button></div>
    <div id="ma-res" class="small" style="margin-top:10px"></div>
    <p class="muted small">Other places: configs/model_access.json (a token typed there is plain text: do not share the file) and the tokens file ${esc(a.tokens_file)}. See docs/AUTHENTICATION.md.</p>`;
  api("/models").then((m) => { $("#ma-model", el).insertAdjacentHTML("beforeend", m.models.map((x) => `<option value="${esc(x.id)}">${esc(x.label)}</option>`).join("")); }).catch(() => {});
  $("#ma-save", el).onclick = guard(async () => {
    const tokens = {}, env = {};
    $$("[data-tok]", el).forEach((i) => { if (i.value.trim()) tokens[i.dataset.tok] = i.value.trim(); });
    $$("[data-env]", el).forEach((i) => { env[i.dataset.env] = i.value.trim(); });
    await api("/models/access", { method: "PUT", body: { endpoint: $("#ma-ep", el).value, proxy: $("#ma-px", el).value, timeout_seconds: +$("#ma-to", el).value, tokens, token_env: env } });
    toast("Model access saved", "ok"); modelAccessCard(el);
  });
  $("#ma-test", el).onclick = guard(async () => {
    $("#ma-res", el).textContent = "Testing…";
    const r = await api("/models/access/test", { method: "POST", body: { model_id: $("#ma-model", el).value || null } });
    $("#ma-res", el).innerHTML = (r.checks || [r]).map((c) => `<div class="chk ${c.ok ? "ok" : "bad"}"><span class="ic">${c.ok ? "✓" : "✕"}</span><div>${esc(c.message || c.title || "")}${c.fix ? `<div>→ ${esc(c.fix)}</div>` : ""}</div></div>`).join("");
  });
}
/* Data access: how the server signs in to dataset sources (Kaggle). The secret lives in an environment variable only. */
async function dataAccessCard(el) {
  const k = await api("/datasets/kaggle/status");
  el.innerHTML = `<h2>Data access (downloading datasets from Kaggle)</h2>
    <p class="small muted">The Kaggle token is read from an <b>environment variable</b> on the server, the same way as the Hugging Face token. It is never saved by the app, never shown after you set it and never written to a log. Create it on kaggle.com → Settings → API.</p>
    <table><tr><th>Source</th><th>Status</th><th>Environment variable</th></tr><tr><td>Kaggle</td>
      <td>${k.configured ? pill("set · " + k.source + (k.masked ? " · " + k.masked : ""), "ok") : pill("not set", "warn")}</td>
      <td class="small"><code>${esc(k.env[0])}</code> or <code>${esc(k.env[1])}</code></td></tr></table>
    <div class="row" style="margin-top:10px"><button class="btn" id="da-test" ${k.configured ? "" : "disabled"}>Test the sign-in</button></div>
    <div id="da-res" class="small" style="margin-top:10px"></div>
    <p class="muted small">Windows: <code>$env:KAGGLE_API_TOKEN = "KGAT_…"</code> then start the app from the same window. Docker: put it in the <code>.env</code> file. The variable names can be changed in configs/data_access.json. See docs/KAGGLE.md.</p>`;
  $("#da-test", el).onclick = guard(async () => {
    $("#da-res", el).textContent = "Asking Kaggle…";
    try { const r = await api("/datasets/kaggle/test", { method: "POST" }); $("#da-res", el).innerHTML = `<div class="chk ok"><span class="ic">✓</span><div>${esc(r.message)}</div></div>`; }
    catch (e) { $("#da-res", el).innerHTML = `<div class="chk bad"><span class="ic">✕</span><div>${esc(e.message)}</div></div>`; }
  });
}
async function guidanceCard(el) {
  const g = await api("/system/training-guidance");
  el.innerHTML = `<h2>Training guidance</h2><p class="small muted">The numbers behind the warnings on the Train page.</p><div class="field-row">
    <label>Recommended files per class<input type="number" id="g-rec" value="${g.recommended_files_per_class}"></label>
    <label>Warn below (per class)<input type="number" id="g-min" value="${g.min_files_per_class_warn}"></label>
    <label>Large dataset: files<input type="number" id="g-lf" value="${g.large_dataset_files}"></label>
    <label>Large dataset: GB<input type="number" step="0.5" id="g-lg" value="${g.large_dataset_gb}"></label>
    <label>Partial set: files per class<input type="number" id="g-pp" value="${g.partial_default_per_class}"></label>
    <label>Ask about a ZIP bigger than (MB)<input type="number" id="g-zp" min="1" value="${g.zip_prompt_mb}"></label></div>
    <p class="small muted">Bigger sets than these limits always ask you first: import everything, or part of it with a size you choose. Nothing is cut automatically.</p>
    <div class="row end" style="margin-top:10px"><button class="btn primary" id="g-ok">Save</button></div>`;
  $("#g-ok", el).onclick = guard(async () => { await api("/system/training-guidance", { method: "PUT", body: { recommended_files_per_class: +$("#g-rec", el).value,
    min_files_per_class_warn: +$("#g-min", el).value, large_dataset_files: +$("#g-lf", el).value, large_dataset_gb: +$("#g-lg", el).value, partial_default_per_class: +$("#g-pp", el).value,
    zip_prompt_mb: Math.max(1, +$("#g-zp", el).value || 500) } });
    S.lim = null; toast("Saved", "ok"); });
}

