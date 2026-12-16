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
from zipfile import ZipFile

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
    def driver(self):
        drv = AndroidDriver(Config())
        drv.serial = "test"
        return drv

    def test_android_ack_required(self):
        drv = self.driver()
        responses = ["Starting service", "Broadcast completed: result=201",
                     "Broadcast completed: result=200", "Broadcast completed: result=204"]
        with patch.object(drv, "_run", side_effect=responses) as adb:
            drv._begin_session()
            drv.set_location(39, 116)
            drv.clear()
            drv.clear()
            self.assertEqual(adb.call_count, 4)
            for call in adb.call_args_list:
                self.assertEqual(call.args[:3], ("-s", "test", "shell"))
                self.assertIn(drv.session, call.args[-1])
        self.assertEqual(drv.confirmed_points, 1)
        self.assertRaises(DriverError, drv.set_location, 39, 116)

    def test_failed_point_never_counted(self):
        for code in (0, 400, 403, 409, 500, 501, 502, 503, 504, 505, 506, 507, 204, -1, None):
            with self.subTest(code=code):
                drv = self.driver()
                drv._started_service = True
                response = "" if code is None else f"Broadcast completed: result={code}"
                with patch.object(drv, "_run", return_value=response):
                    self.assertRaises(DriverError, drv.set_location, 39, 116)
                self.assertEqual(drv.confirmed_points, 0)

    def test_fusion_stats_independent_of_write_ack(self):
        drv = self.driver()
        drv._started_service = True
        result = 'Broadcast completed: result=200'
        responses = [result + ', data="fr1:listening:41:37:803:900"',
                     result + ', data="fr1:passive:0:0:-1:-1"', result]
        with patch.object(drv, "_run", side_effect=responses):
            drv.set_location(39, 116)
            self.assertEqual(drv.fusion, dict(state="listening", fixes=41, matches=37,
                                               cache_ms=803, fix_age_ms=900))
            drv.set_location(39, 116)
            self.assertEqual(drv.fusion["state"], "passive")
            self.assertEqual(drv.fusion["cache_ms"], -1)
            drv.set_location(39, 116)
            self.assertIsNone(drv.fusion)
            self.assertEqual(drv.confirmed_points, 3)

    def test_fusion_rejects_invalid_counts(self):
        for text in ("listening:2:3:10:10", "unsupported:0:0:10:20",
                     "listening:1:1:100:-1", "bad:0:0:-2:-1"):
            self.assertIsNone(AndroidDriver._fusion_stats('data="fr1:' + text + '"'))

    def test_extended_fusion_statistics(self):
        read = AndroidDriver._fusion_stats
        sample = read('data="fr2:listening:523:523:19:507:520:3007:both"')
        self.assertFalse(sample["gps_only"])
        self.assertEqual(sample["marked_matches"], 520)
        self.assertEqual(sample["displacement_m"], 30.07)
        self.assertIsNone(read('data="fr2:listening:1:1:0:2:1:-1:gps"')["displacement_m"])
        self.assertTrue(read('data="fr2:listening:1:1:0:2:1:-1:gps"')["gps_only"])
        self.assertEqual(read('data="fr2:listening:3:3:0:2:0:0:both"')["displacement_m"], 0)
        for value in ("fr2:listening:1:1:0:0:2:-1:gps", "fr2:listening:1:1:0:0:1:0:both",
                      "fr1:listening:1:1:0:0:1:-1", "fr2:passive:0:0:-1:-1",
                      "fr2:passive:2:0:-1:5:0:-1"):
            self.assertIsNone(read('data="' + value + '"'))

    def test_disable_fused_observation(self):
        drv = self.driver()
        drv.cfg.data["android"]["observe_fused"] = False
        with patch.object(drv, "_shell_cmd", return_value="Starting service"), patch.object(
                drv, "_command", return_value=201) as cmd:
            drv._begin_session()
            self.assertIn("--ez observe_fused false", cmd.call_args.args[1])

    def test_rejected_client_cannot_stop_owner(self):
        drv = self.driver()
        with patch.object(drv, "_shell_cmd", return_value="Starting service"), \
                patch.object(drv, "_command", return_value=409) as command:
            with self.assertRaisesRegex(DriverError, "另一电脑"):
                drv._begin_session()
            drv.clear()
            self.assertEqual([c.args[0] for c in command.call_args_list], ["hello"])

    def test_adb_stop_requires_explicit_ack(self):
        for status, output in ((1, "Service stopped"), (0, ""), (0, "Broadcast completed: result=0"),
                               (0, "Broadcast completed: result=503"), (0, "Broadcast completed: result=409")):
            drv = self.driver()
            drv._started_service = True
            with patch("subprocess.run", return_value=subprocess.CompletedProcess([], status, output, "")):
                self.assertRaises(DriverError, drv.clear)

    def test_adb_error_hides_location_and_session(self):
        drv = self.driver()
        drv._started_service = True
        error = subprocess.CompletedProcess([], 1, drv.session + " --es lat 39.0000000", "")
        with patch("subprocess.run", return_value=error), self.assertRaises(DriverError) as cm:
            drv.set_location(39, 116)
        self.assertNotIn(drv.session, str(cm.exception))
        self.assertNotIn("39.0000000", str(cm.exception))

    def test_old_apk_is_rejected(self):
        drv = self.driver()
        values = ["test device", "model", "16", "package:" + drv.PKG,
                  "versionCode=1 minSdk=26", "MOCK_LOCATION: allow"]
        with patch.object(drv, "_run", side_effect=values):
            result = drv.probe()
        self.assertFalse(result["ready"])
        self.assertIn("旧版", result["problems"][0])

    def test_apk_contains_only_pc_receiver(self):
        with ZipFile(ROOT / "dist" / "fakegps-debug.apk") as apk:
            self.assertFalse(any(p.lower().endswith(".kml") for p in apk.namelist()))
            dex = b"".join(apk.read(p) for p in apk.namelist() if p.endswith(".dex"))
            self.assertIn(AndroidDriver.ACTION.encode(), dex)
            for obsolete in (b"FakeGPSActivity", b"com.langqi.fakegps.MOCK_LOCATION", b"three_km"):
                self.assertNotIn(obsolete, dex)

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
