"""iOS 设备检测（usbmux / lockdown）。"""
from __future__ import annotations

import re
from contextlib import suppress
from typing import Any


def _version_tuple(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:3]) or (0,)


def detect_device() -> dict[str, Any]:
    try:
        from pymobiledevice3.lockdown import create_using_usbmux
        from pymobiledevice3.exceptions import NoDeviceConnectedError
    except Exception as exc:  # 依赖没装
        return {"connected": False, "error": f"pymobiledevice3 不可用：{exc}"}

    try:
        lockdown = create_using_usbmux()
    except NoDeviceConnectedError:
        return {"connected": False, "error": "没有检测到 iPhone/iPad，请插好数据线并点「信任」"}
    except Exception as exc:
        return {"connected": False, "error": f"连接设备失败：{exc}"}

    values = getattr(lockdown, "all_values", {}) or {}
    version = str(values.get("ProductVersion") or "")
    try:
        dev_mode = bool(lockdown.developer_mode_status)
    except Exception:
        dev_mode = False

    with suppress(Exception):
        lockdown.close()
    # PasswordProtected 表示设置了锁屏密码，无法用于判断当前是否锁屏。
    major = _version_tuple(version)[0]
    problems = []
    if major and major < 17:
        problems.append(f"系统版本 {version} 过低，仅支持 iOS 17 及以上")
    if not dev_mode:
        problems.append("未开启开发者模式（设置 → 隐私与安全性 → 开发者模式，开启后需重启）")

    return {
        "connected": True,
        "platform": "ios",
        "name": values.get("DeviceName") or "iPhone",
        "udid": values.get("UniqueDeviceID"),
        "version": version,
        "developer_mode": dev_mode,
        "locked": None,
        "ready": not problems,
        "problems": problems,
    }
