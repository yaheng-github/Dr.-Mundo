"""FakeRun Hub 入口。

    python server.py                # 正常启动（iOS 需要管理员权限）
    python server.py --dry-run      # 不连设备，只演示界面
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import webbrowser
from pathlib import Path

try:
    import uvicorn
    from fakerun.config import load_config
    from fakerun.web import create_app
except ModuleNotFoundError as exc:
    if __name__ != "__main__":
        raise
    sys.exit(f"当前 Python 缺少 {exc.name}（{sys.executable}）。请运行 一键安装.bat，然后双击安装目录中的 启动.bat。")


def main() -> None:
    parser = argparse.ArgumentParser(description="FakeRun Hub")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true", help="不连接设备，仅演示")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--elevate", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if sys.platform == "win32" and args.elevate and not args.dry_run:
        import ctypes

        shell = ctypes.windll.shell32
        if not shell.IsUserAnAdmin():
            # 由 Windows 直接启动同一个解释器，保留路径和启动参数。
            flags = ["-s"] if sys.flags.no_user_site else []
            params = subprocess.list2cmdline([*flags, "-X", "utf8", str(Path(__file__).resolve()), *sys.argv[1:]])
            shell.ShellExecuteW.restype = ctypes.c_void_p
            result = shell.ShellExecuteW(None, "runas", sys.executable, params, str(Path(__file__).parent), 1)
            if not result or result <= 32:
                parser.error("未获得管理员权限。只想预览时可双击 预览模式.bat。")
            return

    cfg = load_config()
    host = args.host or cfg.get("server.host", "127.0.0.1")
    port = args.port or int(cfg.get("server.port", 8765))
    url = f"http://{host}:{port}"

    app = create_app(dry_run=args.dry_run)
    class HubServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                print(f"\n  FakeRun Hub 已启动：{url}，按 Ctrl+C 停止。", flush=True)
                if cfg.get("server.open_browser", True) and not args.no_browser:
                    webbrowser.open(url)

    HubServer(uvicorn.Config(app, host=host, port=port, log_level="warning",
                             timeout_graceful_shutdown=3)).run()


if __name__ == "__main__":
    main()
