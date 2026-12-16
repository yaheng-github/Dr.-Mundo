"""路线库。

一条路线 = 少量"控制点" + 是否闭合。控制点可以在前端拖拽，
真正的行走轨迹由 Catmull-Rom 样条加密成约 1 m 一个点。
这样既好编辑，跑起来又足够平滑。

存储：routes/*.json（预设与自定义同目录，用 kind 区分）
    {
      "id": "bupt-main", "name": "北邮本部操场", "kind": "preset",
      "crs": "wgs84", "closed": true,
      "control": [[lat, lng], ...],
      "generator": {"type": "track400", "center": [lat, lng], "bearing": 355.45}
    }
"""
from __future__ import annotations

import json
import math
import re
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable
from xml.sax.saxutils import escape

from . import geo

# ---------------------------------------------------------------- 样条 / 采样

MAX_POINTS = 10000


def validate_points(points, *, allow_empty=False):
    if len(points) > MAX_POINTS:
        raise ValueError(f"路线最多支持 {MAX_POINTS} 个控制点")
    for lat, lng in points:
        if not (-90 < lat < 90 and -180 <= lng <= 180):
            raise ValueError("经纬度无效，请检查坐标顺序（纬度、经度）")
    if not allow_empty and len(set(points)) < 2:
        raise ValueError("至少需要两个不同的路径点")


def _local_frame(points: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    lat0 = sum(p[0] for p in points) / len(points)
    lng0 = sum(p[1] for p in points) / len(points)
    m_lat, m_lng = geo.meters_per_degree(lat0)
    return lat0, lng0, m_lat, m_lng


def _to_local(points, lat0, lng0, m_lat, m_lng):
    return [((p[1] - lng0) * m_lng, (p[0] - lat0) * m_lat) for p in points]


def _from_local(pts, lat0, lng0, m_lat, m_lng):
    return [(lat0 + n / m_lat, lng0 + e / m_lng) for e, n in pts]


def _catmull_rom_segment(p0, p1, p2, p3, step: float, alpha: float = 0.5):
    """向心 Catmull-Rom，从 p1 到 p2，按约 step 米采样。"""
    def tj(ti, pi, pj):
        d = math.hypot(pj[0] - pi[0], pj[1] - pi[1])
        return ti + max(d, 1e-6) ** alpha

    t0 = 0.0
    t1 = tj(t0, p0, p1)
    t2 = tj(t1, p1, p2)
    t3 = tj(t2, p2, p3)
    seg_len = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    n = max(1, int(math.ceil(seg_len / step)))
    out = []
    for i in range(n):
        t = t1 + (t2 - t1) * i / n
        a1 = _lerp2(p0, p1, (t - t0) / (t1 - t0))
        a2 = _lerp2(p1, p2, (t - t1) / (t2 - t1))
        a3 = _lerp2(p2, p3, (t - t2) / (t3 - t2))
        b1 = _lerp2(a1, a2, (t - t0) / (t2 - t0))
        b2 = _lerp2(a2, a3, (t - t1) / (t3 - t1))
        out.append(_lerp2(b1, b2, (t - t1) / (t2 - t1)))
    return out


def _lerp2(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def densify(control: list[tuple[float, float]], closed: bool, step: float = 1.0):
    """控制点 -> 加密轨迹（每点约 step 米）。少于 3 个点时退化为折线。"""
    pts = [(float(a), float(b)) for a, b in control]
    validate_points(pts, allow_empty=True)
    if len(pts) < 2:
        return pts
    lat0, lng0, m_lat, m_lng = _local_frame(pts)
    loc = _to_local(pts, lat0, lng0, m_lat, m_lng)
    n = len(loc)
    dense: list[tuple[float, float]] = []
    if n == 2:
        dense = [loc[0], loc[1], loc[0]] if closed else loc
    else:
        segs = n if closed else n - 1
        # 远距离误点不能触发数百万次插值，长路线按总长自适应采样。
        total = sum(math.dist(loc[i], loc[(i + 1) % n]) for i in range(segs))
        step = max(step, total / 50000)
        for i in range(segs):
            if closed:
                p0, p1, p2, p3 = loc[(i - 1) % n], loc[i], loc[(i + 1) % n], loc[(i + 2) % n]
            else:
                p0 = loc[i - 1] if i > 0 else loc[i]
                p1, p2 = loc[i], loc[i + 1]
                p3 = loc[i + 2] if i + 2 < n else loc[i + 1]
            dense.extend(_catmull_rom_segment(p0, p1, p2, p3, step))
        if closed:
            dense.append(dense[0])
        else:
            dense.append(loc[-1])
    return _from_local(dense, lat0, lng0, m_lat, m_lng)


def simplify(points: list[tuple[float, float]], tol: float = 1.5) -> list[tuple[float, float]]:
    """Ramer-Douglas-Peucker：把导入的密集轨迹压成可拖拽的控制点。"""
    if len(points) < 3:
        return list(points)
    lat0, lng0, m_lat, m_lng = _local_frame(points)
    loc = _to_local(points, lat0, lng0, m_lat, m_lng)

    def rdp(seg):
        if len(seg) < 3:
            return seg[:1] + seg[-1:]
        ax, ay = seg[0]
        bx, by = seg[-1]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy) or 1e-9
        best, idx = -1.0, -1
        for i in range(1, len(seg) - 1):
            px, py = seg[i]
            d = abs(dx * (py - ay) - dy * (px - ax)) / norm
            if d > best:
                best, idx = d, i
        if best <= tol:
            return [seg[0], seg[-1]]
        left = rdp(seg[: idx + 1])
        right = rdp(seg[idx:])
        return left[:-1] + right

    closed = math.hypot(loc[0][0] - loc[-1][0], loc[0][1] - loc[-1][1]) < 3.0
    body = loc[:-1] if closed else loc
    if closed:
        # 闭合：取离起点最远的点把环切成两条开链，避免首尾重合导致退化
        far = max(range(len(body)), key=lambda i: math.hypot(body[i][0] - body[0][0], body[i][1] - body[0][1]))
        keep = rdp(body[: far + 1])[:-1] + rdp(body[far:] + [body[0]])[:-1]
    else:
        keep = rdp(body)
    return _from_local(keep, lat0, lng0, m_lat, m_lng)


# ---------------------------------------------------------------- 标准跑道


def track_oval(center: tuple[float, float], bearing: float, track_len: float = 400.0,
               lane_offset: float = 1.2, n_points: int = 24) -> list[tuple[float, float]]:
    """生成一条标准跑道的中线控制点。

    track_len  跑道一圈长度（400 / 300 / 250）
    bearing    直道方向（罗盘方位角，度）
    lane_offset 相对内圈向外偏移的米数（1.2 ≈ 第 1、2 道之间）
    """
    l_over_r = 4.58632 + 2 * math.pi
    a_over_r = 42.195 / 36.80
    r_in = track_len / l_over_r
    half = a_over_r * r_in          # 半条直道
    r = r_in + lane_offset
    per = 4 * half + 2 * math.pi * r
    pts_local = []
    for i in range(n_points):
        s = per * i / n_points
        if s < 2 * half:
            e, n = r, -half + s
        elif s < 2 * half + math.pi * r:
            k = (s - 2 * half) / r
            e, n = r * math.cos(k), half + r * math.sin(k)
        elif s < 4 * half + math.pi * r:
            e, n = -r, half - (s - 2 * half - math.pi * r)
        else:
            k = math.pi + (s - 4 * half - math.pi * r) / r
            e, n = r * math.cos(k), -half + r * math.sin(k)
        pts_local.append((e, n))
    b = math.radians(bearing)
    ue, un = math.sin(b), math.cos(b)
    ve, vn = un, -ue
    m_lat, m_lng = geo.meters_per_degree(center[0])
    out = []
    for e, n in pts_local:
        de = e * ve + n * ue
        dn = e * vn + n * un
        out.append((center[0] + dn / m_lat, center[1] + de / m_lng))
    return out


# ---------------------------------------------------------------- 路线对象


@dataclass
class Route:
    id: str
    name: str
    kind: str = "custom"           # preset / custom
    crs: str = "wgs84"
    closed: bool = True
    control: list[tuple[float, float]] = field(default_factory=list)
    generator: dict | None = None
    path: Path | None = None
    updated: float = 0.0

    _dense: list[tuple[float, float]] | None = field(default=None, repr=False, compare=False)

    def dense(self) -> list[tuple[float, float]]:
        """WGS-84 加密轨迹（带缓存）。"""
        if self._dense is None:
            pts = densify(self.control, self.closed, 1.0)
            if self.crs != "wgs84":
                pts = [geo.to_wgs84(a, b, self.crs) for a, b in pts]
            self._dense = pts
        return self._dense

    @property
    def length(self) -> float:
        d = geo.path_length(self.dense())
        if not self.closed:
            return d
        # 闭合路线：首尾已在 densify 里接上
        return d

    def summary(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "crs": self.crs,
            "closed": self.closed,
            "points": len(self.control),
            "length": round(self.length, 1),
            "center": [round(sum(p[0] for p in self.control) / max(1, len(self.control)), 6),
                       round(sum(p[1] for p in self.control) / max(1, len(self.control)), 6)],
            "updated": self.updated,
        }

    def to_dict(self) -> dict:
        d = self.summary()
        d["control"] = [[round(a, 7), round(b, 7)] for a, b in self.control]
        d["generator"] = self.generator
        return d


# ---------------------------------------------------------------- 解析 / 导出


def parse_kml(text: str) -> list[tuple[float, float]]:
    blocks = re.findall(r"<coordinates>(.*?)</coordinates>", text, re.S | re.I)
    best: list[tuple[float, float]] = []
    for block in blocks:
        pts = []
        for tok in block.split():
            parts = tok.split(",")
            if len(parts) < 2:
                continue
            try:
                lng, lat = float(parts[0]), float(parts[1])
            except ValueError:
                continue
            pts.append((lat, lng))
        if len(pts) > len(best):
            best = pts
    if not best:
        raise ValueError("KML 里没有找到 <coordinates>")
    return best


def parse_gpx(text: str) -> list[tuple[float, float]]:
    pts = []
    for m in re.finditer(r"<(?:trkpt|rtept|wpt)\b([^>]*)>", text, re.I):
        attrs = dict(re.findall(r'(\w+)\s*=\s*"([^"]*)"', m.group(1)))
        if "lat" in attrs and "lon" in attrs:
            pts.append((float(attrs["lat"]), float(attrs["lon"])))
    if not pts:
        raise ValueError("GPX 里没有找到轨迹点")
    return pts


def parse_legacy_txt(text: str) -> list[tuple[float, float]]:
    """iOSRealRun 的旧格式：{"lng":"116.36","lat":"39.96"},{"lng":...}"""
    pts = []
    for obj in re.findall(r"\{[^{}]*\}", text):
        try:
            d = json.loads(obj)
            pts.append((float(d["lat"]), float(d["lng"])))
        except (ValueError, KeyError, TypeError):
            continue
    if pts:
        return pts
    # 退一步：每行 "lat,lng"
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p for p in re.split(r"[,\s]+", line) if p]
        if len(parts) >= 2:
            try:
                pts.append((float(parts[0]), float(parts[1])))
            except ValueError:
                continue
    if not pts:
        raise ValueError("TXT 里没有找到坐标")
    return pts


def parse_json(text: str) -> list[tuple[float, float]]:
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("control") or data.get("points") or data.get("coordinates") or []
    if not isinstance(data, list):
        raise ValueError("JSON 需要坐标数组")
    pts = []
    for item in data:
        try:
            if isinstance(item, dict):
                pts.append((float(item["lat"]), float(item["lng"])))
            elif isinstance(item, list) and len(item) >= 2:
                pts.append((float(item[0]), float(item[1])))
            else:
                raise ValueError("JSON 中有无效坐标")
        except (KeyError, TypeError, OverflowError) as exc:
            raise ValueError("JSON 中有无效坐标") from exc
    if not pts:
        raise ValueError("JSON 里没有找到坐标")
    return pts


def parse_any(filename: str, text: str) -> list[tuple[float, float]]:
    ext = Path(filename).suffix.lower()
    if ext in (".kml", ".kmz"):
        return parse_kml(text)
    if ext == ".gpx":
        return parse_gpx(text)
    if ext == ".json":
        return parse_json(text)
    if ext == ".txt":
        return parse_legacy_txt(text)
    for fn in (parse_kml, parse_gpx, parse_json, parse_legacy_txt):
        try:
            return fn(text)
        except Exception:
            continue
    raise ValueError("无法识别这个文件格式")


def to_kml(route: Route) -> str:
    pts = route.dense()
    coords = " ".join(f"{lng:.7f},{lat:.7f},0" for lat, lng in pts)
    name = escape(route.name)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<kml xmlns="http://www.opengis.net/kml/2.2">\n<Document>\n'
        f"\t<name>{name}</name>\n"
        '\t<Style id="track"><LineStyle><color>ff2dc0fb</color><width>5</width></LineStyle></Style>\n'
        "\t<Placemark>\n"
        f"\t\t<name>{name}</name>\n\t\t<styleUrl>#track</styleUrl>\n"
        "\t\t<LineString>\n\t\t\t<tessellate>1</tessellate>\n"
        "\t\t\t<altitudeMode>clampToGround</altitudeMode>\n"
        f"\t\t\t<coordinates>{coords}</coordinates>\n"
        "\t\t</LineString>\n\t</Placemark>\n</Document>\n</kml>\n"
    )


# ---------------------------------------------------------------- 路线库


def slugify(name: str) -> str:
    norm = unicodedata.normalize("NFKC", name).strip()
    slug = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", norm).strip("-")
    slug = slug[:64] or f"route-{int(time.time())}"
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", slug):
        slug = "route-" + slug
    return slug


class RouteStore:
    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    # -- 读写 ---------------------------------------------------------------
    def _load(self, path: Path) -> Route:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        control = [(float(a), float(b)) for a, b in data.get("control", [])]
        validate_points(control)
        return Route(
            id=path.stem,
            name=data.get("name") or path.stem,
            kind=data.get("kind") or "custom",
            crs=geo.normalize_crs(data.get("crs")),
            closed=bool(data.get("closed", True)),
            control=control,
            generator=data.get("generator"),
            path=path,
            updated=float(data.get("updated") or path.stat().st_mtime),
        )

    def list(self) -> list[Route]:
        routes = []
        for p in sorted(self.dir.glob("*.json")):
            try:
                routes.append(self._load(p))
            except Exception:
                continue
        routes.sort(key=lambda r: (r.kind != "preset", r.name))
        return routes

    def get(self, route_id: str) -> Route:
        for r in self.list():
            if r.id == route_id:
                return r
        raise KeyError(f"路线不存在: {route_id}")

    def save(self, route: Route) -> Route:
        route.control = [(round(a, 7), round(b, 7)) for a, b in route.control]
        validate_points(route.control)
        route.id = route.id or slugify(route.name)
        path = self.dir / f"{route.id}.json"
        if path.parent != self.dir:
            raise ValueError("路线编号无效")
        route.path = path
        route.updated = time.time()
        route._dense = None
        payload = {
            "id": route.id,
            "name": route.name,
            "kind": route.kind,
            "crs": route.crs,
            "closed": route.closed,
            "control": [[round(a, 7), round(b, 7)] for a, b in route.control],
            "generator": route.generator,
            "updated": route.updated,
        }
        with tempfile.NamedTemporaryFile(dir=self.dir, delete=False) as f:
            tmp = Path(f.name)
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return route

    def delete(self, route_id: str) -> None:
        route = self.get(route_id)
        if route.kind == "preset":
            raise ValueError("预设路线不能删除（可以拖拽修改后保存）")
        if route.path and route.path.exists():
            route.path.unlink()

    # -- 新建 ---------------------------------------------------------------
    def create(self, name: str, control: Iterable[tuple[float, float]], closed: bool = True,
               crs: str = "wgs84", kind: str = "custom", route_id: str | None = None) -> Route:
        base = route_id or slugify(name)
        route_id = base
        suffix = 2
        while (self.dir / f"{route_id}.json").exists():
            route_id = f"{base}-{suffix}"
            suffix += 1
        route = Route(
            id=route_id,
            name=name,
            kind=kind,
            crs=crs,
            closed=closed,
            control=[(float(a), float(b)) for a, b in control],
        )
        return self.save(route)

    def import_file(self, filename: str, data: bytes, crs: str = "wgs84", name: str | None = None) -> Route:
        text = data.decode("utf-8-sig", errors="ignore")
        pts = parse_any(filename, text)
        validate_points(pts)
        if Path(filename).suffix.lower() == ".json":
            obj = json.loads(text)
            if isinstance(obj, dict) and "control" in obj:
                return self.create(name or str(obj.get("name") or Path(filename).stem),
                                   [geo.to_wgs84(a, b, crs) for a, b in pts],
                                   closed=bool(obj.get("closed", True)))
        wgs = [geo.to_wgs84(a, b, crs) for a, b in pts]
        closed = len(wgs) > 3 and geo.haversine(wgs[0][0], wgs[0][1], wgs[-1][0], wgs[-1][1]) < 6.0
        if closed:
            wgs = wgs[:-1]
        control = simplify(wgs, tol=1.5)
        return self.create(name or Path(filename).stem, control, closed=closed, crs="wgs84")

    def reset_preset(self, route_id: str) -> Route:
        route = self.get(route_id)
        gen = route.generator or {}
        if gen.get("type") != "track400":
            raise ValueError("这条路线没有内置生成器，无法恢复默认")
        route.control = track_oval(
            tuple(gen["center"]), float(gen.get("bearing", 0.0)),
            float(gen.get("track_len", 400.0)), float(gen.get("lane_offset", 1.2)),
            int(gen.get("n_points", 24)),
        )
        route.closed = True
        return self.save(route)
