"""Exercise real loopback sockets and concurrent Windows/Python launches in an isolated folder."""
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fakerun.launch import Instance
from server import open_page


class LaunchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.app = self.base / "测试 安装"
        self.app.mkdir()
        for name in ("fakerun", "web", "routes"):
            shutil.copytree(ROOT / name, self.app / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(ROOT / "server.py", self.app)
        self.env = dict(os.environ, TEMP=temp.name, TMP=temp.name, TMPDIR=temp.name, PYTHONUTF8="1")
        self.blocker = socket.socket()
        self.addCleanup(self.blocker.close)
        self.blocker.bind(("127.0.0.1", 0))
        self.blocker.listen(2)
        self.port = self.blocker.getsockname()[1]
        self.index = 0

    def launch(self, dry=True):
        self.index += 1
        log = self.base / f"{self.index}.log"
        args = [sys.executable, "-u", "-X", "utf8", "server.py", "--no-browser", "--port", str(self.port)]
        if dry:
            args.append("--dry-run")
        with log.open("wb") as stream:
            proc = subprocess.Popen(args, cwd=self.app, env=self.env, stdout=stream, stderr=subprocess.STDOUT)
        self.addCleanup(self.stop, proc)
        return proc, log

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.terminate()
            proc.wait(8)

    def address(self, launch):
        proc, log = launch
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            text = log.read_text(encoding="utf-8", errors="replace")
            match = re.search(r"http://127\.0\.0\.1:(\d+)", text)
            if match:
                return int(match[1])
            if proc.poll() is not None:
                break
            time.sleep(.08)
        self.fail(log.read_text(encoding="utf-8", errors="replace"))

    def test_busy_duplicate_restart_and_preview_isolation(self):
        a, b = self.launch(), self.launch()
        active = self.address(a)
        self.assertNotEqual(active, self.port)
        self.assertEqual(active, self.address(b))
        if "已在运行" in a[1].read_text(encoding="utf8"):
            a, b = b, a
        self.assertEqual(b[0].wait(5), 0)
        self.assertIsNone(a[0].poll())
        conn = http.client.HTTPConnection("127.0.0.1", active, timeout=4)
        try:
            conn.request("GET", "/api/health")
            self.assertTrue(json.loads(conn.getresponse().read())["dry_run"])
        finally:
            conn.close()
        normal = self.launch(False)
        self.assertNotEqual(active, self.address(normal))
        self.blocker.close()
        self.assertEqual(active, self.address(self.launch()))
        self.stop(a[0])
        self.assertEqual(self.address(self.launch()), self.port)

    def test_browser_opens_selected_address(self):
        url = Instance("0.0.0.0", 8765, True).url(19001)
        self.assertEqual(url, "http://127.0.0.1:19001")
        with patch("server.webbrowser.open", return_value=True) as opened:
            open_page(url, True, True)
            open_page(url, False, False)
            opened.assert_called_once_with(url)


if __name__ == "__main__":
    unittest.main(verbosity=2)
