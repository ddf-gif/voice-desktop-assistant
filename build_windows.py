"""在专用 Windows 构建环境执行 python build_windows.py。"""
from pathlib import Path
import subprocess
import sys


def main():
    if sys.platform != "win32":
        raise SystemExit("请在 Windows 上打包。")
    root = Path(__file__).resolve().parent
    name = "VoiceDesktopAssistant"
    work = root / "build"
    work.mkdir(exist_ok=True)
    cmd = [sys.executable, "-m", "PyInstaller", "--onefile", "--windowed",
           "--noconfirm", "--noupx", "--name", name, "--specpath", str(work),
           "--workpath", str(work / "temp"), "--distpath", str(root / "dist"),
           "--icon", str(root / "prototype/mascot.png"),
           "--add-data", str(root / "prototype/mascot.png") + ":prototype",
           "--collect-data", "pptx", "--exclude-module", "prototype.self_checks",
           str(root / "windows_entry.py")]
    subprocess.run(cmd, cwd=root, check=True)
    exe = root / "dist" / (name + ".exe")
    subprocess.run([str(exe), "--diagnose"], cwd=work, timeout=90, check=True)
    print(f"打包及离线检查已通过。文件位于 {exe}")


if __name__ == "__main__":
    main()
