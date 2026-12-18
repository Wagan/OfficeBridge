# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
import errno
import json
import queue
import ssl
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

import httpx
if __package__:
    from . import windows
    from .office_sync import Agent, SyncError, atomic, origin, require
else:
    import windows
    from office_sync import Agent, SyncError, atomic, origin, require


def error_text(error):
    if isinstance(error, SyncError):
        return str(error)
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        return {401: "Токен недействителен или отозван", 403: "Нет доступа",
                409: "Изменение на сервере или конфликт имён", 413: "Превышен размер файла или квота",
                429: "Сервер занят"}.get(code, f"Ошибка сервера HTTP {code}")
    cause = error
    seen = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, ssl.SSLCertVerificationError):
            return "Сертификат HTTPS не прошёл проверку. Проверьте адрес и доверие сертификату."
        cause = cause.__cause__ or cause.__context__
    if isinstance(error, httpx.TimeoutException):
        return "Истекло время ожидания ответа сервера."
    if isinstance(error, httpx.ConnectError):
        return "Не удалось подключиться к серверу. Проверьте адрес, порт и запуск сервера."
    if isinstance(error, httpx.HTTPError):
        return "Связь с сервером прервалась во время обмена."
    if isinstance(error, OSError):
        if error.errno == errno.ENOSPC or getattr(error, "winerror", None) == 112:
            return "На локальном диске недостаточно места."
        if getattr(error, "winerror", None) in (32, 33):
            return "Файл занят другой программой. Закройте его и дождитесь повторной сверки."
        if isinstance(error, PermissionError):
            return "Нет доступа к файлу или подпапке. Проверьте права на чтение и запись."
        if isinstance(error, FileNotFoundError):
            return "Файл или подпапка исчезли во время сверки."
        return "Ошибка доступа к локальным данным. Проверьте диск и права на папку."
    return "Проверьте настройки и состояние обмена (" + type(error).__name__ + ")"


class Window:
    def __init__(self, root, home):
        self.home = home
        self.root = root
        self.settings = home / "settings.json"
        self.worker = None
        self.stop = threading.Event()
        self.events = queue.Queue()
        self.last_error = None
        self.lost_connection = False
        self.closing = False
        self.config = {}
        root.title("OfficeBridge · Агент")
        root.minsize(630, 510)
        root.geometry("730x610")
        root.protocol("WM_DELETE_WINDOW", self.close)
        panel = ttk.Frame(root, padding=18)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(1, weight=1)
        panel.rowconfigure(11, weight=1)
        ttk.Label(panel, text="OfficeBridge  /  Общая папка",
                  font=("Segoe UI", 16, "bold")).grid(row=0, columnspan=3, sticky="w", pady=(0,12))
        self.inputs = {}
        self.controls = []
        for i, (key, title) in enumerate([
            ("url", "Сервер HTTPS"), ("token", "Токен агента"), ("folder", "Локальная папка"),
            ("cert", "Сертификат (необяз.)"), ("interval", "Интервал, секунд")], 1):
            ttk.Label(panel, text=title).grid(row=i, column=0, sticky="w", pady=5, padx=(0,12))
            entry = ttk.Entry(panel, show="●" if key == "token" else "")
            entry.grid(row=i, column=1, sticky="ew", pady=4)
            self.inputs[key] = entry
            self.controls.append(entry)
            if key in ("folder", "cert"):
                b = ttk.Button(panel, text="Обзор…", command=lambda k=key: self.browse(k))
                b.grid(row=i, column=2, padx=(8,0))
                self.controls.append(b)

        self.initial_auto = windows.autostart()
        self.auto = tk.BooleanVar(value=self.initial_auto)
        cb = ttk.Checkbutton(panel, text="Запускать при входе в Windows", variable=self.auto)
        cb.grid(row=6, columnspan=3, sticky="w", pady=6)
        self.controls.append(cb)
        buttons = ttk.Frame(panel)
        buttons.grid(row=7, columnspan=3, sticky="ew", pady=7)
        for label, fn in (("Сохранить", self.save), ("Запустить", self.start)):
            b = ttk.Button(buttons, text=label, command=fn)
            b.pack(side="left", padx=(0,8))
            self.controls.append(b)
        self.pause_button = ttk.Button(buttons, text="Пауза", command=self.pause, state="disabled")
        self.pause_button.pack(side="left")
        self.status = tk.StringVar(value="Остановлено")
        self.last = tk.StringVar(value="Последняя успешная сверка: —")
        ttk.Label(panel, textvariable=self.status, wraplength=575, foreground="#086c64").grid(
            row=8, columnspan=3, sticky="w", pady=4)
        ttk.Label(panel, textvariable=self.last).grid(row=9, columnspan=3, sticky="w")
        ttk.Label(panel, text="Журнал операций", font=("Segoe UI",10,"bold")).grid(
            row=10, columnspan=3, sticky="w", pady=(12,5))
        self.journal = ScrolledText(panel, height=8, state="disabled", wrap="word", font=("Segoe UI",10))
        self.journal.grid(row=11, columnspan=3, sticky="nsew")
        if self.settings.exists():
            self.config = json.loads(self.settings.read_text(encoding="utf-8"))
        defaults = {"url":"https://localhost:8443", "interval":10}
        for key in ("url","folder","cert","interval"):
            self.inputs[key].insert(0, self.config.get(key, defaults.get(key, "")))
        if self.config.get("secret"):
            self.event("Токен сохранён. Оставьте поле пустым, чтобы использовать его повторно.")
        else:
            self.event("Введите токен агента из настроек веб-интерфейса.")
        self.root.after(150, self.poll)
        if "--auto" in sys.argv and self.config and self.auto.get():
            self.root.after(250, self.start)

    def browse(self, key):
        selected = (filedialog.askdirectory(mustexist=True) if key == "folder" else
                    filedialog.askopenfilename(filetypes=[("Сертификат PEM", "*.crt *.pem")]))
        if selected:
            self.inputs[key].delete(0, "end")
            self.inputs[key].insert(0, selected)

    def save(self):
        try:
            values = {k: entry.get().strip() for k,entry in self.inputs.items()}
            values["url"] = origin(values["url"])
            require(values["interval"].isdecimal() and 1 <= int(values["interval"]) <= 86400,
                    "Интервал должен быть от 1 до 86400 секунд")
            values["interval"] = int(values["interval"])
            token = values.pop("token")
            if not token:
                require(self.config.get("secret") and all(values[k] == self.config[k] for k in ("url","cert")),
                        "Введите токен для этого адреса и сертификата")
                try:
                    token = windows.decode(self.config["secret"], values["url"])
                except (OSError, ValueError) as exc:
                    raise SyncError("Не удалось прочитать сохранённый токен. Введите его заново.") from exc
            values["secret"] = windows.encode(token, values["url"])
            agent = Agent(values["url"], token, values["folder"], self.home/"state.json",
                          values["cert"], lambda text:self.events.put(("log",text)), self.stop.is_set)
            if values["folder"] != self.config.get("folder") or values["url"] != self.config.get("url"):
                if not messagebox.askokcancel("Проверка папки",
                        "Все файлы выбранной папки станут доступны пользователям сервера. "
                        "Содержимое обеих сторон будет объединено.\n\n" + str(agent.root)):
                    return None
            atomic(self.settings, values)
            self.config = values
            self.inputs["token"].delete(0,"end")
            if self.auto.get() != self.initial_auto:
                windows.autostart(self.auto.get())
                self.initial_auto = self.auto.get()
            self.event("Настройки сохранены")
            return agent
        except Exception as exc:
            messagebox.showerror("Настройки",error_text(exc))
            return None

    def start(self):
        if self.worker:
            return
        agent = self.save()
        if agent is None:
            return
        self.stop.clear()
        for widget in self.controls:
            widget.configure(state="disabled")
        self.pause_button.configure(state="normal")
        self.worker = threading.Thread(target=self.run, args=(agent,self.config["interval"]))
        self.worker.start()

    def run(self, agent, interval):
        while not self.stop.is_set():
            self.events.put(("status","Подключение и сверка…"))
            try:
                agent.cycle()
                self.events.put(("success", time.strftime("%d.%m.%Y %H:%M:%S")))
            except Exception as exc:
                if not self.stop.is_set():
                    kind = "offline" if isinstance(exc, httpx.TransportError) else "error"
                    self.events.put((kind, error_text(exc)))
            self.stop.wait(interval)

    def event(self,text):
        self.journal.configure(state="normal")
        self.journal.insert("end", time.strftime("%H:%M:%S  ") + text + "\n")
        self.journal.delete("1.0", "end-501lines")
        self.journal.see("end")
        self.journal.configure(state="disabled")

    def poll(self):
        while not self.events.empty():
            kind,text = self.events.get_nowait()
            if kind == "success":
                if self.last_error:
                    prefix = "Связь восстановлена." if self.lost_connection else "Ошибка устранена."
                    self.event(prefix + " Синхронизация успешно возобновлена.")
                self.last_error = None
                self.lost_connection = False
                self.last.set("Последняя успешная сверка: " + text)
                self.status.set("На связи · Синхронизировано")
            elif kind == "status":
                self.status.set(text)
            elif kind in ("error", "offline"):
                self.lost_connection |= kind == "offline"
                if self.last_error != text:
                    self.event(text)
                self.last_error = text
                self.status.set(text + " · Повтор автоматически")
            else:
                self.event(text)
        if self.worker and not self.worker.is_alive():
            self.worker = None
            self.status.set("Приостановлено")
            for widget in self.controls:
                widget.configure(state="normal")
        if self.closing and not self.worker:
            self.root.destroy()
        else:
            self.root.after(150,self.poll)

    def pause(self):
        self.stop.set()
        self.status.set("Завершение текущей операции…")
        self.pause_button.configure(state="disabled")

    def close(self):
        self.closing = True
        self.pause()


def main():
    root = tk.Tk()
    try:
        home = windows.home()
        lock = windows.lock(home)
        Window(root, home)
    except Exception as exc:
        messagebox.showerror("OfficeBridge", "Проверьте, не запущен ли уже агент.\n" + error_text(exc))
        root.destroy()
        return
    try:
        root.mainloop()
    finally:
        lock.close()


if __name__ == "__main__":
    main()
