/* Reusable folder / file picker (no build step: a plain script, loaded after core.js).

   attachBrowse(input, options)  puts a "Browse..." button next to any text box that holds a path on the computer that
   runs the app. Clicking it opens a panel under the box: click folders to go in, use the path bar to go back up,
   and press Select. It fills the box and calls options.onPick(path).

   options:
     files   false (default) = pick a folder; true = files (a ZIP, for example) can be picked too
     marker  a file name (e.g. "config.json"): folders that contain it get a badge and a Select button
     badge   the text of that badge (default "found")
     onPick  function(path) called after the box is filled

   It works with Windows (drives, C:\ paths), macOS and Linux paths: the server tells it what the paths look like. */
"use strict";
function attachBrowse(input, options = {}) {
  const o = { files: false, marker: null, badge: "found", onPick: null, ...options };
  if (!input || input.dataset.browse) return null;
  input.dataset.browse = "1";
  const btn = document.createElement("button");
  btn.type = "button"; btn.className = "btn sm"; btn.textContent = "Browse…"; btn.title = "Choose from the folders on this computer";
  const anchor = input.closest(".row") || input.parentElement;
  input.after(btn);
  const panel = document.createElement("div");
  panel.className = "fsp card"; panel.hidden = true; panel.setAttribute("role", "region"); panel.setAttribute("aria-label", "Choose a folder");
  anchor.after(panel);

  const q = (p) => "/fs/browse?path=" + encodeURIComponent(p || "") + (o.files ? "&files=true" : "") + (o.marker ? "&marker=" + encodeURIComponent(o.marker) : "");
  const size = (b) => b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB";
  const pick = (path) => {
    input.value = path; panel.hidden = true;
    input.dispatchEvent(new Event("input", { bubbles: true })); input.dispatchEvent(new Event("change", { bubbles: true }));
    if (o.onPick) o.onPick(path);
  };
  const problem = (e) => /not found/i.test(e.message) && !/does not exist/i.test(e.message)
    ? "This copy of the app is older than this page and cannot browse yet. Close the app, start it again (for example scripts\\start_app.ps1), then reload this page."
    : e.message;

  async function show(path) {
    let r;
    try { r = await api(q(path)); }
    catch (e) {
      if (path && !/older than this page|Not Found/i.test(e.message)) { try { r = await api(q("")); } catch (e2) { e = e2; } }
      if (!r) { panel.innerHTML = `<div class="fsp-err">${esc(problem(e))}</div>`; panel.hidden = false; return; }
    }
    const crumbs = r.crumbs.map((c, i) => `<button type="button" class="fsp-crumb" data-go="${esc(c.path)}">${esc(c.name)}</button>${i < r.crumbs.length - 1 ? '<span class="muted">›</span>' : ""}`).join("");
    const rows = r.entries.map((e) => e.kind === "file"
      ? `<div class="fsp-row"><span class="fsp-name">📄 ${esc(e.name)}</span><span class="muted small">${size(e.size)}</span><button type="button" class="btn sm" data-pick="${esc(e.path)}">Select</button></div>`
      : `<div class="fsp-row"><button type="button" class="btn sm ghost fsp-name" data-go="${esc(e.path)}" title="${esc(e.path)}">${e.kind === "drive" ? "💽" : e.kind === "shortcut" ? "⭐" : "📁"} ${esc(e.name)}</button>
          ${e.marker ? `<span class="pill ok">${esc(o.badge)}</span><button type="button" class="btn sm primary" data-pick="${esc(e.path)}">Select</button>` : ""}</div>`).join("");
    panel.innerHTML = `<div class="fsp-bar"><button type="button" class="btn sm" data-go="${esc(r.parent ?? "")}" ${r.path ? "" : "disabled"}>↑ Up</button>
        <div class="fsp-crumbs"><button type="button" class="fsp-crumb" data-go="">This computer</button>${r.path ? '<span class="muted">›</span>' : ""}${crumbs}</div>
        ${r.path ? `<button type="button" class="btn sm ${r.marker_here ? "primary" : ""}" data-pick="${esc(r.path)}">${r.marker_here ? "Use this folder" : "Select this folder"}</button>` : ""}
        <button type="button" class="btn sm ghost" data-shut aria-label="Close">✕</button></div>
      <div class="fsp-list">${rows || '<div class="muted small" style="padding:8px">Nothing to show in this folder.</div>'}</div>
      ${r.truncated ? '<div class="muted small">Only the first 1000 items are shown: type the path instead.</div>' : ""}`;
    panel.hidden = false;
    $$("[data-go]", panel).forEach((b) => b.onclick = () => show(b.dataset.go));
    $$("[data-pick]", panel).forEach((b) => b.onclick = () => pick(b.dataset.pick));
    $("[data-shut]", panel).onclick = () => { panel.hidden = true; };
  }
  btn.onclick = () => panel.hidden ? show(input.value.trim().replace(/^["']|["']$/g, "")) : (panel.hidden = true);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !panel.hidden) { e.preventDefault(); show(input.value.trim()); } });
  return { open: (p) => show(p), close: () => { panel.hidden = true; } };
}
