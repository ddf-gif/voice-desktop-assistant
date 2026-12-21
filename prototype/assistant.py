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
from pathlib import Path

DESKTOP = Path.home() / "Desktop"
DOWNLOADS = Path.home() / "Downloads"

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
    out = DESKTOP / f"{topic}.pptx"
    prs.save(out)
    print(f"已生成 {out}，共 {len(slides)} 页，正在打开…")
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
                    plan.append((f, DOWNLOADS / cat / f.name))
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
    print(f"整理完成，共移动 {len(plan)} 个文件。")

APPS = {"抖音": "https://www.douyin.com", "微信": "WeChat", "记事本": "notepad", "计算器": "calc"}

def open_app(name):
    target = APPS.get(name, name)
    if target.startswith("http"):
        webbrowser.open(target)
    else:
        subprocess.Popen(target, shell=True)
    print(f"已打开 {name}。")

def delete_file(name):
    path = DESKTOP / name
    if not path.exists():
        print(f"桌面上没有 {name}。")
        return
    if confirm(f"确定删除 {path}？此操作不可恢复"):
        path.unlink()
        print("已删除。")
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

if __name__ == "__main__":
    print("语音桌面助手原型已启动。输入指令，输入「退出」结束。")
    while handle(input("你说: ")):
        pass
