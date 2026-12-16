"""定位驱动：iOS（隧道 + DVT）与 Android（adb 广播）统一成同一套接口。

    driver.connect()                      建立连接，返回设备信息
    driver.set_location(lat, lng, ...)    注入一个定位点
    driver.clear()                        恢复真实定位
    driver.close()                        释放资源

Android 走 dlut-FakeRun 已有的 LocationMockService：
电脑用 `adb shell am broadcast` 把点位发给它，它再写进系统的测试定位提供者。
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import threading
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
    """通过 adb 驱动手机上的 dlut-FakeRun。

    电脑用 m start-foreground-service 拉起 App 里的 LocationMockService，
    再用 m broadcast 把点位逐个发过去（App 原本就监听这个广播）。
    需要手机上装的是把该服务导出（exported）后的版本，见 android/ 目录。
    """

    name = "android"
    PKG = "com.langqi.fakegps"
    ACTION_LOCATION = "com.langqi.fakegps.MOCK_LOCATION"
    SERVICE = "com.langqi.fakegps/.LocationMockService"

    def __init__(self, cfg):
        super().__init__(cfg)
        self.adb = resolve_adb(cfg)
        self.serial: str | None = None
        self._shell: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._sent = 0
        self._acked = 0
        self._started_service = False
        self._last_ack = 0.0
        self._tail: list[str] = []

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
            raise DriverError(f"adb 命令超时：{' '.join(args)}") from exc
        output = (res.stdout or "") + (res.stderr or "")
        # Android 的 am stopservice 在部分系统上成功时也返回非零状态。
        stopped = (args[-1] == f"am stopservice -n {self.SERVICE}" and
                   any(line.strip() in ("Service stopped", "Service not stopped: was not running.")
                       for line in output.splitlines()))
        if res.returncode and not stopped:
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
        installed = self.PKG in self._shell_cmd(f"pm list packages {self.PKG}")
        appops = self._shell_cmd(f"appops get {self.PKG} android:mock_location").strip().lower() if installed else ""

        problems = []
        if not installed:
            problems.append("未安装 FakeGPS，请连接手机后重新运行一键安装，或安装 dist/fakegps-debug.apk")
        if installed and "allow" not in appops:
            problems.append("未把 App 设为模拟位置应用（开发者选项 → 选择模拟位置信息应用）")

        return {
            "connected": True,
            "platform": "android",
            "name": model or "Android",
            "serial": serial,
            "version": version,
            "installed": installed,
            "mock_location": appops,
            "ready": installed and "allow" in appops,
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

        out = self._shell_cmd(f"am start-foreground-service -n {self.SERVICE}")
        if any(k in out for k in ("Error", "SecurityException", "Permission Denial", "not exported")):
            raise DriverError("无法启动手机的模拟定位服务：手机上装的是旧版 App，需要重新编译安装 android/ 工程")
        self._started_service = True
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        self._shell = subprocess.Popen(
            [self.adb, "-s", self.serial, "shell"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1, **kwargs,
        )
        self._reader = threading.Thread(target=self._drain, daemon=True)
        self._reader.start()
        await asyncio.sleep(1.2)   # 等服务起来并注册好广播接收器
        running = self._shell_cmd(f"dumpsys activity services {self.PKG}")
        if "LocationMockService" not in running:
            raise DriverError("模拟定位服务没有起来（请确认 App 已获得定位权限，并被设为模拟位置应用）")
        self._last_ack = time.monotonic()
        return info

    def _drain(self) -> None:
        proc = self._shell
        if proc is None or proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                self._tail.append(line)
                del self._tail[:-20]
                if "Broadcast completed:" in line:
                    self._acked += 1
                    self._last_ack = time.monotonic()
        except Exception:
            pass

    def set_location(self, lat: float, lng: float, *, speed: float = 0.0, bearing: float = 0.0,
                     accuracy: float = 5.0, altitude: float = 0.0) -> None:
        if self._shell is None or self._shell.stdin is None:
            raise DriverError("Android 驱动未连接")
        if self._shell.poll() is not None:
            raise DriverError("adb 连接已断开，请检查数据线和手机授权")
        if self._sent - self._acked > 3:
            if time.monotonic() - self._last_ack > 10:
                raise DriverError("安卓设备长时间未响应，请检查连接")
            return  # 手机端处理不过来：丢掉这一帧，避免越积越滞后
        cmd = (
            f"am broadcast -p {self.PKG} -a {self.ACTION_LOCATION} "
            f"--es lat {lat:.7f} --es lng {lng:.7f} --es alt {altitude:.1f} "
            f"--es bea {bearing:.1f} --es speed {speed:.2f} --es acc {accuracy:.1f}\n"
        )
        try:
            self._shell.stdin.write(cmd)
            self._shell.stdin.flush()
        except Exception as exc:
            raise DriverError(f"adb 写入失败：{exc}") from exc
        self._sent += 1

    def clear(self) -> None:
        if self._started_service:
            self._shell_cmd(f"am stopservice -n {self.SERVICE}")
            self._started_service = False

    def close(self) -> None:
        proc = self._shell
        self._shell = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        if self._reader:
            self._reader.join(timeout=2)
        if proc.stdout:
            proc.stdout.close()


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
