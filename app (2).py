"""ShareLite — Local P2P File Transfer (Antigravity Edition).

Run:  pip install customtkinter   &&   python app.py
Both devices must be on the same Wi-Fi, or one must be connected to the other's hotspot.
"""
import math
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

# ─────────────────────── Antigravity Design Tokens ───────────────────────
BG = "#090A0F"           # Deep obsidian canvas
SIDE = "#0C0E14"         # Subtle elevated rail
CARD = "#11131A"         # Primary surface card
CARD2 = "#171A24"        # Secondary surface / input fill
CARD_HOVER = "#1E2230"   # Interactive hover state
BORDER = "#222636"       # Hairline structural border
BORDER_HI = "#333952"    # Active / focused hairline

# Signature Antigravity / Google Spectral Accents
ACCENT = "#8AB4F8"       # Google Ice Blue
ACCENT_H = "#AECBFA"     # Hover Ice Blue
ACCENT_SOFT = "#162038"  # Translucent blue tint
ACCENT_TXT = "#A8C7FA"   # Highlight text

CTA_BG = "#F8FAFC"       # Crisp white primary action pill
CTA_HOVER = "#E2E8F0"    # Primary action hover
CTA_TXT = "#090A0F"      # High-contrast dark ink on CTA

OK = "#34A853"           # Google Emerald
OK_SOFT = "#11261A"
DANGER = "#F28B82"       # Google Coral Red
DANGER_H = "#EE675C"
DANGER_SOFT = "#2B1618"

TEXT = "#F1F3F4"         # Primary crisp off-white
TEXT_SEC = "#BDC1C6"     # Secondary body text
MUTED = "#80868B"        # Telemetry & metadata gray

FONT = "Segoe UI"
MONO = "Consolas"

ctk.set_appearance_mode("dark")

# Segoe Fluent Icons / MDL2 codepoints (Windows) with clean Unicode fallbacks
_ICONS = {
    "upload": ("\uE898", "↑"), "download": ("\uE896", "↓"), "folder": ("\uE8B7", "▣"),
    "search": ("\uE721", "⌕"), "delete": ("\uE74D", "✕"), "open": ("\uE8A7", "↗"),
    "add": ("\uE710", "+"), "close": ("\uE711", "✕"), "refresh": ("\uE72C", "⟳"),
    "wifi": ("\uE701", "◉"), "copy": ("\uE8C8", "⧉"), "check": ("\uE73E", "✓"),
    "computer": ("\uE770", "▭"), "send": ("\uE724", "✦"), "reveal": ("\uE838", "▤"),
    "sparkle": ("\uE734", "✦"),
}
ICON, ICON_FONT = {}, FONT


def setup_icons():
    global ICON_FONT
    try:
        fams = set(tkfont.families())
        for name in ("Segoe Fluent Icons", "Segoe MDL2 Assets"):
            if name in fams:
                ICON_FONT = name
                ICON.update({k: v[0] for k, v in _ICONS.items()})
                return
    except Exception:  # noqa: BLE001
        pass
    ICON.update({k: v[1] for k, v in _ICONS.items()})


# ───────────────────────────── Helpers ─────────────────────────────
def safe_local_ip():
    try:
        return net.local_ip()
    except Exception:  # noqa: BLE001
        return "127.0.0.1"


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


def shorten(s, n=42):
    return s if len(s) <= n else s[: n // 2 - 1] + "…" + s[-(n // 2):]


CATS = {
    "Images": ({"jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "heic"}, "#F472B6"),
    "Videos": ({"mp4", "mkv", "mov", "avi", "webm"}, "#FBBF24"),
    "Audio": ({"mp3", "wav", "flac", "m4a", "ogg"}, "#C084FC"),
    "Docs": ({"pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "csv"}, "#60A5FA"),
    "Archives": ({"zip", "rar", "7z", "tar", "gz"}, "#2DD4BF"),
}


def category(name):
    ext = Path(name).suffix.lstrip(".").lower()
    for cat, (exts, color) in CATS.items():
        if ext in exts:
            return cat, color
    return "Other", "#94A3B8"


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


# ───────────────────────── Component Primitives ─────────────────────────
def label(parent, text="", size=13, weight="normal", color=TEXT, mono=False, **kw):
    fam = MONO if mono else FONT
    return ctk.CTkLabel(parent, text=text, font=(fam, size, weight), text_color=color, **kw)


def Card(parent, elevated=False, **kw):
    return ctk.CTkFrame(
        parent,
        fg_color=CARD2 if elevated else CARD,
        corner_radius=18,
        border_width=1,
        border_color=BORDER,
        **kw,
    )


def primary_btn(parent, text, command, **kw):
    """Antigravity signature high-contrast pill button."""
    kw.setdefault("height", 42)
    kw.setdefault("corner_radius", 21)
    return ctk.CTkButton(
        parent,
        text=text,
        command=command,
        fg_color=CTA_BG,
        hover_color=CTA_HOVER,
        text_color=CTA_TXT,
        font=(FONT, 13, "bold"),
        **kw,
    )


def accent_btn(parent, text, command, **kw):
    """Soft spectral blue pill button."""
    kw.setdefault("height", 36)
    kw.setdefault("corner_radius", 18)
    return ctk.CTkButton(
        parent,
        text=text,
        command=command,
        fg_color=ACCENT_SOFT,
        hover_color=mix(ACCENT, CARD, 0.72),
        text_color=ACCENT_TXT,
        border_width=1,
        border_color=mix(ACCENT, BORDER, 0.55),
        font=(FONT, 12, "bold"),
        **kw,
    )


def ghost_btn(parent, text, command, **kw):
    """Minimalist dark glass pill button."""
    kw.setdefault("height", 36)
    kw.setdefault("corner_radius", 18)
    return ctk.CTkButton(
        parent,
        text=text,
        command=command,
        fg_color=CARD2,
        hover_color=CARD_HOVER,
        text_color=TEXT_SEC,
        border_width=1,
        border_color=BORDER,
        font=(FONT, 12, "bold"),
        **kw,
    )


def icon_button(parent, name, command, color=MUTED, hover=CARD_HOVER):
    return ctk.CTkButton(
        parent,
        text=ICON[name],
        width=34,
        height=34,
        font=(ICON_FONT, 14),
        fg_color="transparent",
        hover_color=hover,
        text_color=color,
        corner_radius=17,
        command=command,
    )


def badge(parent, name, size=40):
    ext = Path(name).suffix.lstrip(".").upper()[:4] or "FILE"
    _, color = category(name)
    return ctk.CTkLabel(
        parent,
        text=ext,
        width=size,
        height=size,
        corner_radius=12,
        fg_color=mix(color, CARD, 0.84),
        text_color=color,
        font=(MONO, 10, "bold"),
    )


def page_header(parent, eyebrow, title, subtitle):
    f = ctk.CTkFrame(parent, fg_color="transparent")
    pill = ctk.CTkFrame(
        f,
        fg_color=ACCENT_SOFT,
        corner_radius=10,
        border_width=1,
        border_color=mix(ACCENT, BORDER, 0.6),
    )
    pill.pack(anchor="w", pady=(0, 8))
    label(pill, f"✦  {eyebrow.upper()}", 10, "bold", ACCENT_TXT, mono=True).pack(padx=10, pady=3)
    label(f, title, 28, "bold", TEXT).pack(anchor="w")
    label(f, subtitle, 13, color=MUTED).pack(anchor="w", pady=(3, 0))
    return f


def progress_card(parent, idle_title):
    """Telemetry-grade transfer bar card."""
    c = Card(parent)
    c.grid_columnconfigure(0, weight=1)

    top = ctk.CTkFrame(c, fg_color="transparent")
    top.grid(row=0, column=0, sticky="ew", padx=22, pady=(16, 0))
    title = label(top, idle_title, 14, "bold", TEXT)
    title.pack(side="left")
    pct = label(top, "0%", 13, "bold", ACCENT_TXT, mono=True)
    pct.pack(side="right")

    bar = ctk.CTkProgressBar(
        c,
        height=6,
        corner_radius=3,
        fg_color=CARD2,
        progress_color=ACCENT,
    )
    bar.set(0)
    bar.grid(row=1, column=0, sticky="ew", padx=22, pady=12)

    stats = label(c, "Idle • Ready for high-speed LAN transfer", 12, color=MUTED, mono=True)
    stats.grid(row=2, column=0, sticky="w", padx=22, pady=(0, 16))
    return c, title, pct, bar, stats


class NavItem(ctk.CTkFrame):
    def __init__(self, parent, icon_name, text, command):
        # FIX: border_color must be a valid hex color (not "transparent") in CustomTkinter
        super().__init__(
            parent,
            height=44,
            corner_radius=22,
            fg_color="transparent",
            border_width=1,
            border_color=SIDE,
        )
        self.active = False
        self.ic = ctk.CTkLabel(self, text=ICON[icon_name], font=(ICON_FONT, 15), text_color=MUTED, width=26)
        self.ic.pack(side="left", padx=(16, 8), pady=10)
        self.tx = label(self, text, 13, "bold", TEXT_SEC)
        self.tx.pack(side="left")
        for w in (self, self.ic, self.tx):
            w.bind("<Button-1>", lambda e: command())
            w.bind("<Enter>", lambda e: self._hover(True))
            w.bind("<Leave>", lambda e: self._hover(False))

    def _hover(self, on):
        if not self.active:
            self.configure(
                fg_color=CARD2 if on else "transparent",
                border_color=BORDER if on else SIDE,
            )

    def set_active(self, a):
        self.active = a
        self.configure(
            fg_color=CARD2 if a else "transparent",
            border_color=BORDER_HI if a else SIDE,
        )
        self.ic.configure(text_color=ACCENT if a else MUTED)
        self.tx.configure(text_color=TEXT if a else TEXT_SEC)


# ───────────────────────────── Application ─────────────────────────────
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        setup_icons()
        self.title("ShareLite — Local P2P Studio")
        self.geometry("1180x760")
        self.minsize(1040, 680)
        self.configure(fg_color=BG)

        self.device_name = socket.gethostname()
        self.save_dir = Path(getattr(net, "SAVE_DIR", Path.home() / "Downloads" / "ShareLite"))
        self.events = queue.Queue()
        self.receiver = None
        self.files, self.recent = [], []
        self.cancel_evt = threading.Event()
        self.sending = False
        self.t_send = self.t_recv = 0.0
        self.selected_ip = None
        self.dev_rows = {}
        self._toast = None
        self._phase = 0.0

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()

        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew", padx=32, pady=28)
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        self.pages = {
            "send": self._build_send(),
            "receive": self._build_receive(),
            "files": self._build_files(),
        }
        self.render_files()
        self.render_recent()
        self.show("send")
        self.after(80, self._poll)
        self._pulse()
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ───── Sidebar Rail ─────
    def _build_sidebar(self):
        bar = ctk.CTkFrame(self, width=256, corner_radius=0, fg_color=SIDE, border_width=0)
        bar.grid(row=0, column=0, sticky="nsw")
        bar.grid_propagate(False)

        # Right hairline divider
        div = ctk.CTkFrame(bar, width=1, fg_color=BORDER)
        div.place(relx=1.0, rely=0, relheight=1.0, anchor="ne")

        # Brand Header
        logo = ctk.CTkFrame(bar, fg_color="transparent")
        logo.pack(fill="x", padx=22, pady=(30, 32))

        orb = ctk.CTkLabel(
            logo,
            text=ICON["sparkle"],
            font=(ICON_FONT, 17),
            width=40,
            height=40,
            corner_radius=20,
            fg_color=CTA_BG,
            text_color=CTA_TXT,
        )
        orb.pack(side="left")

        txt = ctk.CTkFrame(logo, fg_color="transparent")
        txt.pack(side="left", padx=12)
        title_row = ctk.CTkFrame(txt, fg_color="transparent")
        title_row.pack(anchor="w")
        label(title_row, "ShareLite", 17, "bold", TEXT).pack(side="left")
        ver = ctk.CTkLabel(
            title_row,
            text="P2P",
            font=(MONO, 9, "bold"),
            fg_color=ACCENT_SOFT,
            text_color=ACCENT_TXT,
            corner_radius=6,
            width=30,
            height=18,
        )
        ver.pack(side="left", padx=(6, 0))
        label(txt, "Zero-cloud LAN engine", 11, color=MUTED).pack(anchor="w", pady=(1, 0))

        # Section caption
        label(bar, "WORKSPACE", 10, "bold", MUTED, mono=True).pack(anchor="w", padx=24, pady=(0, 8))

        self.nav = {}
        for key, icon, text in (
            ("send", "upload", "Transmit"),
            ("receive", "download", "Receive"),
            ("files", "folder", "Vault"),
        ):
            n = NavItem(bar, icon, text, lambda k=key: self.show(k))
            n.pack(fill="x", padx=16, pady=3)
            self.nav[key] = n

        # Local Node Telemetry Card
        dev = ctk.CTkFrame(bar, fg_color=CARD, corner_radius=16, border_width=1, border_color=BORDER)
        dev.pack(side="bottom", fill="x", padx=16, pady=20)

        top = ctk.CTkFrame(dev, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 4))
        ctk.CTkLabel(top, text=ICON["computer"], font=(ICON_FONT, 14), text_color=ACCENT).pack(side="left")
        label(top, shorten(self.device_name, 17), 12, "bold", TEXT).pack(side="left", padx=8)
        self.side_dot = label(top, "●", 11, color=MUTED)
        self.side_dot.pack(side="right")

        self.side_ip = label(dev, f"IP  {safe_local_ip()}", 11, color=MUTED, mono=True)
        self.side_ip.pack(anchor="w", padx=14, pady=(0, 12))

    def show(self, key):
        for k, p in self.pages.items():
            p.grid_forget()
            self.nav[k].set_active(k == key)
        self.pages[key].grid(row=0, column=0, sticky="nsew")
        if key == "files":
            self.refresh_files()
        if key == "receive":
            self.rx_ip_val.configure(text=safe_local_ip())

    def toast(self, msg, ok=True):
        if self._toast:
            try:
                self._toast.destroy()
            except tk.TclError:
                pass
        color = OK if ok else DANGER
        bg = OK_SOFT if ok else DANGER_SOFT
        f = ctk.CTkFrame(self, fg_color=bg, corner_radius=20, border_width=1, border_color=color)
        ctk.CTkLabel(
            f,
            text=ICON["check"] if ok else ICON["close"],
            font=(ICON_FONT, 13),
            text_color=color,
        ).pack(side="left", padx=(14, 6), pady=10)
        label(f, msg, 12, "bold", TEXT).pack(side="left", padx=(0, 16))
        f.place(relx=1.0, rely=1.0, x=-28, y=-28, anchor="se")
        self._toast = f

        def kill():
            try:
                f.destroy()
            except tk.TclError:
                pass

        self.after(3200, kill)

    # ───── TRANSMIT (SEND) PAGE ─────
    def _build_send(self):
        p = ctk.CTkFrame(self.content, fg_color="transparent")
        p.grid_columnconfigure(0, weight=3, uniform="c")
        p.grid_columnconfigure(1, weight=2, uniform="c")
        p.grid_rowconfigure(1, weight=1)

        page_header(
            p,
            "Direct Socket Stream",
            "Transmit files",
            "Select local assets, lock onto a peer node, and stream at full Wi-Fi bandwidth.",
        ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 20))

        # Payload Queue Card
        fc = Card(p)
        fc.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        fc.grid_columnconfigure(0, weight=1)
        fc.grid_rowconfigure(1, weight=1)

        h = ctk.CTkFrame(fc, fg_color="transparent")
        h.grid(row=0, column=0, sticky="ew", padx=22, pady=(18, 10))
        label(h, "Payload queue", 15, "bold", TEXT).pack(side="left")
        self.count_chip = ctk.CTkLabel(
            h,
            text="0",
            font=(MONO, 11, "bold"),
            fg_color=CARD2,
            text_color=ACCENT_TXT,
            corner_radius=10,
            width=30,
            height=22,
        )
        self.count_chip.pack(side="left", padx=10)

        ghost_btn(h, "Clear", self.clear_files, width=68, height=32).pack(side="right")
        accent_btn(h, "+  Add files", self.add_files, width=108, height=32).pack(side="right", padx=8)

        self.file_body = ctk.CTkScrollableFrame(fc, fg_color="transparent")
        self.file_body.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 6))

        self.file_total = label(fc, "", 11, color=MUTED, mono=True)
        self.file_total.grid(row=2, column=0, sticky="w", padx=22, pady=(0, 14))

        # Target Peer Card
        rc = Card(p)
        rc.grid(row=1, column=1, sticky="nsew", padx=(10, 0))
        rc.grid_columnconfigure(0, weight=1)
        rc.grid_rowconfigure(1, weight=1)

        h2 = ctk.CTkFrame(rc, fg_color="transparent")
        h2.grid(row=0, column=0, sticky="ew", padx=22, pady=(18, 10))
        label(h2, "Target node", 15, "bold", TEXT).pack(side="left")
        self.scan_btn = ghost_btn(h2, "Scan LAN", self.scan, width=88, height=32)
        self.scan_btn.pack(side="right")
        self.browse_btn = accent_btn(h2, "Browse peer files", self.browse_remote, width=132, height=32)
        self.browse_btn.pack(side="right", padx=(0, 8))

        self.dev_list = ctk.CTkScrollableFrame(rc, fg_color="transparent")
        self.dev_list.grid(row=1, column=0, sticky="nsew", padx=12)
        self.show_peers(None)

        man = ctk.CTkFrame(rc, fg_color="transparent")
        man.grid(row=2, column=0, sticky="ew", padx=22, pady=(8, 12))
        label(man, "DIRECT IPv4 ENDPOINT", 10, "bold", MUTED, mono=True).pack(anchor="w", pady=(0, 6))
        self.ip_entry = ctk.CTkEntry(
            man,
            placeholder_text="192.168.43.1",
            height=40,
            corner_radius=12,
            fg_color=CARD2,
            border_color=BORDER,
            border_width=1,
            font=(MONO, 13),
        )
        self.ip_entry.pack(fill="x")

        self.send_btn = primary_btn(rc, "Initiate transfer", self.send, height=44)
        self.send_btn.grid(row=3, column=0, sticky="ew", padx=22, pady=(4, 20))

        # Telemetry Progress Bar
        tc, self.s_title, self.s_pct, self.send_bar, self.s_stats = progress_card(p, "Ready to transmit")
        tc.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(16, 0))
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
        if f in self.files:
            self.files.remove(f)
        self.render_files()

    def render_files(self):
        for w in self.file_body.winfo_children():
            w.destroy()
        self.count_chip.configure(text=str(len(self.files)))
        if not self.files:
            e = ctk.CTkFrame(self.file_body, fg_color="transparent")
            e.pack(pady=42)
            ctk.CTkLabel(
                e,
                text=ICON["upload"],
                font=(ICON_FONT, 24),
                text_color=ACCENT,
                width=68,
                height=68,
                corner_radius=34,
                fg_color=ACCENT_SOFT,
            ).pack()
            label(e, "Queue is empty", 15, "bold", TEXT).pack(pady=(14, 3))
            label(e, "Stage photos, binaries, or archives for direct transfer.", 12, color=MUTED).pack()
            primary_btn(e, "Browse files", self.add_files, width=136, height=38).pack(pady=16)
            self.file_total.configure(text="")
            return

        for f in self.files:
            r = ctk.CTkFrame(
                self.file_body,
                fg_color=CARD2,
                corner_radius=14,
                border_width=1,
                border_color=BORDER,
            )
            r.pack(fill="x", pady=4, padx=4)
            badge(r, f).pack(side="left", padx=12, pady=10)
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True)
            label(col, shorten(os.path.basename(f)), 13, "bold", TEXT).pack(anchor="w")
            label(col, f"{category(f)[0]}  •  {human(os.path.getsize(f))}", 11, color=MUTED, mono=True).pack(anchor="w")
            icon_button(r, "close", lambda x=f: self.remove_file(x)).pack(side="right", padx=8)

        total = sum(os.path.getsize(f) for f in self.files)
        self.file_total.configure(text=f"{len(self.files)} STAGED  •  {human(total)} TOTAL")

    def scan(self):
        self.scan_btn.configure(state="disabled", text="Scanning…")
        threading.Thread(target=lambda: self.events.put(("peers", net.discover())), daemon=True).start()

    def show_peers(self, peers):
        self.scan_btn.configure(state="normal", text="Scan LAN")
        for w in self.dev_list.winfo_children():
            w.destroy()
        self.dev_rows = {}
        if not peers:
            msg = "No active peers discovered" if peers is not None else "Ready to scan subnet"
            sub = (
                "Ensure Receive mode is active on the target device, or enter its IPv4 below."
                if peers is not None
                else "Click Scan LAN to broadcast discovery packets across your local Wi-Fi."
            )
            e = ctk.CTkFrame(self.dev_list, fg_color="transparent")
            e.pack(pady=24)
            ctk.CTkLabel(
                e,
                text=ICON["wifi"],
                font=(ICON_FONT, 20),
                text_color=MUTED,
                width=52,
                height=52,
                corner_radius=26,
                fg_color=CARD2,
            ).pack()
            label(e, msg, 13, "bold", TEXT).pack(pady=(12, 3))
            label(e, sub, 11, color=MUTED, wraplength=240).pack()
            return

        for name, ip in peers:
            r = ctk.CTkFrame(
                self.dev_list,
                fg_color=CARD2,
                corner_radius=14,
                border_width=1,
                border_color=BORDER,
            )
            r.pack(fill="x", pady=4, padx=4)
            av = ctk.CTkLabel(
                r,
                text=(name[:1] or "?").upper(),
                width=36,
                height=36,
                corner_radius=18,
                fg_color=ACCENT_SOFT,
                text_color=ACCENT_TXT,
                font=(FONT, 13, "bold"),
            )
            av.pack(side="left", padx=12, pady=10)
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left")
            l1 = label(col, shorten(name, 22), 13, "bold", TEXT)
            l1.pack(anchor="w")
            l2 = label(col, ip, 11, color=ACCENT_TXT, mono=True)
            l2.pack(anchor="w")
            for w in (r, av, col, l1, l2):
                w.bind("<Button-1>", lambda e, i=ip: self.pick_device(i))
            self.dev_rows[ip] = r

    def pick_device(self, ip):
        self.selected_ip = ip
        self.ip_entry.delete(0, "end")
        self.ip_entry.insert(0, ip)
        for k, r in self.dev_rows.items():
            r.configure(
                border_color=ACCENT if k == ip else BORDER,
                fg_color=ACCENT_SOFT if k == ip else CARD2,
            )

    def browse_remote(self):
        """Open the selected peer's shared folder using TCP LIST/DOWNLOAD."""
        ip = self.ip_entry.get().strip()
        if not ip:
            return self.toast("Select a peer or enter its IPv4 address", ok=False)

        win = ctk.CTkToplevel(self)
        win.title(f"Shared files — {ip}")
        win.geometry("560x480")
        win.minsize(440, 320)
        win.configure(fg_color=BG)
        win.transient(self)
        label(win, f"REMOTE SHARED DIRECTORY  •  {ip}", 12, "bold", ACCENT_TXT, mono=True).pack(anchor="w", padx=20, pady=(18, 8))
        status = label(win, "Requesting directory listing…", 12, color=MUTED)
        status.pack(anchor="w", padx=20, pady=(0, 10))
        body = ctk.CTkScrollableFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        def fetch():
            try:
                files = net.list_remote_files(ip, self.device_name)
                self.events.put(("remote_list", win, status, body, files))
            except Exception as exc:
                self.events.put(("remote_error", win, status, str(exc)))

        threading.Thread(target=fetch, daemon=True).start()

    def _show_remote_files(self, win, status, body, files):
        if not win.winfo_exists():
            return
        for widget in body.winfo_children():
            widget.destroy()
        status.configure(text=f"{len(files)} file(s) available in the peer's shared folder")
        if not files:
            label(body, "This device's shared folder is empty.", 13, color=MUTED).pack(pady=28)
            return
        for item in files:
            name = item.get("name", "")
            size = int(item.get("size", 0))
            row = ctk.CTkFrame(body, fg_color=CARD, corner_radius=12, border_width=1, border_color=BORDER)
            row.pack(fill="x", padx=4, pady=4)
            badge(row, name, 38).pack(side="left", padx=10, pady=9)
            col = ctk.CTkFrame(row, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True)
            label(col, shorten(name, 38), 12, "bold", TEXT).pack(anchor="w")
            label(col, human(size), 10, color=MUTED, mono=True).pack(anchor="w")
            accent_btn(row, "Download", lambda n=name, w=win, st=status: self._download_remote(w, st, n), width=92, height=32).pack(side="right", padx=10)

    def _download_remote(self, win, status, filename):
        status.configure(text=f"Downloading {filename}…")
        ip = self.ip_entry.get().strip()
        def work():
            try:
                path = net.download_file(ip, filename, self.device_name, save_dir=self.save_dir)
                self.events.put(("remote_download_done", win, status, str(path)))
            except Exception as exc:
                self.events.put(("remote_error", win, status, str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def send(self):
        if self.sending:
            self.cancel_evt.set()
            return
        ip = self.ip_entry.get().strip()
        if not self.files:
            return self.toast("Stage at least one file first", ok=False)
        if not ip:
            return self.toast("Select a peer or enter an IPv4 address", ok=False)
        self.sending = True
        self.cancel_evt.clear()
        self.t_send = time.time()
        self.send_btn.configure(text="Abort transfer", fg_color=DANGER, hover_color=DANGER_H, text_color=CTA_TXT)
        self.s_title.configure(text=f"Handshaking with {ip}…")
        self.send_bar.set(0)
        self.s_pct.configure(text="0%")
        files = list(self.files)

        def work():
            try:
                net.send_files(
                    ip,
                    files,
                    self.device_name,
                    lambda *a: self.events.put(("s_" + a[0],) + a[1:]),
                    self.cancel_evt,
                )
                self.events.put(("s_done", len(files)))
            except Exception as e:  # noqa: BLE001
                self.events.put(("s_error", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _send_finished(self):
        self.sending = False
        self.send_btn.configure(text="Initiate transfer", fg_color=CTA_BG, hover_color=CTA_HOVER, text_color=CTA_TXT)

    @staticmethod
    def _stats(done, total, t0):
        el = max(time.time() - t0, 0.001)
        sp = done / el
        eta = (total - done) / sp if sp else 0
        return f"{human(done)} / {human(total)}   •   {human(sp)}/s   •   ETA {fmt_time(eta)}"

    # ───── RECEIVE PAGE ─────
    def _build_receive(self):
        p = ctk.CTkFrame(self.content, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1, uniform="c")
        p.grid_columnconfigure(1, weight=1, uniform="c")
        p.grid_rowconfigure(1, weight=1)

        page_header(
            p,
            "Orbital Listener",
            "Receive files",
            "Broadcast presence on your local subnet and accept incoming TCP streams.",
        ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 20))

        # Orbital Radar Card
        hero = Card(p)
        hero.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        hero.grid_columnconfigure(0, weight=1)

        self.pulse = tk.Canvas(hero, width=230, height=230, bg=CARD, highlightthickness=0)
        self.pulse.grid(row=0, column=0, pady=(24, 4))

        self.rx_title = label(hero, "Listener standby", 18, "bold", TEXT)
        self.rx_title.grid(row=1, column=0)
        self.rx_sub = label(hero, "Activate listener to become discoverable on LAN", 12, color=MUTED)
        self.rx_sub.grid(row=2, column=0, pady=(3, 16))

        chips = ctk.CTkFrame(hero, fg_color="transparent")
        chips.grid(row=3, column=0)
        self.rx_ip_val = self._chip(chips, "LOCAL IPv4", safe_local_ip())
        self._chip(chips, "TCP PORT", str(getattr(net, "TCP_PORT", 5001)))

        self.rx_btn = primary_btn(hero, "Activate receiver", self.toggle_rx, height=44, width=230)
        self.rx_btn.grid(row=4, column=0, pady=(22, 24))

        # Right Column
        right = ctk.CTkFrame(p, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", padx=(10, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)

        tc, self.r_title, self.r_pct, self.rx_bar, self.r_stats = progress_card(right, "No active stream")
        tc.grid(row=0, column=0, sticky="ew")

        sc = Card(right)
        sc.grid(row=1, column=0, sticky="ew", pady=14)
        sc.grid_columnconfigure(0, weight=1)
        col = ctk.CTkFrame(sc, fg_color="transparent")
        col.grid(row=0, column=0, sticky="w", padx=22, pady=14)
        label(col, "DESTINATION DIRECTORY", 10, "bold", MUTED, mono=True).pack(anchor="w")
        self.save_lbl = label(col, shorten(str(self.save_dir), 36), 12, "bold", TEXT, mono=True)
        self.save_lbl.pack(anchor="w", pady=(2, 0))
        ghost_btn(sc, "Change", self.change_dir, width=84, height=32).grid(row=0, column=1, padx=18)

        rc = Card(right)
        rc.grid(row=2, column=0, sticky="nsew")
        rc.grid_columnconfigure(0, weight=1)
        rc.grid_rowconfigure(1, weight=1)
        label(rc, "Recent arrivals", 15, "bold", TEXT).grid(row=0, column=0, sticky="w", padx=22, pady=(18, 8))
        self.recent_body = ctk.CTkScrollableFrame(rc, fg_color="transparent")
        self.recent_body.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        return p

    def _chip(self, parent, title, value):
        c = ctk.CTkFrame(parent, fg_color=CARD2, corner_radius=14, border_width=1, border_color=BORDER)
        c.pack(side="left", padx=6)
        col = ctk.CTkFrame(c, fg_color="transparent")
        col.pack(side="left", padx=(14, 4), pady=8)
        label(col, title, 9, "bold", MUTED, mono=True).pack(anchor="w")
        v = label(col, value, 13, "bold", TEXT, mono=True)
        v.pack(anchor="w")
        icon_button(
            c,
            "copy",
            lambda: (self.clipboard_clear(), self.clipboard_append(v.cget("text")), self.toast("Copied to clipboard")),
        ).pack(side="left", padx=(0, 6))
        return v

    def _pulse(self):
        """Antigravity orbital gravity-ring animation (integer line widths for Tcl/Tk safety)."""
        c, cx, cy = self.pulse, 115, 115
        c.delete("all")
        on = self.receiver is not None

        if on:
            self._phase = (self._phase + 1.8) % 360
            for k in range(3):
                t = (((self._phase * 0.8) + k * 33) % 100) / 100.0
                r = 44 + t * 64
                col = mix(ACCENT, CARD, min(1.0, t * 1.15))
                c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=col, width=1)

            for idx, rad in enumerate((66, 94)):
                c.create_oval(cx - rad, cy - rad, cx + rad, cy + rad, outline=BORDER_HI, width=1, dash=(3, 4))
                ang = math.radians(self._phase * (1.4 if idx == 0 else -0.9) + idx * 120)
                nx = cx + rad * math.cos(ang)
                ny = cy + rad * math.sin(ang)
                c.create_oval(nx - 4, ny - 4, nx + 4, ny + 4, fill=ACCENT_TXT, outline=CARD, width=1)
        else:
            for r in (64, 88, 108):
                c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=BORDER, width=1, dash=(2, 4))

        c.create_oval(
            cx - 40,
            cy - 40,
            cx + 40,
            cy + 40,
            fill=CTA_BG if on else CARD2,
            outline=ACCENT if on else BORDER_HI,
            width=2 if on else 1,
        )
        c.create_text(
            cx,
            cy,
            text=ICON["download"],
            font=(ICON_FONT, 22),
            fill=CTA_TXT if on else MUTED,
        )
        self.after(40 if on else 350, self._pulse)

    def change_dir(self):
        if self.receiver:
            return self.toast("Deactivate receiver before changing directory", ok=False)
        d = filedialog.askdirectory(title="Choose save folder", initialdir=str(self.save_dir))
        if d:
            self.save_dir = Path(d)
            self.save_lbl.configure(text=shorten(d, 36))

    def toggle_rx(self):
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
            self.rx_btn.configure(text="Activate receiver", fg_color=CTA_BG, hover_color=CTA_HOVER, text_color=CTA_TXT)
            self.rx_title.configure(text="Listener standby")
            self.rx_sub.configure(text="Activate listener to become discoverable on LAN")
            self.side_dot.configure(text_color=MUTED)
            return
        try:
            self.receiver = net.Receiver(
                self.device_name,
                lambda *a: self.events.put(("r_" + a[0],) + a[1:]),
                save_dir=self.save_dir,
            )
            self.receiver.start()
        except OSError as e:
            self.receiver = None
            return self.toast(f"Port {getattr(net, 'TCP_PORT', 5001)} unavailable: {e}", ok=False)

        self.rx_ip_val.configure(text=safe_local_ip())
        self.rx_btn.configure(text="Stop listener", fg_color=DANGER, hover_color=DANGER_H, text_color=CTA_TXT)
        self.rx_title.configure(text="Broadcasting & listening")
        self.rx_sub.configure(text="Visible to all ShareLite nodes on your network")
        self.side_dot.configure(text_color=OK)

    def render_recent(self):
        for w in self.recent_body.winfo_children():
            w.destroy()
        if not self.recent:
            label(self.recent_body, "No incoming files in this session", 12, color=MUTED).pack(pady=28)
            return
        for path in self.recent:
            r = ctk.CTkFrame(
                self.recent_body,
                fg_color=CARD2,
                corner_radius=12,
                border_width=1,
                border_color=BORDER,
            )
            r.pack(fill="x", pady=3, padx=4)
            badge(r, path.name, 34).pack(side="left", padx=10, pady=8)
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left")
            label(col, shorten(path.name, 28), 12, "bold", TEXT).pack(anchor="w")
            try:
                label(col, human(path.stat().st_size), 10, color=MUTED, mono=True).pack(anchor="w")
            except OSError:
                pass
            icon_button(r, "open", lambda x=path: open_path(x)).pack(side="right", padx=6)

    # ───── VAULT (MY FILES) PAGE ─────
    def _build_files(self):
        p = ctk.CTkFrame(self.content, fg_color="transparent")
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(2, weight=1)

        hd = ctk.CTkFrame(p, fg_color="transparent")
        hd.grid(row=0, column=0, sticky="ew", pady=(0, 20))

        page_header(
            hd,
            "Local Storage",
            "Received vault",
            "Inspect, launch, and manage files transferred to this machine.",
        ).pack(side="left")

        # FIX: Removed invalid anchor="s" on side="right" pack
        right_hd = ctk.CTkFrame(hd, fg_color="transparent")
        right_hd.pack(side="right", pady=(28, 0))
        ghost_btn(
            right_hd,
            "Open directory",
            lambda: (self.save_dir.mkdir(parents=True, exist_ok=True), open_path(self.save_dir)),
            width=128,
            height=36,
        ).pack(side="right")
        self.storage = label(right_hd, "", 12, color=MUTED, mono=True)
        self.storage.pack(side="right", padx=16)

        tb = Card(p)
        tb.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        tb.grid_columnconfigure(0, weight=1)

        self.search = ctk.CTkEntry(
            tb,
            placeholder_text="Filter vault by filename…",
            height=38,
            corner_radius=12,
            fg_color=CARD2,
            border_color=BORDER,
            border_width=1,
            font=(FONT, 13),
        )
        self.search.grid(row=0, column=0, sticky="ew", padx=(18, 12), pady=14)
        self.search.bind("<KeyRelease>", lambda e: self.refresh_files())

        self.filter = ctk.CTkSegmentedButton(
            tb,
            values=["All", "Images", "Videos", "Audio", "Docs", "Archives", "Other"],
            command=lambda v: self.refresh_files(),
            selected_color=CTA_BG,
            selected_hover_color=CTA_HOVER,
            unselected_color=CARD2,
            unselected_hover_color=CARD_HOVER,
            fg_color=CARD2,
            text_color=TEXT_SEC,
            font=(FONT, 11, "bold"),
            height=36,
            corner_radius=12,
        )
        self.filter.set("All")
        self.filter.grid(row=0, column=1, padx=(0, 18))

        card = Card(p)
        card.grid(row=2, column=0, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(0, weight=1)
        self.dl_list = ctk.CTkScrollableFrame(card, fg_color="transparent")
        self.dl_list.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
        return p

    def refresh_files(self):
        for w in self.dl_list.winfo_children():
            w.destroy()
        self.save_dir.mkdir(parents=True, exist_ok=True)
        allf = [f for f in self.save_dir.iterdir() if f.is_file()]
        self.storage.configure(text=f"{len(allf)} ITEMS  •  {human(sum(f.stat().st_size for f in allf))}")

        q, flt = self.search.get().strip().lower(), self.filter.get()
        items = [f for f in allf if q in f.name.lower() and (flt == "All" or category(f.name)[0] == flt)]
        items.sort(key=lambda f: f.stat().st_mtime, reverse=True)

        if not items:
            e = ctk.CTkFrame(self.dl_list, fg_color="transparent")
            e.pack(pady=68)
            ctk.CTkLabel(
                e,
                text=ICON["folder"],
                font=(ICON_FONT, 24),
                text_color=MUTED,
                width=68,
                height=68,
                corner_radius=34,
                fg_color=CARD2,
            ).pack()
            label(e, "Vault is empty", 15, "bold", TEXT).pack(pady=(14, 3))
            label(e, "Incoming files will appear here automatically.", 12, color=MUTED).pack()
            return

        for f in items:
            st = f.stat()
            r = ctk.CTkFrame(
                self.dl_list,
                fg_color=CARD2,
                corner_radius=14,
                border_width=1,
                border_color=BORDER,
            )
            r.pack(fill="x", pady=4, padx=4)
            badge(r, f.name).pack(side="left", padx=12, pady=10)
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left")
            label(col, shorten(f.name, 52), 13, "bold", TEXT).pack(anchor="w")
            when = datetime.fromtimestamp(st.st_mtime).strftime("%d %b %Y  %H:%M")
            label(col, f"{category(f.name)[0]}  •  {human(st.st_size)}  •  {when}", 11, color=MUTED, mono=True).pack(
                anchor="w"
            )
            icon_button(
                r,
                "delete",
                lambda x=f: self.delete_file(x),
                color=DANGER,
                hover=DANGER_SOFT,
            ).pack(side="right", padx=(0, 8))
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

    # ───── Worker Thread → UI Events ─────
    def _poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                k = ev[0]
                if k == "peers":
                    self.show_peers(ev[1])
                elif k == "remote_list":
                    _, win, status, body, files = ev
                    self._show_remote_files(win, status, body, files)
                elif k == "remote_error":
                    _, win, status, message = ev
                    try:
                        if win.winfo_exists():
                            status.configure(text=f"Error: {message}")
                    except tk.TclError:
                        pass
                    self.toast(message, ok=False)
                elif k == "remote_download_done":
                    _, win, status, path = ev
                    try:
                        if win.winfo_exists():
                            status.configure(text=f"Downloaded: {Path(path).name}")
                    except tk.TclError:
                        pass
                    self.toast(f"Downloaded {Path(path).name}")
                    self.recent.insert(0, Path(path))
                    del self.recent[8:]
                    self.render_recent()
                elif k == "s_progress":
                    _, done, total, name = ev
                    frac = done / total if total else 1
                    self.send_bar.set(frac)
                    self.s_pct.configure(text=f"{frac * 100:.0f}%")
                    self.s_title.configure(text=f"Streaming {shorten(name, 44)}")
                    self.s_stats.configure(text=self._stats(done, total, self.t_send))
                elif k == "s_done":
                    self.send_bar.set(1)
                    self.s_pct.configure(text="100%")
                    self.s_title.configure(text="Transmission complete")
                    self.s_stats.configure(text=f"Sent {ev[1]} file(s) in {fmt_time(time.time() - self.t_send)}")
                    self._send_finished()
                    self.toast(f"Sent {ev[1]} file(s)")
                elif k == "s_error":
                    self.s_title.configure(text="Transmission failed")
                    self.s_stats.configure(text=ev[1])
                    self._send_finished()
                    self.toast(ev[1], ok=False)
                elif k == "r_incoming":
                    self.t_recv = time.time()
                    self.rx_bar.set(0)
                    self.rx_title.configure(text=f"Receiving from {shorten(ev[1], 20)}")
                    self.r_title.configure(text=f"Incoming stream: {ev[2]} file(s), {human(ev[3])}")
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
                    self.rx_title.configure(text="Broadcasting & listening")
                    self.r_title.configure(text="Stream complete")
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