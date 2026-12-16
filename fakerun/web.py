"""FastAPI 接口 + 静态前端。"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .config import config
from .drivers import AndroidDriver
from .engine import Engine, EngineError
from .events import Broker
from .routes import MAX_POINTS, RouteStore, to_kml, validate_points

PLATFORMS = ("ios", "android")


class StartBody(BaseModel):
    route_id: str
    platform: str = "ios"
    speed: float | None = None


class SpeedBody(BaseModel):
    speed: float


class RouteBody(BaseModel):
    name: str | None = None
    closed: bool = True
    control: list[tuple[float, float]] = Field(default_factory=list, max_length=MAX_POINTS)

    def checked(self, *, preview=False):
        try:
            points = [(round(a, 7), round(b, 7)) for a, b in self.control]
            validate_points(points, allow_empty=preview)
            return points
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc


def create_app(dry_run: bool = False) -> FastAPI:
    cfg = config()
    store = RouteStore(cfg.resolve("paths.routes", "routes"))
    broker = Broker()
    engine = Engine(store, broker, cfg, dry_run=dry_run)
    web_dir = cfg.resolve("paths.web", "web")

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            await asyncio.to_thread(engine.shutdown)

    app = FastAPI(title="FakeRun Hub", version=__version__, lifespan=lifespan)
    app.state.engine = engine
    app.state.store = store
    app.state.broker = broker

    # ------------------------------------------------------------ 状态
    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "dry_run": dry_run,
                "instance": getattr(app.state, "instance", None)}

    @app.get("/api/state")
    async def state() -> dict[str, Any]:
        snap = engine.snapshot()
        snap["defaults"] = {
            "speed": cfg.get("run.speed", 3.0),
            "jitter_m": cfg.get("run.jitter_m", 1.2),
            "speed_noise": cfg.get("run.speed_noise", 0.1),
        }
        return snap

    @app.get("/api/events")
    async def events() -> StreamingResponse:
        q = broker.subscribe()

        async def gen():
            try:
                yield "data: " + json.dumps({"type": "state", "data": engine.snapshot()},
                                             ensure_ascii=False) + "\n\n"
                loop = asyncio.get_running_loop()
                while True:
                    try:
                        ev = await loop.run_in_executor(None, q.get, True, 1.0)
                    except queue.Empty:
                        yield ": ping\n\n"
                        continue
                    yield "data: " + json.dumps(ev, ensure_ascii=False) + "\n\n"
            finally:
                broker.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
        })

    # ------------------------------------------------------------ 环境自检
    @app.get("/api/selfcheck")
    def selfcheck() -> dict[str, Any]:
        import importlib
        import shutil as _shutil

        from .config import ROOT as _root
        from .drivers import resolve_adb

        checks = []
        for mod in ("fastapi", "uvicorn", "yaml", "python_multipart", "pymobiledevice3.lockdown",
                    "pymobiledevice3.services.dvt.instruments.location_simulation"):
            try:
                importlib.import_module(mod)
                ok, detail = True, "已安装"
            except Exception as exc:
                ok, detail = False, str(exc)
            checks.append({"key": mod, "label": f"Python 依赖 {mod}", "ok": ok, "detail": detail})

        adb = resolve_adb(cfg)
        adb_ok = bool(_shutil.which(adb) or os.path.exists(adb))
        checks.append({"key": "adb", "label": "adb（安卓连接用）", "ok": adb_ok, "detail": adb})

        apk = _root / "dist" / "fakegps-debug.apk"
        checks.append({"key": "apk", "label": "安卓 App 安装包", "ok": apk.exists(),
                       "detail": str(apk) if apk.exists() else "未找到 dist/fakegps-debug.apk"})

        web_ok = all((web_dir / f).is_file() for f in
                     ("index.html", "app.js", "style.css", "vendor/leaflet.js", "vendor/leaflet.css"))
        checks.append({"key": "web", "label": "前端资源", "ok": web_ok, "detail": ""})

        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    # ------------------------------------------------------------ 设备
    @app.get("/api/devices")
    async def devices(platform: str = Query("ios")) -> dict[str, Any]:
        if dry_run:
            return {"connected": True, "platform": "dry", "name": "模拟模式（未连接设备）", "ready": True}
        if platform == "ios":
            from . import device as ios_device
            return await asyncio.to_thread(ios_device.detect_device)
        if platform == "android":
            return await asyncio.to_thread(AndroidDriver(cfg).probe)
        raise HTTPException(400, "platform 只能是 ios 或 android")

    # ------------------------------------------------------------ 路线
    @app.get("/api/routes")
    async def list_routes() -> list[dict[str, Any]]:
        return [r.summary() for r in store.list()]

    @app.get("/api/routes/{route_id}")
    async def get_route(route_id: str) -> dict[str, Any]:
        try:
            route = store.get(route_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        data = route.to_dict()
        data["path"] = [[round(a, 7), round(b, 7)] for a, b in route.dense()]
        return data

    @app.put("/api/routes/{route_id}")
    async def update_route(route_id: str, body: RouteBody) -> dict[str, Any]:
        try:
            route = store.get(route_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        route.control = body.checked()
        route.closed = body.closed
        if body.name:
            route.name = body.name
        store.save(route)
        engine.route_updated(route)
        return route.to_dict()

    @app.post("/api/routes")
    async def create_route(body: RouteBody) -> dict[str, Any]:
        name = (body.name or "").strip() or "自定义路线"
        route = store.create(name, body.checked(), closed=body.closed)
        return route.to_dict()

    @app.post("/api/routes/{route_id}/reset")
    async def reset_route(route_id: str) -> dict[str, Any]:
        try:
            route = store.reset_preset(route_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        engine.route_updated(route)
        return route.to_dict()

    @app.delete("/api/routes/{route_id}")
    async def delete_route(route_id: str) -> dict[str, Any]:
        if engine.using_route(route_id):
            raise HTTPException(409, "这条路线正在使用，请先停止")
        try:
            store.delete(route_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True}

    @app.post("/api/routes/import")
    async def import_route(file: UploadFile = File(...), crs: str = Form("wgs84"),
                           name: str = Form("")) -> dict[str, Any]:
        limit = 5 * 1024 * 1024
        data = await file.read(limit + 1)
        if len(data) > limit:
            raise HTTPException(413, "文件大小不能超过 5 MB")
        try:
            route = store.import_file(file.filename or "route.kml", data, crs=crs, name=name or None)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return route.to_dict()

    @app.get("/api/routes/{route_id}/export")
    async def export_route(route_id: str, fmt: str = Query("kml")):
        try:
            route = store.get(route_id)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        if fmt not in ("kml", "json"):
            raise HTTPException(400, "仅支持 KML 或 JSON")
        headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{urllib.parse.quote(route.id)}.{fmt}"}
        if fmt == "kml":
            from fastapi.responses import Response
            return Response(to_kml(route), media_type="application/vnd.google-earth.kml+xml",
                            headers=headers)
        return JSONResponse(route.to_dict(), headers=headers)

    @app.post("/api/preview")
    async def preview(body: RouteBody) -> dict[str, Any]:
        """把控制点加密成平滑轨迹（前端拖拽时实时预览）。"""
        if len(body.control) < 2:
            return {"path": [], "length": 0.0}
        from .routes import densify
        pts = body.checked(preview=True)
        dense = densify(pts, body.closed, 1.0)
        from . import geo
        return {
            "path": [[round(a, 7), round(b, 7)] for a, b in dense],
            "length": round(geo.path_length(dense), 1),
        }
    # ------------------------------------------------------------ 搜索地点
    @app.get("/api/geocode")
    async def geocode(q: str = Query(..., min_length=1)) -> list[dict[str, Any]]:
        def _search() -> list[dict[str, Any]]:
            url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({
                "format": "json", "limit": 8, "accept-language": "zh-CN", "q": q,
            })
            req = urllib.request.Request(url, headers={"User-Agent": "fakerun-hub/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))

        try:
            raw = await asyncio.to_thread(_search)
        except Exception as exc:
            raise HTTPException(502, f"地点搜索失败：{exc}") from exc
        return [{"name": item.get("display_name"), "lat": float(item["lat"]), "lng": float(item["lon"])}
                for item in raw]

    # ------------------------------------------------------------ 运行
    @app.post("/api/run/start")
    async def run_start(body: StartBody) -> dict[str, Any]:
        if body.platform not in PLATFORMS and not dry_run:
            raise HTTPException(400, "platform 只能是 ios 或 android")
        try:
            engine.start(body.route_id, body.platform, body.speed)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except EngineError as exc:
            raise HTTPException(409, str(exc)) from exc
        return engine.snapshot()

    @app.post("/api/run/stop")
    async def run_stop() -> dict[str, Any]:
        engine.stop()
        return engine.snapshot()

    @app.post("/api/run/speed")
    async def run_speed(body: SpeedBody) -> dict[str, Any]:
        try:
            engine.set_speed(body.speed)
        except EngineError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"speed": engine.snapshot()["speed"]}

    # ------------------------------------------------------------ 静态前端
    if web_dir.exists():
        app.mount("/", StaticFiles(directory=str(web_dir), html=True), name="web")

    return app
