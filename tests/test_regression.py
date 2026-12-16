"""在隔离的临时路线库中检查 API、生命周期和安装入口。"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from fakerun.config import Config
from fakerun.drivers import AndroidDriver, DriverError
from fakerun.tunnel import TunnelError, TunnelManager
from fakerun.web import create_app

POINTS = [[39, 116], [39.001, 116]]


class ApiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (ROOT / "routes").glob("bupt-*.json"):
            shutil.copyfile(p, Path(tmp.name) / p.name)
        cfg = Config(Path(tmp.name) / "defaults.yaml")
        cfg.data["paths"]["routes"] = tmp.name
        with patch("fakerun.web.config", return_value=cfg):
            self.app = create_app(dry_run=True)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def create(self, name):
        result = self.client.post("/api/routes", json={"name": name, "control": POINTS})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def test_same_name_preserves_preset_and_first_copy(self):
        preset = self.client.get("/api/routes/bupt-main").json()
        a = self.create("bupt-main")
        b = self.create("bupt-main")
        self.assertEqual(len({a["id"], b["id"], "bupt-main"}), 3)
        self.assertEqual(preset, self.client.get("/api/routes/bupt-main").json())
        self.assertEqual(self.client.delete("/api/routes/bupt-main").status_code, 400)

    def test_unicode_kml_and_json_round_trip(self):
        route = self.create("中文 & <测试>")
        url = "/api/routes/" + route["id"]
        kml = self.client.get(url + "/export")
        self.assertIn("UTF-8''", kml.headers["content-disposition"])
        self.assertEqual(ET.fromstring(kml.content).find(".//{*}name").text, route["name"])
        data = self.client.get(url + "/export?fmt=json")
        result = self.client.post("/api/routes/import", files={"file": ("copy.json", data.content)})
        self.assertEqual(result.json()["control"], route["control"])
        self.assertTrue(result.json()["closed"])

    def test_reject_invalid_routes(self):
        for control in ([[1], [2]], [[91, 0], [0, 0]], [[0, 0], [0, 0]]):
            r = self.client.post("/api/routes", json={"control": control})
            self.assertIn(r.status_code, (400, 422))
        for bad in (b"null", b"[{}]", b"[[1,2]]", b"[[1,2],[NaN,3]]"):
            r = self.client.post("/api/routes/import", files={"file": ("bad.json", bad)})
            self.assertEqual(r.status_code, 400)
        self.assertEqual(len(self.client.get("/api/routes").json()), 2)

    def test_preview_two_points_and_long_route(self):
        def preview(pts, closed):
            return self.client.post("/api/preview", json={"control": pts, "closed": closed}).json()
        loop = preview(POINTS, True)
        self.assertAlmostEqual(loop["length"], 2 * preview(POINTS, False)["length"], delta=0.2)
        self.assertEqual(loop["path"][0], loop["path"][-1])
        self.assertLess(len(preview([[20, 10], [40, 60], [30, 0]], True)["path"]), 50005)

    def test_import_formats(self):
        for filename, content in (
            ("route.gpx", '<gpx><trkpt lat="39" lon="116"/><trkpt lat="39.001" lon="116"/></gpx>'),
            ("legacy.txt", '{"lat":"39","lng":"116"},{"lat":"39.001","lng":"116"}'),
            ("route.kml", '<coordinates>116,39,0 116,39.001,0</coordinates>'),
        ):
            r = self.client.post("/api/routes/import", files={"file": (filename, content)})
            self.assertEqual(r.json()["control"], POINTS)

    def test_busy_and_speed(self):
        route = self.create("临时")
        data = {"platform": "ios", "route_id": route["id"]}
        self.assertEqual(self.client.post("/api/run/start", json=data).status_code, 200)
        self.assertEqual(self.client.post("/api/run/start", json=data).status_code, 409)
        self.assertEqual(self.client.delete("/api/routes/" + route["id"]).status_code, 409)
        self.assertEqual(self.client.post("/api/run/speed", json={"speed": 0}).status_code, 400)
        self.app.state.engine.shutdown()
        self.assertEqual(self.app.state.engine.snapshot()["state"], "idle")

    def test_lifespan_stops_engine(self):
        with patch("fakerun.web.config", return_value=self.app.state.engine._cfg):
            app = create_app(dry_run=True)
        with TestClient(app) as client:
            response = client.post("/api/run/start", json={"route_id": "bupt-main"})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(app.state.engine.snapshot()["state"], "idle")


class DeviceTests(unittest.TestCase):
    def test_adb_nonzero_stop(self):
        drv = AndroidDriver(Config())
        drv.serial = "test"
        drv._started_service = True
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, "Service stopped\n", "")):
            drv.clear()
        drv._started_service = True
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "disconnected")):
            self.assertRaises(DriverError, drv.clear)

    def test_silent_tunnel_has_deadline(self):
        real = subprocess.Popen

        def silent(cmd, **kwargs):
            return real([sys.executable, "-c", "import time;time.sleep(6)"], **kwargs)

        tunnel = TunnelManager(timeout=0.2)
        start = time.monotonic()
        with patch("subprocess.Popen", side_effect=silent):
            with self.assertRaisesRegex(TunnelError, "超时"):
                tunnel.start()
        self.assertLess(time.monotonic() - start, 3)
        self.assertFalse(tunnel.alive())

    @unittest.skipUnless(os.name == "nt", "Windows 安装脚本")
    def test_windows_powershell(self):
        script = ROOT / "scripts" / "setup.ps1"
        self.assertTrue(script.read_bytes().startswith(b"\xef\xbb\xbf"))
        cmd = ("$e=$null; $null=[System.Management.Automation.Language.Parser]::"
               "ParseFile((Resolve-Path scripts/setup.ps1),[ref]$null,[ref]$e); exit $e.Count")
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                       cwd=ROOT, check=True, timeout=20)


if __name__ == "__main__":
    unittest.main(verbosity=2)
