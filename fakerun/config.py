"""配置：config.yaml 与默认值深度合并。"""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict[str, Any] = {
    "server": {"host": "127.0.0.1", "port": 8765, "open_browser": True},
    # 界面上只暴露"中心速度"，其余随机扰动参数都在这里调
    "run": {
        "speed": 3.0,            # 中心速度 m/s（约 5'33"/km）
        "dt": {"ios": 0.25, "android": 0.5},  # 定位刷新间隔 s
        "jitter_m": 1.2,         # 位置随机扰动幅度 m（沿法线方向的平滑噪声，0 = 关闭）
        "speed_noise": 0.10,     # 速度随机扰动比例（±10%，平滑起伏）
        "accuracy_m": 5.0,       # 上报给安卓的定位精度
        "altitude": 45.0,        # 上报给安卓的海拔
    },
    "paths": {"routes": "routes", "web": "web", "tools": "tools"},
    "adb": "adb",
    "android": {"observe_fused": True},
    "node": "node",
    "ios": {"tunnel_timeout": 45},
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else ROOT / "config.yaml"
        self.data = copy.deepcopy(DEFAULTS)
        if self.path.exists():
            import yaml

            with open(self.path, "r", encoding="utf-8") as f:
                self.data = _merge(DEFAULTS, yaml.safe_load(f) or {})

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def resolve(self, dotted: str, default: str = "") -> Path:
        value = self.get(dotted, default) or default
        p = Path(value)
        return p if p.is_absolute() else (ROOT / p)

    def dt_for(self, platform: str) -> float:
        dt = self.get("run.dt", {}) or {}
        try:
            return float(dt.get(platform, 0.4))
        except (TypeError, ValueError):
            return 0.4


_config: Config | None = None


def load_config(path: Path | None = None) -> Config:
    global _config
    _config = Config(path)
    return _config


def config() -> Config:
    global _config
    if _config is None:
        _config = Config()
    return _config


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")
