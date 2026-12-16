/* Small inline icons (no files to load, they take the text colour). ico("eye") -> an <svg> string. */
"use strict";
const ICON_PATHS = {
  eye: '<path d="M1.5 12S5.5 5 12 5s10.5 7 10.5 7-4 7-10.5 7S1.5 12 1.5 12Z"/><circle cx="12" cy="12" r="3"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="3.5" cy="6" r="1"/><circle cx="3.5" cy="12" r="1"/><circle cx="3.5" cy="18" r="1"/>',
  open: '<path d="M7 17 17 7M8 7h9v9"/>',
  doc: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
  back: '<path d="M19 12H5M11 6l-6 6 6 6"/>',
  play: '<path d="M7 4.5v15l12-7.5z"/>',
  download: '<path d="M12 4v11M7 11l5 5 5-5M5 20h14"/>',
};
const ico = (name) => `<svg class="ico" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[name] || ""}</svg>`;
/* a row action: a visible button with an icon; live=true adds a pulsing dot (for "Watch" on a running job) */
const act = (label, href, icon, extra = "") => `<a class="btn sm act ${extra}" href="${href}">${extra.includes("live") ? '<i class="live-dot"></i>' : ico(icon)}<span>${label}</span></a>`;
