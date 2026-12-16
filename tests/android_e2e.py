"""单台安卓设备端到端自检。只临时修改模拟位置授权，退出时恢复原值。"""
from __future__ import annotations

import re
import asyncio
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fakerun.config import config
from fakerun.drivers import AndroidDriver, DriverError
from fakerun.engine import Engine
from fakerun.events import Broker
from fakerun.routes import RouteStore

PKG = AndroidDriver.PKG


def main() -> int:
    android = AndroidDriver(config())
    info = android.probe()
    if not info.get("installed"):
        print(info.get("error") or info.get("problems"))
        return 1
    print("设备", info["serial"], info["name"], info["version"])

    def sh(*args):
        return subprocess.check_output([android.adb, "-s", info["serial"], *args],
                                       encoding="utf-8", errors="replace", timeout=30)

    def services():
        return "LocationMockService" in sh("shell", "dumpsys", "activity", "services", PKG)

    def logs():
        return sh("logcat", "-d", "-v", "epoch", "-s", "langqi_log").splitlines()

    if services():
        raise RuntimeError("已有服务在运行，请先停止")
    if "android.permission.ACCESS_FINE_LOCATION: granted=true" not in sh("shell", "dumpsys", "package", PKG):
        raise RuntimeError("请先在手机上为 FakeGPS 授予精确位置权限")
    mode = re.search(r"mock_location:\s*(\w+)", info["mock_location"])
    original = mode.group(1) if mode else "default"
    before = set(logs())
    eng = Engine(RouteStore(ROOT / "routes"), Broker(), config())
    try:
        sh("shell", "appops", "set", PKG, "android:mock_location", "allow")
        eng.start("bupt-main", "android", 3.0)
        deadline = time.monotonic() + 30
        while eng.snapshot()["state"] == "preparing" and time.monotonic() < deadline:
            time.sleep(0.1)
        if eng.snapshot()["state"] != "running":
            raise RuntimeError(eng.snapshot()["error"] or "启动超时")
        time.sleep(1)
        # 第二个客户端不得接管定位或在断开时停止原会话。
        other = AndroidDriver(config())
        try:
            asyncio.run(other.connect())
        except DriverError as exc:
            if "另一电脑会话" not in str(exc):
                raise
            print("已拒绝第二个电脑会话")
        else:
            raise RuntimeError("另一个会话错误取得控制权")
        finally:
            other.clear()
        time.sleep(3)
        eng.set_speed(4.5)
        time.sleep(4)
        snap = eng.snapshot()
        print("运行统计", snap["stats"])
        fixes = snap["stats"].get("confirmed_points", 0)
        print("手机确认的定位点", fixes)
        if info.get("apk_version_code", 0) >= 3:
            fusion = snap["stats"].get("fusion")
            if not fusion or not 0 <= fusion["matches"] <= fusion["fixes"]:
                raise RuntimeError("未收到有效的融合定位统计")
            if info["apk_version_code"] >= 4:
                if not 0 <= fusion["marked_matches"] <= fusion["matches"]:
                    raise RuntimeError("融合定位模拟标记计数无效")
                if snap["stats"]["apk_version"] != info["apk_version"]:
                    raise RuntimeError("采样版本与已连接手机不一致")
            print("系统融合定位", fusion)
        if fixes < 2 or snap["state"] != "running" or snap["stats"]["speed"] < 4:
            raise RuntimeError(snap["error"] or "定位点或调速检查失败")
    finally:
        try:
            eng.shutdown()
            time.sleep(1)
        finally:
            sh("shell", "appops", "set", PKG, "android:mock_location", original)
            print("恢复模拟位置授权", original)
    after = "\n".join(line for line in logs() if line not in before)
    if eng.snapshot()["state"] != "idle" or services():
        raise RuntimeError(eng.snapshot()["error"] or "服务未正常停止")
    expected = ["gps"] if (snap["stats"].get("fusion") or {}).get("gps_only") else ["gps", "network"]
    if not all("Removed test provider " + name in after for name in expected):
        raise RuntimeError("未确认本次使用的测试定位提供者都已移除")
    print("服务已停止，已移除的测试定位提供者", expected)
    return 0


if __name__ == "__main__":
    sys.exit(main())
