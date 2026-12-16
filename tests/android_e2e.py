"""安卓真机/模拟器端到端自检：python tests/android_e2e.py

需要：一台已连接、已开 USB 调试的安卓设备，且已装 dist/fakegps-debug.apk。
脚本会临时把 App 设为模拟位置应用、跑 8 秒、再还原。
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fakerun.config import config
from fakerun.engine import Engine
from fakerun.events import Broker
from fakerun.routes import RouteStore

PKG = "com.langqi.fakegps"


def sh(*args: str) -> str:
    r = subprocess.run(["adb", *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=30)
    return (r.stdout or "") + (r.stderr or "")


def main() -> int:
    print("设备：", sh("devices").strip().splitlines()[-1] if "device" in sh("devices") else "未连接")
    print("授权模拟位置 + 定位权限 ...")
    sh("shell", "appops", "set", PKG, "android:mock_location", "allow")
    sh("shell", "pm", "grant", PKG, "android.permission.ACCESS_FINE_LOCATION")
    sh("shell", "pm", "grant", PKG, "android.permission.ACCESS_COARSE_LOCATION")
    sh("logcat", "-c")

    eng = Engine(RouteStore(ROOT / "routes"), Broker(), config(), dry_run=False)
    eng.start("bupt-main", "android", 3.0)
    t0 = time.time()
    while eng.snapshot()["state"] != "running" and time.time() - t0 < 30:
        time.sleep(0.3)
    snap = eng.snapshot()
    if snap["state"] != "running":
        print("启动失败：", snap["error"])
        return 1
    print("已运行，设备：", snap["device"]["name"], snap["device"]["version"])

    time.sleep(8)
    snap = eng.snapshot()
    print("统计：", {k: snap["stats"][k] for k in ("distance", "speed", "lat", "lng", "heading")})

    log = sh("logcat", "-d", "-s", "langqi_log")
    hits = [l for l in log.splitlines() if "解析到位置" in l]
    print(f"手机端收到定位点：{len(hits)} 条")
    if hits:
        print("  例：", hits[-1].split(": ", 1)[-1][:120])

    eng.stop()
    t0 = time.time()
    while eng.snapshot()["state"] in ("running", "stopping") and time.time() - t0 < 15:
        time.sleep(0.3)
    print("停止后状态：", eng.snapshot()["state"])
    time.sleep(1.0)
    svc = sh("shell", "dumpsys", "activity", "services", PKG)
    print("服务是否还在：", "LocationMockService" in svc)

    sh("shell", "appops", "set", PKG, "android:mock_location", "deny")
    print("已还原模拟位置授权")
    return 0 if hits else 2


if __name__ == "__main__":
    sys.exit(main())