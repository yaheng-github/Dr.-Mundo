"""pymobiledevice3 隧道子进程管理。

用 `pymobiledevice3 lockdown start-tunnel --script-mode` 起隧道，
它只会打印 "地址 端口" 一行，比解析彩色日志稳。
老版本没有 --script-mode 时退回到解析 RSD Address / RSD Port。
"""
from __future__ import annotations

import queue
import re
import subprocess
import sys
import threading
import time


class TunnelError(Exception):
    pass


_SCRIPT_RE = re.compile(r"^\s*([0-9a-fA-F:.]{4,})\s+(\d{2,5})\s*$")
_RSD_INLINE = re.compile(r"--rsd\s+(\S+)\s+(\d+)")
_RSD_ADDR = re.compile(r"RSD Address:\s*(\S+)")
_RSD_PORT = re.compile(r"RSD Port:\s*(\d+)")


class TunnelManager:
    def __init__(self, python: str | None = None, timeout: float = 45.0):
        self.python = python or sys.executable
        self.timeout = timeout
        self.process: subprocess.Popen | None = None
        self.address: str | None = None
        self.port: int | None = None
        self._tail: list[str] = []

    def start(self) -> tuple[str, int]:
        cmd = [self.python, "-s", "-u", "-X", "utf8", "-m", "pymobiledevice3", "lockdown", "start-tunnel", "--script-mode"]
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        try:
            self.process = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1, **kwargs,
            )
        except FileNotFoundError as exc:
            raise TunnelError(f"找不到 python：{exc}") from exc

        # readline 本身会无限等待。单独持续排空管道，避免超时失效或子进程阻塞。
        lines = queue.Queue()
        ready = threading.Event()

        def drain(stream):
            try:
                for raw in stream:
                    if not ready.is_set():
                        lines.put(raw.strip())
            finally:
                lines.put(None)

        threading.Thread(target=drain, args=(self.process.stdout,), daemon=True).start()
        deadline = time.monotonic() + self.timeout
        addr = port = None
        while time.monotonic() < deadline:
            try:
                line = lines.get(timeout=max(0, deadline - time.monotonic()))
            except queue.Empty:
                break
            if line is None:
                self.stop()
                raise TunnelError("隧道进程提前退出：\n" + "\n".join(self._tail[-8:]))
            if not line:
                continue
            self._tail.append(line)
            del self._tail[:-20]
            if (m := _RSD_INLINE.search(line)):
                addr, port = m.group(1), int(m.group(2))
            elif (m := _SCRIPT_RE.match(line)):
                addr, port = m.group(1), int(m.group(2))
            elif (m := _RSD_ADDR.search(line)):
                addr = m.group(1)
            elif (m := _RSD_PORT.search(line)):
                port = int(m.group(1))
            if addr and port:
                break

        ready.set()
        if not (addr and port):
            self.stop()
            raise TunnelError("隧道建立超时（需要管理员权限，且设备已解锁并信任）")
        self.address, self.port = addr, port
        return addr, port

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stop(self) -> None:
        proc = self.process
        self.process = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception:
            pass
        finally:
            try:
                if proc.stdout:
                    proc.stdout.close()
            except Exception:
                pass
