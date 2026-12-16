"""核心逻辑自检：python tests/test_core.py"""
from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fakerun import geo
from fakerun.config import config
from fakerun.engine import Engine
from fakerun.events import Broker
from fakerun.routes import RouteStore, densify, parse_legacy_txt, simplify, track_oval
from fakerun.walker import RouteWalker, SpeedJitter

FAILED = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        FAILED.append(name)
        print(f"  FAIL {name} {detail}")


def test_geo():
    print("geo")
    lat, lng = 39.9592, 116.3540
    g = geo.wgs84_to_gcj02(lat, lng)
    w = geo.gcj02_to_wgs84(*g)
    check("gcj 往返", abs(w[0] - lat) < 1e-7 and abs(w[1] - lng) < 1e-7, f"{w}")
    b = geo.gcj02_to_bd09(*g)
    w2 = geo.to_wgs84(*b, crs="bd09")
    check("bd09 -> wgs84", abs(w2[0] - lat) < 1e-6 and abs(w2[1] - lng) < 1e-6, f"{w2}")
    d = geo.haversine(39.0, 116.0, 39.001, 116.0)
    check("1 纬度差 ≈ 111 m", 110 < d < 112, f"{d:.2f}")
    check("境外不偏移", geo.to_wgs84(35.0, -120.0, "gcj02") == (35.0, -120.0))


def test_routes():
    print("routes")
    ctrl = track_oval((39.9591891, 116.3540052), 355.45, 400.0, 1.2, 24)
    dense = densify(ctrl, True, 1.0)
    lap = geo.path_length(dense)
    check("标准跑道一圈 ≈ 407 m", 395 < lap < 420, f"{lap:.1f}")
    check("加密后点数合理", 350 < len(dense) < 500, f"{len(dense)}")
    check("闭合", geo.haversine(*dense[0], *dense[-1]) < 1.0)

    back = simplify(dense, tol=1.5)
    check("简化后点数变少", 8 < len(back) < len(dense) / 4, f"{len(back)}")
    re_dense = densify(back, True, 1.0)
    check("简化后长度基本不变", abs(geo.path_length(re_dense) - lap) < 12,
          f"{geo.path_length(re_dense):.1f} vs {lap:.1f}")

    legacy = '{"lng":"116.3667","lat":"39.9671"},{"lng":"116.3666","lat":"39.9671"}'
    pts = parse_legacy_txt(legacy)
    check("旧版 TXT 解析", len(pts) == 2 and pts[0] == (39.9671, 116.3667), f"{pts}")

    with tempfile.TemporaryDirectory() as tmp:
        for name in ("bupt-main.json", "bupt-shahe.json"):
            shutil.copyfile(ROOT / "routes" / name, Path(tmp) / name)
        check_presets(RouteStore(Path(tmp)))


def check_presets(store):
    ids = {r.id for r in store.list()}
    check("两个预设都在", {"bupt-main", "bupt-shahe"} <= ids, f"{ids}")
    main = store.get("bupt-main")
    check("本部一圈 400 m 上下", 380 < main.length < 430, f"{main.length:.1f}")
    check("预设可恢复默认", len(store.reset_preset("bupt-main").control) == 24)


def test_walker():
    print("walker")
    ctrl = track_oval((39.9591891, 116.3540052), 0.0, 400.0, 1.2, 24)
    dense = densify(ctrl, True, 1.0)
    w = RouteWalker(dense, True, jitter_m=0.0, seed=1)
    a = w.sample(0.0)
    b = w.sample(w.total)
    check("跑完一圈回到起点", geo.haversine(a.lat, a.lng, b.lat, b.lng) < 0.5,
          f"{geo.haversine(a.lat, a.lng, b.lat, b.lng):.2f} m")
    check("圈数计数", w.sample(w.total * 2.5).lap == 2)

    step = 0.3
    v = 3.0
    p0 = w.sample(0.0)
    p1 = w.sample(v * step)
    moved = geo.haversine(p0.lat, p0.lng, p1.lat, p1.lng)
    check("按里程行走准确", abs(moved - v * step) < 0.05, f"{moved:.3f} vs {v * step:.3f}")

    wj = RouteWalker(dense, True, jitter_m=1.2, seed=2)
    offs = []
    for i in range(400):
        s = i * 1.0
        base = w.sample(s)
        jit = wj.sample(s)
        offs.append(geo.haversine(base.lat, base.lng, jit.lat, jit.lng))
    check("抖动幅度受控", 0 < max(offs) <= 1.25 and max(offs) > 0.4, f"max={max(offs):.2f}")

    sj = SpeedJitter(0.1, seed=3)
    vals = [sj.factor(t) for t in range(0, 600)]
    check("速度扰动在 ±10% 内", 0.9 <= min(vals) and max(vals) <= 1.1, f"{min(vals):.3f}~{max(vals):.3f}")
    check("速度扰动确实在动", max(vals) - min(vals) > 0.05)

    open_w = RouteWalker([(39.0, 116.0), (39.001, 116.0), (39.002, 116.0)], False, jitter_m=0)
    s = open_w.total * 1.5
    smp = open_w.sample(s)
    check("开放路线往返", abs(smp.lat - 39.001) < 1e-5, f"{smp.lat}")


def test_engine():
    print("engine (dry-run)")
    store = RouteStore(ROOT / "routes")
    broker = Broker()
    eng = Engine(store, broker, config(), dry_run=True)
    eng.start("bupt-main", "ios", 3.0)
    deadline = time.time() + 20
    snap = eng.snapshot()
    while snap["state"] != "running" and time.time() < deadline:
        time.sleep(0.2)
        snap = eng.snapshot()
    check("引擎进入运行状态", snap["state"] == "running", snap["state"])
    time.sleep(3)
    snap = eng.snapshot()
    dist = snap["stats"].get("distance", 0)
    check("里程在增长", 4 < dist < 20, f"{dist}")
    check("速度在中心速度附近", 2.2 < snap["stats"].get("speed", 0) < 3.9, f"{snap['stats'].get('speed')}")
    eng.set_speed(5.0)
    time.sleep(1.5)
    snap = eng.snapshot()
    check("运行中可调速", 4.0 < snap["stats"].get("speed", 0) < 6.2, f"{snap['stats'].get('speed')}")
    eng.stop()
    deadline = time.time() + 10
    while eng.snapshot()["state"] in ("running", "stopping") and time.time() < deadline:
        time.sleep(0.2)
    check("停止后回到空闲", eng.snapshot()["state"] == "idle", eng.snapshot()["state"])


if __name__ == "__main__":
    test_geo()
    test_routes()
    test_walker()
    test_engine()
    print()
    if FAILED:
        print(f"失败 {len(FAILED)} 项：{FAILED}")
        sys.exit(1)
    print("全部通过")
