/* Start: theme, sign-in, boot
   Part of the browser client (no build step: plain scripts, loaded in the order listed in index.html). */
/* ------------------------------------------------------------------ start */
const ACCENTS = { phoenix: ["#e8590c", "Phoenix orange"], indigo: ["#4f46e5", "Indigo"], teal: ["#0d9488", "Teal"], rose: ["#e11d48", "Rose"] };
function setAccent(name) {
  if (!ACCENTS[name]) name = "phoenix";
  document.documentElement.dataset.accent = name; localStorage.setItem("aivd_accent", name);
  $$("#accents button").forEach((b) => b.classList.toggle("on", b.dataset.a === name));
}
$("#accents").innerHTML = Object.entries(ACCENTS).map(([k, [c, l]]) => `<button type="button" data-a="${k}" title="${l}" aria-label="${l}" style="background:${c}"></button>`).join("");
$$("#accents button").forEach((b) => b.onclick = () => setAccent(b.dataset.a));
setAccent(localStorage.getItem("aivd_accent") || "phoenix");
function fillWho() { const u = S.user; $("#who").innerHTML = `<a class="who" href="#/profile" title="Your profile">${avatar(u)}<span>${esc(u.full_name || u.username)}<small>${esc(sentence(u.role))}</small></span></a>`; }
function applyPrefs() {       // preferences saved on the account win over this browser's
  const p = S.user.prefs || {};
  if (p.accent) setAccent(p.accent); if (p.theme) setTheme(p.theme === "dark");
  if (p.formats) localStorage.setItem("aivd_formats", JSON.stringify(p.formats));
}
function setTheme(dark) { document.documentElement.dataset.theme = dark ? "dark" : "light"; localStorage.setItem("aivd_theme", dark ? "dark" : "light"); $("#theme-toggle").checked = dark; }
function logout(notify = true) { if (notify && S.token) { fetch(API + "/auth/logout", { method: "POST", headers: { Authorization: "Bearer " + S.token } }).catch(() => {}); } S.user = null; S.token = null; sessionStorage.removeItem("aivd_token"); $("#app").classList.add("hidden"); $("#login").classList.remove("hidden"); }
/* What to tell a person whose sign-in failed (the server's own words are kept when they already say it well). */
function loginMessage(e) {
  const m = e.message || "";
  if (e.status === 401 && /wrong username or password/i.test(m)) return "The username or password is not right. Check both and try again (the password is case-sensitive).";
  if (e.status === 429) return m.replace(/^too many wrong passwords/i, "Too many wrong passwords in a row") + ". This protects the account; wait, then try again, or ask an admin to unlock it.";
  if (e.status === 403 && /switched off/i.test(m)) return "This account has been switched off. Ask an administrator to switch it back on.";
  return m || "Sign-in did not work. Please try again.";
}
let _started = false;
async function start() {
  try { S.user = await api("/auth/me"); S.info = await api("/info"); }
  catch (e) { const msg = e.message; logout(!!S.token); $("#login-error").textContent = "Could not open the app: " + msg; return; }
  $("#login").classList.add("hidden"); $("#app").classList.remove("hidden");
  fillWho(); applyPrefs(); setupSideResize(); $("#ro-banner")?.remove();
  if (S.user.must_change_password) { renderNav(); $("#page").innerHTML = ""; forcePasswordChange(); return; }   // nothing else opens until a new password is chosen
  if (!_started) { _started = true; watchPerms(); }
  renderNav();
  if (readOnlyRole()) $("#page").insertAdjacentHTML("beforebegin", `<div class="ro-banner" id="ro-banner">You have read-only access (${esc(S.user.role_label || S.user.role)}): you can look at what is shared with your role, but not change anything.</div>`);
  const cur = location.hash.replace(/^#\//, "").split("/")[0];
  if (!cur || (PAGE_PERM[cur] && !can(PAGE_PERM[cur]))) location.hash = "#/" + firstAllowedPage();
  refreshBusy = async () => {
    clearTimeout(S.busyT);
    try {
      if (!document.hidden) {
        const q = await api("/jobs/queue"), run = Object.values(q).reduce((a, x) => a + x.running, 0), wait = Object.values(q).reduce((a, x) => a + x.queued, 0), el = $("#busy");
        el.classList.toggle("hidden", !(run + wait));
        el.textContent = `▶ ${run} running${wait ? ` · ${wait} waiting` : ""}`;
        el.title = "Open the Jobs page: " + Object.entries(q).map(([k, x]) => `${LANES[k][0]} ${x.running}/${x.size}`).join(", ");
      }
    } catch { /* ignore */ }
    S.busyT = setTimeout(refreshBusy, document.hidden ? 20000 : 8000);
  };
  refreshBusy();
}
window.addEventListener("hashchange", () => { if (S.user) route(); });
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal" && !e.target.dataset.locked) closeModal(); });
$("#logout").onclick = () => logout();
$("#theme-toggle").onchange = (e) => setTheme(e.target.checked);
setTheme(localStorage.getItem("aivd_theme") === "dark" || (!localStorage.getItem("aivd_theme") && matchMedia("(prefers-color-scheme: dark)").matches));
$("#login-form").onsubmit = async (e) => {
  e.preventDefault(); setLoginError("");
  const f = new FormData(e.target), btn = $("button[type=submit]", e.target);
  if (btn.dataset.busy) return;
  btn.dataset.busy = "1"; btn.classList.add("busy"); btn.setAttribute("aria-busy", "true"); const label = btn.textContent; btn.textContent = "Signing in…";
  try {
    const r = await api("/auth/login", { method: "POST", body: { username: String(f.get("username")).trim(), password: f.get("password") } });
    S.token = r.access_token; sessionStorage.setItem("aivd_token", S.token); e.target.password.value = ""; await start();
  } catch (err) { setLoginError(loginMessage(err)); e.target.password.select(); }
  finally { delete btn.dataset.busy; btn.classList.remove("busy"); btn.removeAttribute("aria-busy"); btn.textContent = label; }
};
function setLoginError(msg) { const el = $("#login-error"); el.textContent = msg; el.classList.toggle("on", !!msg); }
$$("#login-form input").forEach((i) => i.addEventListener("input", () => setLoginError("")));
(() => {                                                    // show/hide the password, and a hint when Caps Lock is on
  const pw = $("#login-form input[name=password]"), box = pw.parentElement;
  const t = document.createElement("button"); t.type = "button"; t.className = "pw-toggle"; t.textContent = "Show"; t.setAttribute("aria-label", "Show or hide the password");
  t.onclick = () => { pw.type = pw.type === "password" ? "text" : "password"; t.textContent = pw.type === "password" ? "Show" : "Hide"; pw.focus(); };
  const caps = document.createElement("small"); caps.className = "caps-hint"; caps.hidden = true; caps.textContent = "Caps Lock is on";
  box.append(t, caps);
  pw.addEventListener("keyup", (ev) => { caps.hidden = !(ev.getModifierState && ev.getModifierState("CapsLock")); });
  pw.addEventListener("blur", () => { caps.hidden = true; });
})();
fetch(API + "/branding").then((r) => r.json()).then((b) => {
  $$(".brand b").forEach((x, i) => { if (i === 0 || x.closest(".side")) x.textContent = b.app_name; });
  $$(".brand small").forEach((x) => { x.textContent = x.closest(".side") ? b.team : b.team; });
  document.title = `${b.app_name} - ${b.team}`;
}).catch(() => {});
fetch(API + "/health").then((r) => r.json()).then((h) => { $("#first-run").hidden = !h.first_run; }).catch(() => {});
fetch(API + "/auth/providers").then((r) => r.json()).then((p) => {
  $("#reg-link").hidden = !p.registration;
  $("#sso").innerHTML = p.providers.map((x) => `<a class="btn wide" href="${x.login_url}">${x.id === "google" ? "<b style='color:#4285f4'>G</b> " : ""}${esc(x.label)}</a>`).join("");
}).catch(() => {});
$("#reg-link").onclick = (e) => { e.preventDefault(); $("#login-form").classList.add("hidden"); $("#reg-form").classList.remove("hidden"); };
$("#login-link").onclick = (e) => { e.preventDefault(); $("#reg-form").classList.add("hidden"); $("#login-form").classList.remove("hidden"); };
$("#reg-form").onsubmit = async (e) => {
  e.preventDefault(); $("#reg-error").textContent = "";
  const f = new FormData(e.target);
  if (f.get("password") !== f.get("password2")) { $("#reg-error").textContent = "The two passwords are different"; return; }
  try {
    const r = await api("/auth/register", { method: "POST", body: { username: f.get("username"), password: f.get("password"), full_name: f.get("full_name") } });
    S.token = r.access_token; sessionStorage.setItem("aivd_token", S.token); start(); toast("Account created - welcome!", "ok");
  } catch (err) { $("#reg-error").textContent = err.message; }
};
{ // returning from "Sign in with Google": a one-time code (never the token) arrives in the address fragment
  const m = location.hash.match(/code=([^&]+)/), er = location.hash.match(/login_error=([^&]+)/);
  if (er) { setTimeout(() => { $("#login-error").textContent = decodeURIComponent(er[1]); }, 50); history.replaceState(null, "", "/"); }
  if (m) {
    history.replaceState(null, "", "/#/dashboard");
    api("/auth/exchange", { method: "POST", body: { code: decodeURIComponent(m[1]) } })
      .then((r) => { S.token = r.access_token; sessionStorage.setItem("aivd_token", S.token); start(); })
      .catch((e) => { $("#login-error").textContent = e.message; });
  }
}
if (S.token) start(); else logout();


fetch(API + "/health").then((r) => r.json()).then((h) => { const b = document.getElementById("build"); if (b) b.textContent = "Version " + h.version; }).catch(() => {});

/* A link inside a dialog (for example "Settings -> Data access") leaves the dialog: close it, then go there.
   The Kaggle "no sign-in" notice (on any page) also scrolls to the Data access card once Settings has opened. */
document.addEventListener("click", (e) => {
  const a = e.target.closest && e.target.closest("a[href^='#/']");
  if (!a) return;
  if (a.closest("#modal")) closeModal();
  if (a.getAttribute("href") === "#/settings" && /Kaggle/.test(a.textContent)) {
    const go = (n) => { const c = document.getElementById("s-data"); if (c) c.scrollIntoView({ behavior: "smooth", block: "start" }); else if (n < 12) setTimeout(() => go(n + 1), 250); };
    setTimeout(() => go(0), 300);
  }
});
window.addEventListener("hashchange", () => { const m = $("#modal"); if (m && !m.classList.contains("hidden") && !m.dataset.locked) closeModal(); });
