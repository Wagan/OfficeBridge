// Author: Vagan Sarukhanov
// Company: Magnetoring LLC (Armenia)
// Email: vagan@magnetoring.am
// Date: 16.12.2026
"use strict";
const el = id => document.getElementById(id);
let state, parentId = null, tab = "files", replacement = null;
const date = t => new Date(t * 1000).toLocaleString("ru-RU");
const size = n => n < 1024 ? n + " Б" : n < 1048576 ?
  (n / 1024).toFixed(1) + " КиБ" : (n / 1048576).toFixed(1) + " МиБ";
function notice(text = "") {
  el("notice").textContent = text;
  el("notice").hidden = !text;
  if (text) el("notice").scrollIntoView({block:"nearest"});
}
function action(fn) {
  return async event => {
    event.preventDefault();
    notice();
    try { await fn(); } catch (e) { notice(e.message); }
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
function loggedOut() {
  state = null;
  parentId = null;
  tab = "files";
  el("workspace").hidden = el("account").hidden = true;
  el("signin").hidden = false;
  el("secret").value = "";
  el("create").reset();
  for (const id of ["list","users","crumbs","summary","who"]) el(id).replaceChildren();
}
let retryTimer;
function reconnect() {
  clearTimeout(retryTimer);
  retryTimer = setTimeout(() => {
    notice();
    refresh().catch(e => { if (el("signin").hidden) notice(e.message); });
  }, 3000);
  return new Error("Сервер недоступен. Повторное подключение через 3 секунды.");
}
async function api(path, data, headers = {}) {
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
    if (path === "state") throw reconnect();
    throw new Error("Связь с сервером прервана. Обновите список перед повтором операции.");
  }
  if (path === "state" && [502, 503, 504].includes(r.status)) throw reconnect();
  if (r.status === 401) loggedOut();
  if (!r.ok) {
    const error = await r.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "Ошибка запроса");
  }
  try {
    return await r.json();
  } catch (error) {
    if (path === "state" && error instanceof TypeError) throw reconnect();
    throw error;
  }
}
async function refresh() {
  clearTimeout(retryTimer);
  state = await api("state");
  el("signin").hidden = true;
  el("workspace").hidden = el("account").hidden = false;
  el("who").textContent = state.login + (state.admin ? " · Администратор" : " · Пользователь");
  render();
}
async function change(op, data = {}) {
  await api(op, data);
  await refresh();
}
function download(item) {
  const a = document.createElement("a");
  a.href = "/api/file/" + item.id + "?sha=" + item.sha;
  a.click();
}
async function upload(file, name, replace = 0) {
  if (file.size > state.max_file) throw Error("Лимит файла — " + size(state.max_file));
  const folder = parentId, revision = state.revision;
  const sha = await hash(file);
  if (parentId !== folder || revision !== state.revision) throw Error("Повторите выбор файла");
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
    row.append(node("span",title),button("Восстановить", async () => {
      const name = prompt("Имя при восстановлении в исходную папку", item.name);
      if (name) await change("restore", {id:item.id, name});
    }));
    if (state.admin) row.append(button("Удалить навсегда", async () => {
      const confirm = prompt("Безвозвратное удаление вместе с содержимым. Введите имя", "");
      if (confirm !== null) await change("purge", {id:item.id, confirm});
    }));
    return row;
  }
  row.append(button(title, () => item.folder ? openFolder(item.id) : download(item), "link"),
    node("span", (item.folder ? "" : size(item.size) + " · ") + date(item.modified), "meta"));
  if (!item.folder) row.append(button("Скачать", () => download(item)), button("Заменить", () => pick(item)));
  row.append(button("Переименовать", async () => {
    const name = prompt("Новое имя", item.name);
    if (name) await change("rename",{id:item.id,name});
  }), button("В корзину", async () => {
    if (confirm("Переместить в корзину «" + item.name + "» вместе с содержимым?"))
      await change("trash",{id:item.id});
  }));
  return row;
}
function render() {
  const list = el("list");
  list.replaceChildren();
  el("secret").hidden = true;
  el("secret").value = "";
  el("settings").hidden = tab !== "settings";
  el("actions").hidden = el("crumbs").hidden = tab !== "files";
  for (const b of document.querySelectorAll("nav button")) {
    b.hidden = !state.admin && ["settings","events"].includes(b.dataset.tab);
    b.classList.toggle("selected", b.dataset.tab === tab);
    if (b.dataset.tab === tab) el("title").textContent = b.textContent;
  }
  const status = !state.registered ? "не зарегистрирован" : state.seen ?
    "последняя связь " + date(state.seen) : "ожидает подключения";
  el("summary").textContent = "Занято " + size(state.used) + " из " + size(state.quota) +
    " с корзиной · Файл до " + size(state.max_file) + " · Агент: " + status;
  if (tab === "settings") {
    el("users").replaceChildren();
    for (const u of state.users) {
      const row = node("div","","item");
      row.append(node("span",u.login + (u.admin ? " · Администратор" : u.active ? " · Пользователь" : " · Заблокирован")));
      if (!u.admin) row.append(button(u.active ? "Заблокировать" : "Разблокировать",
        () => change("toggle",{id:u.id})));
      el("users").append(row);
    }
    return;
  }
  if (tab === "events") {
    for (const e of state.events) list.append(node("div",
      [date(e.stamp), e.actor, e.action, e.target].filter(Boolean).join(" · "), "item"));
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
  crumbs.prepend(button("Общая папка", () => openFolder(null), "link"));
  const items = tab === "trash" ? state.entries.filter(x => x.trash) : active.filter(x => x.parent === parentId);
  for (const item of items) list.append(fileRow(item));
  if (!items.length) list.append(node("p",tab === "trash" ? "Корзина пуста" : "В этой папке пока нет файлов"));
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
  const name = prompt("Название папки");
  if (name) await change("mkdir",{parent:parentId,name});
});
el("empty").onclick = action(async () => {
  const name = prompt("Имя нового файла");
  if (name) await upload(new Blob(),name);
});
el("send").onclick = action(() => pick());
el("picker").onchange = action(async () => {
  const file = el("picker").files[0];
  if (!file) return;
  if (replacement && !confirm("Заменить «" + replacement.name + "» содержимым «" + file.name + "»?")) return;
  let name = replacement ? replacement.name : file.name;
  if (!replacement && state.entries.some(x => !x.trash && x.parent === parentId &&
      x.name.toLowerCase() === name.toLowerCase())) {
    name = prompt("Имя занято. Введите другое имя для сохранения обеих копий", name);
    if (!name) return;
  }
  await upload(file, name, replacement?.id);
});
el("issue").onclick = action(async () => {
  if (!confirm("Выдать токен и отменить предыдущий?")) return;
  const result = await api("token",{});
  await refresh();
  el("secret").hidden = false;
  el("secret").value = result.token;
  el("secret").select();
});
el("revoke").onclick = action(async () => {
  if (confirm("Отозвать доступ агента?")) await change("revoke");
});
refresh().catch(e => { if (el("signin").hidden) notice(e.message); });
