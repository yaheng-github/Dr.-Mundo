"""坐标与测距工具。

国内地图坐标系：
    WGS-84  GPS 原始坐标（iOS / Android 模拟定位、Google Earth、KML、GPX）
    GCJ-02  高德 / 腾讯（加密偏移）
    BD-09   百度（再加密一次，iOSRealRun 的旧路线文件就是这个）

引擎内部统一用 WGS-84，路线入库时记录自己的坐标系，发给设备前再转换。
"""
from __future__ import annotations

import math
from typing import Iterable

EARTH_R = 6371008.8
X_PI = math.pi * 3000.0 / 180.0
_A = 6378245.0            # 克拉索夫斯基椭球长半轴
_EE = 0.00669342162296594323

CRS_ALIASES = {
    "wgs84": "wgs84", "wgs-84": "wgs84", "wgs": "wgs84", "gps": "wgs84",
    "gcj02": "gcj02", "gcj-02": "gcj02", "amap": "gcj02", "gaode": "gcj02",
    "bd09": "bd09", "bd-09": "bd09", "bd09ll": "bd09", "baidu": "bd09",
}


def normalize_crs(crs: str | None) -> str:
    key = (crs or "wgs84").strip().lower().replace("_", "").replace(" ", "")
    if key not in CRS_ALIASES:
        raise ValueError(f"未知坐标系: {crs}（可选 wgs84 / gcj02 / bd09）")
    return CRS_ALIASES[key]


def haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """两点间大圆距离（米）。"""
    la1, la2 = math.radians(lat1), math.radians(lat2)
    dla = la2 - la1
    dlo = math.radians(lng2 - lng1)
    h = math.sin(dla / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin(dlo / 2) ** 2
    return 2 * EARTH_R * math.asin(math.sqrt(h))


def path_length(points: Iterable[tuple[float, float]]) -> float:
    """折线长度（米）。points 为 (lat, lng) 序列。"""
    total = 0.0
    prev = None
    for p in points:
        if prev is not None:
            total += haversine(prev[0], prev[1], p[0], p[1])
        prev = p
    return total


def meters_per_degree(lat: float) -> tuple[float, float]:
    """(纬度 1° 的米数, 经度 1° 的米数)。"""
    r = math.radians(lat)
    m_lat = 111132.92 - 559.82 * math.cos(2 * r) + 1.175 * math.cos(4 * r)
    m_lng = 111320.0 * math.cos(r)
    return m_lat, m_lng


def out_of_china(lat: float, lng: float) -> bool:
    return not (72.004 <= lng <= 137.8347 and 0.8293 <= lat <= 55.8271)


def _transform_lat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lng(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lat: float, lng: float) -> tuple[float, float]:
    if out_of_china(lat, lng):
        return lat, lng
    d_lat = _transform_lat(lng - 105.0, lat - 35.0)
    d_lng = _transform_lng(lng - 105.0, lat - 35.0)
    rad = math.radians(lat)
    magic = 1 - _EE * math.sin(rad) ** 2
    sqrt_magic = math.sqrt(magic)
    d_lng = (d_lng * 180.0) / (_A / sqrt_magic * math.cos(rad) * math.pi)
    d_lat = (d_lat * 180.0) / (_A * (1 - _EE) / (magic * sqrt_magic) * math.pi)
    return lat + d_lat, lng + d_lng


def gcj02_to_wgs84(lat: float, lng: float, iterations: int = 6) -> tuple[float, float]:
    """迭代求逆，精度约 1e-9 度（比一次性近似公式更准）。"""
    if out_of_china(lat, lng):
        return lat, lng
    w_lat, w_lng = lat, lng
    for _ in range(iterations):
        g_lat, g_lng = wgs84_to_gcj02(w_lat, w_lng)
        d_lat, d_lng = g_lat - lat, g_lng - lng
        w_lat -= d_lat
        w_lng -= d_lng
        if abs(d_lat) < 1e-10 and abs(d_lng) < 1e-10:
            break
    return w_lat, w_lng


def bd09_to_gcj02(lat: float, lng: float) -> tuple[float, float]:
    x = lng - 0.0065
    y = lat - 0.006
    z = math.sqrt(x * x + y * y) - 0.00002 * math.sin(y * X_PI)
    theta = math.atan2(y, x) - 0.000003 * math.cos(x * X_PI)
    return z * math.sin(theta), z * math.cos(theta)


def gcj02_to_bd09(lat: float, lng: float) -> tuple[float, float]:
    z = math.sqrt(lng * lng + lat * lat) + 0.00002 * math.sin(lat * X_PI)
    theta = math.atan2(lat, lng) + 0.000003 * math.cos(lng * X_PI)
    return z * math.sin(theta) + 0.006, z * math.cos(theta) + 0.0065


def to_wgs84(lat: float, lng: float, crs: str = "wgs84") -> tuple[float, float]:
    """任意坐标系 -> WGS-84。"""
    crs = normalize_crs(crs)
    if crs == "wgs84":
        return lat, lng
    if crs == "gcj02":
        return gcj02_to_wgs84(lat, lng)
    return gcj02_to_wgs84(*bd09_to_gcj02(lat, lng))


def from_wgs84(lat: float, lng: float, crs: str = "wgs84") -> tuple[float, float]:
    """WGS-84 -> 任意坐标系（导出给高德/百度系工具用）。"""
    crs = normalize_crs(crs)
    if crs == "wgs84":
        return lat, lng
    g_lat, g_lng = wgs84_to_gcj02(lat, lng)
    if crs == "gcj02":
        return g_lat, g_lng
    return gcj02_to_bd09(g_lat, g_lng)