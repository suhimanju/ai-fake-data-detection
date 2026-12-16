/* Tables: every table with a header row gets resizable columns and click-to-sort headers.
   - drag the right edge of a header to resize it (double-click the edge to reset); widths are remembered
   - click a header to sort (click again to reverse, a third time to go back); numbers, sizes, percentages and dates sort
     as such, other text sorts naturally. A cell can force its sort value with data-sort="...".
   - works for tables that are drawn again (Jobs refreshes itself): sort order and widths are re-applied.
   Nothing to call: a MutationObserver finds new tables in the page and in dialogs.                                      */
"use strict";
const TBL = (() => {
  let paused = false;
  const memo = new Map();                          // table key -> {col, dir}
  const KEY = "aivd_cols_";
  const saved = (k) => { try { return JSON.parse(localStorage.getItem(KEY + k) || "null"); } catch { return null; } };
  const store = (k, v) => { try { localStorage.setItem(KEY + k, JSON.stringify(v)); } catch { /* storage may be blocked */ } };

  const headRow = (t) => [...t.rows].find((r) => r.cells.length && [...r.cells].every((c) => c.tagName === "TH")) || null;
  const keyOf = (t, hr) => {
    const page = (location.hash.replace(/^#\//, "").split("/")[0]) || "home";
    return page + ":" + [...hr.cells].map((c) => c.textContent.trim().toLowerCase()).join("|").slice(0, 80);
  };
  const dataRows = (t, hr) => { const all = t.rows, out = []; let seen = false;           // one pass (rowIndex per row is slow on big tables)
    for (let i = 0; i < all.length; i++) { if (seen) out.push(all[i]); else if (all[i] === hr) seen = true; } return out; };

  /* ---------- sorting */
  const UNIT = { kb: 1e3, mb: 1e6, gb: 1e9, tb: 1e12, s: 1, min: 60, h: 3600 };
  const NUM = /^[-+]?\d+(\.\d+)?\s*(%|kb|mb|gb|tb|s|min|h)?\b/i;
  function value(cell) {
    if (!cell) return null;
    let el = cell.dataset && cell.dataset.sort !== undefined ? cell : cell.querySelector("[data-sort]");
    if (el) { const v = el.dataset.sort; const n = v === "" ? NaN : +v; return v === "" ? null : Number.isNaN(n) ? v.toLowerCase() : n; }
    const sel = cell.querySelector("select");                                  // a dropdown in a cell: sort by what is chosen
    let txt;
    if (sel) txt = sel.options[sel.selectedIndex]?.text || "";
    else { const inp = cell.querySelector("input:not([type=checkbox]):not([type=radio])"); txt = inp ? inp.value : cell.textContent; }
    txt = (txt || "").replace(/\s+/g, " ").trim();
    if (cell.querySelector("input[type=checkbox]") && !txt) return cell.querySelector("input[type=checkbox]").checked ? 1 : 0;
    if (!txt || txt === "–" || txt === "-") return null;
    const num = txt.replace(/,/g, "").match(NUM);
    if (num && num[0].length >= Math.min(txt.length, 3)) { let n = parseFloat(num[0]); const u = (num[2] || "").toLowerCase(); if (UNIT[u]) n *= UNIT[u]; return n; }
    const d = /^\d{4}-\d{2}-\d{2}/.test(txt) ? Date.parse(txt.replace(" ", "T")) : NaN;
    return Number.isNaN(d) ? txt.toLowerCase() : d;
  }
  const COLLATOR = new Intl.Collator(undefined, { numeric: true, sensitivity: "base" });
  const cmp = (a, b) => {
    if (a === null && b === null) return 0; if (a === null) return 1; if (b === null) return -1;          // empty cells last
    if (typeof a === "number" && typeof b === "number") return a - b;
    return COLLATOR.compare(String(a), String(b));
  };
  function sortBy(t, hr, col, dir, key) {
    const body = dataRows(t, hr), plain = body.filter((r) => r.cells.length >= hr.cells.length && !r.querySelector("[colspan]"));
    const rest = body.filter((r) => !plain.includes(r));
    if (!plain.length) return;
    if (!t._orig) t._orig = plain.slice();
    const rows = dir ? plain.map((r, i) => [value(r.cells[col]), i, r]).sort((x, y) => (dir === "asc" ? 1 : -1) * cmp(x[0], y[0]) || x[1] - y[1]).map((x) => x[2]) : t._orig.filter((r) => plain.includes(r));
    const parent = plain[0].parentNode;
    paused = true;                                                              // our own DOM changes need no re-scan
    const frag = document.createDocumentFragment();
    rows.forEach((r) => frag.appendChild(r));
    parent.appendChild(frag);
    rest.forEach((r) => r.parentNode.appendChild(r));
    requestAnimationFrame(() => { paused = false; });
    [...hr.cells].forEach((c, i) => { c.removeAttribute("aria-sort"); if (i === col && dir) c.setAttribute("aria-sort", dir === "asc" ? "ascending" : "descending"); });
    if (dir) memo.set(key, { col, dir }); else memo.delete(key);
  }

  /* ---------- resizing */
  function freeze(t, hr) {                        // fix every column at its current width so one can change alone
    if (t.dataset.fixed) return;
    if (!t.parentElement.classList.contains("tbl-wrap")) {            // a table wider than its card scrolls sideways inside it
      const w = document.createElement("div"); w.className = "tbl-wrap auto"; t.parentNode.insertBefore(w, t); w.appendChild(t);
    }
    const w = [...hr.cells].map((c) => c.getBoundingClientRect().width);
    let cg = t.querySelector("colgroup.tbl-cols"); if (cg) cg.remove();
    cg = document.createElement("colgroup"); cg.className = "tbl-cols";
    w.forEach((x) => { const c = document.createElement("col"); c.style.width = x + "px"; cg.appendChild(c); });
    t.insertBefore(cg, t.firstChild); t.style.width = w.reduce((a, b) => a + b, 0) + "px"; t.classList.add("fixed"); t.dataset.fixed = "1";
  }
  function widths(t) { return [...t.querySelectorAll("colgroup.tbl-cols col")].map((c) => parseFloat(c.style.width)); }
  function applyWidths(t, hr, w) {
    if (!w || w.length !== hr.cells.length) return;
    t.dataset.fixed = ""; freeze(t, hr);
    const cols = t.querySelectorAll("colgroup.tbl-cols col");
    w.forEach((x, i) => { cols[i].style.width = Math.max(40, x) + "px"; });
    t.style.width = w.reduce((a, b) => a + Math.max(40, b), 0) + "px";
  }
  function addHandle(t, hr, th, i, key) {
    const h = document.createElement("span"); h.className = "col-grip"; h.title = "Drag to resize, double-click to reset"; h.setAttribute("role", "separator");
    h.addEventListener("click", (e) => e.stopPropagation());
    h.addEventListener("dblclick", (e) => { e.stopPropagation(); localStorage.removeItem(KEY + key); t.style.width = ""; t.classList.remove("fixed"); t.dataset.fixed = ""; t.querySelectorAll("colgroup.tbl-cols").forEach((c) => c.remove()); });
    h.addEventListener("pointerdown", (e) => {
      e.preventDefault(); e.stopPropagation(); freeze(t, hr); h.setPointerCapture(e.pointerId); document.body.classList.add("resizing"); h.classList.add("drag");
      const cols = t.querySelectorAll("colgroup.tbl-cols col"), start = e.clientX, w0 = parseFloat(cols[i].style.width), all0 = widths(t);
      const move = (ev) => { const w = Math.max(40, w0 + ev.clientX - start); cols[i].style.width = w + "px"; t.style.width = all0.reduce((a, b, k) => a + (k === i ? w : b), 0) + "px"; };
      const up = () => { h.classList.remove("drag"); document.body.classList.remove("resizing"); h.removeEventListener("pointermove", move); h.removeEventListener("pointerup", up); store(key, widths(t)); };
      h.addEventListener("pointermove", move); h.addEventListener("pointerup", up);
    });
    th.appendChild(h);
  }

  function enhance(t) {
    const hr = headRow(t);
    if (!hr || t.classList.contains("plain") || t.closest(".no-tbl") || hr.cells.length < 2 && t.rows.length < 2) return;
    const sig = hr.cells.length + ":" + t.rows.length;
    if (t._sig === sig && hr.querySelector(".col-grip")) return;                 // already done for this content
    const key = keyOf(t, hr); t._sig = sig; t.dataset.tk = key;
    [...hr.cells].forEach((th, i) => {
      if (th.classList.contains("nosort") || (!th.textContent.trim() && !th.querySelector("input"))) return;           // action columns: no sort, no grip needed
      th.classList.add("sortable"); th.tabIndex = 0;
      if (!th.querySelector(".col-grip")) addHandle(t, hr, th, i, key);
      const go = () => { const cur = memo.get(key); const dir = !cur || cur.col !== i ? "asc" : cur.dir === "asc" ? "desc" : null; sortBy(t, hr, i, dir, key); };
      th.onclick = (e) => { if (e.target.closest("input,button,a")) return; go(); };
      th.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } };
    });
    const w = saved(key); if (w) applyWidths(t, hr, w);
    const s = memo.get(key); if (s) { t._orig = null; sortBy(t, hr, s.col, s.dir, key); }
  }

  let queued = false;
  const scan = () => { queued = false; document.querySelectorAll("#page table, #modal table").forEach((t) => { try { enhance(t); } catch (e) { console.warn("table:", e.message); } }); };
  const later = () => { if (!queued && !paused) { queued = true; requestAnimationFrame(scan); } };
  new MutationObserver(later).observe(document.documentElement, { childList: true, subtree: true });
  window.addEventListener("hashchange", later);
  return { scan, enhance };
})();
