// Author: Vagan Sarukhanov
// Company: Magnetoring LLC (Armenia)
// Email: vagan@magnetoring.am
// Date: 16.12.2026
"use strict";
const el = id => document.getElementById(id);
let state, parentId = null, tab = "files", replacement = null;
let packs, lang, currentNotice;
let printSource, printTimer, printRequest = 0;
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
  clearTimeout(printTimer);
  printSource = null;
  el("list").replaceChildren();
  el("printLimits").replaceChildren();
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
  if (!item.folder && /\.pdf$/i.test(item.name)) row.append(button(t("print.send"), () => {
    printSource = item;
    tab = "printers";
    render();
  }));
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

function printField(container, key, values, maximum) {
  const label = node("label", t("print." + key));
  const control = node(Array.isArray(values) ? "select" : "input", "");
  control.name = key;
  if (Array.isArray(values)) {
    for (const value of values) {
      const text = ["media","dpi"].includes(key) ? String(value).toUpperCase() : t("print." + value);
      control.add(new Option(text, value));
    }
  } else {
    control.type = "number";
    control.min = 1;
    control.max = maximum;
    control.required = true;
    control.value = values;
  }
  label.append(control);
  container.append(label);
}
function nativePanel(list, native, printers) {
  const panel = node("details", "", "nativePrint");
  panel.append(node("summary", t("ipp.title")));
  if (!native.host) {
    panel.append(node("p", t("ipp.off")));
  } else {
    panel.append(node("p", t("ipp.help")));
    const actions = node("div", "", "printGrid"), result = node("div");
    function controls(login) {
      actions.replaceChildren();
      if (login) actions.append(node("code", login));
      const issue = button(t(login ? "ipp.replace" : "ipp.issue"), async () => {
        if (login && !confirm(t("ipp.confirm"))) return;
        issue.disabled = true;
        try {
          const key = await api("native/issue", {});
          if (!panel.isConnected) return;
          controls(key.login);
          const password = node("input");
          password.readOnly = true;
          password.autocomplete = "off";
          password.setAttribute("aria-label", t("web.password"));
          password.value = key.password;
          result.replaceChildren(node("p", t("ipp.once")), password);
          password.select();
          setTimeout(() => { password.value = ""; password.remove(); }, 60000);
        } finally { issue.disabled = false; }
      });
      actions.append(issue);
      if (login) actions.append(button(t("web.revoke"), async () => {
        if (!confirm(t("ipp.confirm"))) return;
        await api("native/revoke", {});
        result.replaceChildren();
        controls(null);
      }));
    }
    controls(native.login);
    panel.append(actions, result);
    for (const p of printers) {
      const row = node("div", "", "item");
      const address = "ipps://" + native.host + ":443/ipp/printers/" + p.id;
      row.append(node("strong", p.name), node("code", address),
        button(t("ipp.copy"), () => navigator.clipboard.writeText(address)));
      panel.append(row);
    }
  }
  list.append(panel);
}

function printView({printers, jobs, limits, maximum, seen, stale, native}) {
  const list = el("list");
  if (tab === "settings") {
    const form = node("form", "", "printGrid");
    for (const [k,v] of Object.entries(limits)) printField(form,k,v,maximum[k]);
    form.append(node("button",t("agent.save"),"primary"));
    form.onsubmit = action(async () => {
      await api("print/limits",Object.fromEntries(Array.from(new FormData(form), ([k,v]) => [k,Number(v)])));
      notice(problem("agent.saved"));
    });
    el("printLimits").replaceChildren(node("h3",t("print.limits")),form);
    if (native) {
      el("printLimits").append(node("h3", t("ipp.title")), node("p", t("ipp.security")),
        button(t(native.host ? "ipp.disable" : "ipp.enable"), async () => {
          if (!confirm(t(native.host ? "ipp.stop" : "ipp.security"))) return;
          await api("native/" + (native.host ? "disable" : "enable"), {});
          render();
        }));
    }
    return;
  }
  list.replaceChildren(node("p",[stale && t("print.offline"),seen && t("print.seen",{date:date(seen)})]
    .filter(Boolean).join(" · ")));
  if (tab === "jobs") {
    if (!jobs.length) list.append(node("p",t("print.empty")));
    for (const job of jobs) {
      const row = node("div","","item"), x = job.ticket;
      row.append(node("span",[date(job.created),job.login,job.ipp ? "IPPS #" + job.ipp : "Web",job.label,job.id.slice(0,8),
        x.media.toUpperCase(),t("print."+x.orientation),t("print."+x.color),t("print."+x.sides),
        x.dpi+" dpi",t("print.copies")+" "+x.copies].join(" · ")),
        node("strong",t("print."+job.state)));
      if (job.reason) row.append(node("span",t("print."+job.reason)));
      if (job.state === "held" && job.login === state.login && native?.host) {
        row.append(button(t("ipp.release"), async () => {
          if (!confirm(t("ipp.repeat"))) return;
          await api("native/release/" + job.id, {});
          render();
        }));
      }
      if (["held","queued","leased","dispatch"].includes(job.state)) row.append(button(t("print.cancel"),async () => {
        await api("print/cancel",{id:job.id});
        render();
      }));
      list.append(row);
    }
    return;
  }
  if (native) nativePanel(list, native, printers);
  if (!printers.length) return list.append(node("p",t("print.none")));
  const form = node("form","","printGrid"), picker = node("select",""), file = node("input","");
  const source = printSource, settings = node("div","","printGrid");
  const label = node("label",t("print.printers"));
  for (const p of printers) picker.add(new Option(p.name,p.id));
  label.append(picker);
  file.type = "file";
  file.accept = ".pdf,application/pdf";
  file.required = true;
  file.setAttribute("aria-label","PDF");
  form.append(label,source ? node("strong",source.name) : file,settings);
  picker.onchange = () => {
    settings.replaceChildren();
    const caps = printers[picker.selectedIndex].caps;
    for (const k of ["media","orientation","color","sides","dpi"]) printField(settings,k,caps[k]);
    printField(settings,"copies",1,Math.min(caps.copies,limits.copies,limits.impressions));
  };
  picker.onchange();
  const submit = node("button",t("print.send"),"primary");
  form.append(submit);
  list.append(node("p",t("print.summary",limits)),form);
  let key;
  form.oninput = () => { key = null; };
  form.onsubmit = action(async () => {
    if (submit.disabled) return;
    const ticket = Object.fromEntries(new FormData(form)), pdf = file.files[0];
    ticket.copies = Number(ticket.copies);
    ticket.dpi = Number(ticket.dpi);
    if ((source || pdf).size > limits.pdf_mb * 1048576) throw problem("error.print_limit");
    key ||= crypto.randomUUID().replaceAll("-","");
    const headers = {"X-Print-Key":key,"X-Printer":picker.value,"X-Ticket":JSON.stringify(ticket)};
    for (const field of form.elements) field.disabled = true;
    try {
      headers["X-SHA256"] = source ? source.sha : await hash(pdf);
      if (!form.isConnected) return;
      if (source) headers["X-Entry"] = String(source.id);
      await api("print/submit",source ? new Blob([]) : pdf,headers);
      if (form.isConnected) {
        printSource = null;
        tab = "jobs";
        render();
      }
    } finally {
      for (const field of form.elements) field.disabled = false;
    }
  });
}
async function loadPrint() {
  const seq = ++printRequest, session = state, view = tab;
  const current = () => session === state && seq === printRequest && view === tab;
  try {
    const data = await api("print");
    if (current()) printView(data);
  } catch (e) {
    if (current()) notice(e);
  } finally {
    if (current() && tab === "jobs") printTimer = setTimeout(loadPrint,5000);
  }
}
function render(languageOnly = false) {
  clearTimeout(printTimer);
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
  if (["settings","printers","jobs"].includes(tab)) loadPrint();
  if (["printers","jobs"].includes(tab)) return;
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
  printSource = null;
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
