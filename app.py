"""ShareLite - SHAREit-style desktop file sharing over Wi-Fi/hotspot using raw sockets.

Run:  pip install customtkinter  &&  python app.py
Both devices must be on the same Wi-Fi network or one must be connected to the other's hotspot.
"""
import os
import platform
import queue
import socket
import subprocess
import threading
from tkinter import filedialog, messagebox

import customtkinter as ctk

import net

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

ACCENT = "#3b82f6"


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return f"{n:.1f} TB"


def open_path(path):
    if platform.system() == "Windows":
        os.startfile(path)  # noqa: S606
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("ShareLite")
        self.geometry("920x600")
        self.minsize(820, 540)
        self.device_name = socket.gethostname()
        self.events = queue.Queue()
        self.receiver = None
        self.files = []
        self.cancel_evt = threading.Event()
        self.sending = False

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.pages = {"send": self._build_send(), "receive": self._build_receive(), "files": self._build_files()}
        self.show("send")
        self.after(80, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._close)

    # ---------- layout ----------
    def _build_sidebar(self):
        bar = ctk.CTkFrame(self, width=200, corner_radius=0)
        bar.grid(row=0, column=0, sticky="nsw")
        bar.grid_propagate(False)
        ctk.CTkLabel(bar, text="ShareLite", font=("Segoe UI", 26, "bold"), text_color=ACCENT).pack(pady=(28, 2))
        ctk.CTkLabel(bar, text=self.device_name, text_color="gray").pack(pady=(0, 24))
        self.nav = {}
        for key, label in (("send", "⬆  Send"), ("receive", "⬇  Receive"), ("files", "📁  My Files")):
            b = ctk.CTkButton(bar, text=label, anchor="w", height=42, fg_color="transparent",
                              hover_color=("gray75", "gray25"), font=("Segoe UI", 15),
                              command=lambda k=key: self.show(k))
            b.pack(fill="x", padx=14, pady=4)
            self.nav[key] = b
        ctk.CTkLabel(bar, text=f"My IP: {net.local_ip()}", text_color="gray").pack(side="bottom", pady=16)

    def show(self, key):
        for k, p in self.pages.items():
            p.grid_forget()
            self.nav[k].configure(fg_color=ACCENT if k == key else "transparent")
        self.pages[key].grid(row=0, column=1, sticky="nsew", padx=24, pady=24)
        if key == "files":
            self.refresh_files()

    def _page(self):
        f = ctk.CTkFrame(self, fg_color="transparent")
        f.grid_columnconfigure(0, weight=1)
        return f

    # ---------- send page ----------
    def _build_send(self):
        p = self._page()
        p.grid_rowconfigure(2, weight=1)
        ctk.CTkLabel(p, text="Send files", font=("Segoe UI", 22, "bold")).grid(row=0, column=0, sticky="w")

        top = ctk.CTkFrame(p)
        top.grid(row=1, column=0, sticky="ew", pady=12)
        top.grid_columnconfigure(2, weight=1)
        ctk.CTkButton(top, text="+ Add files", width=110, command=self.add_files).grid(row=0, column=0, padx=10, pady=10)
        ctk.CTkButton(top, text="Clear", width=70, fg_color="gray30", command=self.clear_files).grid(row=0, column=1)
        self.sel_label = ctk.CTkLabel(top, text="No files selected", text_color="gray")
        self.sel_label.grid(row=0, column=2, sticky="e", padx=12)

        self.file_list = ctk.CTkScrollableFrame(p, label_text="Selected files")
        self.file_list.grid(row=2, column=0, sticky="nsew")

        dev = ctk.CTkFrame(p)
        dev.grid(row=3, column=0, sticky="ew", pady=12)
        dev.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(dev, text="Receiver IP").grid(row=0, column=0, padx=10, pady=10)
        self.ip_entry = ctk.CTkEntry(dev, placeholder_text="e.g. 192.168.43.1 (hotspot) or scan →")
        self.ip_entry.grid(row=0, column=1, sticky="ew", padx=6)
        self.scan_btn = ctk.CTkButton(dev, text="🔍 Scan", width=90, command=self.scan)
        self.scan_btn.grid(row=0, column=2, padx=6)
        self.peer_row = ctk.CTkFrame(dev, fg_color="transparent")
        self.peer_row.grid(row=1, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 8))

        self.send_btn = ctk.CTkButton(p, text="Send", height=42, font=("Segoe UI", 15, "bold"), command=self.send)
        self.send_btn.grid(row=4, column=0, sticky="ew")
        self.send_bar = ctk.CTkProgressBar(p)
        self.send_bar.set(0)
        self.send_bar.grid(row=5, column=0, sticky="ew", pady=(12, 2))
        self.send_status = ctk.CTkLabel(p, text="Idle", text_color="gray")
        self.send_status.grid(row=6, column=0, sticky="w")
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
        for w in self.file_list.winfo_children():
            w.destroy()
        for f in self.files:
            row = ctk.CTkFrame(self.file_list, fg_color="transparent")
            row.pack(fill="x")
            ctk.CTkLabel(row, text=f"{os.path.basename(f)}   ({human(os.path.getsize(f))})", anchor="w").pack(side="left", padx=6)
            ctk.CTkButton(row, text="✕", width=28, fg_color="transparent", hover_color="gray30",
                          command=lambda x=f: self.remove_file(x)).pack(side="right")
        total = sum(os.path.getsize(f) for f in self.files)
        self.sel_label.configure(text=f"{len(self.files)} file(s) • {human(total)}" if self.files else "No files selected")

    def scan(self):
        self.scan_btn.configure(state="disabled", text="Scanning…")
        threading.Thread(target=lambda: self.events.put(("peers", net.discover())), daemon=True).start()

    def show_peers(self, peers):
        self.scan_btn.configure(state="normal", text="🔍 Scan")
        for w in self.peer_row.winfo_children():
            w.destroy()
        if not peers:
            ctk.CTkLabel(self.peer_row, text="No receivers found – enter the IP manually.", text_color="gray").pack()
        for name, ip in peers:
            ctk.CTkButton(self.peer_row, text=f"{name} ({ip})", height=28, fg_color="gray25",
                          command=lambda i=ip: (self.ip_entry.delete(0, "end"), self.ip_entry.insert(0, i))).pack(side="left", padx=4)

    def send(self):
        if self.sending:
            self.cancel_evt.set()
            return
        ip = self.ip_entry.get().strip()
        if not self.files:
            return messagebox.showinfo("ShareLite", "Add at least one file first.")
        if not ip:
            return messagebox.showinfo("ShareLite", "Enter or scan for the receiver's IP.")
        self.sending = True
        self.cancel_evt.clear()
        self.send_btn.configure(text="Cancel", fg_color="#dc2626", hover_color="#b91c1c")

        def work():
            try:
                net.send_files(ip, list(self.files), self.device_name,
                               lambda *a: self.events.put(("s_" + a[0],) + a[1:]), self.cancel_evt)
                self.events.put(("s_done",))
            except Exception as e:  # noqa: BLE001
                self.events.put(("s_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _send_finished(self, msg):
        self.sending = False
        self.send_btn.configure(text="Send", fg_color=ACCENT, hover_color="#2563eb")
        self.send_status.configure(text=msg)

    # ---------- receive page ----------
    def _build_receive(self):
        p = self._page()
        ctk.CTkLabel(p, text="Receive files", font=("Segoe UI", 22, "bold")).grid(row=0, column=0, sticky="w")
        card = ctk.CTkFrame(p)
        card.grid(row=1, column=0, sticky="ew", pady=14)
        card.grid_columnconfigure(0, weight=1)
        self.rx_state = ctk.CTkLabel(card, text="● Not listening", font=("Segoe UI", 16), text_color="gray")
        self.rx_state.grid(row=0, column=0, pady=(20, 4))
        self.rx_ip = ctk.CTkLabel(card, text=f"Your IP: {net.local_ip()}   Port: {net.TCP_PORT}", text_color="gray")
        self.rx_ip.grid(row=1, column=0)
        self.rx_btn = ctk.CTkButton(card, text="Start receiving", height=42, command=self.toggle_rx)
        self.rx_btn.grid(row=2, column=0, pady=18)
        ctk.CTkLabel(card, text=f"Saving to: {net.SAVE_DIR}", text_color="gray").grid(row=3, column=0, pady=(0, 16))
        self.rx_bar = ctk.CTkProgressBar(p)
        self.rx_bar.set(0)
        self.rx_bar.grid(row=2, column=0, sticky="ew")
        self.rx_status = ctk.CTkLabel(p, text="", text_color="gray")
        self.rx_status.grid(row=3, column=0, sticky="w", pady=4)
        return p

    def toggle_rx(self):
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
            self.rx_btn.configure(text="Start receiving")
            self.rx_state.configure(text="● Not listening", text_color="gray")
            return
        try:
            self.receiver = net.Receiver(self.device_name, lambda *a: self.events.put(("r_" + a[0],) + a[1:]))
            self.receiver.start()
        except OSError as e:
            self.receiver = None
            return messagebox.showerror("ShareLite", f"Cannot listen on port {net.TCP_PORT}:\n{e}")
        self.rx_ip.configure(text=f"Your IP: {net.local_ip()}   Port: {net.TCP_PORT}")
        self.rx_btn.configure(text="Stop receiving")
        self.rx_state.configure(text="● Waiting for sender…", text_color="#22c55e")

    # ---------- files page ----------
    def _build_files(self):
        p = self._page()
        p.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(p, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(head, text="Downloaded files", font=("Segoe UI", 22, "bold")).pack(side="left")
        ctk.CTkButton(head, text="Open folder", width=100, command=lambda: (net.SAVE_DIR.mkdir(parents=True, exist_ok=True), open_path(str(net.SAVE_DIR)))).pack(side="right")
        ctk.CTkButton(head, text="Refresh", width=80, fg_color="gray30", command=self.refresh_files).pack(side="right", padx=8)
        self.dl_list = ctk.CTkScrollableFrame(p)
        self.dl_list.grid(row=1, column=0, sticky="nsew", pady=12)
        return p

    def refresh_files(self):
        for w in self.dl_list.winfo_children():
            w.destroy()
        net.SAVE_DIR.mkdir(parents=True, exist_ok=True)
        items = sorted((f for f in net.SAVE_DIR.iterdir() if f.is_file()), key=lambda f: f.stat().st_mtime, reverse=True)
        if not items:
            ctk.CTkLabel(self.dl_list, text="Nothing here yet.", text_color="gray").pack(pady=20)
        for f in items:
            row = ctk.CTkFrame(self.dl_list)
            row.pack(fill="x", pady=3)
            ctk.CTkLabel(row, text=f"{f.name}   ({human(f.stat().st_size)})", anchor="w").pack(side="left", padx=10, pady=8)
            ctk.CTkButton(row, text="Delete", width=64, fg_color="#dc2626", hover_color="#b91c1c",
                          command=lambda x=f: self.delete_file(x)).pack(side="right", padx=6)
            ctk.CTkButton(row, text="Open", width=64, command=lambda x=f: open_path(str(x))).pack(side="right")

    def delete_file(self, f):
        if messagebox.askyesno("Delete", f"Delete {f.name}?"):
            try:
                f.unlink()
            except OSError as e:
                messagebox.showerror("ShareLite", str(e))
            self.refresh_files()

    # ---------- thread -> UI events ----------
    def _poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                k = ev[0]
                if k == "peers":
                    self.show_peers(ev[1])
                elif k == "s_progress":
                    _, done, total, name = ev
                    self.send_bar.set(done / total if total else 1)
                    self.send_status.configure(text=f"Sending {name} — {human(done)} / {human(total)}")
                elif k == "s_done":
                    self.send_bar.set(1)
                    self._send_finished("✔ Transfer complete")
                elif k == "s_error":
                    self._send_finished(f"✖ {ev[1]}")
                elif k == "r_incoming":
                    self.rx_state.configure(text=f"● Receiving from {ev[1]}", text_color=ACCENT)
                    self.rx_bar.set(0)
                elif k == "r_progress":
                    _, done, total, name = ev
                    self.rx_bar.set(done / total if total else 1)
                    self.rx_status.configure(text=f"{name} — {human(done)} / {human(total)}")
                elif k == "r_batch_done":
                    self.rx_state.configure(text="● Waiting for sender…", text_color="#22c55e")
                    self.rx_status.configure(text=f"✔ Received {ev[2]} file(s) from {ev[1]}")
                elif k == "r_error":
                    self.rx_status.configure(text=f"✖ {ev[1]}")
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _close(self):
        if self.receiver:
            self.receiver.stop()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
