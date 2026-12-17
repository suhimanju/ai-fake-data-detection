/* Permissions: what the signed-in role may see and do.
   The server decides (configs/roles.json); this file only hides what a role cannot use, like any modern app.
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */

/* can("datasets.write") - does the signed-in user hold this permission? (the admin role holds all of them) */
const can = (perm) => !!(S.user && (S.user.permissions || []).includes(perm));

/* Menu entry -> permission that shows it. A page that has no entry here is shown to everybody. */
const PAGE_PERM = { dashboard: "page.dashboard", datasets: "page.datasets", models: "page.models", train: "page.train", test: "page.test",
  analyse: "page.analyse", results: "page.results", reports: "page.reports", projects: "page.projects", jobs: "page.jobs",
  assets: "page.assets", settings: "page.settings", admin: "page.admin" };

/* Buttons and boxes to take away from a role that lacks the permission. One table, per page ("*" = every page and dialog).
   To cover a new button, add its selector here; the server refuses the call anyway, this only keeps the screen tidy. */
const UI_RULES = {
  "*": [],
  datasets: [["#d-new, #d-del, #d-sort, #d-rebuild, #d-drop, #d-edit, [data-rm]", "datasets.write"], ["#d-import, #d-inspect, #d-kg, #d-path, #d-kaggle, #d-pathbox", "datasets.import"]],
  projects: [["#p-new, #pj-del, #pj-edit, #pj-cpds, #pj-drop, #pj-other, [data-rm]", "projects.write"], ["#pj-run", "predict.run"],
             ["#pj-import, #pj-inspect, #pj-path, #pj-pathbox, #pj-kaggle", "datasets.import"]],
  test: [["#p-go", "predict.run"], ["#p-new", "datasets.write"]],
  analyse: [["#a-go, .drop", "predict.run"]],
  train: [["#t-go, #t-dlnow", "train.run"], ["#t-new", "datasets.write"]],
  results: [["[data-rm]", "predict.run"]],
  reports: [["[data-make]", "reports.write"]],
  jobs: [["#jcancel, [data-cancel]", "jobs.manage"]],
  assets: [["[data-del]", "assets.manage"], ["#as-clean", "settings.manage"]],
  models: [["#m-auto, #lm-open, [data-dl], [data-imp], [data-cache], [data-del], [data-rmm], #c-add, #m-access", "models.manage"]],
  dashboard: [["[data-quick='train']", "train.run"]],
};
/* the same selectors work inside every dialog and add-data box, whatever page they are on */
UI_RULES["*"] = [["#jcancel", "jobs.manage"], [".kaggle-box, #ad-kaggle", "datasets.import"], [".add-drop, #ad-drop", "datasets.write"]];

function applyPerms(root = document) {
  const id = (location.hash.replace(/^#\//, "").split("/")[0]) || "dashboard";
  for (const [sel, perm] of [...(UI_RULES["*"] || []), ...(UI_RULES[id] || [])]) {
    if (can(perm)) continue;
    $$(sel, root).forEach((e) => { e.hidden = true; e.setAttribute("data-no-perm", perm); e.style.display = "none"; });
  }
}

/* The first page this role may open (where "Home" is not allowed to it). */
function firstAllowedPage() {
  for (const [id, perm] of Object.entries(PAGE_PERM)) if (can(perm) && PAGES[id] && !PAGES[id].hidden) return id;
  return "profile";
}

/* A role that cannot change anything gets the read-only notice. */
const readOnlyRole = () => !(S.user.permissions || []).some((p) => !p.startsWith("page.") && p !== "users.manage");

/* The page a role may not open: say so, plainly, and offer a way out. */
function noAccessCard(title) {
  const first = firstAllowedPage();
  return `<div class="card empty"><h2 style="margin-top:0">You do not have access to ${esc(title)}</h2>
    <p class="muted">Your role (${esc(S.user.role_label || S.user.role)}) does not include this page. Ask an administrator if you need it.</p>
    <a class="btn primary" href="#/${first}">Go to ${esc(PAGES[first]?.title || "your profile")}</a></div>`;
}

/* Pages fill parts of themselves after they first draw, and dialogs open at any time: watch both and tidy again. */
let _permT = 0;
function watchPerms() {
  const redo = () => { cancelAnimationFrame(_permT); _permT = requestAnimationFrame(() => { applyPerms($("#page")); applyPerms($("#modal-body")); }); };
  new MutationObserver(redo).observe($("#page"), { childList: true, subtree: true });
  new MutationObserver(redo).observe($("#modal-body"), { childList: true, subtree: true });
}
