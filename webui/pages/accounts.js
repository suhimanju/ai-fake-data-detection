/* Accounts: users and roles, your sessions, the audit log, forced password change, Settings and the admin page.
   Loaded before app.js; uses its helpers when a page is opened. */
"use strict";

const ROLE_PILL = { admin: "accent", analyst: "info", viewer: "" };
const rolePill = (r, label) => pill(label || r, ROLE_PILL[r] ?? "ok");
const fmtAgent = (a) => { a = a || ""; const b = /Edg\//.test(a) ? "Edge" : /Chrome\//.test(a) ? "Chrome" : /Firefox\//.test(a) ? "Firefox" : /Safari\//.test(a) ? "Safari" : /python|curl/i.test(a) ? "script" : "browser";
  const o = /Windows/.test(a) ? "Windows" : /Mac OS/.test(a) ? "macOS" : /Android/.test(a) ? "Android" : /iPhone|iPad/.test(a) ? "iOS" : /Linux/.test(a) ? "Linux" : ""; return o ? `${b} on ${o}` : b; };

function passwordRules() {
  const n = S.info?.security?.min_password_length || 10;
  return `At least ${n} characters, not a common password, and it must not contain your user name.`;
}

/* ---------------- your sessions (Settings) */
async function sessionsCard(box) {
  const ss = await api("/auth/sessions");
  box.innerHTML = `<div class="spread"><h2 style="margin:0">Where you are signed in</h2>${ss.length > 1 ? `<button class="btn sm" id="ss-others">Sign out everywhere else</button>` : ""}</div>
    <p class="small muted">Sessions end by themselves after ${S.info?.security?.session_idle_minutes || 60} idle minutes. If you see one you do not recognise, end it and change your password.</p>
    <div class="tbl-wrap"><table><tr><th>Device</th><th>Address</th><th>Signed in</th><th>Last active</th><th></th></tr>
    ${ss.map((s) => `<tr><td>${esc(fmtAgent(s.agent))} ${s.current ? pill("this one", "ok") : ""}<div class="small muted">${esc(s.provider)}</div></td><td>${esc(s.ip)}</td><td class="small">${esc(s.created)}</td><td class="small">${esc(s.last_seen)}</td>
      <td>${s.current ? "" : `<button class="btn sm danger" data-end="${esc(s.id)}">End</button>`}</td></tr>`).join("")}</table></div>`;
  $$("[data-end]", box).forEach((b) => b.onclick = guard(async () => { await api(`/auth/sessions/${b.dataset.end}`, { method: "DELETE" }); toast("Session ended", "ok"); sessionsCard(box); }));
  const o = $("#ss-others", box); if (o) o.onclick = guard(async () => { await api("/auth/logout-others", { method: "POST" }); toast("Signed out everywhere else", "ok"); sessionsCard(box); });
}

/* ---------------- settings (admin only: model access and training guidance; everything personal is on the Profile page) */
async function pageSettings(el) {
  if (!can("users.manage")) { location.hash = "#/" + firstAllowedPage(); return; }
  el.innerHTML = `<p class="muted small" style="margin:0 0 12px">System settings for administrators. Your own details, password, sign-ins and preferences are on your <a href="#/profile">profile</a>.</p>
    <div class="card" id="s-access" style="margin-bottom:14px"></div><div class="card" id="s-data" style="margin-bottom:14px"></div><div class="card" id="s-guid"></div>`;
  guard(() => modelAccessCard($("#s-access")))(); guard(() => dataAccessCard($("#s-data")))(); guard(() => guidanceCard($("#s-guid")))();
}

/* ---------------- profile: who you are, security, preferences, activity, API access */
const initialsOf = (u) => ((u.full_name || u.username || "?").trim().split(/[\s._@-]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("") || "?").toUpperCase();
const avatar = (u, big) => `<span class="avatar ${big ? "big" : ""}" data-c="${esc(u.avatar_color || "phoenix")}" aria-hidden="true">${esc(initialsOf(u))}</span>`;
const ACTION_TEXT = { "auth.login": "Signed in", "auth.logout": "Signed out", "auth.login_failed": "Failed sign-in", "auth.password_change": "Changed password",
  "auth.profile_update": "Updated profile", "auth.session_end": "Ended a session", "auth.logout_others": "Signed out other sessions" };
const actionText = (a) => ACTION_TEXT[a] || sentence(a.replace(/[._]/g, " "));
const TIMEZONES = (() => { try { return Intl.supportedValuesOf("timeZone"); } catch { return ["UTC", "Asia/Kolkata", "Europe/London", "America/New_York"]; } })();

async function pageProfile(el, rest) {
  const tabs = [["overview", "Overview"], ["details", "Personal details"], ["security", "Security"], ["prefs", "Preferences"], ["activity", "Activity"], ["api", "API access"]];
  const cur = tabs.some((t) => t[0] === rest[0]) ? rest[0] : "overview";
  const p = await api("/auth/profile"), u = p.user;
  $("#page-title").textContent = "Profile";
  el.innerHTML = `<div class="card profile-head"><div class="row" style="gap:18px;flex-wrap:nowrap">${avatar(u, true)}
      <div style="min-width:0"><h2 style="margin:0;font-size:20px">${esc(u.full_name || u.username)}</h2>
        <div class="muted">${esc(u.job_title || "No job title yet")}${u.organisation ? " · " + esc(u.organisation) : ""}</div>
        <div class="row" style="margin-top:8px;gap:8px">${pill(sentence(u.role), ROLE_PILL[u.role])}${pill(u.provider === "password" ? "Password sign-in" : "Signed in with " + sentence(u.provider), "")}
          ${u.email ? `<span class="small muted">✉ ${esc(u.email)}</span>` : ""}<span class="small muted">Member since ${esc((u.created || "").slice(0, 10))}</span></div></div></div></div>
    <div class="tabs" style="margin-top:14px">${tabs.map(([k, l]) => `<button data-tab="${k}" class="${k === cur ? "active" : ""}">${l}</button>`).join("")}</div><div id="pf-body"></div>`;
  $$("[data-tab]", el).forEach((b) => b.onclick = () => { history.replaceState(null, "", `#/profile/${b.dataset.tab}`); pageProfile(el, [b.dataset.tab]); });
  const body = $("#pf-body", el), st = p.stats;
  const saveProfile = async (fields, msg = "Saved") => { const nu = await api("/auth/profile", { method: "PATCH", body: fields }); Object.assign(S.user, nu); fillWho(); toast(msg, "ok"); return nu; };
  if (cur === "overview") {
    body.innerHTML = `<div class="grid g4">${[["Datasets you own", st.datasets], ["Trainings finished", st.trainings], ["Prediction runs", st.predictions], ["Reports made", st.reports]]
      .map(([l, v]) => `<div class="card kpi"><span class="k-l">${l}</span><b>${v}</b></div>`).join("")}</div>
      <div class="grid g2" style="margin-top:14px"><div class="card"><h2>What you can do</h2><p>${esc(p.role_help)}.</p>
        <table><tr><th>Role</th><th>Can</th></tr>${p.all_roles.map((r) => `<tr><td>${pill(sentence(r.role), ROLE_PILL[r.role])}${r.role === u.role ? " <span class='small muted'>you</span>" : ""}</td><td class="small">${esc(r.can)}</td></tr>`).join("")}</table>
        <p class="small muted" style="margin-top:8px">Only an administrator can change a role.</p></div>
        <div class="card"><h2>Your account</h2><table><tr><td class="muted">User name</td><td><code>${esc(u.username)}</code></td></tr>
          <tr><td class="muted">Last sign-in</td><td>${esc(u.last_login || "this is the first one")}</td></tr>
          <tr><td class="muted">Open sessions</td><td>${st.sessions} <a href="#/profile/security">manage</a></td></tr>
          <tr><td class="muted">Jobs</td><td>${st.jobs} in total${st.jobs_running ? ` · ${st.jobs_running} running` : ""}${st.jobs_failed ? ` · ${st.jobs_failed} failed` : ""} <a href="#/jobs">open Jobs</a></td></tr>
          <tr><td class="muted">Password</td><td>${p.security.has_password ? (p.security.password_changed ? "changed " + esc(p.security.password_changed) : "set by an administrator or at sign-up") : "none (signs in with " + esc(p.security.provider) + ")"}</td></tr></table>
          ${u.bio ? `<h3 style="margin-top:14px">About you</h3><p class="small">${esc(u.bio)}</p>` : `<p class="small muted" style="margin-top:12px">Add a short “about you” in <a href="#/profile/details">Personal details</a>.</p>`}</div></div>`;
  } else if (cur === "details") {
    body.innerHTML = `<div class="card"><h2>Personal details</h2><div class="field-row">
      <label>Full name<input id="pd-n" value="${esc(u.full_name)}" maxlength="120" autocomplete="name"></label>
      <label>E-mail<input id="pd-e" type="email" value="${esc(u.email)}" maxlength="160" autocomplete="email" placeholder="you@example.com"></label>
      <label>Job title<input id="pd-j" value="${esc(u.job_title)}" maxlength="80" placeholder="Student, analyst…"></label>
      <label>Organisation or team<input id="pd-o" value="${esc(u.organisation)}" maxlength="120" placeholder="Team Phoenix"></label>
      <label>Time zone<select id="pd-z"><option value="">Use my browser's</option>${TIMEZONES.map((z) => `<option ${z === u.timezone ? "selected" : ""}>${esc(z)}</option>`).join("")}</select></label>
      <label>User name<input value="${esc(u.username)}" disabled></label></div>
      <label style="margin-top:12px">About you<textarea id="pd-b" rows="3" maxlength="300" placeholder="A line or two about what you work on">${esc(u.bio)}</textarea></label>
      <div style="margin-top:12px"><label style="margin-bottom:6px">Avatar colour</label><div class="row">${["phoenix", "indigo", "teal", "rose"].map((c) => `<label class="avatar-pick"><input type="radio" name="pd-c" value="${c}" ${(u.avatar_color || "phoenix") === c ? "checked" : ""}>${avatar({ ...u, avatar_color: c })}</label>`).join("")}</div></div>
      <div class="row end" style="margin-top:14px"><button class="btn primary" id="pd-save">Save changes</button></div></div>`;
    $("#pd-save").onclick = guard(async () => { await saveProfile({ full_name: $("#pd-n").value, email: $("#pd-e").value, job_title: $("#pd-j").value, organisation: $("#pd-o").value,
      timezone: $("#pd-z").value, bio: $("#pd-b").value, avatar_color: $("input[name=pd-c]:checked").value }); pageProfile(el, ["details"]); });
  } else if (cur === "security") {
    body.innerHTML = `<div class="grid g2"><div class="card"><h2>Change your password</h2>${p.security.has_password ? `<p class="small muted">${esc(passwordRules())} Your other sessions are signed out.</p>
        <div class="stack"><label>Current password<input type="password" id="s-cur" autocomplete="current-password"></label><label>New password<input type="password" id="s-new" autocomplete="new-password"></label>
        <label>New password again<input type="password" id="s-new2" autocomplete="new-password"></label><div class="small" id="s-meter"></div><div class="row end"><button class="btn primary" id="s-pw">Change password</button></div></div>`
        : `<p class="muted">This account signs in with ${esc(p.security.provider)}, so it has no password here.</p>`}</div>
      <div class="card" id="s-sess"><div class="empty">Loading…</div></div></div>`;
    guard(() => sessionsCard($("#s-sess")))();
    const nw = $("#s-new"); if (nw) { nw.oninput = () => { const v = nw.value, n = S.info?.security?.min_password_length || 10;
      const score = (v.length >= n) + (/[a-z]/.test(v) && /[A-Z]/.test(v)) + /\d/.test(v) + /[^A-Za-z0-9]/.test(v) + (v.length >= n + 6);
      $("#s-meter").innerHTML = v ? `${["Too weak", "Weak", "Fair", "Good", "Strong", "Very strong"][score]} ${pill(v.length + " characters", v.length >= n ? "ok" : "warn")}` : ""; };
      $("#s-pw").onclick = guard(async () => { if ($("#s-new").value !== $("#s-new2").value) throw new Error("the two new passwords are not the same");
        await api("/auth/change-password", { method: "POST", body: { current_password: $("#s-cur").value, new_password: $("#s-new").value } });
        $("#s-cur").value = $("#s-new").value = $("#s-new2").value = ""; $("#s-meter").innerHTML = ""; toast("Password changed", "ok"); sessionsCard($("#s-sess")); }); }
  } else if (cur === "prefs") {
    const pr = u.prefs || {}, dark = document.documentElement.dataset.theme === "dark", acc = document.documentElement.dataset.accent || "phoenix";
    body.innerHTML = `<div class="card"><h2>Preferences</h2><p class="small muted">Saved to your account, so they follow you to other browsers.</p>
      <div class="field-row"><div><label style="margin-bottom:6px">Theme</label>${seg("pr-t", [["light", "Light"], ["dark", "Dark"]], dark ? "dark" : "light")}</div>
      <div><label style="margin-bottom:6px">Colours</label>${seg("pr-a", [["phoenix", "Phoenix"], ["indigo", "Indigo"], ["teal", "Teal"], ["rose", "Rose"]], acc)}</div>
      <label>Rows per page in long lists<select id="pr-ps">${opts([[25, "25"], [50, "50"], [100, "100"], [200, "200"]], pr.page_size || 50)}</select></label></div>
      <div style="margin-top:14px"><label style="margin-bottom:6px">Report formats ticked by default</label>${chips("s-fmt", FORMATS, prefFormats())}</div>
      <div class="row end" style="margin-top:14px"><button class="btn primary" id="pr-save">Save preferences</button></div></div>`;
    $$("input[name=pr-t]", body).forEach((r) => r.onchange = () => setTheme(r.value === "dark"));
    $$("input[name=pr-a]", body).forEach((r) => r.onchange = () => setAccent(r.value));
    $("#pr-save").onclick = guard(async () => { const f = checkedVals(el, "s-fmt"); localStorage.setItem("aivd_formats", JSON.stringify(f));
      await saveProfile({ prefs: { theme: $("input[name=pr-t]:checked").value, accent: $("input[name=pr-a]:checked").value, formats: f, page_size: +$("#pr-ps").value } }, "Preferences saved"); });
  } else if (cur === "activity") {
    body.innerHTML = `<div class="card"><h2>Your recent activity</h2><p class="small muted">The last ${p.recent.length} things done with your account. If something here is not you, change your password and end your other sessions.</p>
      <div class="tbl-wrap"><table><tr><th>When</th><th>What</th><th>Details</th><th>Address</th></tr>${p.recent.map((e) => `<tr><td class="small">${esc(e.time)}</td><td>${esc(actionText(e.action))} ${e.outcome !== "ok" ? pill(sentence(e.outcome), "bad") : ""}</td><td class="small muted">${esc(e.target)}</td><td class="small">${esc(e.ip)}</td></tr>`).join("") || `<tr><td colspan="4" class="empty">Nothing yet</td></tr>`}</table></div></div>`;
  } else {
    body.innerHTML = `<div class="card"><h2>Use the API</h2><p class="small">Everything in this app is a REST API call. Interactive documentation: <a href="/docs" target="_blank" rel="noopener">/docs</a> (Swagger) · <a href="/redoc" target="_blank" rel="noopener">/redoc</a> · <a href="${API}/openapi.json" target="_blank" rel="noopener">OpenAPI JSON</a>.</p>
      <p class="small">Your token for this session (keep it secret: anyone with it can act as you; it ends when you sign out):</p>
      <div class="row"><input id="s-tok" readonly type="password" value="${esc(S.token)}" style="flex:1;font-family:var(--mono);font-size:11px"><button class="btn sm" id="s-show">Show</button><button class="btn sm" id="s-copy">Copy</button></div>
      <pre class="log" style="margin-top:12px">curl -s -X POST ${location.origin}${API}/auth/login \\
  -H "Content-Type: application/json" \\
  -d '{"username":"${esc(S.user.username)}","password":"YOUR_PASSWORD"}'

curl -s ${location.origin}${API}/detectors -H "Authorization: Bearer TOKEN"

python client/aivd_client.py login --user ${esc(S.user.username)}
python client/aivd_client.py analyse my_video.mp4</pre></div>`;
    $("#s-show").onclick = () => { const i = $("#s-tok"); i.type = i.type === "password" ? "text" : "password"; $("#s-show").textContent = i.type === "password" ? "Show" : "Hide"; };
    $("#s-copy").onclick = () => { navigator.clipboard.writeText(S.token); toast("Token copied", "ok"); };
  }
}

/* ---------------- forced password change (first sign-in of an account an admin created, or after a reset) */
function forcePasswordChange() {
  modal(`<h2>Welcome. Choose your own password</h2><p class="small">An administrator set your first password. Choose a new one to continue; nothing else opens until you do. ${esc(passwordRules())}</p>
    <div class="stack"><label>Current password (the one you were given)<input id="fp-c" type="password" autocomplete="current-password"></label><label>New password<input id="fp-n" type="password" autocomplete="new-password"></label>
    <label>New password again<input id="fp-n2" type="password" autocomplete="new-password"></label><div class="error" id="fp-e"></div></div>
    <div class="row end" style="margin-top:12px"><button class="btn" id="fp-out">Sign out</button><button class="btn primary" id="fp-ok">Save and continue</button></div>`,
    (m) => {
      $(".modal-close, [data-close]", m)?.remove();
      $("#fp-out", m).onclick = () => { closeModal(); logout(); };
      $("#fp-ok", m).onclick = async () => {
        if ($("#fp-n", m).value !== $("#fp-n2", m).value) { $("#fp-e", m).textContent = "The two new passwords are different"; return; }
        try { await api("/auth/change-password", { method: "POST", body: { current_password: $("#fp-c", m).value, new_password: $("#fp-n", m).value } });
          closeModal(); toast("Password changed. Welcome!", "ok"); start(); } catch (e) { $("#fp-e", m).textContent = e.message; }
      };
    });
  $("#modal").dataset.locked = "1";
}

/* ---------------- admin: users, roles, audit log, system */
async function pageAdmin(el) {
  const [users, roles, perms, sys] = await Promise.all([api("/users"), api("/users/roles"), api("/users/permissions"), api("/system/storage")]);
  const roleLabel = Object.fromEntries(roles.map((r) => [r.name, r.label]));
  const roleOpts = (sel) => opts(roles.map((r) => [r.name, r.label]), sel);
  const nPages = (r) => r.permissions.filter((p) => p.startsWith("page.")).length, nActs = (r) => r.permissions.filter((p) => !p.startsWith("page.")).length;
  el.innerHTML = `<div class="card"><div class="spread"><div><h2 style="margin:0">Roles</h2><p class="small muted" style="margin:4px 0 0">A role decides which pages a person sees and which buttons they can use. Admin is locked; analyst and viewer can be adjusted; add your own roles for anything else.</p></div>
      <button class="btn primary" id="r-new">+ New role</button></div>
      <div class="roleinfo" id="r-list">${roles.map((r) => `<div class="rolecard"><div class="spread">${rolePill(r.name, r.label)}<span class="small muted">${r.users} user${r.users === 1 ? "" : "s"}</span></div>
        <p class="small muted" style="margin:8px 0">${esc(r.description || "No description")}</p>
        <div class="row small">${pill(nPages(r) + " pages")} ${pill(nActs(r) + " actions")} ${r.builtin ? pill(r.locked ? "locked" : r.customised ? "adjusted" : "built in", r.customised ? "warn" : "") : pill("custom", "ok")}</div>
        <div class="row" style="margin-top:10px"><button class="btn sm" data-redit="${esc(r.name)}">${r.locked ? "View" : "Edit"}</button>
          ${r.builtin && !r.locked && r.customised ? `<button class="btn sm" data-rreset="${esc(r.name)}">Reset</button>` : ""}
          ${!r.builtin ? `<button class="btn sm danger" data-rdel="${esc(r.name)}" ${r.users ? `disabled title="${r.users} user(s) still have this role"` : ""}>Delete</button>` : ""}</div></div>`).join("")}</div></div>
    <div class="card" style="margin-top:14px"><h2>Users (${users.length})</h2><div class="tbl-wrap"><table><tr><th>User</th><th>Role</th><th>Status</th><th>Last sign-in</th><th></th></tr>${users.map((u) => {
      const me = u.username === S.user.username;
      return `<tr><td>${esc(u.username)}${me ? " " + pill("you", "ok") : ""}<div class="muted small">${esc(u.full_name || "")} ${u.provider !== "password" ? "· " + esc(u.provider) : ""}</div></td>
      <td><select data-role="${esc(u.username)}" ${me ? "disabled title=\"You cannot change your own role\"" : ""} aria-label="Role of ${esc(u.username)}">${roleOpts(u.role)}</select></td>
      <td>${u.locked ? pill("locked", "bad") + " " : ""}${u.active ? pill("active", "ok") : pill("disabled", "warn")}${u.must_change_password ? " " + pill("will choose a password at first sign-in", "info") : ""}</td>
      <td class="small">${esc(u.last_login || "–")}</td>
      <td class="nowrap"><button class="btn sm" data-sess="${esc(u.username)}">Sessions</button> ${u.locked ? `<button class="btn sm" data-unlock="${esc(u.username)}">Unlock</button>` : ""}
        ${me ? "" : `<button class="btn sm" data-act="${esc(u.username)}" data-to="${u.active ? 0 : 1}">${u.active ? "Disable" : "Enable"}</button>`}
        <button class="btn sm" data-pw="${esc(u.username)}">Password</button> ${me ? "" : `<button class="btn sm danger" data-del="${esc(u.username)}">Delete</button>`}</td></tr>`; }).join("")}</table></div>
    <h3 style="margin-top:16px">Add a user</h3><p class="small muted">${esc(passwordRules())} The person must choose their own password at first sign-in.</p>
    <div class="field-row"><label>Username<input id="u-n" autocomplete="off" placeholder="e.g. rajatp"></label><label>First password<input id="u-p" type="password" autocomplete="new-password" placeholder="they change it at first sign-in"></label>
    <label>Role<select id="u-r">${roleOpts("analyst")}</select></label><button class="btn primary" id="u-add">Add user</button></div></div>
    <div class="grid g2" style="margin-top:14px"><div class="card"><h2>System</h2><table>
      <tr><td>Database</td><td><b>${esc(sys.database.backend)}</b><div class="muted small">${esc(sys.database.location)}</div></td></tr>
      <tr><td>File storage</td><td><b>${esc(sys.storage.backend)}</b><div class="muted small">${esc(sys.storage.location)}</div></td></tr>
      <tr><td>Disk</td><td>${sys.disk.free_gb} GB free of ${sys.disk.total_gb} GB</td></tr>
      <tr><td>Uploads</td><td>up to ${sys.uploads.max_upload_gb} GB per file, ${sys.uploads.chunk_mb} MB chunks</td></tr>
      <tr><td>Records</td><td class="small">${Object.entries(sys.database.counts).map(([k, v]) => `${k}: ${v}`).join(" · ")}</td></tr></table>
      <p class="muted small">Change these in configs/server.json (database, storage, uploads, security, scaling) and restart the server. See the deployment guide.</p></div>
    <div class="card"><h2>Security settings in force</h2><table>${Object.entries(S.info?.security || {}).map(([k, v]) => `<tr><td>${esc(k.replace(/_/g, " "))}</td><td><b>${esc(v)}</b></td></tr>`).join("")}</table></div></div>
    <div class="card" style="margin-top:14px" id="audit"></div>`;
  const act = (fn) => guard(async (...a) => { await fn(...a); route(); });
  $("#u-add").onclick = act(async () => { const n = $("#u-n").value.trim(); if (!n || !$("#u-p").value) throw new Error("Enter a username and a first password."); await api("/users", { method: "POST", body: { username: n, password: $("#u-p").value, role: $("#u-r").value, must_change_password: true } }); toast(`User ${n} added. They sign in with the first password and then choose their own.`, "ok"); });
  $$("[data-del]", el).forEach((b) => b.onclick = () => modal(`<h2>Delete ${esc(b.dataset.del)}?</h2><p>The account and its sessions are removed. This cannot be undone.</p><div class="row end"><button class="btn" data-close>Cancel</button><button class="btn danger" id="dl-ok">Delete</button></div>`,
    (m) => $("#dl-ok", m).onclick = act(async () => { await api(`/users/${b.dataset.del}`, { method: "DELETE" }); closeModal(); })));
  $$("[data-role]", el).forEach((s) => s.onchange = guard(async () => { await api(`/users/${s.dataset.role}`, { method: "PATCH", body: { role: s.value } }); toast("Role changed. It applies to them at once.", "ok"); route(); }));
  $$("[data-role-old]", el).forEach((s) => s.onchange = act(async () => { await api(`/users/${s.dataset.role}`, { method: "PATCH", body: { role: s.value } }); toast("Role changed. It applies to them at once.", "ok"); }));
  $$("[data-act]", el).forEach((b) => b.onclick = act(async () => { await api(`/users/${b.dataset.act}`, { method: "PATCH", body: { active: b.dataset.to === "1" } }); }));
  $$("[data-unlock]", el).forEach((b) => b.onclick = act(async () => { await api(`/users/${b.dataset.unlock}`, { method: "PATCH", body: { unlock: true } }); toast("Unlocked", "ok"); }));
  $$("[data-pw]", el).forEach((b) => b.onclick = () => modal(`<h2>New password for ${esc(b.dataset.pw)}</h2><p class="small muted">${esc(passwordRules())} Their sessions end.</p><label>Password<input id="np" type="password" autocomplete="new-password"></label>
    <label class="switch" style="margin-top:10px"><input type="checkbox" id="np-f" checked><span></span> They must choose their own at next sign-in</label>
    <div class="row end" style="margin-top:12px"><button class="btn" data-close>Cancel</button><button class="btn primary" id="np-ok">Save</button></div>`,
    (m) => $("#np-ok", m).onclick = guard(async () => { await api(`/users/${b.dataset.pw}/password`, { method: "POST", body: { new_password: $("#np", m).value, must_change_password: $("#np-f", m).checked } }); closeModal(); toast("Password changed", "ok"); route(); })));
  $$("[data-sess]", el).forEach((b) => b.onclick = guard(async () => {
    const name = b.dataset.sess, u = users.find((x) => x.username === name) || {}, ss = await api(`/users/${name}/sessions`);
    modal(`<h2>Sessions of ${esc(name)}</h2><p class="small muted">${rolePill(u.role, roleLabel[u.role])} ${u.last_login ? `Last signed in ${esc(u.last_login)}.` : "Has not signed in yet."} A session is one place where the person is signed in.</p>
      ${ss.length ? `<div class="tbl-wrap"><table><tr><th>Device</th><th>Address</th><th>Signed in</th><th>Last active</th><th>Ends</th><th></th></tr>${ss.map((x) => `<tr><td>${esc(fmtAgent(x.agent))}<div class="small muted">${esc(x.provider || "password")}</div></td><td class="small">${esc(x.ip || "–")}</td><td class="small">${esc(x.created)}</td><td class="small">${esc(x.last_seen)}</td><td class="small">${esc(x.expires)}</td>
        <td><button class="btn sm danger" data-end1="${esc(x.id)}">End</button></td></tr>`).join("")}</table></div>`
        : `<div class="empty">No open sessions. ${u.last_login ? "Their earlier sessions have ended or expired." : `${esc(name)} has not signed in yet.`}</div>`}
      <div class="row end" style="margin-top:12px"><button class="btn" data-close>Close</button>${ss.length ? `<button class="btn danger" id="se-all">End all sessions</button>` : ""}</div>`,
      (m) => { const e = $("#se-all", m); if (e) e.onclick = act(async () => { await api(`/users/${name}/sessions`, { method: "DELETE" }); closeModal(); toast("All sessions ended", "ok"); });
        $$("[data-end1]", m).forEach((x) => x.onclick = guard(async () => { await api(`/users/${name}/sessions/${x.dataset.end1}`, { method: "DELETE" }); toast("Session ended", "ok"); closeModal(); b.click(); })); });
  }));
  /* ---- roles */
  const permGroups = [...new Set(perms.map((p) => p.group))].filter((g) => g !== "Administration");
  const editor = (r) => {
    const mine = !!r, locked = !!(r && r.locked), has = (k) => !r || r.permissions.includes(k);
    modal(`<h2>${!mine ? "New role" : locked ? "Role: " + esc(r.label) : "Edit role: " + esc(r.label)}</h2>
      ${locked ? `<p class="small muted">The admin role is locked: it always has every permission, so nobody can lock themselves out.</p>` : ""}
      <div class="stack">${mine ? "" : `<label>Role name<input id="rn-n" autocomplete="off" placeholder="e.g. auditor" maxlength="32"><small class="muted">Letters, numbers, - or _. It cannot be changed later.</small></label>`}
      ${!mine || true ? `<label>Shown as<input id="rn-l" maxlength="40" value="${esc(r ? r.label : "")}" placeholder="e.g. Auditor" ${r && r.builtin ? "disabled" : ""}></label>` : ""}
      <label>What is this role for?<input id="rn-d" maxlength="300" value="${esc(r ? r.description : "")}" placeholder="One sentence" ${locked ? "disabled" : ""}></label>
      ${mine ? "" : ""}${r ? "" : `<label>Start from<select id="rn-from"><option value="">Nothing ticked</option>${roles.filter((x) => !x.locked).map((x) => `<option value="${esc(x.name)}">${esc(x.label)} (copy its permissions)</option>`).join("")}</select></label>`}</div>
      ${permGroups.map((g) => `<h3 style="margin:14px 0 6px">${esc(g)}</h3><div class="permgrid">${perms.filter((p) => p.group === g && !p.admin_only).map((p) => `<label class="permrow"><input type="checkbox" data-perm="${esc(p.key)}" ${has(p.key) ? "checked" : ""} ${locked ? "disabled" : ""}><span>${esc(p.label)}</span></label>`).join("")}</div>`).join("")}
      <p class="small muted" style="margin-top:10px">Managing users and roles is only for admins and cannot be given to another role.</p>
      <div class="error" id="rn-e"></div>
      <div class="row end" style="margin-top:12px"><button class="btn" data-close>${locked ? "Close" : "Cancel"}</button>${locked ? "" : `<button class="btn primary" id="rn-ok">${r ? "Save changes" : "Create role"}</button>`}</div>`,
      (m) => {
        const sel = $("#rn-from", m);
        if (sel) sel.onchange = () => { const src = roles.find((x) => x.name === sel.value); $$("[data-perm]", m).forEach((c) => c.checked = !!src && src.permissions.includes(c.dataset.perm)); };
        const ok = $("#rn-ok", m); if (!ok) return;
        ok.onclick = async () => {
          const body = { description: $("#rn-d", m).value, permissions: $$("[data-perm]:checked", m).map((c) => c.dataset.perm) };
          if (!body.permissions.some((p) => p.startsWith("page."))) { $("#rn-e", m).textContent = "Tick at least one page, otherwise the role has nothing to open."; return; }
          ok.disabled = true; ok.classList.add("busy");
          try {
            if (r) { if (!r.builtin) body.label = $("#rn-l", m).value; await api(`/users/roles/${r.name}`, { method: "PATCH", body }); toast("Role saved. It applies to its users at once.", "ok"); }
            else { body.name = $("#rn-n", m).value.trim(); body.label = $("#rn-l", m).value.trim(); if (!body.name) { $("#rn-e", m).textContent = "Give the role a name."; ok.disabled = false; ok.classList.remove("busy"); return; }
              await api("/users/roles", { method: "POST", body }); toast(`Role ${body.name} created. Choose it when you add or edit a user.`, "ok"); }
            closeModal(); route();
          } catch (e) { $("#rn-e", m).textContent = e.message; ok.disabled = false; ok.classList.remove("busy"); }
        };
      });
  };
  $("#r-new").onclick = () => editor(null);
  $$("[data-redit]", el).forEach((b) => b.onclick = () => editor(roles.find((r) => r.name === b.dataset.redit)));
  $$("[data-rreset]", el).forEach((b) => b.onclick = act(async () => { await api(`/users/roles/${b.dataset.rreset}/reset`, { method: "POST" }); toast("Back to the default permissions", "ok"); }));
  $$("[data-rdel]", el).forEach((b) => b.onclick = () => modal(`<h2>Delete the role ${esc(b.dataset.rdel)}?</h2><p>The role is removed. Nobody has it now, so no one loses access.</p><div class="row end"><button class="btn" data-close>Cancel</button><button class="btn danger" id="rd-ok">Delete role</button></div>`,
    (m) => $("#rd-ok", m).onclick = act(async () => { await api(`/users/roles/${b.dataset.rdel}`, { method: "DELETE" }); closeModal(); toast("Role deleted", "ok"); })));
  auditCard($("#audit"));
}

async function auditCard(box, st = { user: "", action: "", outcome: "", text: "", off: 0 }) {
  const lim = 25, qs = new URLSearchParams({ limit: lim, offset: st.off });
  for (const k of ["user", "action", "outcome", "text"]) if (st[k]) qs.set(k, st[k]);
  const r = await api(`/audit?${qs}`);
  box.innerHTML = `<div class="spread" style="flex-wrap:wrap;gap:8px"><h2 style="margin:0">Audit log <span class="muted small">${r.total} entries · passwords and tokens are never recorded</span></h2>
    <div class="row"><input id="au-u" placeholder="user" style="width:110px" value="${esc(st.user)}"><select id="au-a"><option value="">All actions</option>${["auth.", "user.", "role.", "session.", "http."].map((a) => `<option ${st.action === a ? "selected" : ""}>${a}</option>`).join("")}</select>
    <select id="au-o"><option value="">Any result</option>${["ok", "denied", "error"].map((a) => `<option ${st.outcome === a ? "selected" : ""}>${a}</option>`).join("")}</select>
    <input id="au-t" placeholder="search" style="width:130px" value="${esc(st.text)}"><button class="btn sm" id="au-go">Filter</button></div></div>
    <div class="tbl-wrap"><table><tr><th>Time</th><th>User</th><th>Action</th><th>Target</th><th>Result</th><th>Address</th><th>Detail</th></tr>
    ${r.entries.map((e) => `<tr><td class="small nowrap">${esc(e.time)}</td><td>${esc(e.user)}</td><td><code>${esc(e.action)}</code></td><td class="small">${esc(e.target)}</td>
      <td>${pill(e.outcome, e.outcome === "ok" ? "ok" : e.outcome === "denied" ? "warn" : "bad")}</td><td class="small">${esc(e.ip)}</td><td class="small muted">${esc(e.detail)}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">No entries.</td></tr>`}</table></div>
    <div class="row end small" style="margin-top:8px"><span>${r.total ? st.off + 1 : 0}–${Math.min(r.total, st.off + lim)} of ${r.total}</span><button class="btn sm" id="au-p" ${st.off ? "" : "disabled"}>‹</button><button class="btn sm" id="au-n" ${st.off + lim < r.total ? "" : "disabled"}>›</button></div>`;
  const go = (off) => guard(() => auditCard(box, { user: $("#au-u", box).value, action: $("#au-a", box).value, outcome: $("#au-o", box).value, text: $("#au-t", box).value, off }))();
  $("#au-go", box).onclick = () => go(0); $("#au-p", box).onclick = () => go(Math.max(0, st.off - lim)); $("#au-n", box).onclick = () => go(st.off + lim);
}

/* ---------------- dataset leakage and quality audit (card on the dataset page) */
async function auditDatasetCard(box, id) {
  box.innerHTML = `<div class="empty">Checking…</div>`;
  const a = await api(`/datasets/${id}/audit`).catch((e) => ({ error: e.message }));
  if (a.error) { box.innerHTML = `<h2>Leakage and quality audit</h2><p class="small muted">${esc(a.error)}</p>`; return; }
  const risk = a.leakage_risk, col = risk > 0.05 ? C_AI : risk > 0 ? C_UNC : C_REAL;
  box.innerHTML = `<div class="spread"><h2 style="margin:0">Leakage and quality audit</h2><span class="verdict" style="color:${col};font-size:18px">leakage risk ${(100 * risk).toFixed(1)}%</span></div>
    <p class="small muted">Checks the sorted files without running a model: duplicates, files that also sit in another dataset, class balance, and whether file size alone gives the answer away.</p>
    ${a.findings.map((f) => `<div class="chk ${f.level === "error" ? "bad" : f.level === "warn" ? "warn" : "ok"}"><span class="ic">${f.level === "error" ? "✕" : f.level === "warn" ? "!" : f.level === "ok" ? "✓" : "i"}</span><div><b>${esc(f.title)}</b><div class="small muted">${esc(f.detail)}</div></div></div>`).join("")}
    ${a.overlaps.length ? `<div class="tbl-wrap" style="margin-top:8px"><table><tr><th>Also in dataset</th><th class="num">Files</th><th class="num">Share</th><th>Used for training</th></tr>${a.overlaps.map((o) => `<tr><td>${esc(o.dataset)}</td><td class="num">${o.n}</td><td class="num">${pct(o.share)}</td><td>${o.used_for_training ? pill("yes", "bad") : pill("no", "")}</td></tr>`).join("")}</table></div>` : ""}`;
}
