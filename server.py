"""FakeRun Hub 入口。

    python server.py                # 正常启动（iOS 需要管理员权限）
    python server.py --dry-run      # 不连设备，只演示界面
"""
from __future__ import annotations

import argparse
import threading
import webbrowser

import uvicorn

from fakerun.config import config, load_config
from fakerun.web import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="FakeRun Hub")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--dry-run", action="store_true", help="不连接设备，仅演示")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    cfg = load_config()
    host = args.host or cfg.get("server.host", "127.0.0.1")
    port = args.port or int(cfg.get("server.port", 8765))
    url = f"http://{host}:{port}"

    app = create_app(dry_run=args.dry_run)
    print(f"\n  FakeRun Hub 已启动：{url}")
    print("  iOS 需要管理员权限；安卓需要手机开启 USB 调试并安装带 PC 控制模式的 App。\n")

    if cfg.get("server.open_browser", True) and not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()