// Author: Vagan Sarukhanov
// Company: Magnetoring LLC (Armenia)
// Email: vagan@magnetoring.am
// Date: 16.12.2026
"use strict";
const el = id => document.getElementById(id);
let state, parentId = null, tab = "files", replacement = null;
let packs, lang, currentNotice;
const preference = "officebridge.language";

function t(key, params = {}) {
  const template = packs[lang].messages[key] ?? packs.en.messages[key];
  return template.replace(/\{([a-z][a-z0-9_]*)\}/g, (_, name) => String(params[name]));
}
const date = stamp => new Date(stamp * 1000).toLocaleString(lang);
function size(n) {
  const unit = n < 1024 ? "web.bytes" : n < 1048576 ? "web.kib" : "web.mib";
  const value = n < 1024 ? n : (n < 1048576 ? n / 1024 : n / 1048576)
    .toLocaleString(lang, {minimumFractionDigits:1, maximumFractionDigits:1});
  return value + " " + t(unit);
}
function display(code) {
  lang = code;
  document.documentElement.lang = lang;
  el("language").value = lang;
  for (const n of document.querySelectorAll("[data-i18n]")) n.textContent = t(n.dataset.i18n);
  for (const n of document.querySelectorAll("[data-aria]")) n.setAttribute("aria-label", t(n.dataset.aria));
  for (const n of document.querySelectorAll("[data-placeholder]")) n.placeholder = t(n.dataset.placeholder);
  if (state) render(true);
  notice(currentNotice);
}
async function initialize() {
  try {
    const response = await fetch("/locales");
    if (!response.ok) throw Error();
    packs = await response.json();
    if (!packs.en?.messages) throw Error();
  } catch {
    el("notice").textContent = "Cannot load OfficeBridge language resources. Retrying…";
    el("notice").hidden = false;
    setTimeout(initialize, 3000);
    return;
  }
  const selector = el("language");
  for (const {meta} of Object.values(packs)) selector.add(new Option(meta.nativeName, meta.code));
  let saved;
  try { saved = localStorage.getItem(preference); } catch { /* Session only. */ }
  const preferred = (navigator.languages || [navigator.language])
    .map(code => code.toLowerCase().split("-")[0]).find(code => Object.hasOwn(packs, code));
  display(saved == null ? preferred || "en" : Object.hasOwn(packs, saved) ? saved : "en");
  selector.hidden = false;
  selector.onchange = () => {
    try { localStorage.setItem(preference, selector.value); } catch { /* Session only. */ }
    display(selector.value);
  };
  refresh().catch(e => { if (el("signin").hidden) notice(e); });
}
function problem(key, params = {}) {
  return Object.assign(new Error(key), {key, params});
}
function notice(error) {
  currentNotice = error;
  const text = error ? t(error.key || "web.request", error.params) : "";
  el("notice").textContent = text;
  el("notice").hidden = !text;
  if (text) el("notice").scrollIntoView({block:"nearest"});
}
function action(fn) {
  return async event => {
    event.preventDefault();
    notice();
    try { await fn(); } catch (e) { notice(e); }
  };
}
function node(tag, text, cls = "") {
  const n = document.createElement(tag);
  n.textContent = text;
  n.className = cls;
  return n;
}
function button(label, fn, cls) {
  const b = node("button", label, cls);
  b.onclick = action(fn);
  return b;
}
let updateInfo;
function renderUpdate() {
  const info = updateInfo;
  el("upgrade").hidden = !info?.tag;
  el("updateResult").textContent = info ? t(info.tag ? "update.offer" : "update.current",
    {...info, size:size(info.bytes)}) : "";
  if (info?.tag) el("releasePage").href = "https://github.com/Wagan/OfficeBridge/releases/tag/" + info.tag;
}
el("preview").onchange = () => { updateInfo = null; renderUpdate(); };
el("checkUpdate").onclick = action(async () => {
  const check = el("checkUpdate"), preview = el("preview");
  check.disabled = preview.disabled = true;
  preview.onchange();
  el("updateResult").textContent = t("update.wait");
  try {
    const info = await api("updates?preview=" + preview.checked, {});
    if (state?.admin) updateInfo = info;
  } finally {
    check.disabled = preview.disabled = false;
    renderUpdate();
  }
});
let stateRequest = 0;
function loggedOut() {
  ++stateRequest;
  clearTimeout(retryTimer);
  state = null;
  updateInfo = null;
  el("preview").checked = false;
  renderUpdate();
  parentId = null;
  tab = "files";
  el("workspace").hidden = el("account").hidden = true;
  el("signin").hidden = false;
  el("secret").value = "";
  el("create").reset();
  el("policy").reset();
  el("binControls").hidden = true;
  el("quotaWarning").hidden = true;
  for (const id of ["list","users","crumbs","summary","who","capacity","breakdown","protected","quotaWarning"]) el(id).replaceChildren();
}
let retryTimer;
function reconnect() {
  clearTimeout(retryTimer);
  retryTimer = setTimeout(() => {
    notice();
    refresh().catch(e => { if (el("signin").hidden) notice(e); });
  }, 3000);
  return problem("web.retry");
}
async function api(path, data, headers = {}) {
  const request = stateRequest;
  const superseded = () => path === "state" && request !== stateRequest;
  const options = {headers: {"X-OfficeBridge":"1", ...headers}};
  if (state) options.headers["X-Revision"] = String(state.revision);
  if (data !== undefined) {
    options.method = "POST";
    options.body = data instanceof Blob ? data : JSON.stringify(data);
  }
  let r;
  try {
    r = await fetch("/api/" + path, options);
  } catch (error) {
    if (superseded()) return;
    if (path === "state") throw reconnect();
    throw problem("web.broken");
  }
  if (superseded()) return;
  if (path === "state" && [502, 503, 504].includes(r.status)) throw reconnect();
  if (r.status === 401) loggedOut();
  if (!r.ok) {
    const error = await r.json().catch(() => ({}));
    if (r.status !== 401 && superseded()) return;
    const key = error?.message_id;
    if (typeof key === "string" && (key.startsWith("error.") || key.startsWith("update.")) && Object.hasOwn(packs.en.messages, key))
      throw problem(key, error.params || {});
    throw problem("web.http", {code:r.status});
  }
  try {
    return await r.json();
  } catch (error) {
    if (superseded()) return;
    if (path === "state" && error instanceof TypeError) throw reconnect();
    throw error;
  }
}
async function refresh() {
  clearTimeout(retryTimer);
  // A slow read must never overwrite a later refresh or restore a signed-out view.
  const request = ++stateRequest;
  const snapshot = await api("state");
  if (request !== stateRequest) return;
  state = snapshot;
  el("signin").hidden = true;
  el("workspace").hidden = el("account").hidden = false;

  render();
}
async function change(op, data = {}) {
  const result = await api(op, data);
  await refresh();
  if (result?.partial) notice(problem("web.partial"));
}
function download(item) {
  const a = document.createElement("a");
  a.href = "/api/file/" + item.id + "?sha=" + item.sha;
  a.click();
}
async function upload(file, name, replace = 0) {
  if (file.size > state.max_file) throw problem("web.limit", {size:size(state.max_file)});
  const folder = parentId, revision = state.revision;
  const sha = await hash(file);
  if (parentId !== folder || revision !== state.revision) throw problem("web.pick");
  await api("upload?parent=" + (folder || 0) + "&replace=" + replace, file,
    {"X-Name":encodeURIComponent(name), "X-SHA256":sha});
  await refresh();
}
function pick(item = null) {
  replacement = item;
  el("picker").value = "";
  el("picker").click();
}
function openFolder(id) {
  parentId = id;
  render();
}
function fileRow(item) {
  const row = node("div", "", "item");
  const title = item.folder ? "📁 " + item.name : item.name;
  if (item.trash) {
    const stamp = item.deleted_at ? date(item.deleted_at) : t("web.undated");
    row.append(node("span",title + " · " + stamp),button(t("web.restore"), async () => {
      const name = prompt(t("web.restore_name"), item.name);
      if (name) await change("restore", {id:item.id, name});
    }));
    if (state.admin) row.append(button(t("web.purge"), async () => {
      const confirm = prompt(t("web.purge_name"), "");
      if (confirm !== null) await change("purge", {id:item.id, confirm});
    }));
    return row;
  }
  row.append(button(title, () => item.folder ? openFolder(item.id) : download(item), "link"),
    node("span", (item.folder ? "" : size(item.size) + " · ") + date(item.modified), "meta"));
  if (!item.folder) row.append(button(t("web.download"), () => download(item)), button(t("web.replace"), () => pick(item)));
  row.append(button(t("web.rename"), async () => {
    const name = prompt(t("web.new_name"), item.name);
    if (name) await change("rename",{id:item.id,name});
  }), button(t("web.trash"), async () => {
    if (confirm(t("web.confirm_trash", {name:item.name})))
      await change("trash",{id:item.id});
  }));
  return row;
}
function renderStorage(languageOnly) {
  const bar = el("capacity"), legend = el("breakdown");
  bar.replaceChildren();
  legend.replaceChildren();
  let offset = 0;
  for (const key of ["working","trash_bytes","reserved","available"]) {
    const bytes = state[key];
    const part = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    const width = 100 * bytes / Math.max(state.quota, state.used);
    part.setAttribute("class", key);
    part.setAttribute("x", offset + "%");
    part.setAttribute("width", width + "%");
    part.setAttribute("height", "100%");
    bar.append(part);
    offset += width;
    legend.append(node("span", t("web." + key) + " " + size(bytes), key));
  }
  const warning = el("quotaWarning");
  warning.hidden = !state.warning;
  warning.dataset.level = state.warning;
  warning.textContent = state.warning === 100 ? t("web.full") :
    t("web.threshold", {level: state.warning});
  const controls = el("binControls");
  controls.hidden = !state.admin || tab !== "trash";
  if (controls.hidden) return;
  if (!languageOnly) {
    el("binLimit").value = state.policy.mb;
    el("binDays").value = state.policy.days;
    el("binAuto").checked = state.policy.auto;
  }
  el("protected").hidden = !state.protected_roots;
  el("protected").textContent = t("web.protected",
    {count: state.protected_roots, size:size(state.protected_bytes)});
  el("emptyTrash").disabled = !state.trash_roots;
}
el("policy").onsubmit = action(async () => {
  const auto = el("binAuto").checked;
  if (auto && !confirm(t("web.confirm_auto"))) return;
  await change("trash_policy", {mb:el("binLimit").value, days:el("binDays").value,
    auto:auto ? "1" : "0"});
  notice(problem("web.bin_saved"));
});
el("emptyTrash").onclick = action(async () => {
  if (confirm(t("web.confirm_empty", {count:state.trash_roots, size:size(state.trash_bytes)})))
    await change("empty_trash", {confirm:"empty"});
});

function render(languageOnly = false) {
  renderStorage(languageOnly);
  el("who").textContent = state.login + " · " + t(state.admin ? "web.admin" : "web.user");
  const list = el("list");
  list.replaceChildren();
  if (!languageOnly) {
    el("secret").hidden = true;
    el("secret").value = "";
  }
  el("settings").hidden = tab !== "settings";
  el("actions").hidden = el("crumbs").hidden = tab !== "files";
  for (const b of document.querySelectorAll("nav button")) {
    b.hidden = !state.admin && ["settings","events"].includes(b.dataset.tab);
    b.classList.toggle("selected", b.dataset.tab === tab);
    if (b.dataset.tab === tab) el("title").textContent = b.textContent;
  }
  const status = !state.registered ? t("web.absent") : state.seen ?
    t("web.seen", {date:date(state.seen)}) : t("web.waiting");
  el("summary").textContent = t("web.summary", {used:size(state.used), quota:size(state.quota),
    limit:size(state.max_file), status});
  el("dav").hidden = tab !== "files" || (!state.webdav && !state.admin);
  el("davHelp").textContent = t(state.webdav ? "web.dav_map" : "web.dav_off");
  el("davUrl").textContent = state.webdav ? location.origin + "/dav/" : "";
  if (tab === "settings") {
    renderUpdate();
    el("users").replaceChildren();
    for (const u of state.users) {
      const row = node("div","","item");
      row.append(node("span",u.login + " · " + t(u.admin ? "web.admin" : u.active ? "web.user" : "web.blocked")));
      if (!u.admin) row.append(button(u.active ? t("web.block") : t("web.unblock"),
        () => change("toggle",{id:u.id})));
      el("users").append(row);
    }
    return;
  }
  if (tab === "events") {
    for (const e of state.events) list.append(node("div",
      [date(e.stamp), e.actor === "[system]" ? t("web.system") : e.actor === packs.ru?.messages["web.actor"] ? t("web.actor") : e.actor,
       e.action_id && Object.hasOwn(packs.en.messages, e.action_id) ? t(e.action_id) : e.action, e.target].filter(Boolean).join(" · "), "item"));
    return;
  }
  const active = state.entries.filter(x => !x.trash);
  const folders = new Map(active.filter(x => x.folder).map(x => [x.id,x]));
  if (!folders.has(parentId)) parentId = null;
  const crumbs = el("crumbs");
  crumbs.replaceChildren();
  for (let id = parentId; id; id = folders.get(id).parent) {
    const f = folders.get(id);
    crumbs.prepend(button(f.name, () => openFolder(f.id), "link"));
  }
  crumbs.prepend(button(t("web.root"), () => openFolder(null), "link"));
  const items = tab === "trash" ? state.entries.filter(x => x.trash) : active.filter(x => x.parent === parentId);
  for (const item of items) list.append(fileRow(item));
  if (!items.length) list.append(node("p",tab === "trash" ? t("web.empty_trash") : t("web.empty_folder")));
}
for (const b of document.querySelectorAll("nav button")) b.onclick = action(async () => {
  tab = b.dataset.tab;
  await refresh();
});
for (const id of ["signin","create"]) el(id).onsubmit = action(async () => {
  const form = el(id);
  const data = Object.fromEntries(new FormData(form));
  form.elements.password.value = "";
  await change(id === "signin" ? "login" : "user", data);
  form.reset();
});
el("exit").onclick = action(async () => { await api("logout",{}); loggedOut(); });
el("refresh").onclick = action(refresh);
el("folder").onclick = action(async () => {
  const name = prompt(t("web.folder_name"));
  if (name) await change("mkdir",{parent:parentId,name});
});
el("empty").onclick = action(async () => {
  const name = prompt(t("web.file_name"));
  if (name) await upload(new Blob(),name);
});
el("send").onclick = action(() => pick());
el("picker").onchange = action(async () => {
  const file = el("picker").files[0];
  if (!file) return;
  if (replacement && !confirm(t("web.confirm_replace", {name:replacement.name, file:file.name}))) return;
  let name = replacement ? replacement.name : file.name;
  if (!replacement && state.entries.some(x => !x.trash && x.parent === parentId &&
      x.name.toLowerCase() === name.toLowerCase())) {
    name = prompt(t("web.duplicate"), name);
    if (!name) return;
  }
  await upload(file, name, replacement?.id);
});
el("issue").onclick = action(async () => {
  if (!confirm(t("web.confirm_issue"))) return;
  const result = await api("token",{});
  await refresh();
  el("secret").hidden = false;
  el("secret").value = result.token;
  el("secret").select();
});
el("revoke").onclick = action(async () => {
  if (confirm(t("web.confirm_revoke"))) await change("revoke");
});
initialize();
