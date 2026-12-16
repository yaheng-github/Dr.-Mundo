"""沿路线行走：按里程插值 + 横向低频抖动。

与原 iOSRealRun 的 randLoc 相比，这里不再把路线整体朝中心缩放，
而是沿"垂直于前进方向"叠加一条平滑的低频噪声（周期几十米），
形状不变、像真人跑出来的 GPS 漂移。
"""
from __future__ import annotations

import bisect
import math
import random
from dataclasses import dataclass

from . import geo


@dataclass
class Sample:
    lat: float
    lng: float
    heading: float     # 罗盘方位角，度
    lap: int           # 已完成圈数（开放路线按"趟"计）
    progress: float    # 本圈完成比例 0~1


class RouteWalker:
    def __init__(self, points: list[tuple[float, float]], closed: bool = True,
                 jitter_m: float = 0.0, seed: float | None = None):
        if len(points) < 2:
            raise ValueError("路线至少需要两个点")
        self.points = [(float(a), float(b)) for a, b in points]
        self.closed = closed
        self.jitter_m = float(jitter_m)

        segs = list(zip(self.points[:-1], self.points[1:]))
        if closed:
            gap = geo.haversine(*self.points[-1], *self.points[0])
            if gap > 0.5:
                segs.append((self.points[-1], self.points[0]))
        self.seg_start = [s for s, _ in segs]
        self.seg_end = [e for _, e in segs]
        self.seg_len = [max(geo.haversine(*s, *e), 1e-6) for s, e in segs]
        self.cum = [0.0]
        for length in self.seg_len:
            self.cum.append(self.cum[-1] + length)
        self.total = self.cum[-1]

        rng = random.Random(seed if seed is not None else random.random())
        # 横向噪声：三条不同周期的正弦叠加，峰值不超过 jitter_m
        self._waves = [
            (rng.uniform(60, 180), 0.55, rng.uniform(0, math.tau)),
            (rng.uniform(30, 70), 0.30, rng.uniform(0, math.tau)),
            (rng.uniform(12, 28), 0.15, rng.uniform(0, math.tau)),
        ]
        self._phase = rng.uniform(0, 1000.0)

    # ------------------------------------------------------------------
    def _lateral(self, s: float) -> float:
        if self.jitter_m <= 0:
            return 0.0
        acc = 0.0
        for period, weight, phase in self._waves:
            acc += weight * math.sin(math.tau * (s + self._phase) / period + phase)
        return self.jitter_m * acc

    def _locate(self, s: float):
        """把里程 s 映射到 (线段下标, 段内比例, 是否反向)。"""
        if self.closed:
            lap = int(s // self.total)
            r = s - lap * self.total
            reverse = False
        else:
            lap = int(s // self.total)
            r = s - lap * self.total
            reverse = lap % 2 == 1
            if reverse:
                r = self.total - r
        r = min(max(r, 0.0), self.total)
        i = min(bisect.bisect_right(self.cum, r) - 1, len(self.seg_len) - 1)
        t = (r - self.cum[i]) / self.seg_len[i]
        return i, t, reverse, lap, r

    def sample(self, s: float) -> Sample:
        i, t, reverse, lap, r = self._locate(s)
        a, b = self.seg_start[i], self.seg_end[i]
        lat = a[0] + (b[0] - a[0]) * t
        lng = a[1] + (b[1] - a[1]) * t

        m_lat, m_lng = geo.meters_per_degree(lat)
        de = (b[1] - a[1]) * m_lng
        dn = (b[0] - a[0]) * m_lat
        norm = math.hypot(de, dn) or 1e-9
        he, hn = de / norm, dn / norm

        off = self._lateral(s)
        if off:
            lat += (hn * off) / m_lat
            lng += (-he * off) / m_lng

        heading = math.degrees(math.atan2(he, hn)) % 360
        if reverse:
            heading = (heading + 180) % 360
        return Sample(lat=lat, lng=lng, heading=heading, lap=lap, progress=r / self.total if self.total else 0.0)

    def position(self, s: float) -> tuple[float, float]:
        smp = self.sample(s)
        return smp.lat, smp.lng


class SpeedJitter:
    """速度随机扰动：围绕中心速度做平滑起伏，峰值 ±ratio。"""

    def __init__(self, ratio: float = 0.1, seed: float | None = None):
        self.ratio = float(ratio)
        rng = random.Random(seed if seed is not None else random.random())
        self._waves = [
            (rng.uniform(35, 80), 0.5, rng.uniform(0, math.tau)),
            (rng.uniform(12, 30), 0.3, rng.uniform(0, math.tau)),
            (rng.uniform(5, 11), 0.2, rng.uniform(0, math.tau)),
        ]

    def factor(self, t: float) -> float:
        if self.ratio <= 0:
            return 1.0
        acc = 0.0
        for period, weight, phase in self._waves:
            acc += weight * math.sin(math.tau * t / period + phase)
        return 1.0 + self.ratio * acc