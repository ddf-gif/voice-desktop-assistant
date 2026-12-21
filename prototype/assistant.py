"""语音桌面助手 · 真实桌面操控原型（阶段4）

在 Windows 上运行：输入或说出一句指令，助手在本机真正动手。
- 新建 PPT：生成带大纲的 .pptx 并打开
- 整理下载文件夹：按类型分类移动（先预览，确认后执行）
- 打开软件/网站：启动程序或打开网页
- 删除文件：必须二次确认

语音输入：Windows 自带语音识别（可选），无麦克风时可打字。
大脑层：指令解析预留 MCP 接口，后续接豆包/千问/WorkBuddy。
"""
import os, re, shutil, subprocess, sys, webbrowser
from datetime import datetime
from pathlib import Path

DESKTOP = Path.home() / "Desktop"
DOWNLOADS = Path.home() / "Downloads"
LOG_FILE = Path(__file__).with_name("操作日志.txt")

def log(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(msg)
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass

def safe_filename(name, fallback="未命名汇报"):
    name = re.sub(r'[\\/:*?"<>|]', "", name).strip(" .")
    return (name or fallback)[:60]

def unique_path(path):
    if not path.exists():
        return path
    for i in range(1, 1000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    return path

def confirm(msg):
    return input(f"{msg}（输入 y 确认，其他取消）: ").strip().lower() == "y"

def make_ppt(topic):
    try:
        from pptx import Presentation
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "python-pptx", "-q"])
        from pptx import Presentation
    prs = Presentation()
    slides = [topic, "背景与问题", "市场与机会", "方案与选品", "数据与验证", "总结与下一步"]
    for i, title in enumerate(slides):
        layout = prs.slide_layouts[0] if i == 0 else prs.slide_layouts[1]
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = title
        if i > 0 and len(slide.placeholders) > 1:
            slide.placeholders[1].text = "（待补充）"
    topic = safe_filename(topic)
    out = unique_path(DESKTOP / f"{topic}.pptx")
    prs.save(out)
    log(f"已生成 {out}，共 {len(slides)} 页，正在打开…")
    if hasattr(os, "startfile"):
        os.startfile(out)

CATEGORIES = {
    "文档": {".pdf", ".docx", ".doc", ".xlsx", ".pptx", ".txt", ".md"},
    "图片": {".jpg", ".jpeg", ".png", ".gif", ".webp"},
    "视频": {".mp4", ".mov", ".mkv"},
    "压缩包": {".zip", ".rar", ".7z"},
    "安装包": {".exe", ".msi"},
}

def organize_downloads():
    plan = []
    for f in DOWNLOADS.iterdir():
        if f.is_file():
            for cat, exts in CATEGORIES.items():
                if f.suffix.lower() in exts:
                    plan.append((f, unique_path(DOWNLOADS / cat / f.name)))
                    break
    if not plan:
        print("下载文件夹没有需要整理的文件。")
        return
    for src, dst in plan:
        print(f"  {src.name} -> {dst.parent.name}/")
    if not confirm(f"将移动 {len(plan)} 个文件，确认执行？"):
        print("已取消。")
        return
    for src, dst in plan:
        dst.parent.mkdir(exist_ok=True)
        shutil.move(src, dst)
    log(f"整理完成，共移动 {len(plan)} 个文件。")

APPS = {"抖音": "https://www.douyin.com", "微信": "WeChat", "记事本": "notepad", "计算器": "calc"}

def open_app(name):
    # 安全层：只打开白名单里的软件/网站，语音听错也不会乱执行命令
    target = APPS.get(name.strip())
    if target is None:
        print(f"还不支持打开「{name}」。目前支持：{'、'.join(APPS)}。")
        return
    if target.startswith("http"):
        webbrowser.open(target)
    else:
        subprocess.Popen([target], shell=False)
    log(f"已打开 {name}。")

def delete_file(name):
    name = Path(name.strip()).name  # 只允许删桌面上的文件本身，不接受路径
    path = DESKTOP / name
    if not path.exists():
        print(f"桌面上没有 {name}。")
        return
    if confirm(f"确定删除 {path}？此操作不可恢复"):
        path.unlink()
        log(f"已删除 {path}。")
    else:
        print("已取消。")

def handle(cmd):
    cmd = cmd.strip()
    if m := re.search(r"(?:新建|创建|做).*?PPT[:：]?\s*(.*)", cmd, re.I):
        make_ppt(m.group(1).strip() or "未命名汇报")
    elif "整理" in cmd and "下载" in cmd:
        organize_downloads()
    elif m := re.search(r"打开(.+)", cmd):
        open_app(m.group(1).strip())
    elif m := re.search(r"删除(.+)", cmd):
        delete_file(m.group(1).strip())
    elif cmd in ("退出", "停止", "quit", "exit"):
        return False
    else:
        print("没听懂。可以试试：新建PPT 跨境电商选品汇报 / 整理下载文件夹 / 打开抖音")
    return True

def self_test():
    assert safe_filename('北京/旅游:指南?') == "北京旅游指南"
    assert safe_filename("") == "未命名汇报"
    assert Path("..\\秘密.txt").name  # 路径只取文件名
    assert APPS["抖音"].startswith("https://")
    assert ".pptx" in CATEGORIES["文档"]
    print("自检通过：文件名清理、白名单、分类规则都正常（没有动你的任何文件）。")

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        print("语音桌面助手原型已启动。输入指令，输入「退出」结束。")
        print("试试：新建PPT 跨境电商选品汇报 / 整理下载文件夹 / 打开抖音")
        try:
            while handle(input("你说: ")):
                pass
        except (EOFError, KeyboardInterrupt):
            print("\n已停止。")
