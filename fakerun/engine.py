"""运行引擎：一个后台线程 + 一个事件循环，驱动设备沿路线无限循环。

界面上只有"中心速度"可调；位置与速度的随机扰动幅度来自 config.yaml。
"""
from __future__ import annotations

import asyncio
import math
import random
import threading
import time
from collections import deque
from typing import Any

from .drivers import make_driver
from .events import Broker
from .routes import Route, RouteStore
from .walker import RouteWalker, SpeedJitter

IDLE, PREPARING, RUNNING, STOPPING, FINISHED, ERROR = (
    "idle", "preparing", "running", "stopping", "finished", "error")

BUSY = {PREPARING, RUNNING, STOPPING}


class EngineError(Exception):
    pass


class Engine:
    def __init__(self, store: RouteStore, broker: Broker, cfg, dry_run: bool = False):
        self._store = store
        self._broker = broker
        self._cfg = cfg
        self.dry_run = dry_run

        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._state = IDLE
        self._stats: dict[str, Any] = {}
        self._logs: deque[str] = deque(maxlen=400)
        self._speed = float(cfg.get("run.speed", 3.0))
        self._route_id: str | None = None
        self._platform: str | None = None
        self._device: dict[str, Any] | None = None
        self._error: str | None = None
        self._walker: RouteWalker | None = None
        self._pending_route: Route | None = None
        self._s = 0.0

    # ------------------------------------------------------------------ 对外
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "state": self._state,
                "error": self._error,
                "platform": self._platform,
                "route_id": self._route_id,
                "device": self._device,
                "speed": round(self._speed, 2),
                "dry_run": self.dry_run,
                "stats": dict(self._stats),
                "logs": list(self._logs)[-120:],
            }

    def start(self, route_id: str, platform: str, speed: float | None = None) -> None:
        with self._lock:
            if self._state in BUSY:
                raise EngineError("已经在跑了，先点停止")
            route = self._store.get(route_id)
            if len(route.control) < 2:
                raise EngineError("这条路线至少需要两个点")
            if speed is not None:
                self._speed = self._clamp_speed(speed)
            self._route_id = route_id
            self._platform = platform
            self._error = None
            self._device = None
            self._stats = {}
            self._s = 0.0
            self._pending_route = None
            self._stop.clear()
            self._set_state(PREPARING)
            self._thread = threading.Thread(target=self._thread_main, name="fakerun-engine", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            if self._state not in BUSY:
                return
            self._set_state(STOPPING)
            self._stop.set()

    def using_route(self, route_id: str) -> bool:
        with self._lock:
            return self._state in BUSY and self._route_id == route_id

    def shutdown(self) -> None:
        self.stop()
        if self._thread:
            self._thread.join()

    def set_speed(self, speed: float) -> float:
        with self._lock:
            self._speed = self._clamp_speed(speed)
            self._log(f"中心速度 → {self._speed:.2f} m/s（{self._pace_text(self._speed)}）")
            return self._speed

    def route_updated(self, route: Route) -> None:
        """路线被拖拽/保存后，如果正在跑这条线，下一帧切换到新轨迹。"""
        with self._lock:
            if self._state in (PREPARING, RUNNING) and route.id == self._route_id:
                self._pending_route = route

    # ------------------------------------------------------------------ 内部
    @staticmethod
    def _clamp_speed(speed: float) -> float:
        try:
            v = float(speed)
        except (TypeError, ValueError):
            raise EngineError("速度必须是数字")
        if not 0.3 <= v <= 15.0:
            raise EngineError("速度请填 0.3 ~ 15 m/s 之间")
        return v

    @staticmethod
    def _pace_text(speed: float) -> str:
        if speed <= 0:
            return "--"
        sec = int(1000.0 / speed + 0.5)
        return f"{int(sec // 60)}'{int(sec % 60):02d}\"/km"

    def _log(self, message: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        with self._lock:
            self._logs.append(line)
        self._broker.publish("log", line)

    def _set_state(self, state: str) -> None:
        with self._lock:
            self._state = state
        self._broker.publish("state", {"state": state, "error": self._error})

    def _publish_stats(self) -> None:
        with self._lock:
            payload = dict(self._stats)
        self._broker.publish("stats", payload)

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception as exc:  # 兜底
            self._fail(exc)
        else:
            self._set_state(IDLE if self._stop.is_set() else FINISHED)

    def _fail(self, exc: Exception) -> None:
        with self._lock:
            self._error = str(exc) or exc.__class__.__name__
        self._log(f"出错：{self._error}")
        self._set_state(ERROR)

    async def _main(self) -> None:
        with self._lock:
            route_id = self._route_id
            platform = self._platform
        route = self._store.get(route_id)
        jitter = float(self._cfg.get("run.jitter_m", 1.2))
        noise = float(self._cfg.get("run.speed_noise", 0.1))
        accuracy = float(self._cfg.get("run.accuracy_m", 5.0))
        altitude = float(self._cfg.get("run.altitude", 45.0))
        dt = self._cfg.dt_for(platform or "ios")
        if not math.isfinite(dt) or not 0.05 <= dt <= 60:
            raise EngineError("定位刷新间隔应在 0.05 到 60 秒之间")

        self._walker = RouteWalker(route.dense(), route.closed, jitter_m=jitter, seed=random.random())
        speed_jitter = SpeedJitter(noise, seed=random.random())
        driver = make_driver(platform or "ios", self._cfg, dry_run=self.dry_run)

        self._log(f"路线「{route.name}」一圈 {self._walker.total:.0f} m，"
                  f"中心速度 {self._speed:.2f} m/s，位置扰动 ±{jitter} m，速度扰动 ±{noise * 100:.0f}%")

        connected = False
        failed = False
        try:
            info = await driver.connect()
            connected = True
            with self._lock:
                self._device = info
                if self._stop.is_set():
                    return
                self._set_state(RUNNING)
            extra = info.get("version") or info.get("serial") or ""
            self._log(f"已连接：{info.get('name')}" + (f"（{extra}）" if extra else ""))
            await self._loop(driver, speed_jitter, dt, accuracy, altitude)
        except Exception:
            failed = True
            raise
        finally:
            # 直到旧连接完全关闭才允许下次启动。清理失败也要通知用户。
            try:
                driver.clear()
                if connected:
                    self._log("预览已停止" if self.dry_run else "已停止模拟定位")
            except Exception as exc:
                self._log(f"未能确认手机已停止，请检查设备：{exc}")
                if not failed:
                    raise EngineError(f"未能确认手机已停止：{exc}") from exc
            finally:
                await driver.aclose()

    async def _loop(self, driver, speed_jitter: SpeedJitter, dt: float,
                    accuracy: float, altitude: float) -> None:
        started = time.monotonic()
        last = started
        next_tick = started
        last_emit = 0.0
        moving = 0.0

        while not self._stop.is_set():
            with self._lock:
                pending = self._pending_route
                self._pending_route = None
                speed = self._speed
            if pending is not None:
                self._walker = RouteWalker(pending.dense(), pending.closed,
                                           jitter_m=self._walker.jitter_m, seed=random.random())
                self._log(f"已切换到修改后的路线（{len(pending.control)} 个控制点）")

            now = time.monotonic()
            step = min(now - last, max(dt * 2, 1.0))
            last = now
            moving += step
            v = speed * speed_jitter.factor(moving)
            s = self._s + v * step
            smp = self._walker.sample(s)
            driver.set_location(smp.lat, smp.lng, speed=v, bearing=smp.heading,
                                accuracy=accuracy, altitude=altitude)

            with self._lock:
                self._s = s
                self._stats = {
                    "distance": round(s, 1),
                    "moving_time": round(moving, 1),
                    "elapsed": round(now - started, 1),
                    "laps": smp.lap,
                    "progress": round(smp.progress, 4),
                    "speed": round(v, 2),
                    "avg_speed": round(s / moving, 2) if moving > 0 else 0.0,
                    "pace": self._pace_text(v),
                    "lat": round(smp.lat, 7),
                    "lng": round(smp.lng, 7),
                    "heading": round(smp.heading, 1),
                    "route_length": round(self._walker.total, 1),
                }
                if driver.name == "android":
                    self._stats["confirmed_points"] = driver.confirmed_points
                    self._stats["fusion"] = driver.fusion
                    self._stats["android_version"] = (self._device or {}).get("version")
                    self._stats["apk_version"] = (self._device or {}).get("apk_version")
            if now - last_emit >= 0.4:
                last_emit = now
                self._publish_stats()

            next_tick += dt
            delay = next_tick - time.monotonic()
            if delay > 0:
                await asyncio.to_thread(self._stop.wait, delay)
            else:
                next_tick = time.monotonic()
        self._publish_stats()
