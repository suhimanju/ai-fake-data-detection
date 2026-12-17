# Extending the user interface

The UI has three layers, each easy to change on its own:

| Layer | File | Change it to |
|---|---|---|
| **Design tokens** | `webui/tokens.css` | Colours, fonts, sizes, radius, shadows. Add a colour theme with one `[data-accent="name"]` block and one entry in `ACCENTS` (app.js). Dark mode is `[data-theme="dark"]` |
| **Components** | `webui/style.css` | `.card`, `.btn`, `.pill`, `.seg`, `.chk`, tables, skeletons. They only use tokens |
| **Pages** | `webui/pages/*.js` | One function per page, listed in `PAGES` (`webui/core/shell.js`). Add the script to `index.html` before `core/shell.js` |
| **Tables** | `webui/core/tables.js` | Every table with a header row is sortable and resizable automatically; add `data-sort="value"` to a cell to control its sort value, or class `plain` to the table to opt out |
| **Icons and row actions** | `webui/core/icons.js` | `ico("eye")` and `act("Watch", href, "eye")` give the same look on every page |

Fonts: **Inter** (text) and **JetBrains Mono** (logs, code), bundled in `webui/fonts/` (SIL Open Font License), so the app looks the same offline.

## Add a page without touching the app files

Edit `webui/ext/extensions.js`:

```js
AIVD.registerPage("hello", {
  title: "Hello", icon: "★", sec: "My pages",          // sec starts a new menu group
  render: async (el) => {
    const jobs = await AIVD.api("/jobs?limit=5");          // every REST endpoint is available
    el.innerHTML = `<div class="card"><h2>Hello ${AIVD.esc(AIVD.S.user.username)}</h2>
      <p>${jobs.length} recent jobs</p></div>`;
  },
});
```

`AIVD` offers `api`, `$`, `$$`, `esc`, `pill`, `toast`, `modal`, `closeModal`, `fmt`, `pct`, `mb`, `guard`, `isAdmin`, `S`, `PAGES`, `route`, `registerPage`.
Options on a page: `admin: true` (admins only), `write: true` (hidden from read-only users).

## Rules that keep the UI fast

* A page draws at once and fills slow data in later (see `assets.js`: the API answers immediately with `null` sizes and a `pending` count).
* Never draw more than a few hundred table rows; page the rest (`limit` / `offset`).
* Identical `GET`s at the same moment share one request, and are remembered for 2.5 s; any write forgets them (`api()` in app.js).
* No inline scripts or styles that need `unsafe-inline`: the security policy allows only files from the app itself.


## Folder picker (reusable)
Any text box that holds a path on the computer that runs the app can get a Browse button with one line:

```js
attachBrowse($("#my-path"), { files: false });                              // pick a folder
attachBrowse($("#zip"), { files: true });                                   // folders and files (a ZIP, say)
attachBrowse($("#model"), { marker: "config.json", badge: "model", onPick: (path) => check(path) });
```
`marker` flags folders that contain that file. The server side is `aivd/fsbrowse.py` (pure functions, the operating system is a parameter so Windows / macOS / Linux behaviour is unit-tested on any computer) behind `GET /api/v1/fs/browse` (administrators only; names only, file contents are never read).


## Layout kit (`webui/layout.css`)
Boxes adapt to their own width, not the window's, so a result panel in the right half of a page re-flows correctly at any screen size, zoom or menu width.
- `.grid.g2 / g3 / g4` become 1, 2, 3 or 4 columns by the width of the page or panel that holds them (container queries). Nothing to change in a page.
- `.insp` (evidence inspector) and `.page-in` (every page) are the containers. Add class `rx` to any other box that should do the same for its children.
- `.auto-grid` with `--min: 220px`: as many columns as fit. `.scroll-x` on a wrapper: a wide table scrolls inside its card. `.fit-text`: long names wrap without widening the box.
- Under 900 px the side menu becomes a strip at the top (the menu scrolls sideways).
Keep the numbers in `@container (min-width: ...)` rules the only breakpoints; do not add new window-width media queries for content.
