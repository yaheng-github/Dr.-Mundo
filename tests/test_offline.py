"""Windows 离线包回归测试。用法：python tests/test_offline.py dist/Dr.-Mundo-v1.0.4-win-x64.zip"""
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile


def check(archive):
    env = os.environ.copy()
    windows = Path(env["SYSTEMROOT"])
    env["PATH"] = os.pathsep.join(map(str, (windows, windows / "System32",
                                            windows / "System32/WindowsPowerShell/v1.0")))
    env["FAKERUN_PYTHON"] = r"X:\invalid\python.exe"

    def run(folder, batch, *args, expected=None):
        # --help 在依赖加载后退出。测试不会拉起管理员窗口、打开浏览器或操作手机。
        p = subprocess.run([str(folder / batch), *args], cwd=folder, env=env, timeout=180,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           encoding="utf-8", errors="replace")
        if p.returncode or (expected and ("--dry-run" not in p.stdout or
                                         f"启动位置 {expected}" not in p.stdout)):
            raise RuntimeError(p.stdout)
        print("通过", batch, expected or "安装")

    with tempfile.TemporaryDirectory() as tmp, ZipFile(archive) as z:
        if any("routes/legacy/" in f or f.lower().endswith(".kml") for f in z.namelist()):
            raise RuntimeError("离线包仍含旧样例")
        target = Path(tmp) / "安装 目录！！！"
        for scenario in ("直接启动", "先安装"):
            folder = Path(tmp) / scenario
            z.extractall(folder)
            root, = folder.iterdir()
            if scenario == "直接启动":
                with ThreadPoolExecutor(max_workers=2) as pool:
                    jobs = [pool.submit(run, root, entry, "--help", expected=root)
                            for entry in ("预览模式.bat", "一键启动.bat")]
                    for job in jobs:
                        job.result()
                if not (root / "runtime/python.exe").is_file():
                    raise RuntimeError("未生成独立运行环境")
            else:
                run(root, "一键安装.bat", "-Target", str(target), "-NoShortcut", "-SkipDevice")
                run(root, "一键启动.bat", "--help", expected=target)
                run(root, "预览模式.bat", "--help", expected=target)
                run(target, "启动.bat", "--help", expected=target)
                if (root / "runtime").exists():
                    raise RuntimeError("已安装时不应重复创建运行环境")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
