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
Loaded after `style.css`. It deliberately touches only: the evidence inspector (`.insp`, a narrow panel that re-flows by its own width with container queries), the picture preview, and the menu strip under 900 px. Page grids (`.g2/.g3/.g4`, wizards, tables) keep the behaviour from `style.css`; do not add global container rules there (they broke page-specific column layouts once).
Opt-in helpers: `.rx` (make a box a container), `.auto-grid` with `--min`, `.scroll-x` (wide table scrolls inside its card), `.fit-text`.
Before changing layout CSS, compare every page with and without the change (a screenshot diff at 1900 / 1300 px, light and dark) and look at the phone width (390 px).

## Kaggle box (reusable)
`kaggleBox(el, { start(body) -> job, onDone })` in `webui/pages/data.js` draws the Kaggle download box (sign-in state, Check, Download, progress). Give it a function that starts the right import (a dataset or a project) and it behaves the same everywhere.
