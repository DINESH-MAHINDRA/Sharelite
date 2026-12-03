"""Socket layer for ShareLite: FTP-style file transfer over raw TCP.

Protocol (all control messages are length-prefixed JSON: 4-byte big-endian length + UTF-8 JSON):
    sender   -> {"hello": <device name>, "count": N, "total": <bytes>}
    receiver -> {"accept": true}
    for each file:
        sender   -> {"name": <filename>, "size": <bytes>}
        sender   -> <size raw bytes>
        receiver -> {"ok": true}

Discovery: sender broadcasts b"SHRL_DISCOVER" on UDP; receivers answer with JSON {"name": ..., "port": ...}.
"""
import json
import os
import socket
import struct
import threading
import time
from pathlib import Path

TCP_PORT = 50505
UDP_PORT = 50506
CHUNK = 64 * 1024
DISCOVER = b"SHRL_DISCOVER"
SAVE_DIR = Path.home() / "Downloads" / "ShareLite"


def local_ip() -> str:
    """Best-effort LAN/hotspot IP of this machine."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packets are actually sent
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


# ---------- framing helpers ----------
def send_msg(sock, obj):
    data = json.dumps(obj).encode()
    sock.sendall(struct.pack("!I", len(data)) + data)


def recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise ConnectionError("Connection closed by peer")
        buf += part
    return bytes(buf)


def recv_msg(sock):
    (length,) = struct.unpack("!I", recv_exact(sock, 4))
    if length > 1_000_000:
        raise ValueError("Control message too large")
    return json.loads(recv_exact(sock, length))


def unique_path(folder: Path, name: str) -> Path:
    name = os.path.basename(name) or "file"  # strip any path -> prevents traversal
    p = folder / name
    stem, suf, i = p.stem, p.suffix, 1
    while p.exists():
        p = folder / f"{stem} ({i}){suf}"
        i += 1
    return p


# ---------- sending ----------
def send_files(ip, paths, device_name, emit, cancel: threading.Event):
    """emit(kind, *args) is called with ('progress', done, total, filename)."""
    sizes = [os.path.getsize(p) for p in paths]
    total = sum(sizes)
    done = 0
    with socket.create_connection((ip, TCP_PORT), timeout=10) as s:
        s.settimeout(None)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        send_msg(s, {"hello": device_name, "count": len(paths), "total": total})
        if not recv_msg(s).get("accept"):
            raise PermissionError("Receiver declined the transfer")
        for path, size in zip(paths, sizes):
            name = os.path.basename(path)
            send_msg(s, {"name": name, "size": size})
            with open(path, "rb") as f:
                while True:
                    if cancel.is_set():
                        raise InterruptedError("Cancelled")
                    chunk = f.read(CHUNK)
                    if not chunk:
                        break
                    s.sendall(chunk)
                    done += len(chunk)
                    emit("progress", done, total, name)
            if not recv_msg(s).get("ok"):
                raise IOError(f"Receiver failed on {name}")


def discover(timeout=2.0):
    """Broadcast and collect replies -> [(name, ip)]"""
    found = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.5)
    try:
        s.sendto(DISCOVER, ("255.255.255.255", UDP_PORT))
        t_end = time.time() + timeout
        while time.time() < t_end:
            try:
                data, addr = s.recvfrom(1024)
                found[addr[0]] = json.loads(data).get("name", addr[0])
            except socket.timeout:
                continue
            except (ValueError, OSError):
                continue
    finally:
        s.close()
    return [(n, ip) for ip, n in found.items()]


# ---------- receiving ----------
class Receiver:
    def __init__(self, device_name, emit, save_dir=SAVE_DIR, port=TCP_PORT):
        self.name, self.emit, self.save_dir, self.port = device_name, emit, Path(save_dir), port
        self.stop_evt = threading.Event()
        self.threads = []

    def start(self):
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self.stop_evt.clear()
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("0.0.0.0", self.port))
        self.srv.listen(5)
        self.srv.settimeout(1.0)
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.udp.bind(("0.0.0.0", UDP_PORT))
        self.udp.settimeout(1.0)
        for target in (self._accept_loop, self._discovery_loop):
            t = threading.Thread(target=target, daemon=True)
            t.start()
            self.threads.append(t)

    def stop(self):
        self.stop_evt.set()
        for s in (getattr(self, "srv", None), getattr(self, "udp", None)):
            try:
                s and s.close()
            except OSError:
                pass

    def _discovery_loop(self):
        while not self.stop_evt.is_set():
            try:
                data, addr = self.udp.recvfrom(1024)
            except (socket.timeout, OSError):
                continue
            if data == DISCOVER:
                reply = json.dumps({"name": self.name, "port": self.port}).encode()
                try:
                    self.udp.sendto(reply, addr)
                except OSError:
                    pass

    def _accept_loop(self):
        while not self.stop_evt.is_set():
            try:
                conn, addr = self.srv.accept()
            except (socket.timeout, OSError):
                continue
            threading.Thread(target=self._handle, args=(conn, addr), daemon=True).start()

    def _handle(self, conn, addr):
        try:
            with conn:
                hello = recv_msg(conn)
                peer = hello.get("hello", addr[0])
                total, count = int(hello["total"]), int(hello["count"])
                send_msg(conn, {"accept": True})
                self.emit("incoming", peer, count, total)
                done = 0
                for _ in range(count):
                    meta = recv_msg(conn)
                    size = int(meta["size"])
                    dest = unique_path(self.save_dir, meta["name"])
                    got = 0
                    with open(dest, "wb") as f:
                        while got < size:
                            chunk = conn.recv(min(CHUNK, size - got))
                            if not chunk:
                                raise ConnectionError("Sender disconnected")
                            f.write(chunk)
                            got += len(chunk)
                            done += len(chunk)
                            self.emit("progress", done, total, dest.name)
                    send_msg(conn, {"ok": True})
                    self.emit("received", str(dest))
                self.emit("batch_done", peer, count)
        except Exception as e:  # noqa: BLE001
            self.emit("error", f"Receive failed: {e}")
