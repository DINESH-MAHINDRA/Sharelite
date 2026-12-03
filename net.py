"""ShareLite networking layer: custom file sharing over TCP stream sockets.

TCP control messages use 4-byte big-endian length-prefixed JSON. File contents
are transferred as raw TCP bytes. UDP is used only for LAN device discovery.

Commands:
  LIST      -> return entries from the receiver's shared directory
  DOWNLOAD  -> validate and send one file from the shared directory
  SEND      -> receive one or more files into the receiver's save directory

This is a custom application protocol over TCP, not the standard FTP protocol.
"""
import hashlib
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
SHARE_DIR = Path.home() / "ShareLite_Shared"
MAX_CONTROL_MESSAGE = 1_000_000
MAX_FILES_PER_BATCH = 1000


def local_ip() -> str:
    """Best-effort LAN/hotspot IP of this machine."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def send_msg(sock, obj):
    data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    if len(data) > MAX_CONTROL_MESSAGE:
        raise ValueError("Control message too large")
    sock.sendall(struct.pack("!I", len(data)) + data)


def recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            raise ConnectionError("Connection closed by peer")
        buf.extend(part)
    return bytes(buf)


def recv_msg(sock):
    (length,) = struct.unpack("!I", recv_exact(sock, 4))
    if length > MAX_CONTROL_MESSAGE:
        raise ValueError("Control message too large")
    return json.loads(recv_exact(sock, length).decode("utf-8"))


def _safe_name(name):
    """Return a plain filename; reject paths and special names."""
    if not isinstance(name, str) or not name or name in {".", ".."}:
        raise ValueError("Invalid filename")
    if name != os.path.basename(name) or "/" in name or "\\" in name:
        raise ValueError("Paths are not allowed")
    return name


def unique_path(folder: Path, name: str) -> Path:
    name = os.path.basename(name) or "file"
    p = folder / name
    stem, suf, i = p.stem, p.suffix, 1
    while p.exists():
        p = folder / f"{stem} ({i}){suf}"
        i += 1
    return p


def _sha256_file(path, cancel=None, emit=None, progress=None):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Cancelled")
            chunk = f.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
            if emit and progress:
                emit(*progress(len(chunk)))
    return digest.hexdigest()


def _send_file_bytes(sock, path, size, cancel=None, emit=None, done=0, total=None):
    sent = 0
    with open(path, "rb") as f:
        while sent < size:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Cancelled")
            chunk = f.read(min(CHUNK, size - sent))
            if not chunk:
                raise IOError(f"File changed while sending: {path.name}")
            sock.sendall(chunk)
            sent += len(chunk)
            done += len(chunk)
            if emit:
                emit("progress", done, total if total is not None else size, path.name)
    return done


def send_files(ip, paths, device_name, emit, cancel: threading.Event):
    """Send selected files to a ShareLite receiver using TCP."""
    paths = [Path(p) for p in paths]
    if not paths:
        raise ValueError("Select at least one file")
    if len(paths) > MAX_FILES_PER_BATCH:
        raise ValueError(f"Maximum {MAX_FILES_PER_BATCH} files per transfer")
    for p in paths:
        if not p.is_file():
            raise FileNotFoundError(p)

    sizes = [p.stat().st_size for p in paths]
    total = sum(sizes)
    done = 0
    with socket.create_connection((ip, TCP_PORT), timeout=10) as s:
        s.settimeout(None)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        send_msg(s, {"command": "SEND", "hello": device_name,
                     "count": len(paths), "total": total})
        reply = recv_msg(s)
        if not reply.get("accept"):
            raise PermissionError(reply.get("error", "Receiver declined the transfer"))
        for path, size in zip(paths, sizes):
            checksum = _sha256_file(path)
            send_msg(s, {"name": path.name, "size": size, "sha256": checksum})
            done = _send_file_bytes(s, path, size, cancel, emit, done, total)
            result = recv_msg(s)
            if not result.get("ok"):
                raise IOError(result.get("error", f"Receiver failed on {path.name}"))


def list_remote_files(ip, device_name="ShareLite", timeout=10):
    """Request the receiver's shared-directory listing. Returns metadata dicts."""
    with socket.create_connection((ip, TCP_PORT), timeout=timeout) as s:
        send_msg(s, {"command": "LIST", "hello": device_name})
        reply = recv_msg(s)
        if not reply.get("ok"):
            raise IOError(reply.get("error", "Could not list remote directory"))
        return reply.get("files", [])


def download_file(ip, filename, device_name="ShareLite", emit=None,
                  cancel=None, save_dir=SAVE_DIR, timeout=10):
    """Download one validated file from a peer and verify its SHA-256 checksum.

    Returns the saved file path. `emit` receives ('progress', done, total, name).
    """
    filename = _safe_name(filename)
    cancel = cancel or threading.Event()
    save_dir = Path(save_dir)
    save_dir.mkdir(parents=True, exist_ok=True)
    with socket.create_connection((ip, TCP_PORT), timeout=timeout) as s:
        s.settimeout(None)
        send_msg(s, {"command": "DOWNLOAD", "hello": device_name,
                     "name": filename})
        meta = recv_msg(s)
        if not meta.get("ok"):
            raise FileNotFoundError(meta.get("error", "Remote file not available"))
        size = int(meta["size"])
        expected_hash = meta["sha256"]
        dest = unique_path(save_dir, filename)
        digest = hashlib.sha256()
        got = 0
        try:
            with open(dest, "wb") as f:
                while got < size:
                    if cancel.is_set():
                        raise InterruptedError("Cancelled")
                    chunk = s.recv(min(CHUNK, size - got))
                    if not chunk:
                        raise ConnectionError("Sender disconnected during download")
                    f.write(chunk)
                    digest.update(chunk)
                    got += len(chunk)
                    if emit:
                        emit("progress", got, size, filename)
            if digest.hexdigest() != expected_hash:
                raise IOError("SHA-256 checksum mismatch; downloaded file is corrupted")
            return dest
        except Exception:
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
            raise


def discover(timeout=2.0):
    """Broadcast for receivers and return [(device_name, ip), ...]."""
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
    return [(name, ip) for ip, name in found.items()]


class Receiver:
    """TCP receiver plus UDP discovery responder.

    `save_dir` stores files received from peers. `share_dir` contains files
    exposed to peers through LIST and DOWNLOAD. For backward compatibility,
    share_dir defaults to save_dir; pass a separate folder to keep them apart.
    """
    def __init__(self, device_name, emit, save_dir=SAVE_DIR, port=TCP_PORT,
                 share_dir=None):
        self.name = device_name
        self.emit = emit
        self.save_dir = Path(save_dir)
        self.share_dir = Path(share_dir) if share_dir is not None else SHARE_DIR
        self.port = port
        self.stop_evt = threading.Event()
        self.threads = []

    def start(self):
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self.share_dir.mkdir(parents=True, exist_ok=True)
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
        for sock in (getattr(self, "srv", None), getattr(self, "udp", None)):
            try:
                if sock:
                    sock.close()
            except OSError:
                pass

    def _discovery_loop(self):
        while not self.stop_evt.is_set():
            try:
                data, addr = self.udp.recvfrom(1024)
            except (socket.timeout, OSError):
                continue
            if data == DISCOVER:
                reply = json.dumps({"name": self.name, "port": self.port}).encode("utf-8")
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
                request = recv_msg(conn)
                command = request.get("command", "SEND")  # old clients default to SEND
                if command == "LIST":
                    self._handle_list(conn)
                elif command == "DOWNLOAD":
                    self._handle_download(conn, request)
                elif command == "SEND":
                    self._handle_send(conn, request, addr)
                else:
                    send_msg(conn, {"ok": False, "accept": False,
                                    "error": "Unknown command"})
        except Exception as exc:
            self.emit("error", f"Connection from {addr[0]} failed: {exc}")

    def _handle_list(self, conn):
        files = []
        for path in sorted(self.share_dir.iterdir(), key=lambda p: p.name.lower()):
            if path.is_file() and not path.is_symlink():
                try:
                    stat = path.stat()
                    files.append({"name": path.name, "size": stat.st_size})
                except OSError:
                    continue
        send_msg(conn, {"ok": True, "files": files})

    def _handle_download(self, conn, request):
        try:
            name = _safe_name(request.get("name"))
            path = self.share_dir / name
            # Resolve and ensure the requested file stays directly inside share_dir.
            root = self.share_dir.resolve()
            resolved = path.resolve(strict=True)
            if resolved.parent != root or not resolved.is_file() or path.is_symlink():
                raise FileNotFoundError(name)
            size = resolved.stat().st_size
            checksum = _sha256_file(resolved)
        except (ValueError, OSError):
            send_msg(conn, {"ok": False, "error": "File not found or not permitted"})
            return
        send_msg(conn, {"ok": True, "name": name, "size": size, "sha256": checksum})
        _send_file_bytes(conn, resolved, size)

    def _handle_send(self, conn, hello, addr):
        peer = hello.get("hello", addr[0])
        total, count = int(hello.get("total", 0)), int(hello.get("count", 0))
        if count < 1 or count > MAX_FILES_PER_BATCH or total < 0:
            send_msg(conn, {"accept": False, "error": "Invalid transfer request"})
            return
        send_msg(conn, {"accept": True})
        self.emit("incoming", peer, count, total)
        done = 0
        for _ in range(count):
            meta = recv_msg(conn)
            name = _safe_name(meta.get("name"))
            size = int(meta.get("size", -1))
            expected_hash = meta.get("sha256")
            if size < 0 or size > 20 * 1024 * 1024 * 1024 or not isinstance(expected_hash, str):
                send_msg(conn, {"ok": False, "error": "Invalid file metadata"})
                return
            dest = unique_path(self.save_dir, name)
            digest = hashlib.sha256()
            got = 0
            try:
                with open(dest, "xb") as f:
                    while got < size:
                        chunk = conn.recv(min(CHUNK, size - got))
                        if not chunk:
                            raise ConnectionError("Sender disconnected")
                        f.write(chunk)
                        digest.update(chunk)
                        got += len(chunk)
                        done += len(chunk)
                        self.emit("progress", done, total, dest.name)
                if digest.hexdigest() != expected_hash:
                    dest.unlink(missing_ok=True)
                    send_msg(conn, {"ok": False, "error": f"Checksum mismatch for {name}"})
                    return
            except Exception:
                dest.unlink(missing_ok=True)
                raise
            send_msg(conn, {"ok": True})
            self.emit("received", str(dest))
        self.emit("batch_done", peer, count)
