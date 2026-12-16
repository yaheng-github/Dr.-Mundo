"""定位驱动：iOS（隧道 + DVT）与 Android（adb 广播）统一成同一套接口。

    driver.connect()                      建立连接，返回设备信息
    driver.set_location(lat, lng, ...)    注入一个定位点
    driver.clear()                        恢复真实定位
    driver.close()                        释放资源

Android 每次写入都需要收到当前会话的确认。
"""
from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from typing import Any

from . import device as ios_device
from .config import ROOT
from .tunnel import TunnelError, TunnelManager


def resolve_adb(cfg) -> str:
    """配置的自定义路径优先，默认使用随安装包提供的版本。"""
    adb = str(cfg.get("adb", "adb") or "adb")
    if os.path.isabs(adb) and os.path.exists(adb):
        return adb
    # 相对路径按安装目录解析（安装向导会写 adb: tools/platform-tools/adb.exe）
    if not os.path.isabs(adb) and (ROOT / adb).exists():
        return str(ROOT / adb)
    name = "adb.exe" if sys.platform == "win32" else "adb"
    local = ROOT / "tools" / "platform-tools" / name
    if adb not in ("adb", "adb.exe") and shutil.which(adb):
        return shutil.which(adb)
    return str(local) if local.is_file() else (shutil.which("adb") or adb)


class DriverError(Exception):
    pass


class BaseDriver:
    name = "base"

    def __init__(self, cfg):
        self.cfg = cfg

    async def connect(self) -> dict[str, Any]:
        raise NotImplementedError

    def set_location(self, lat: float, lng: float, *, speed: float = 0.0, bearing: float = 0.0,
                     accuracy: float = 5.0, altitude: float = 0.0) -> None:
        raise NotImplementedError

    def clear(self) -> None:
        pass

    def close(self) -> None:
        pass

    async def aclose(self) -> None:
        self.close()


# ------------------------------------------------------------------ iOS


class IosDriver(BaseDriver):
    name = "ios"

    def __init__(self, cfg):
        super().__init__(cfg)
        self._tunnel: TunnelManager | None = None
        self._rsd = None
        self._dvt = None
        self._sim = None

    async def connect(self) -> dict[str, Any]:
        info = await asyncio.to_thread(ios_device.detect_device)
        if not info.get("connected"):
            raise DriverError(info.get("error") or "没有检测到 iOS 设备")
        if not info.get("ready"):
            raise DriverError("；".join(info.get("problems") or ["设备未就绪"]))

        timeout = float(self.cfg.get("ios.tunnel_timeout", 45))
        self._tunnel = TunnelManager(timeout=timeout)
        try:
            address, port = await asyncio.to_thread(self._tunnel.start)
        except TunnelError as exc:
            raise DriverError(str(exc)) from exc

        from pymobiledevice3.remote.remote_service_discovery import RemoteServiceDiscoveryService
        from pymobiledevice3.services.dvt.dvt_secure_socket_proxy import DvtSecureSocketProxyService
        from pymobiledevice3.services.dvt.instruments.location_simulation import LocationSimulation

        self._rsd = RemoteServiceDiscoveryService((address, port))
        await asyncio.sleep(1.5)
        try:
            await self._rsd.connect()
            self._dvt = DvtSecureSocketProxyService(self._rsd)
            self._dvt.perform_handshake()
            self._sim = LocationSimulation(self._dvt)
        except Exception as exc:
            raise DriverError(f"连接 DVT 失败：{exc}") from exc
        return info

    def set_location(self, lat: float, lng: float, **_: Any) -> None:
        if self._sim is None:
            raise DriverError("iOS 驱动未连接")
        self._sim.set(lat, lng)

    def clear(self) -> None:
        if self._sim is not None:
            self._sim.clear()

    async def aclose(self) -> None:
        try:
            if self._dvt is not None:
                self._dvt.close()
        finally:
            try:
                if self._rsd is not None:
                    await self._rsd.close()
            finally:
                if self._tunnel is not None:
                    self._tunnel.stop()
                self._sim = self._dvt = self._rsd = self._tunnel = None


# ------------------------------------------------------------------ Android


class AndroidDriver(BaseDriver):
    """一次连接拥有一个会话，定位点收到手机确认后才计入统计。"""

    name = "android"
    PKG = "com.langqi.fakegps"
    ACTION = "com.langqi.fakegps.PC_COMMAND"
    SERVICE = "com.langqi.fakegps/.LocationMockService"
    MIN_VERSION = 2
    ERRORS = {
        0: "未收到手机定位服务的确认，服务可能已经停止，请检查手机上的 FakeGPS",
        400: "手机拒绝了无效定位参数，请检查路线和配置",
        403: "手机拒绝定位请求，请检查 FakeGPS 的位置权限和模拟位置应用设置",
        409: "另一电脑会话正在控制此设备，请先停止原会话",
        500: "手机测试定位不可用，请检查系统定位开关及服务权限",
        501: "手机 GPS 测试定位写入失败，已停止本次运行",
        502: "手机网络测试定位写入失败，已停止本次运行",
        503: "手机未能清理测试定位，请检查 FakeGPS 和系统定位状态",
        504: "GPS 写入后未读回同一定位点，请检查精确位置权限和系统定位开关",
        505: "网络定位写入后未读回同一定位点，请检查精确位置权限和系统定位开关",
        506: "两次更新之间，系统返回的 GPS 定位点发生变化或已不可读，已停止",
        507: "两次更新之间，系统返回的网络定位点发生变化或已不可读，已停止",
        508: "设备没有提供 GPS 定位服务，未启动测试",
        509: "仅有 GPS 定位的设备需要配套的新版电脑端",
    }

    def __init__(self, cfg):
        super().__init__(cfg)
        self.adb = resolve_adb(cfg)
        self.serial: str | None = None
        self.session = secrets.token_hex(16)
        self._started_service = False
        self.confirmed_points = 0
        self.fusion: dict[str, Any] | None = None

    # -- adb 小工具 --------------------------------------------------------
    def _run(self, *args: str, timeout: float = 20.0) -> str:
        cmd = [self.adb, *args]
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                                 encoding="utf-8", errors="replace", **kwargs)
        except OSError as exc:
            raise DriverError(f"无法运行 adb（{self.adb}），请检查 Android Platform Tools 或 config.yaml：{exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise DriverError("adb 命令超时，请检查 USB 连接和手机授权") from None
        output = (res.stdout or "") + (res.stderr or "")
        if res.returncode:
            if any(self.session in arg for arg in args):
                # adb 可能回显完整命令，避免把会话和坐标带入日志。
                raise DriverError("adb 控制命令失败，请检查 USB 连接、手机授权和配套 APK")
            raise DriverError(f"adb 命令失败：{output.strip()}")
        return output

    def _shell_cmd(self, command: str) -> str:
        return self._run("-s", self.serial, "shell", command)

    @staticmethod
    def _parse_devices(text: str) -> list[str]:
        out = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("List of devices"):
                continue
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                out.append(parts[0])
        return out

    def probe(self) -> dict[str, Any]:
        """只读探测：给界面上"检测设备"用。"""
        try:
            return self._probe()
        except DriverError as exc:
            return {"connected": False, "platform": "android", "error": str(exc)}

    def _probe(self) -> dict[str, Any]:
        text = self._run("devices")
        serials = self._parse_devices(text)
        if not serials:
            return {"connected": False, "platform": "android",
                    "error": "没有检测到安卓设备（请插好 USB、打开 USB 调试并授权）"}
        if len(serials) > 1:
            raise DriverError("同时检测到多台安卓设备，请只保留要使用的一台再试")
        serial = serials[0]
        self.serial = serial
        model = self._shell_cmd("getprop ro.product.model").strip()
        version = self._shell_cmd("getprop ro.build.version.release").strip()
        installed = f"package:{self.PKG}" in self._shell_cmd(f"pm list packages {self.PKG}").splitlines()
        appops = ""
        version_code = None
        apk_version = None
        problems = []
        if not installed:
            problems.append("未安装 FakeGPS，请连接手机后重新运行一键安装，或安装 dist/fakegps-debug.apk")
        else:
            package = self._shell_cmd(f"dumpsys package {self.PKG}")
            match = re.search(r"\bversionCode=(\d+)", package)
            version_code = int(match[1]) if match else None
            name = re.search(r"\bversionName=([0-9.]+)\b", package)
            apk_version = name[1] if name else None
            if version_code is None:
                problems.append("无法确认 FakeGPS 版本，请检查 USB 授权并安装配套 APK")
            elif version_code < self.MIN_VERSION:
                problems.append("手机仍是旧版 FakeGPS，需用新版安装包内的 dist/fakegps-debug.apk 覆盖安装")
            if "android.permission.ACCESS_FINE_LOCATION: granted=false" in package:
                problems.append("请打开 FakeGPS 并授予精确位置权限")
            appops = self._shell_cmd(f"appops get {self.PKG} android:mock_location").strip().lower()
            if not re.search(r"mock_location:\s*allow\b", appops):
                problems.append("未把 App 设为模拟位置应用（开发者选项 → 选择模拟位置信息应用）")

        return {
            "connected": True,
            "platform": "android",
            "name": model or "Android",
            "serial": serial,
            "version": version,
            "installed": installed,
            "mock_location": appops,
            "apk_version_code": version_code,
            "apk_version": apk_version,
            "ready": not problems,
            "problems": problems,
        }

    # -- 生命周期 ----------------------------------------------------------
    async def connect(self) -> dict[str, Any]:
        info = await asyncio.to_thread(self.probe)
        if not info.get("connected"):
            raise DriverError(info.get("error") or "没有检测到安卓设备")
        blocking = info.get("problems", [])
        if blocking:
            raise DriverError("；".join(blocking))

        await asyncio.to_thread(self._begin_session)
        return info

    def _begin_session(self):
        out = self._shell_cmd(f"am start-foreground-service -n {self.SERVICE} --es session {self.session}")
        if any(key in out for key in ("Error", "SecurityException", "Permission Denial", "not exported")):
            raise DriverError("无法启动 FakeGPS，请检查手机权限并安装配套 APK")
        timeout_ms = max(12000, int(self.cfg.dt_for("android") * 2500))
        try:
            for attempt in range(8):
                observe = "true" if self.cfg.get("android.observe_fused", True) else "false"
                code = self._command("hello", f"--ei timeout {timeout_ms} --ez observe_fused {observe} "
                                              "--ez extended_stats true")
                if code or attempt == 7:
                    break
                time.sleep(0.25)  # 等待服务注册接收器
        except DriverError:
            # 握手的回复丢失时，服务可能已接管定位。只尝试释放本会话。
            try:
                self._command("stop")
            except DriverError:
                pass  # 手机端还会在超时后自行清理
            raise
        self._require(code, 201)
        self._started_service = True

    def _command(self, op: str, extras: str = "") -> int:
        command = (f"am broadcast -p {self.PKG} -a {self.ACTION} "
                   f"--es session {self.session} --es op {op} {extras}")
        response = self._run("-s", self.serial, "shell", command, timeout=5.0)
        result = re.search(r"Broadcast completed:\s*result=(-?\d+)", response)
        if not result:
            raise DriverError("手机未返回有效的服务响应，请检查 USB 连接和配套 APK")
        code = int(result[1])
        if op == "point":
            # v1.0.3 only acknowledges the two writes. Never reuse an older sample.
            self.fusion = self._fusion_stats(response) if code == 200 else None
        return code

    @staticmethod
    def _fusion_stats(response: str) -> dict[str, Any] | None:
        match = re.search(
            r'\bdata="fr([12]):(listening|unsupported|denied|unavailable|passive):'
            r'(\d{1,10}):(\d{1,10}):(-[12]|\d{1,15}):(-1|\d{1,15})'
            r'(?::(\d{1,10}):(-1|\d{1,10}):(gps|both))?"', response)
        if not match:
            return None
        fixes, matches, cache_ms, fix_age_ms = map(int, match.groups()[2:6])
        if matches > fixes or (fixes > 0) != (fix_age_ms >= 0):
            return None
        if (match[1] == "2") != (match[7] is not None) or (match[2] != "listening" and fixes):
            return None
        data = {"state": match[2], "fixes": fixes, "matches": matches,
                "cache_ms": cache_ms, "fix_age_ms": fix_age_ms}
        if match[1] == "2":
            marked, cm = int(match[7]), int(match[8])
            if marked > matches or (cm >= 0 and matches < 2):
                return None
            data.update(marked_matches=marked, displacement_m=None if cm < 0 else cm / 100,
                        gps_only=match[9] == "gps")
        return data

    @classmethod
    def _require(cls, code: int, expected: int):
        if code != expected:
            raise DriverError(cls.ERRORS.get(code, f"手机响应异常（{code}），请检查 FakeGPS 版本"))

    def set_location(self, lat: float, lng: float, *, speed: float = 0.0, bearing: float = 0.0,
                     accuracy: float = 5.0, altitude: float = 0.0) -> None:
        if not self._started_service:
            raise DriverError("Android 驱动未连接")
        code = self._command("point", (
            f"--es lat {lat:.7f} --es lng {lng:.7f} --es alt {altitude:.1f} "
            f"--es bea {bearing:.1f} --es speed {speed:.2f} --es acc {accuracy:.1f}"
        ))
        self._require(code, 200)
        self.confirmed_points += 1

    def clear(self) -> None:
        if not self._started_service:
            return
        self._started_service = False
        self._require(self._command("stop"), 204)


# ------------------------------------------------------------------ 空跑


class DryDriver(BaseDriver):
    """不连设备，只算轨迹 —— 用来调试界面。"""

    name = "dry"

    async def connect(self) -> dict[str, Any]:
        return {"connected": True, "platform": "dry", "name": "模拟模式（未连接设备）", "ready": True}

    def set_location(self, lat: float, lng: float, **_: Any) -> None:
        return None


def make_driver(platform: str, cfg, dry_run: bool = False) -> BaseDriver:
    if dry_run:
        return DryDriver(cfg)
    if platform == "ios":
        return IosDriver(cfg)
    if platform == "android":
        return AndroidDriver(cfg)
    raise DriverError(f"未知平台：{platform}")
