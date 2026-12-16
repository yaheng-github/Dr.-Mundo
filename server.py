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
    from fakerun.launch import Instance
    from fakerun.web import create_app
except ModuleNotFoundError as exc:
    if __name__ != "__main__":
        raise
    sys.exit(f"当前 Python 缺少 {exc.name}（{sys.executable}）。请运行 一键安装.bat，然后双击安装目录中的 启动.bat。")


def open_page(url: str, browser: bool, reuse: bool) -> None:
    status = "已在运行，打开现有页面" if reuse else "已启动，按 Ctrl+C 停止"
    print(f"\n  FakeRun Hub {status}  {url}", flush=True)
    if browser:
        try:
            if webbrowser.open(url):
                return
        except (OSError, webbrowser.Error):
            pass
        print(f"  浏览器未能自动打开，请手动访问 {url}", flush=True)
        if reuse and sys.stdin.isatty():
            input("按回车关闭此窗口…")


def main() -> None:
    parser = argparse.ArgumentParser(description="FakeRun Hub")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true", help="不连接设备，仅演示")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--elevate", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--elevated-child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    cfg = load_config()
    host = args.host or cfg.get("server.host", "127.0.0.1")
    port = args.port if args.port is not None else int(cfg.get("server.port", 8765))
    browser = cfg.get("server.open_browser", True) and not args.no_browser
    instance = Instance(host, port, args.dry_run)

    if sys.platform == "win32" and args.elevate and not args.dry_run:
        import ctypes

        shell = ctypes.windll.shell32
        if not shell.IsUserAnAdmin():
            if args.elevated_child:
                parser.error("未获得管理员权限，请使用预览模式或检查 Windows 权限。")
            running = instance.running_port()
            if running:
                open_page(instance.url(running), browser, True)
                return
            # 由 Windows 直接启动同一个解释器，保留路径和启动参数。
            flags = ["-s"] if sys.flags.no_user_site else []
            params = subprocess.list2cmdline([*flags, "-X", "utf8", str(Path(__file__).resolve()),
                                             *sys.argv[1:], "--elevated-child"])
            shell.ShellExecuteW.restype = ctypes.c_void_p
            result = shell.ShellExecuteW(None, "runas", sys.executable, params, str(Path(__file__).parent), 1)
            if not result or result <= 32:
                parser.error("未获得管理员权限。只想预览时可双击 预览模式.bat。")
            return

    class HubServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                open_page(instance.url(actual_port), browser, False)

    with instance.acquire() as (sock, actual_port):
        if sock is None:
            open_page(instance.url(actual_port), browser, True)
            return
        if port and port != actual_port:
            print(f"端口 {port} 已占用或不可用，已自动改用 {actual_port}。", flush=True)
        app = create_app(dry_run=args.dry_run)
        app.state.instance = instance.id
        server = HubServer(uvicorn.Config(app, host=host, port=actual_port, log_level="warning",
                                          timeout_graceful_shutdown=3))
        server.run(sockets=[sock])
        if not server.started:
            raise RuntimeError("网页服务未完成启动，请检查上方日志。")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (Exception, SystemExit) as exc:
        if isinstance(exc, SystemExit) and not exc.code:
            raise
        if "--elevated-child" in sys.argv and sys.stdin.isatty():
            import traceback
            traceback.print_exc()
            input("启动失败，按回车关闭此窗口…")
        raise
