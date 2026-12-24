# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 17.12.2026
from collections import deque
from pathlib import Path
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

if not __package__ and not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    from officebridge_i18n import PACKS, language, translate
except SystemExit as exc:
    if __name__ == "__main__":
        messagebox.showerror("OfficeBridge", str(exc))
    raise

from agent import windows, updates, printing
import officebridge_updates as releases
import subprocess
import webbrowser
from agent.office_sync import Agent, Message, SyncError, atomic, origin, require

RESOURCES = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
COMPONENT = json.loads((RESOURCES / "packaging/release/components.json").read_bytes())["agent"]
VERSION = COMPONENT["version"]
TAG = "agent-v" + VERSION + ("-" + COMPONENT["build"] if COMPONENT.get("build") else "")


def error_message(error):
    if isinstance(error, SyncError):
        return Message(error.args[0], {})
    if isinstance(error, httpx.HTTPStatusError):
        code = error.response.status_code
        try:
            body = error.response.json()
            key = body.get("message_id")
            if isinstance(key, str) and key.startswith("error.") and key in PACKS["en"]["messages"]:
                return Message(key, {})
        except (ValueError, AttributeError, httpx.ResponseNotRead):
            pass
        fallback = {
            401: "agent.revoked", 403: "agent.denied",
            409: "agent.changed", 413: "agent.quota",
            429: "agent.busy",
        }.get(code)
        return Message(fallback, {}) if fallback else Message("agent.http", {"code": code})
    cause = error
    seen = set()
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, ssl.SSLCertVerificationError):
            return Message("agent.tls", {})
        cause = cause.__cause__ or cause.__context__
    if isinstance(error, httpx.TimeoutException):
        return Message("agent.timeout", {})
    if isinstance(error, httpx.ConnectError):
        return Message("agent.offline", {})
    if isinstance(error, httpx.HTTPError):
        return Message("agent.broken", {})
    if isinstance(error, OSError):
        if error.args and error.args[0] in ("windows.owner", "windows.length", "windows.home"):
            return Message(error.args[0], {})
        if error.errno == errno.ENOSPC or getattr(error, "winerror", None) == 112:
            return Message("agent.disk", {})
        if getattr(error, "winerror", None) in (32, 33):
            return Message("agent.locked", {})
        if isinstance(error, PermissionError):
            return Message("agent.permission", {})
        if isinstance(error, FileNotFoundError):
            return Message("agent.gone", {})
        return Message("agent.io", {})
    return Message("agent.unexpected", {"kind": type(error).__name__})


def error_text(error, lang=None):
    return error_message(error).render(lang)


# Windows virtual keys stay the same when the layout changes the Tk keysym.
SHORTCUTS = {ord("A"): "<<SelectAll>>", ord("C"): "<<Copy>>",
             ord("V"): "<<Paste>>", ord("X"): "<<Cut>>"}


def entry_shortcut(event):
    command = SHORTCUTS.get(event.keycode)
    # Leave Shift, Alt/AltGr and non-editable fields to the native bindings.
    if not command or event.state & (0x01 | 0x08 | 0x20000):
        return
    if event.widget.instate(("!disabled", "!readonly")):
        event.widget.event_generate(command)
        return "break"


class Window:
    def __init__(self, root, home):
        self.home = home
        self.root = root
        self.settings = home / "settings.json"
        self.worker = None
        self.stop = threading.Event()
        self.events = queue.Queue()
        self.printing = printing.Controller(home, self.events)
        self.last_error = None
        self.lost_connection = False
        self.closing = False
        self.config = {}
        if self.settings.exists():
            self.config = json.loads(self.settings.read_text(encoding="utf-8"))
        self.lang = language(self.config["language"]) if "language" in self.config else windows.preferred_language()
        self.codes = list(PACKS)
        self.labels = {}
        self.history = deque(maxlen=500)
        self.current = "agent.stopped"
        self.last_time = "вЂ”"
        root.minsize(630, 510)
        root.geometry("730x610")
        root.protocol("WM_DELETE_WINDOW", self.close)
        panel = ttk.Frame(root, padding=18)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(1, weight=1)
        panel.rowconfigure(11, weight=1)
        ttk.Label(panel, textvariable=self.label("agent.heading"),
                  font=("Segoe UI", 16, "bold"), wraplength=410).grid(row=0, columnspan=2, sticky="w", pady=(0,12))
        self.selector = ttk.Combobox(panel, state="readonly", width=13,
                                     values=[p["meta"]["nativeName"] for p in PACKS.values()])
        self.selector.grid(row=0, column=2, sticky="e", pady=(0,12))
        self.selector.current(self.codes.index(self.lang))
        self.selector.bind("<<ComboboxSelected>>", self.switch)
        self.inputs = {}
        self.controls = []
        for i, (key, title) in enumerate([
            ("url", "agent.url"), ("token", "agent.token"), ("folder", "agent.folder"),
            ("cert", "agent.cert"), ("interval", "agent.interval")], 1):
            ttk.Label(panel, textvariable=self.label(title)).grid(row=i, column=0, sticky="w", pady=5, padx=(0,12))
            entry = ttk.Entry(panel, show="в—Џ" if key == "token" else "")
            entry.bind("<Control-KeyPress>", entry_shortcut)
            entry.grid(row=i, column=1, sticky="ew", pady=4)
            self.inputs[key] = entry
            self.controls.append(entry)
            if key in ("folder", "cert"):
                b = ttk.Button(panel, textvariable=self.label("agent.browse"), command=lambda k=key: self.browse(k))
                b.grid(row=i, column=2, padx=(8,0))
                self.controls.append(b)

        self.initial_auto = windows.autostart()
        self.auto = tk.BooleanVar(value=self.initial_auto)
        cb = ttk.Checkbutton(panel, textvariable=self.label("agent.auto"), variable=self.auto)
        cb.grid(row=6, columnspan=3, sticky="w", pady=6)
        self.controls.append(cb)
        buttons = ttk.Frame(panel)
        buttons.grid(row=7, columnspan=3, sticky="ew", pady=7)
        for label, fn in (("agent.save", self.save), ("agent.start", self.start)):
            b = ttk.Button(buttons, textvariable=self.label(label), command=fn)
            b.pack(side="left", padx=(0,8))
            self.controls.append(b)
        self.pause_button = ttk.Button(buttons, textvariable=self.label("agent.pause"), command=self.pause, state="disabled")
        self.pause_button.pack(side="left")
        self.print_button = ttk.Button(buttons, textvariable=self.label("print.printers"),
                                       command=self.choose_printers)
        self.print_button.pack(side="left", padx=8)
        self.updating = False
        self.ready = None
        self.preview = tk.BooleanVar()
        row = ttk.Frame(panel)
        row.grid(row=12, columnspan=3, sticky="ew", pady=(8,0))
        self.check_button = ttk.Button(row, textvariable=self.label("update.check"), command=self.check_release)
        self.check_button.pack(side="left")
        ttk.Checkbutton(row, textvariable=self.label("update.preview"), variable=self.preview).pack(side="left")
        self.status = tk.StringVar()
        self.last = tk.StringVar()
        ttk.Label(panel, textvariable=self.status, wraplength=575, foreground="#086c64").grid(
            row=8, columnspan=3, sticky="w", pady=4)
        ttk.Label(panel, textvariable=self.last).grid(row=9, columnspan=3, sticky="w")
        ttk.Label(panel, textvariable=self.label("agent.journal"), font=("Segoe UI",10,"bold")).grid(
            row=10, columnspan=3, sticky="w", pady=(12,5))
        self.journal = ScrolledText(panel, height=8, state="disabled", wrap="word", font=("Segoe UI",10))
        self.journal.grid(row=11, columnspan=3, sticky="nsew")
        self.redraw()
        defaults = {"url":"https://localhost:8443", "interval":10}
        for key in ("url","folder","cert","interval"):
            self.inputs[key].insert(0, self.config.get(key, defaults.get(key, "")))
        if self.config.get("secret"):
            self.event("agent.saved_token")
        else:
            self.event("agent.enter_token")
        self.root.after(150, self.poll)
        if getattr(sys, "frozen", False) and (home/"upgrade.json").exists():
            self.root.after(250, self.finish_update)
        else:
            self.printing.configure(self.config)
            if "--auto" in sys.argv and self.config.get("secret") and self.auto.get():
                self.root.after(250, self.start)

    def choose_printers(self):
        if not self.config.get("secret"):
            self.event("agent.enter_token")
            return
        self.print_button.configure(state="disabled")
        def scan():
            try:
                self.events.put(("devices", printing.winprint.devices()))
            except Exception:
                self.events.put(("devices", None))
        threading.Thread(target=scan, daemon=True).start()

    def printer_dialog(self, names):
        self.print_button.configure(state="normal")
        if names is None:
            self.event("print.device")
            return
        url = self.config["url"]
        selected = printing.selection(self.home,url)["bindings"]
        dialog = tk.Toplevel(self.root)
        dialog.title(translate("print.printers",self.lang))
        dialog.transient(self.root)
        dialog.grab_set()
        ttk.Label(dialog,text=translate("print.choose",self.lang),wraplength=460).pack(padx=16,pady=12)
        choices = tk.Listbox(dialog,selectmode="multiple",exportselection=False,width=65)
        choices.pack(padx=16,fill="both",expand=True)
        for i,name in enumerate(names):
            choices.insert("end",name)
            if any(row["name"]==name for row in selected.values()):
                choices.selection_set(i)
        def apply_selection():
            picked = [names[i] for i in choices.curselection()]
            if not messagebox.askokcancel(dialog.title(),translate("print.confirm",self.lang),
                                          parent=dialog):
                return
            dialog.destroy()
            self.print_button.configure(state="disabled")
            def save_selection():
                try:
                    printing.configure(self.home,url,picked)
                    self.events.put(("published",True))
                except Exception:
                    self.events.put(("published",False))
            threading.Thread(target=save_selection,daemon=True).start()
        ttk.Button(dialog,text=translate("agent.save",self.lang),command=apply_selection).pack(pady=12)

    def update_task(self, kind, fn):
        self.updating = True
        self.check_button.configure(state="disabled")
        self.event("update.wait")

        def run():
            try:
                self.events.put((kind, fn()))
            except releases.UpdateError as error:
                self.events.put(("resume_error" if kind == "resume" else "update_error", str(error)))
            except Exception:
                self.events.put(("resume_error" if kind == "resume" else "update_error", "update.unavailable"))
        threading.Thread(target=run, daemon=True).start()

    def check_release(self):
        if getattr(sys, "frozen", False) and (self.home/"upgrade.json").exists():
            self.finish_update()
            return
        preview = self.preview.get()
        self.update_task("release", lambda: releases.discover("agent", TAG, preview))

    def finish_update(self):
        if self.updating:
            return
        try:
            folder, record = updates.pending(self.home)
            if TAG == record["target"]:
                saved = json.loads((folder/"profile"/"settings.json").read_bytes())
                # A language switch during verification is independent of the profile.
                releases.require(dict(saved, language=None) == dict(self.config, language=None))
                snapshot = folder/"profile"/"state.json"
                state = self.home/"state.json"
                releases.require(state.exists() == snapshot.exists())
                if snapshot.exists():
                    releases.require(state.read_bytes() == snapshot.read_bytes())
                for copy in (folder/"profile").iterdir():
                    if copy.name == "printers.json" or copy.match("print-*.sqlite"):
                        releases.require((self.home/copy.name).read_bytes() == copy.read_bytes())

                def resume():
                    updates.check_peer(self.home, self.config)
                    return record
                self.update_task("resume", resume)
                return
            releases.require(TAG == record["previous"])
            if messagebox.askyesno("OfficeBridge", translate("update.repair", self.lang)):
                path = updates.installer(folder/"previous", TAG)
                subprocess.Popen([str(path)], cwd=path.parent)
                self.close()
            (self.home/"upgrade.json").unlink()
        except Exception:
            self.update_result("resume_error", "update.invalid")

    def update_result(self, kind, result):
        self.updating = False
        self.check_button.configure(state="normal")
        if self.closing:
            return
        if kind == "resume_error":
            self.event(result)
            if messagebox.askyesno("OfficeBridge", translate("update.retry", self.lang)):
                try:
                    folder, record = updates.pending(self.home)
                    path = updates.installer(folder/"previous", record["previous"])
                    subprocess.Popen([str(path)], cwd=path.parent)
                    (self.home/"upgrade.json").unlink()
                    self.close()
                except Exception:
                    self.event("update.invalid")
        elif kind == "update_error":
            self.event(result)
        elif kind == "resume":
            try:
                agent = updates.profile(self.home, self.config)
                (self.home/"upgrade.json").unlink()
            except Exception:
                self.event("update.invalid")
                return
            self.event("update.done")
            self.printing.configure(self.config)
            if result["running"]:
                agent.log = lambda text:self.events.put(("log", text))
                agent.stopped = self.stop.is_set
                self.begin_sync(agent)
        elif kind == "staged":
            self.printing.configure()
            self.ready = (*result, bool(self.worker))
            self.check_button.configure(state="disabled")
            self.pause()
        elif not result:
            self.event(Message("update.current", {"installed": TAG}))
        else:
            title = translate("update.title", self.lang)
            details = translate("update.offer", self.lang, installed=TAG, tag=result["tag"],
                                size=f'{result["bytes"]/1048576:.1f} MiB')
            link = releases.RELEASES + "/tag/" + result["tag"]
            if not getattr(sys, "frozen", False):
                if messagebox.askyesno(title, details + "\n" + translate("update.notes", self.lang)):
                    webbrowser.open(link)
                return
            answer = messagebox.askyesnocancel(title, details + "\n" + translate("update.install", self.lang))
            if answer is False:
                webbrowser.open(link)
            elif answer:
                settings = self.config.copy()
                self.update_task("staged", lambda: (updates.stage(self.home, settings, TAG, result),
                                                     result["tag"], settings))

    def label(self, key):
        if key not in self.labels:
            self.labels[key] = tk.StringVar()
        return self.labels[key]

    def switch(self, event=None):
        code = self.codes[self.selector.current()]
        # Only the last saved profile participates, never the editable form.
        updated = dict(self.config, language=code)
        try:
            atomic(self.settings, updated)
        except OSError as exc:
            self.selector.current(self.codes.index(self.lang))
            messagebox.showerror(translate("agent.settings", self.lang), error_text(exc, self.lang))
            return
        self.config = updated
        self.lang = code
        self.redraw()

    def redraw(self):
        self.root.title(f'{translate("agent.title", self.lang)} {VERSION}')
        for key, var in self.labels.items():
            var.set(translate(key, self.lang))
        self.set_status(self.current)
        self.last.set(translate("agent.last", self.lang, time=self.last_time))
        self.journal.configure(state="normal")
        self.journal.delete("1.0", "end")
        for stamp, message in self.history:
            self.journal.insert("end", stamp + message.render(self.lang) + "\n")
        self.journal.see("end")
        self.journal.configure(state="disabled")

    def set_status(self, value):
        self.current = value
        if isinstance(value, Message):
            self.status.set(translate("agent.retry", self.lang, reason=value.render(self.lang)))
        else:
            self.status.set(translate(value, self.lang))

    def browse(self, key):
        selected = (filedialog.askdirectory(mustexist=True) if key == "folder" else
                    filedialog.askopenfilename(filetypes=[(translate("agent.pem", self.lang), "*.crt *.pem")]))
        if selected:
            self.inputs[key].delete(0, "end")
            self.inputs[key].insert(0, selected)

    def save(self):
        try:
            values = {k: entry.get().strip() for k,entry in self.inputs.items()}
            values["url"] = origin(values["url"])
            require(values["interval"].isdecimal() and 1 <= int(values["interval"]) <= 86400,
                    "agent.seconds")
            values["interval"] = int(values["interval"])
            token = values.pop("token")
            reconnect_print = bool(token)
            if not token:
                require(self.config.get("secret") and all(values[k] == self.config[k] for k in ("url","cert")),
                        "agent.new_token")
                try:
                    token = windows.decode(self.config["secret"], values["url"])
                except (OSError, ValueError) as exc:
                    raise SyncError("agent.unreadable") from exc
            values["secret"] = windows.encode(token, values["url"])
            agent = Agent(values["url"], token, values["folder"], self.home/"state.json",
                          values["cert"], lambda text:self.events.put(("log",text)), self.stop.is_set)
            if values["folder"] != self.config.get("folder") or values["url"] != self.config.get("url"):
                if not messagebox.askokcancel(translate("agent.verify", self.lang),
                        translate("agent.confirm", self.lang, path=agent.root)):
                    return None
            if "language" in self.config:
                values["language"] = self.config["language"]
            atomic(self.settings, values)
            self.config = values
            if reconnect_print:
                self.printing.configure(values)
            self.inputs["token"].delete(0,"end")
            if self.auto.get() != self.initial_auto:
                windows.autostart(self.auto.get())
                self.initial_auto = self.auto.get()
            self.event("agent.saved")
            return agent
        except Exception as exc:
            messagebox.showerror(translate("agent.settings", self.lang), error_text(exc, self.lang))
            return None

    def start(self):
        if self.worker or self.ready:
            return
        if getattr(sys, "frozen", False) and (self.home/"upgrade.json").exists():
            self.finish_update()
            return
        agent = self.save()
        if agent is not None:
            self.begin_sync(agent)

    def begin_sync(self, agent):
        self.stop.clear()
        for widget in self.controls:
            widget.configure(state="disabled")
        self.pause_button.configure(state="normal")
        self.worker = threading.Thread(target=self.run, args=(agent,self.config["interval"]))
        self.worker.start()

    def run(self, agent, interval):
        while not self.stop.is_set():
            self.events.put(("status","agent.connecting"))
            try:
                agent.cycle()
                self.events.put(("success", time.strftime("%d.%m.%Y %H:%M:%S")))
            except Exception as exc:
                if not self.stop.is_set():
                    kind = "offline" if isinstance(exc, httpx.TransportError) else "error"
                    self.events.put((kind, error_message(exc)))
            self.stop.wait(interval)

    def event(self, text):
        message = text if isinstance(text, Message) else Message(text, {})
        stamp = time.strftime("%H:%M:%S  ")
        self.history.append((stamp, message))
        self.journal.configure(state="normal")
        self.journal.insert("end", stamp + message.render(self.lang) + "\n")
        self.journal.delete("1.0", "end-501lines")
        self.journal.see("end")
        self.journal.configure(state="disabled")

    def poll(self):
        while not self.events.empty():
            kind,text = self.events.get_nowait()
            if kind in ("release", "resume", "resume_error", "staged", "update_error"):
                self.update_result(kind, text)
            elif kind == "devices":
                if not self.closing:
                    self.printer_dialog(text)
            elif kind == "published":
                self.print_button.configure(state="normal")
                if text and not self.closing and not self.ready:
                    self.printing.configure(self.config)
                elif not text:
                    self.event("print.device")
            elif kind == "success":
                if self.last_error:
                    self.event("agent.recovered" if self.lost_connection else "agent.resolved")
                self.last_error = None
                self.lost_connection = False
                self.last_time = text
                self.last.set(translate("agent.last", self.lang, time=text))
                self.set_status("agent.online")
            elif kind == "status":
                self.set_status(text)
            elif kind in ("error", "offline"):
                self.lost_connection |= kind == "offline"
                if self.last_error != text:
                    self.event(text)
                self.last_error = text
                self.set_status(text)
            else:
                self.event(text)
        if self.worker and not self.worker.is_alive():
            self.worker = None
            self.set_status("agent.paused")
            for widget in self.controls:
                widget.configure(state="normal")
        printing_busy = self.printing.poll()
        if self.ready and not self.worker and not self.closing and not printing_busy:
            folder, tag, settings, running = self.ready
            self.ready = None
            try:
                releases.require(settings == self.config)
                updates.launch(self.home, settings, folder, TAG, tag, running)
                self.closing = True
            except Exception:
                self.check_button.configure(state="normal")
                self.printing.configure(self.config)
                self.event("update.invalid")
        if self.closing and not self.worker and not printing_busy:
            self.root.destroy()
        else:
            self.root.after(150,self.poll)

    def pause(self):
        self.stop.set()
        self.set_status("agent.finishing")
        self.pause_button.configure(state="disabled")

    def close(self):
        self.closing = True
        self.printing.configure()
        self.pause()


def main():
    root = tk.Tk()
    try:
        home = windows.home()
        lock = windows.lock(home)
        Window(root, home)
    except Exception as exc:
        lang = windows.preferred_language()
        messagebox.showerror("OfficeBridge", translate("agent.startup", lang, reason=error_text(exc, lang)))
        root.destroy()
        return
    try:
        root.mainloop()
    finally:
        lock.close()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    if sys.argv[1:] == ["--pdf-worker"]:
        from agent.pdf_worker import run
        run()
    else:
        main()
