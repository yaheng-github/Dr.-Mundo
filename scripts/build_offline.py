"""用全新 Python 3.13 x64 venv（pip install -r requirements.txt）构建 Windows 离线包。"""
import argparse
import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fakerun import __version__

# https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip
EMBED_SHA = "76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0"
NAME = f"Dr.-Mundo-v{__version__}-win-x64"


def make_runtime(embed, archive):
    if hashlib.sha256(embed.read_bytes()).hexdigest() != EMBED_SHA:
        raise ValueError("需要官方 python-3.13.12-embed-amd64.zip")
    if sys.version_info[:2] != (3, 13) or sys.prefix == sys.base_prefix or sys.platform != "win32":
        raise RuntimeError("请从仅包含本项目依赖的 Windows Python 3.13 x64 venv 运行")
    subprocess.run([sys.executable, "-m", "pip", "check"], check=True)
    packages = Path(sys.prefix) / "Lib" / "site-packages"
    with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=5) as out, ZipFile(embed) as src:
        for entry in src.namelist():
            if not entry.endswith("._pth"):
                out.writestr(entry, src.read(entry))
        out.writestr("python313._pth", "python313.zip\n.\nLib\\site-packages\n..\nimport site\n")
        for p in sorted(packages.rglob("*")):
            rel = p.relative_to(packages)
            if not p.is_file() or "__pycache__" in rel.parts or p.suffix == ".pyc":
                continue
            if rel.parts[0] == "pip" or rel.parts[0].startswith("pip-"):
                continue
            out.write(p, "Lib/site-packages/" + rel.as_posix())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("embed", type=Path, help="python-3.13.12-embed-amd64.zip")
    ap.add_argument("adb_dir", type=Path, help="Android SDK platform-tools 文件夹")
    args = ap.parse_args()
    dest = ROOT / "dist" / (NAME + ".zip")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "runtime.zip"
        make_runtime(args.embed, archive)
        with ZipFile(dest, "w", ZIP_DEFLATED) as out:
            out.write(archive, NAME + "/payload/runtime.zip", compress_type=ZIP_STORED)
            out.writestr(NAME + "/payload/runtime.zip.sha256", hashlib.sha256(archive.read_bytes()).hexdigest())
            for file in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt", "source.properties"):
                out.write(args.adb_dir / file, NAME + "/payload/platform-tools/" + file)
            files = ["README.md", "LICENSE", "requirements.txt", "requirements-core.txt",
                     "server.py", "config.yaml", "dist/fakegps-debug.apk",
                     "一键安装.bat", "预览模式.bat", "一键启动.bat",
                     "routes/bupt-main.json", "routes/bupt-shahe.json"]
            for folder in ("fakerun", "scripts", "tests", "web", "tools", "routes/legacy", "docs/screenshots"):
                for path in sorted((ROOT / folder).rglob("*")):
                    if path.is_file() and not {"__pycache__", "platform-tools"}.intersection(path.parts):
                        if path.suffix not in (".pyc", ".zip", ".log"):
                            files.append(path.relative_to(ROOT).as_posix())
            for file in files:
                p = ROOT / file
                if p.suffix in (".ps1", ".bat"):
                    text = p.read_text(encoding="utf-8-sig").replace("\n", "\r\n")
                    out.writestr(NAME + "/" + file, text.encode("utf-8-sig" if p.suffix == ".ps1" else "utf-8"))
                else:
                    out.write(p, NAME + "/" + file)
    print(dest, hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    main()
