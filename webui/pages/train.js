/* Page: Train
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
"use strict";
/* ---------- train */
async function pageTrain(el) {
  if (!can("train.run")) { el.innerHTML = `<div class="card empty">Only an admin can train. Ask an admin, or use Test to check files with a trained detector.</div>`; return; }
  let [models, L] = await Promise.all([api("/models"), limits()]);
  let dt = S.trainType || "video", all = [], access = null;
  const sel = new Set(JSON.parse(sessionStorage.getItem("aivd_train_sel") || "[]"));
  el.innerHTML = `<div class="grid g2 tight"><div class="stack">
      <div class="card"><h2>1. What kind of data?</h2>${seg("t-dt", DT, dt)}</div>
      <div class="card"><div class="spread"><h2>2. Datasets to train on</h2><button class="btn sm" id="t-new">+ New dataset</button></div>
        <p class="muted small">Only datasets tagged <b>train</b> are listed. Tick one or more. Only labelled files (real or AI-generated) are used for training.</p>
        <div id="t-list"></div>
        <details style="margin-top:12px" id="t-add"><summary>Add or upload training files</summary><div style="margin-top:10px" id="t-addbox"></div></details></div>
      <div class="card"><h2>3. Model and amount of data</h2><div class="stack">
        <label>Pretrained model<select id="t-m"></select></label>
        <div><label style="margin-bottom:6px">Where does the model come from?</label>
          ${seg("t-src", [["local", "My local copy (no internet)"], ["auto", "Local copy, or download once if missing"], ["online", "Internet every time"]], "auto")}
          <div class="small muted" style="margin-top:6px">A local copy is the same as offline: the model is read from this computer and works without internet.</div></div>
        <div id="t-mchk"></div><div id="t-acc"></div>
        <div><label style="margin-bottom:6px">How much data?</label>${seg("t-amt", [["all", "All files"], ["part", "Partial set"]], "all")}
          <span id="t-partbox" class="hidden"> <input type="number" id="t-n" min="1" value="${L.partial_default_per_class}" style="width:90px"> files per class (chosen at random)</span>
          <div class="small" id="t-bigmsg" style="margin-top:6px"></div></div>
        <div><label style="margin-bottom:6px">If the pretrained model cannot be loaded</label>${seg("t-fail", [["continue", "Continue with forensic measurements only (recommended)"], ["stop", "Stop and tell me"]], "continue")}</div>
        <label class="switch"><input type="checkbox" id="t-rob"><span></span> Also run the robustness check (compression, resizing, noise)</label></div></div>
    </div><div class="stack">
      <div class="card"><h2>Check before training</h2><div id="t-pf"><div class="empty">Choose datasets to see the checks.</div></div>
        <div class="row end" style="margin-top:12px"><button class="btn primary" id="t-go" disabled>Start training</button></div></div>
      <div class="card"><h2>Progress</h2><div id="t-job"><div class="empty">Steps: sort the data → measure every file → compare algorithms with cross-validation → train the final detector → charts.</div></div><div id="t-out"></div></div>
    </div></div>`;
  const usable = (x) => x.downloaded || x.in_huggingface_cache;
  const srcVal = () => $("input[name=t-src]:checked").value;
  const setSrc = (v) => { const r = $(`input[name=t-src][value=${v}]`); if (r) r.checked = true; };
  const stateOf = (x) => x.problem ? "⚠ needs repair" : x.downloaded ? `✓ local copy · ${x.local_size_mb} MB` : x.in_huggingface_cache ? "✓ in Hugging Face cache" : "⬇ not downloaded";
  const fillModels = (first) => {
    const list = models.models.filter((x) => x.data_types.includes(dt));
    const prev = first ? null : $("#t-m").value;
    if (first || !list.some((x) => usable(x))) setSrc(list.some((x) => usable(x)) ? "local" : "auto");   // a copy exists: use it
    const src = srcVal();
    let pick = list.find((x) => x.id === prev) || list.find((x) => x.id === models.default[dt]);
    if (src === "local" && !(pick && usable(pick))) pick = list.find((x) => usable(x)) || pick;
    $("#t-m").innerHTML = list.map((x) => `<option value="${x.id}" ${pick && pick.id === x.id ? "selected" : ""} ${src === "local" && !usable(x) ? "disabled" : ""}>${esc(x.label)} — ${stateOf(x)}</option>`).join("") + `<option value="none">None (forensic measurements only)</option>`;
  };
  const modelCheck = async () => {
    const id = $("#t-m").value, box = $("#t-mchk"), src = srcVal();
    if (id === "none") { box.innerHTML = `<div class="small muted">Forensic measurements only: no model is needed or downloaded.</div>`; return; }
    try {
      const c = await api(`/models/${id}/check`);
      if (!document.body.contains(box)) return;           // the page was left while waiting
      const good = c.local, internet = src === "online";
      $("#t-acc").style.display = good && !internet ? "none" : "";
      const next = internet ? "You chose \"Internet every time\", so the model is loaded from the internet and this copy is ignored. Choose \"My local copy\" to use it offline."
        : good ? "Nothing will be downloaded." : src === "local" ? "Training will not start: you chose the local copy only. Download it first." : c.action === "copy_cache" ? "It will be copied from the cache, no download." : "It will be downloaded once when training starts.";
      box.innerHTML = `<div class="chk ${good ? "ok" : src === "local" ? "bad" : "warn"}"><span class="ic">${good ? "✓" : src === "local" ? "✕" : "!"}</span><div><b>${good ? (internet ? "Local copy found, but not used" : "Local copy found: works offline") : "No usable local copy"}</b>
        <div class="small muted">${internet && good ? "" : esc(c.message) + " "}${esc(next)}${good ? `<br>${esc(c.path)} · ${c.size_mb} MB · ${esc(c.weights_file || "")}` : ""}</div>
        ${!good && can("train.run") ? `<div class="row" style="margin-top:6px"><button class="btn sm primary" id="t-dlnow">${c.action === "copy_cache" ? "Copy from cache now" : c.action === "repair" ? "Repair now" : "Download now"}</button></div><div id="t-dljob"></div>` : ""}</div></div>`;
      const b = $("#t-dlnow"); if (b) b.onclick = guard(async () => { b.disabled = true;
        const j = await api(`/models/${id}/${c.action === "copy_cache" ? "import" : "download"}`, { method: "POST", body: c.action === "copy_cache" ? {} : undefined });
        followJob(j.id, $("#t-dljob"), async () => { models = await api("/models"); fillModels(false); modelCheck(); check(); }); });
    } catch (e) { if (box) box.innerHTML = ""; }
  };
  const accessChip = async () => {
    const box = $("#t-acc"); if (!box) return;
    try { access = await api("/models/access"); const sc = access.scopes.find((s) => s.scope === dt), df = access.scopes.find((s) => s.scope === "default");
      const ok = sc?.token_set || df?.token_set;
      box.innerHTML = ok ? `<div class="note ok"><span class="ic">✓</span><span>Signed in to the model hub · token ${esc(sc?.token_set ? sc.source : df.source)}</span></div>`
        : `<a href="#/settings" class="note warn"><span class="ic">!</span><span>No model-hub access token is set, so downloads may fail. Set one in Settings → Model access.</span></a>`;
    } catch { box.innerHTML = ""; }
  };
  const bodyReq = () => ({ data_type: dt, datasets: [...sel], pretrained_model: $("#t-m").value, model_source: $("input[name=t-src]:checked").value,
    max_per_class: $("input[name=t-amt]:checked").value === "part" ? Math.max(1, +$("#t-n").value || 1) : null,
    if_model_fails: $("input[name=t-fail]:checked").value, robustness_check: $("#t-rob").checked });
  let tmr; const check = () => { clearTimeout(tmr); S.timers.push(tmr = setTimeout(guard(async () => {
    if (!document.body.contains(el)) return;               // the page was left
    sessionStorage.setItem("aivd_train_sel", JSON.stringify([...sel]));
    const chosen = all.filter((d) => sel.has(d.id)), n = chosen.reduce((a, d) => { const c = countsOf(d, dt); return a + c.real + c.fake; }, 0);
    const big = n > L.large_dataset_files;
    $("#t-bigmsg").innerHTML = big ? `<span style="color:var(--warn)">⚠ ${n} labelled files is a large set: training may take a long time. Choose “Partial set” for a quicker run, or keep “All files”.</span>` : "";
    if (!sel.size) { $("#t-pf").innerHTML = `<div class="empty">Choose datasets to see the checks.</div>`; $("#t-go").disabled = true; return; }
    const pf = await api("/training/preflight", { method: "POST", body: bodyReq() });
    const sm = pf.summary || {};
    $("#t-pf").innerHTML = `<p><b>${pf.ok ? "Ready to train" : "Fix the red items first"}</b>${sm.will_use_real !== undefined ? ` · will use ${sm.will_use_real} real and ${sm.will_use_fake} AI-generated files` : ""}</p>` + checksHtml(pf); $("#t-go").disabled = !pf.ok;
  }), 250)); };
  const load = guard(async () => {
    all = await api("/datasets?purpose=train&data_type=" + dt);
    if (!document.body.contains(el)) return;
    [...sel].forEach((i) => { if (!all.some((d) => d.id === i)) sel.delete(i); });
    datasetPicker($("#t-list"), all, dt, sel, check);
    addDataBox($("#t-addbox"), () => dt, all, () => setTimeout(load, 600), "train"); check();
  });
  $$("input[name=t-dt]", el).forEach((r) => r.onchange = () => { dt = r.value; S.trainType = dt; sel.clear(); fillModels(true); modelCheck(); accessChip(); load(); });
  $$("input[name=t-amt]", el).forEach((r) => r.onchange = () => { $("#t-partbox").classList.toggle("hidden", r.value !== "part" || !r.checked); check(); });
  ["#t-n", "#t-rob"].forEach((s) => $(s).onchange = check);
  $("#t-m").onchange = () => { modelCheck(); check(); };
  $$("input[name=t-src]", el).forEach((r) => r.onchange = () => { fillModels(false); modelCheck(); check(); });
  $$("input[name=t-fail]", el).forEach((r) => r.onchange = check);
  $("#t-new").onclick = () => newDatasetModal(dt, () => load(), "train");
  $("#t-go").onclick = guard(async () => {
    $("#t-go").disabled = true;
    const j = await api("/training", { method: "POST", body: bodyReq() });
    followJob(j.id, $("#t-job"), async (d) => {
      $("#t-go").disabled = false;
      if (d.status === "succeeded") {
        let adv = []; try { adv = (await api(`/detectors/${dt}`)).advice || []; } catch { /* ignore */ }
        $("#t-out").innerHTML = `<div class="row" style="margin:12px 0"><a class="btn primary" href="#/results/${dt}">See the validation results</a><a class="btn" href="#/test">Test new data</a></div>` +
          (adv.length ? `<h3>What the results mean</h3>${checksHtml({ checks: adv.map((a) => ({ level: a.level || "info", title: a.title, detail: a.detail, fix: a.fix })) })}` : "");
      } else if (d.status === "failed") {
        $("#t-out").innerHTML = `<p class="small" style="color:var(--bad)">Training stopped. Read the last lines of the log above: they say what to fix (for a model download problem see Settings → Model access).</p>`;
      }
    });
  });
  fillModels(true); modelCheck(); accessChip(); load();
}

