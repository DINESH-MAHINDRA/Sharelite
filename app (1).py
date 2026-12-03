"""ShareLite - SHAREit-style desktop file sharing over Wi-Fi / hotspot (raw TCP sockets).

Run:  pip install customtkinter   &&   python app.py
Both devices must be on the same Wi-Fi, or one must be connected to the other's hotspot.
"""
import os
import platform
import queue
import socket
import subprocess
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from tkinter import font as tkfont

import customtkinter as ctk

import net

# ───────────────────────────── design tokens ─────────────────────────────
BG, SIDE, CARD, CARD2, BORDER = "#0b0f19", "#0e1424", "#131a2b", "#1a2238", "#222b44"
ACCENT, ACCENT_H, ACCENT_SOFT, ACCENT_TXT = "#6366f1", "#5457e5", "#1c2250", "#a5b4fc"
OK, DANGER, DANGER_H = "#10b981", "#ef4444", "#dc2626"
TEXT, MUTED = "#e8ebf5", "#8a93aa"
FONT = "Segoe UI"

ctk.set_appearance_mode("dark")

# Segoe Fluent Icons / MDL2 codepoints (Windows) with plain-text fallbacks (macOS/Linux)
_ICONS = {
    "upload": ("\uE898", "↑"), "download": ("\uE896", "↓"), "folder": ("\uE8B7", "▣"),
    "search": ("\uE721", "⌕"), "delete": ("\uE74D", "✕"), "open": ("\uE8A7", "↗"),
    "add": ("\uE710", "+"), "close": ("\uE711", "✕"), "refresh": ("\uE72C", "⟳"),
    "wifi": ("\uE701", "◉"), "copy": ("\uE8C8", "⧉"), "check": ("\uE73E", "✓"),
    "computer": ("\uE770", "▭"), "send": ("\uE724", "➤"), "reveal": ("\uE838", "▤"),
}
ICON, ICON_FONT = {}, FONT


def setup_icons():
    global ICON_FONT
    fams = set(tkfont.families())
    for name in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
        if name in fams:
            ICON_FONT = name
            ICON.update({k: v[0] for k, v in _ICONS.items()})
            return
    ICON.update({k: v[1] for k, v in _ICONS.items()})


# ───────────────────────────── helpers ─────────────────────────────
def mix(a, b, t):
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(x + (y - x) * t) for x, y in zip(ca, cb))


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{int(n)} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def fmt_time(s):
    s = int(max(s, 0))
    return f"{s // 60:02d}:{s % 60:02d}" if s < 3600 else f"{s // 3600}h {s % 3600 // 60:02d}m"


def shorten(s, n=40):
    return s if len(s) <= n else s[: n // 2 - 1] + "…" + s[-(n // 2):]


CATS = {
    "Images": ({"jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "heic"}, "#ec4899"),
    "Videos": ({"mp4", "mkv", "mov", "avi", "webm"}, "#f59e0b"),
    "Audio": ({"mp3", "wav", "flac", "m4a", "ogg"}, "#8b5cf6"),
    "Docs": ({"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "csv"}, "#3b82f6"),
    "Archives": ({"zip", "rar", "7z", "tar", "gz"}, "#14b8a6"),
}


def category(name):
    ext = Path(name).suffix.lstrip(".").lower()
    for cat, (exts, color) in CATS.items():
        if ext in exts:
            return cat, color
    return "Other", "#64748b"


def open_path(path):
    s = platform.system()
    if s == "Windows":
        os.startfile(str(path))  # noqa: S606
    else:
        subprocess.Popen(["open" if s == "Darwin" else "xdg-open", str(path)])


def reveal(path):
    s = platform.system()
    if s == "Windows":
        subprocess.Popen(["explorer", f"/select,{path}"])
    elif s == "Darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(Path(path).parent)])


# ───────────────────────────── widget factories ─────────────────────────────
def label(parent, text="", size=13, weight="normal", color=TEXT, **kw):
    return ctk.CTkLabel(parent, text=text, font=(FONT, size, weight), text_color=color, **kw)


def Card(parent, **kw):
    return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=16, border_width=1, border_color=BORDER, **kw)


def primary_btn(parent, text, command, **kw):
    kw.setdefault("height", 40)
    return ctk.CTkButton(parent, text=text, command=command, corner_radius=10, fg_color=ACCENT,
                         hover_color=ACCENT_H, font=(FONT, 13, "bold"), **kw)


def ghost_btn(parent, text, command, **kw):
    kw.setdefault("height", 40)
    return ctk.CTkButton(parent, text=text, command=command, corner_radius=10, fg_color=CARD2,
                         hover_color=BORDER, text_color=TEXT, font=(FONT, 13, "bold"), **kw)


def icon_button(parent, name, command, color=MUTED, hover=BORDER):
    return ctk.CTkButton(parent, text=ICON[name], width=34, height=34, font=(ICON_FONT, 15),
                         fg_color="transparent", hover_color=hover, text_color=color,
                         corner_radius=8, command=command)


def badge(parent, name, size=42):
    ext = Path(name).suffix.lstrip(".").upper()[:4] or "FILE"
    _, color = category(name)
    return ctk.CTkLabel(parent, text=ext, width=size, height=size, corner_radius=10,
                        fg_color=mix(color, CARD, 0.80), text_color=color, font=(FONT, 10, "bold"))


def page_header(parent, title, subtitle):
    f = ctk.CTkFrame(parent, fg_color="transparent")
    label(f, title, 26, "bold").pack(anchor="w")
    label(f, subtitle, 13, color=MUTED).pack(anchor="w", pady=(2, 0))
    return f


def progress_card(parent, idle_title):
    """Returns (card, title_label, pct_label, bar, stats_label)."""
    c = Card(parent)
    c.grid_columnconfigure(0, weight=1)
    title = label(c, idle_title, 14, "bold")
    title.grid(row=0, column=0, sticky="w", padx=20, pady=(16, 0))
    pct = label(c, "", 14, "bold", ACCENT_TXT)
    pct.grid(row=0, column=1, sticky="e", padx=20, pady=(16, 0))
    bar = ctk.CTkProgressBar(c, height=8, corner_radius=4, fg_color=CARD2, progress_color=ACCENT)
    bar.set(0)
    bar.grid(row=1, column=0, columnspan=2, sticky="ew", padx=20, pady=12)
    stats = label(c, "Waiting…", 12, color=MUTED)
    stats.grid(row=2, column=0, columnspan=2, sticky="w", padx=20, pady=(0, 16))
    return c, title, pct, bar, stats


class NavItem(ctk.CTkFrame):
    def __init__(self, parent, icon_name, text, command):
        super().__init__(parent, height=44, corner_radius=10, fg_color="transparent")
        self.active = False
        self.ic = ctk.CTkLabel(self, text=ICON[icon_name], font=(ICON_FONT, 17), text_color=MUTED, width=28)
        self.ic.pack(side="left", padx=(14, 6), pady=10)
        self.tx = label(self, text, 14, "bold", MUTED)
        self.tx.pack(side="left")
        for w in (self, self.ic, self.tx):
            w.bind("<Button-1>", lambda e: command())
            w.bind("<Enter>", lambda e: self._hover(True))
            w.bind("<Leave>", lambda e: self._hover(False))

    def _hover(self, on):
        if not self.active:
            self.configure(fg_color=CARD2 if on else "transparent")

    def set_active(self, a):
        self.active = a
        self.configure(fg_color=ACCENT_SOFT if a else "transparent")
        self.ic.configure(text_color=ACCENT_TXT if a else MUTED)
        self.tx.configure(text_color=TEXT if a else MUTED)


# ───────────────────────────── application ─────────────────────────────
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        setup_icons()
        self.title("ShareLite")
        self.geometry("1120x720")
        self.minsize(1000, 660)
        self.configure(fg_color=BG)

        self.device_name = socket.gethostname()
        self.save_dir = net.SAVE_DIR
        self.events = queue.Queue()
        self.receiver = None
        self.files, self.recent = [], []
        self.cancel_evt = threading.Event()
        self.sending = False
        self.t_send = self.t_recv = 0.0
        self.selected_ip = None
        self.dev_rows = {}
        self._toast = None
        self._phase = 0

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=28, pady=24)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)
        self.pages = {"send": self._build_send(), "receive": self._build_receive(), "files": self._build_files()}
        self.render_files()
        self.render_recent()
        self.show("send")
        self.after(80, self._poll)
        self._pulse()
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ───── sidebar ─────
    def _build_sidebar(self):
        bar = ctk.CTkFrame(self, width=240, corner_radius=0, fg_color=SIDE)
        bar.grid(row=0, column=0, sticky="nsw")
        bar.grid_propagate(False)
        logo = ctk.CTkFrame(bar, fg_color="transparent")
        logo.pack(fill="x", padx=20, pady=(28, 28))
        ctk.CTkLabel(logo, text=ICON["send"], font=(ICON_FONT, 18), width=42, height=42, corner_radius=12,
                     fg_color=ACCENT, text_color="white").pack(side="left")
        txt = ctk.CTkFrame(logo, fg_color="transparent")
        txt.pack(side="left", padx=12)
        label(txt, "ShareLite", 18, "bold").pack(anchor="w")
        label(txt, "Local file sharing", 11, color=MUTED).pack(anchor="w")

        self.nav = {}
        for key, icon, text in (("send", "upload", "Send"), ("receive", "download", "Receive"),
                                ("files", "folder", "My Files")):
            n = NavItem(bar, icon, text, lambda k=key: self.show(k))
            n.pack(fill="x", padx=14, pady=3)
            self.nav[key] = n

        dev = ctk.CTkFrame(bar, fg_color=CARD, corner_radius=14, border_width=1, border_color=BORDER)
        dev.pack(side="bottom", fill="x", padx=14, pady=18)
        top = ctk.CTkFrame(dev, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 2))
        ctk.CTkLabel(top, text=ICON["computer"], font=(ICON_FONT, 16), text_color=ACCENT_TXT).pack(side="left")
        label(top, shorten(self.device_name, 18), 13, "bold").pack(side="left", padx=8)
        self.side_dot = label(top, "●", 12, color=MUTED)
        self.side_dot.pack(side="right")
        self.side_ip = label(dev, f"{net.local_ip()}", 12, color=MUTED)
        self.side_ip.pack(anchor="w", padx=14, pady=(0, 12))

    def show(self, key):
        for k, p in self.pages.items():
            p.grid_forget()
            self.nav[k].set_active(k == key)
        self.pages[key].grid(row=0, column=0, sticky="nsew")
        if key == "files":
            self.refresh_files()
        if key == "receive":
            self.rx_ip_val.configure(text=net.local_ip())

    def toast(self, msg, ok=True):
        if self._toast:
            try:
                self._toast.destroy()
            except tk.TclError:
                pass
        color = OK if ok else DANGER
        f = ctk.CTkFrame(self, fg_color=CARD2, corner_radius=12, border_width=1, border_color=color)
        ctk.CTkLabel(f, text=ICON["check"] if ok else ICON["close"], font=(ICON_FONT, 14),
                     text_color=color).pack(side="left", padx=(14, 6), pady=12)
        label(f, msg, 13).pack(side="left", padx=(0, 16))
        f.place(relx=1.0, rely=1.0, x=-24, y=-24, anchor="se")
        self._toast = f

        def kill():
            try:
                f.destroy()
            except tk.TclError:
                pass
        self.after(3200, kill)

    # ───── SEND page ─────
    def _build_send(self):
        p = ctk.CTkFrame(self.content, fg_color="transparent")
        p.grid_columnconfigure(0, weight=3, uniform="c")
        p.grid_columnconfigure(1, weight=2, uniform="c")
        p.grid_rowconfigure(1, weight=1)
        page_header(p, "Send files", "Pick files, choose a nearby device, and send.").grid(
            row=0, column=0, columnspan=2, sticky="ew", pady=(0, 18))

        # files card
        fc = Card(p)
        fc.grid(row=1, column=0, sticky="nsew", padx=(0, 9))
        fc.grid_columnconfigure(0, weight=1)
        fc.grid_rowconfigure(1, weight=1)
        h = ctk.CTkFrame(fc, fg_color="transparent")
        h.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 8))
        label(h, "Files", 16, "bold").pack(side="left")
        self.count_chip = ctk.CTkLabel(h, text="0", font=(FONT, 11, "bold"), fg_color=ACCENT_SOFT,
                                       text_color=ACCENT_TXT, corner_radius=8, width=28, height=22)
        self.count_chip.pack(side="left", padx=10)
        ghost_btn(h, "Clear", self.clear_files, width=70, height=32).pack(side="right")
        primary_btn(h, "+  Add files", self.add_files, width=110, height=32).pack(side="right", padx=8)
        self.file_body = ctk.CTkScrollableFrame(fc, fg_color="transparent")
        self.file_body.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 6))
        self.file_total = label(fc, "", 12, color=MUTED)
        self.file_total.grid(row=2, column=0, sticky="w", padx=20, pady=(0, 14))

        # device card
        rc = Card(p)
        rc.grid(row=1, column=1, sticky="nsew", padx=(9, 0))
        rc.grid_columnconfigure(0, weight=1)
        rc.grid_rowconfigure(1, weight=1)
        h2 = ctk.CTkFrame(rc, fg_color="transparent")
        h2.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 8))
        label(h2, "Send to", 16, "bold").pack(side="left")
        self.scan_btn = ghost_btn(h2, "Scan", self.scan, width=84, height=32)
        self.scan_btn.pack(side="right")
        self.dev_list = ctk.CTkScrollableFrame(rc, fg_color="transparent")
        self.dev_list.grid(row=1, column=0, sticky="nsew", padx=10)
        self.show_peers(None)
        man = ctk.CTkFrame(rc, fg_color="transparent")
        man.grid(row=2, column=0, sticky="ew", padx=20, pady=(8, 10))
        label(man, "Or enter IP address", 12, color=MUTED).pack(anchor="w", pady=(0, 6))
        self.ip_entry = ctk.CTkEntry(man, placeholder_text="192.168.43.1", height=40, corner_radius=10,
                                     fg_color=CARD2, border_color=BORDER, border_width=1, font=(FONT, 13))
        self.ip_entry.pack(fill="x")
        self.send_btn = primary_btn(rc, "Send files", self.send, height=46)
        self.send_btn.grid(row=3, column=0, sticky="ew", padx=20, pady=(4, 18))

        # transfer card
        tc, self.s_title, self.s_pct, self.send_bar, self.s_stats = progress_card(p, "Ready to send")
        tc.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        return p

    def add_files(self):
        for f in filedialog.askopenfilenames(title="Select files to send"):
            if f not in self.files:
                self.files.append(f)
        self.render_files()

    def clear_files(self):
        self.files.clear()
        self.render_files()

    def remove_file(self, f):
        self.files.remove(f)
        self.render_files()

    def render_files(self):
        for w in self.file_body.winfo_children():
            w.destroy()
        self.count_chip.configure(text=str(len(self.files)))
        if not self.files:
            e = ctk.CTkFrame(self.file_body, fg_color="transparent")
            e.pack(pady=46)
            ctk.CTkLabel(e, text=ICON["upload"], font=(ICON_FONT, 28), text_color=ACCENT_TXT, width=76,
                         height=76, corner_radius=38, fg_color=ACCENT_SOFT).pack()
            label(e, "No files yet", 16, "bold").pack(pady=(16, 2))
            label(e, "Add photos, videos, documents — anything.", 12, color=MUTED).pack()
            primary_btn(e, "Select files", self.add_files, width=140).pack(pady=18)
            self.file_total.configure(text="")
            return
        for f in self.files:
            r = ctk.CTkFrame(self.file_body, fg_color=CARD2, corner_radius=12)
            r.pack(fill="x", pady=4, padx=4)
            badge(r, f).pack(side="left", padx=12, pady=10)
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True)
            label(col, shorten(os.path.basename(f)), 13, "bold").pack(anchor="w")
            label(col, f"{category(f)[0]} • {human(os.path.getsize(f))}", 11, color=MUTED).pack(anchor="w")
            icon_button(r, "close", lambda x=f: self.remove_file(x)).pack(side="right", padx=8)
        total = sum(os.path.getsize(f) for f in self.files)
        self.file_total.configure(text=f"{len(self.files)} file(s) • {human(total)} total")

    def scan(self):
        self.scan_btn.configure(state="disabled", text="Scanning…")
        threading.Thread(target=lambda: self.events.put(("peers", net.discover())), daemon=True).start()

    def show_peers(self, peers):
        self.scan_btn.configure(state="normal", text="Scan")
        for w in self.dev_list.winfo_children():
            w.destroy()
        self.dev_rows = {}
        if not peers:
            msg = "Press Scan to find devices" if peers is None else "No devices found"
            sub = ("Ask the other device to open Receive." if peers is None
                   else "Check you're on the same network, or enter the IP below.")
            e = ctk.CTkFrame(self.dev_list, fg_color="transparent")
            e.pack(pady=28)
            ctk.CTkLabel(e, text=ICON["wifi"], font=(ICON_FONT, 22), text_color=MUTED, width=56, height=56,
                         corner_radius=28, fg_color=CARD2).pack()
            label(e, msg, 14, "bold").pack(pady=(12, 2))
            label(e, sub, 11, color=MUTED, wraplength=230).pack()
            return
        for name, ip in peers:
            r = ctk.CTkFrame(self.dev_list, fg_color=CARD2, corner_radius=12, border_width=1, border_color=CARD2)
            r.pack(fill="x", pady=4, padx=4)
            av = ctk.CTkLabel(r, text=(name[:1] or "?").upper(), width=38, height=38, corner_radius=19,
                              fg_color=ACCENT_SOFT, text_color=ACCENT_TXT, font=(FONT, 14, "bold"))
            av.pack(side="left", padx=12, pady=10)
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left")
            l1 = label(col, shorten(name, 22), 13, "bold")
            l1.pack(anchor="w")
            l2 = label(col, ip, 11, color=MUTED)
            l2.pack(anchor="w")
            for w in (r, av, col, l1, l2):
                w.bind("<Button-1>", lambda e, i=ip: self.pick_device(i))
            self.dev_rows[ip] = r

    def pick_device(self, ip):
        self.selected_ip = ip
        self.ip_entry.delete(0, "end")
        self.ip_entry.insert(0, ip)
        for k, r in self.dev_rows.items():
            r.configure(border_color=ACCENT if k == ip else CARD2)

    def send(self):
        if self.sending:
            self.cancel_evt.set()
            return
        ip = self.ip_entry.get().strip()
        if not self.files:
            return self.toast("Add at least one file first", ok=False)
        if not ip:
            return self.toast("Choose a device or enter an IP", ok=False)
        self.sending = True
        self.cancel_evt.clear()
        self.t_send = time.time()
        self.send_btn.configure(text="Cancel", fg_color=DANGER, hover_color=DANGER_H)
        self.s_title.configure(text=f"Connecting to {ip}…")
        self.send_bar.set(0)
        self.s_pct.configure(text="")
        files = list(self.files)

        def work():
            try:
                net.send_files(ip, files, self.device_name,
                               lambda *a: self.events.put(("s_" + a[0],) + a[1:]), self.cancel_evt)
                self.events.put(("s_done", len(files)))
            except Exception as e:  # noqa: BLE001
                self.events.put(("s_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _send_finished(self):
        self.sending = False
        self.send_btn.configure(text="Send files", fg_color=ACCENT, hover_color=ACCENT_H)

    @staticmethod
    def _stats(done, total, t0):
        el = max(time.time() - t0, 0.001)
        sp = done / el
        eta = (total - done) / sp if sp else 0
        return f"{human(done)} of {human(total)}   •   {human(sp)}/s   •   {fmt_time(eta)} left"

    # ───── RECEIVE page ─────
    def _build_receive(self):
        p = ctk.CTkFrame(self.content, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1, uniform="c")
        p.grid_columnconfigure(1, weight=1, uniform="c")
        p.grid_rowconfigure(1, weight=1)
        page_header(p, "Receive files", "Make this device visible and wait for a sender.").grid(
            row=0, column=0, columnspan=2, sticky="ew", pady=(0, 18))

        hero = Card(p)
        hero.grid(row=1, column=0, sticky="nsew", padx=(0, 9))
        hero.grid_columnconfigure(0, weight=1)
        self.pulse = tk.Canvas(hero, width=220, height=220, bg=CARD, highlightthickness=0)
        self.pulse.grid(row=0, column=0, pady=(26, 0))
        self.rx_title = label(hero, "Not receiving", 18, "bold")
        self.rx_title.grid(row=1, column=0)
        self.rx_sub = label(hero, "Press start to become discoverable", 12, color=MUTED)
        self.rx_sub.grid(row=2, column=0, pady=(2, 14))
        chips = ctk.CTkFrame(hero, fg_color="transparent")
        chips.grid(row=3, column=0)
        self.rx_ip_val = self._chip(chips, "IP address", net.local_ip())
        self._chip(chips, "Port", str(net.TCP_PORT))
        self.rx_btn = primary_btn(hero, "Start receiving", self.toggle_rx, height=46, width=240)
        self.rx_btn.grid(row=4, column=0, pady=(20, 24))

        right = ctk.CTkFrame(p, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", padx=(9, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        tc, self.r_title, self.r_pct, self.rx_bar, self.r_stats = progress_card(right, "No incoming transfer")
        tc.grid(row=0, column=0, sticky="ew")

        sc = Card(right)
        sc.grid(row=1, column=0, sticky="ew", pady=14)
        sc.grid_columnconfigure(0, weight=1)
        col = ctk.CTkFrame(sc, fg_color="transparent")
        col.grid(row=0, column=0, sticky="w", padx=20, pady=14)
        label(col, "Save location", 12, color=MUTED).pack(anchor="w")
        self.save_lbl = label(col, shorten(str(self.save_dir), 34), 13, "bold")
        self.save_lbl.pack(anchor="w")
        ghost_btn(sc, "Change", self.change_dir, width=84, height=34).grid(row=0, column=1, padx=16)

        rc = Card(right)
        rc.grid(row=2, column=0, sticky="nsew")
        rc.grid_columnconfigure(0, weight=1)
        rc.grid_rowconfigure(1, weight=1)
        label(rc, "Recently received", 15, "bold").grid(row=0, column=0, sticky="w", padx=20, pady=(16, 6))
        self.recent_body = ctk.CTkScrollableFrame(rc, fg_color="transparent")
        self.recent_body.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 10))
        return p

    def _chip(self, parent, title, value):
        c = ctk.CTkFrame(parent, fg_color=CARD2, corner_radius=12)
        c.pack(side="left", padx=6)
        col = ctk.CTkFrame(c, fg_color="transparent")
        col.pack(side="left", padx=(14, 4), pady=8)
        label(col, title, 11, color=MUTED).pack(anchor="w")
        v = label(col, value, 14, "bold")
        v.pack(anchor="w")
        icon_button(c, "copy", lambda: (self.clipboard_clear(), self.clipboard_append(v.cget("text")),
                                        self.toast("Copied to clipboard"))).pack(side="left", padx=(0, 6))
        return v

    def _pulse(self):
        c, cx, cy = self.pulse, 110, 110
        c.delete("all")
        on = self.receiver is not None
        if on:
            self._phase = (self._phase + 2) % 100
            for k in range(3):
                t = ((self._phase + k * 33) % 100) / 100
                r = 44 + t * 62
                c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=mix(ACCENT, CARD, min(1, t * 1.1)), width=2)
        else:
            for r in (62, 86, 106):
                c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=mix(BORDER, CARD, 0.4), width=1)
        c.create_oval(cx - 42, cy - 42, cx + 42, cy + 42, fill=ACCENT if on else CARD2, outline="")
        c.create_text(cx, cy, text=ICON["download"], font=(ICON_FONT, 26), fill="white" if on else MUTED)
        self.after(50 if on else 400, self._pulse)

    def change_dir(self):
        if self.receiver:
            return self.toast("Stop receiving before changing the folder", ok=False)
        d = filedialog.askdirectory(title="Choose save folder", initialdir=str(self.save_dir))
        if d:
            self.save_dir = Path(d)
            self.save_lbl.configure(text=shorten(d, 34))

    def toggle_rx(self):
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
            self.rx_btn.configure(text="Start receiving", fg_color=ACCENT, hover_color=ACCENT_H)
            self.rx_title.configure(text="Not receiving")
            self.rx_sub.configure(text="Press start to become discoverable")
            self.side_dot.configure(text_color=MUTED)
            return
        try:
            self.receiver = net.Receiver(self.device_name, lambda *a: self.events.put(("r_" + a[0],) + a[1:]),
                                         save_dir=self.save_dir)
            self.receiver.start()
        except OSError as e:
            self.receiver = None
            return self.toast(f"Can't listen on port {net.TCP_PORT}: {e}", ok=False)
        self.rx_ip_val.configure(text=net.local_ip())
        self.rx_btn.configure(text="Stop receiving", fg_color=DANGER, hover_color=DANGER_H)
        self.rx_title.configure(text="Ready to receive")
        self.rx_sub.configure(text="Visible to devices on your network")
        self.side_dot.configure(text_color=OK)

    def render_recent(self):
        for w in self.recent_body.winfo_children():
            w.destroy()
        if not self.recent:
            label(self.recent_body, "Nothing received yet", 12, color=MUTED).pack(pady=24)
            return
        for path in self.recent:
            r = ctk.CTkFrame(self.recent_body, fg_color=CARD2, corner_radius=12)
            r.pack(fill="x", pady=3, padx=4)
            badge(r, path.name, 36).pack(side="left", padx=10, pady=8)
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left")
            label(col, shorten(path.name, 28), 12, "bold").pack(anchor="w")
            try:
                label(col, human(path.stat().st_size), 11, color=MUTED).pack(anchor="w")
            except OSError:
                pass
            icon_button(r, "open", lambda x=path: open_path(x)).pack(side="right", padx=6)

    # ───── FILES page ─────
    def _build_files(self):
        p = ctk.CTkFrame(self.content, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(2, weight=1)
        hd = ctk.CTkFrame(p, fg_color="transparent")
        hd.grid(row=0, column=0, sticky="ew", pady=(0, 18))
        page_header(hd, "My files", "Everything you've received.").pack(side="left")
        ghost_btn(hd, "Open folder", lambda: (self.save_dir.mkdir(parents=True, exist_ok=True),
                                              open_path(self.save_dir)), width=120).pack(side="right")
        self.storage = label(hd, "", 13, color=MUTED)
        self.storage.pack(side="right", padx=16)

        tb = Card(p)
        tb.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        tb.grid_columnconfigure(0, weight=1)
        self.search = ctk.CTkEntry(tb, placeholder_text="Search files", height=38, corner_radius=10,
                                   fg_color=CARD2, border_color=BORDER, border_width=1, font=(FONT, 13))
        self.search.grid(row=0, column=0, sticky="ew", padx=(16, 10), pady=14)
        self.search.bind("<KeyRelease>", lambda e: self.refresh_files())
        self.filter = ctk.CTkSegmentedButton(
            tb, values=["All", "Images", "Videos", "Audio", "Docs", "Archives", "Other"],
            command=lambda v: self.refresh_files(), selected_color=ACCENT, selected_hover_color=ACCENT_H,
            unselected_color=CARD2, unselected_hover_color=BORDER, fg_color=CARD2, text_color=TEXT,
            font=(FONT, 12, "bold"), height=36)
        self.filter.set("All")
        self.filter.grid(row=0, column=1, padx=(0, 16))

        card = Card(p)
        card.grid(row=2, column=0, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(0, weight=1)
        self.dl_list = ctk.CTkScrollableFrame(card, fg_color="transparent")
        self.dl_list.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        return p

    def refresh_files(self):
        for w in self.dl_list.winfo_children():
            w.destroy()
        self.save_dir.mkdir(parents=True, exist_ok=True)
        allf = [f for f in self.save_dir.iterdir() if f.is_file()]
        self.storage.configure(text=f"{len(allf)} files • {human(sum(f.stat().st_size for f in allf))}")
        q, flt = self.search.get().strip().lower(), self.filter.get()
        items = [f for f in allf if q in f.name.lower() and (flt == "All" or category(f.name)[0] == flt)]
        items.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        if not items:
            e = ctk.CTkFrame(self.dl_list, fg_color="transparent")
            e.pack(pady=70)
            ctk.CTkLabel(e, text=ICON["folder"], font=(ICON_FONT, 26), text_color=MUTED, width=72, height=72,
                         corner_radius=36, fg_color=CARD2).pack()
            label(e, "No files found", 15, "bold").pack(pady=(14, 2))
            label(e, "Received files will show up here.", 12, color=MUTED).pack()
            return
        for f in items:
            st = f.stat()
            r = ctk.CTkFrame(self.dl_list, fg_color=CARD2, corner_radius=12)
            r.pack(fill="x", pady=4, padx=4)
            badge(r, f.name).pack(side="left", padx=12, pady=10)
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left")
            label(col, shorten(f.name, 50), 13, "bold").pack(anchor="w")
            when = datetime.fromtimestamp(st.st_mtime).strftime("%d %b %Y, %H:%M")
            label(col, f"{category(f.name)[0]} • {human(st.st_size)} • {when}", 11, color=MUTED).pack(anchor="w")
            icon_button(r, "delete", lambda x=f: self.delete_file(x), color=DANGER,
                        hover=mix(DANGER, CARD2, 0.8)).pack(side="right", padx=(0, 8))
            icon_button(r, "reveal", lambda x=f: reveal(x)).pack(side="right")
            icon_button(r, "open", lambda x=f: open_path(x)).pack(side="right")

    def delete_file(self, f):
        if messagebox.askyesno("Delete file", f"Permanently delete “{f.name}”?"):
            try:
                f.unlink()
                self.toast("File deleted")
            except OSError as e:
                self.toast(str(e), ok=False)
            self.refresh_files()

    # ───── worker thread → UI events ─────
    def _poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                k = ev[0]
                if k == "peers":
                    self.show_peers(ev[1])
                elif k == "s_progress":
                    _, done, total, name = ev
                    frac = done / total if total else 1
                    self.send_bar.set(frac)
                    self.s_pct.configure(text=f"{frac * 100:.0f}%")
                    self.s_title.configure(text=f"Sending {shorten(name, 44)}")
                    self.s_stats.configure(text=self._stats(done, total, self.t_send))
                elif k == "s_done":
                    self.send_bar.set(1)
                    self.s_pct.configure(text="100%")
                    self.s_title.configure(text="Transfer complete")
                    self.s_stats.configure(text=f"Sent {ev[1]} file(s) in {fmt_time(time.time() - self.t_send)}")
                    self._send_finished()
                    self.toast(f"Sent {ev[1]} file(s)")
                elif k == "s_error":
                    self.s_title.configure(text="Transfer failed")
                    self.s_stats.configure(text=ev[1])
                    self._send_finished()
                    self.toast(ev[1], ok=False)
                elif k == "r_incoming":
                    self.t_recv = time.time()
                    self.rx_bar.set(0)
                    self.rx_title.configure(text=f"Receiving from {shorten(ev[1], 20)}")
                    self.r_title.configure(text=f"Incoming: {ev[2]} file(s), {human(ev[3])}")
                elif k == "r_progress":
                    _, done, total, name = ev
                    frac = done / total if total else 1
                    self.rx_bar.set(frac)
                    self.r_pct.configure(text=f"{frac * 100:.0f}%")
                    self.r_stats.configure(text=self._stats(done, total, self.t_recv))
                elif k == "r_received":
                    self.recent.insert(0, Path(ev[1]))
                    del self.recent[8:]
                    self.render_recent()
                elif k == "r_batch_done":
                    self.rx_title.configure(text="Ready to receive")
                    self.r_title.configure(text="Transfer complete")
                    self.r_stats.configure(text=f"Received {ev[2]} file(s) from {ev[1]}")
                    self.toast(f"Received {ev[2]} file(s) from {ev[1]}")
                elif k == "r_error":
                    self.toast(ev[1], ok=False)
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _close(self):
        if self.receiver:
            self.receiver.stop()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
