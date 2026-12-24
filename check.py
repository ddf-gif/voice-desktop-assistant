"""从项目根目录运行 python check.py。自检不读密钥，不发起网络请求。"""
import importlib.util
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def run_check(title, *args):
    print(f"\n[{title}]", flush=True)
    try:
        result = subprocess.run(
            [sys.executable, *args], cwd=ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=120,
            env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
                 "DASHSCOPE_API_KEY": "", "VOICE_ASSISTANT_LOCAL_ONLY": "0", "VOICE_ASSISTANT_AUTO_INSTALL": "0"})
    except subprocess.TimeoutExpired:
        print("超过 120 秒，已终止此项。")
        return False
    for line in result.stdout.splitlines():
        if not line.startswith("PASS "):
            print(line)
    if result.stderr.strip():
        print(result.stderr.strip())
    return result.returncode == 0


def main():
    print(f"Python {sys.version.split()[0]}  {sys.executable}")
    modules = ["tkinter", "PIL", "pptx", "pyautogui", "pyscreeze"]
    if sys.platform == "win32":
        modules.extend(("win32com", "pythoncom"))
    missing = [m for m in modules if not importlib.util.find_spec(m)]
    if missing:
        print("缺少运行组件 " + "、".join(missing) + "。请运行 安装依赖.bat，Tk 需随 Python 安装。")
    if sys.platform != "win32":
        print("当前只检查离线逻辑，桌面功能需要 Windows。")
    checks = [
        not missing,
        run_check("语法检查", "-m", "compileall", "-q", "prototype", "tests", "check.py"),
        run_check("终端版", "-m", "prototype.assistant", "--self-test"),
        run_check("悬浮球版", "-m", "prototype.assistant_float", "--self-test"),
        run_check("回归测试", "-m", "unittest", "discover", "-s", "tests", "-b"),
    ]
    print("\n全部检查通过。" if all(checks) else "\n有检查未通过，请查看上方结果。")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
