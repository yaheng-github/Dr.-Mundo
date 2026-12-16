"""Choose the listener atomically, and reuse only a verified instance of this installation."""
from __future__ import annotations

import errno
import hashlib
import http.client
import json
import os
import secrets
import socket
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from . import __version__
from .config import ROOT


def reserve(host: str, port: int) -> socket.socket:
    if not 0 <= port <= 65535:
        raise ValueError("端口必须在 0 到 65535 之间")
    family, kind, protocol, _, address = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0]
    sock = socket.socket(family, kind, protocol)
    try:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(address)
        except OSError as exc:
            if not port or exc.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise
            # Port 0 asks the OS for a free port. Keep this socket until Uvicorn exits.
            sock.bind((address[0], 0, *address[2:]))
        sock.listen(128)
        return sock
    except BaseException:
        sock.close()
        raise


def _try_lock(stream) -> bool:
    stream.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EAGAIN):
            raise
        return False


class Instance:
    def __init__(self, host: str, preferred: int, dry_run: bool):
        self.host = host
        self.local = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
        self.preferred = preferred
        self.dry_run = dry_run
        self.id = secrets.token_hex(16)
        key = (os.path.normcase(str(ROOT.resolve())), __version__, host, preferred, dry_run)
        name = hashlib.sha256(repr(key).encode()).hexdigest()[:24]
        self.path = Path(tempfile.gettempdir()) / ("fakerun-hub-" + name + ".lock")

    def url(self, port: int) -> str:
        name = f"[{self.local}]" if ":" in self.local else self.local
        return f"http://{name}:{port}"

    def running_port(self) -> int | None:
        try:
            with self.path.open("rb", buffering=0) as stream:
                stream.seek(1)  # Byte zero belongs to the OS lock.
                marker = json.loads(stream.read(512))
            port = marker["port"]
            if not isinstance(port, int) or not 0 < port < 65536:
                return None
            conn = http.client.HTTPConnection(self.local, port, timeout=.6)
            try:
                conn.request("GET", "/api/health")
                res = conn.getresponse()
                if res.status != 200:
                    return None
                health = json.loads(res.read(2048))
                if (health["ok"] is True and health["dry_run"] is self.dry_run and
                        health["version"] == __version__ and health["instance"] == marker["id"]):
                    return port
            finally:
                conn.close()
        except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
            pass
        return None

    @contextmanager
    def acquire(self):
        # Keep the file, not the lock, after a crash. The OS releases locks on exit.
        with self.path.open("a+b", buffering=0) as stream:
            deadline = time.monotonic() + 12
            while not _try_lock(stream):
                port = self.running_port()
                if port is not None:
                    yield None, port
                    return
                if time.monotonic() > deadline:
                    raise RuntimeError("另一个 FakeRun Hub 窗口正在启动或无响应，请查看该窗口的提示")
                time.sleep(.12)
            stream.truncate(1)
            with reserve(self.host, self.preferred) as sock:
                port = sock.getsockname()[1]
                stream.write(json.dumps({"port": port, "id": self.id}).encode())
                yield sock, port
