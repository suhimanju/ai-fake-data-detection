/* Shell: menu, routing, resizable panes, extension point
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
/* ------------------------------------------------------------------ pages */
const PAGES = {
  dashboard: { title: "Home", icon: "◧", render: pageDashboard, sec: "Start here" },
  datasets: { title: "Datasets", icon: "⬒", render: pageDatasets, sec: "Do the work" },
  models: { title: "Pretrained models", icon: "◎", render: pageModels },
  train: { title: "Train", icon: "▶", render: pageTrain, admin: true },
  test: { title: "Test", icon: "✓", render: pageTest, write: true },
  analyse: { title: "Analyse one file", icon: "⌕", render: pageAnalyse, write: true },
  results: { title: "Results", icon: "▲", render: pageResults, sec: "See the outcome" },
  reports: { title: "Reports", icon: "▦", render: pageReports },
  projects: { title: "Projects", icon: "▤", render: pageProjects },
  jobs: { title: "Jobs", icon: "≡", render: pageJobs, sec: "Manage" },
  assets: { title: "Assets and cleanup", icon: "⌫", render: pageAssets, write: true },
  admin: { title: "Users and system", icon: "⚙", render: pageAdmin, admin: true },
  settings: { title: "Settings", icon: "✎", render: pageSettings, admin: true },
  profile: { title: "Profile", icon: "☺", render: pageProfile, hidden: true },
};

function renderNav() {
  $("#nav").innerHTML = Object.entries(PAGES).filter(([id, p]) => !p.hidden && (!PAGE_PERM[id] || can(PAGE_PERM[id]))).map(([id, p]) =>
    (p.sec ? `<div class="sec">${p.sec}</div>` : "") + `<a href="#/${id}" data-p="${id}"><span class="ico">${p.icon}</span>${p.title}</a>`).join("");
}
async function route() {
  S.timers.forEach(clearTimeout); S.timers = [];
  const [id, ...rest] = (location.hash.replace(/^#\//, "") || "dashboard").split("/");
  let page = PAGES[id === "start" ? "dashboard" : id] || PAGES.dashboard;
  const pageId = PAGES[id === "start" ? "dashboard" : id] ? (id === "start" ? "dashboard" : id) : "dashboard";
  const denied = PAGE_PERM[pageId] && !can(PAGE_PERM[pageId]);
  $$("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.p === id));
  $("#page-title").textContent = page.title;
  const mine = S.routeId = (S.routeId || 0) + 1;
  $("#page").innerHTML = skeleton();
  document.title = `${page.title} · AI Fake Data Detection`;
  try {
    // The page draws into a hidden box that is already part of the document (pages look things up with $("#id")),
    // while the grey skeleton stays visible; when it is ready the skeleton is swapped out.
    const box = document.createElement("div"); box.className = "page-in"; box.style.display = "none";
    $("#page").appendChild(box);
    if (denied) box.innerHTML = noAccessCard(page.title); else await page.render(box, rest);
    applyPerms(box);
    if (mine !== S.routeId) return;                          // the user already went somewhere else
    $("#page").replaceChildren(box); box.style.display = ""; enableSplit(box);
  } catch (e) { if (mine === S.routeId) $("#page").innerHTML = `<div class="card error">${esc(e.message)}</div>`; }
}

const skeleton = () => `<div class="skel-wrap"><div class="grid g4">${"<div class='card'><i class='skel w40'></i><i class='skel h24 w60'></i><i class='skel w80'></i></div>".repeat(4)}</div>
  <div class="card" style="margin-top:14px"><i class="skel w30"></i><i class="skel"></i><i class="skel w90"></i><i class="skel w70"></i></div></div>`;

/* ---- resizable panes: the menu on the left, and the two columns of the work pages (sizes are remembered) */
function dragger(handle, onMove, onDone) {
  handle.addEventListener("pointerdown", (e) => {
    e.preventDefault(); handle.setPointerCapture(e.pointerId); handle.classList.add("drag"); document.body.classList.add("resizing");
    const move = (ev) => onMove(ev.clientX);
    const up = () => { handle.classList.remove("drag"); document.body.classList.remove("resizing"); handle.removeEventListener("pointermove", move); handle.removeEventListener("pointerup", up); onDone && onDone(); };
    handle.addEventListener("pointermove", move); handle.addEventListener("pointerup", up);
  });
}
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
function setupSideResize() {
  const h = $("#side-resizer"), root = document.documentElement.style;
  const set = (w) => root.setProperty("--side-w", clamp(w, 180, 420) + "px");
  try { const w = +localStorage.getItem("aivd_side_w"); if (w) set(w); } catch { /* storage may be blocked */ }
  dragger(h, (x) => set(x), () => { try { localStorage.setItem("aivd_side_w", parseInt(getComputedStyle(document.documentElement).getPropertyValue("--side-w"))); } catch { /* ignore */ } });
  h.ondblclick = () => { root.removeProperty("--side-w"); try { localStorage.removeItem("aivd_side_w"); } catch { /* ignore */ } };
  h.onkeydown = (e) => { const cur = $(".side").getBoundingClientRect().width; if (e.key === "ArrowLeft") set(cur - 16); if (e.key === "ArrowRight") set(cur + 16); };
}
function enableSplit(page) {                       // two-column pages: drag the gap between the columns
  $$(".grid.g2.tight", page).forEach((g) => {
    if (g.children.length !== 2 || g.classList.contains("split")) return;
    const key = "aivd_split_" + (location.hash.split("/")[1] || "home"), h = document.createElement("div");
    h.className = "split-handle"; h.tabIndex = 0; h.setAttribute("role", "separator"); h.setAttribute("aria-label", "Resize the two columns"); h.title = "Drag to resize (double-click to reset)";
    g.insertBefore(h, g.children[1]); g.classList.add("split");
    const set = (r) => { r = clamp(r, 0.28, 0.72); g.style.setProperty("--sl", r + "fr"); g.style.setProperty("--sr", 1 - r + "fr"); return r; };
    let r = 0.5; try { r = +localStorage.getItem(key) || 0.5; } catch { /* ignore */ } set(r);
    const save = () => { try { localStorage.setItem(key, r); } catch { /* ignore */ } };
    dragger(h, (x) => { const b = g.getBoundingClientRect(); r = set((x - b.left) / b.width); }, save);
    h.ondblclick = () => { r = set(0.5); save(); };
    h.onkeydown = (e) => { if (e.key === "ArrowLeft") { r = set(r - 0.03); save(); } if (e.key === "ArrowRight") { r = set(r + 0.03); save(); } };
  });
}

/* ---- extension point: add a page or a menu entry without touching this file (see docs/UI_EXTENDING.md) */
function registerPage(id, def) { PAGES[id] = def; if (S.user) renderNav(); }
window.AIVD = { registerPage, api, $, $$, esc, pill, toast, modal, closeModal, fmt, pct, mb, guard, isAdmin, S, PAGES, route,
  version: "3.4" };

