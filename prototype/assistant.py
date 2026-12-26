"""语音桌面助手 · 真实桌面操控原型（阶段4）

在 Windows 上运行：输入或说出一句指令，助手在本机真正动手。
- 新建 PPT：生成带大纲的 .pptx 并打开
- 整理下载文件夹：按类型分类移动（先预览，确认后执行）
- 打开软件/网站：启动程序或打开网页
- 删除文件：必须二次确认

语音输入：Windows 自带语音识别（可选），无麦克风时可打字。
大脑层：指令解析预留 MCP 接口，后续接豆包/千问/WorkBuddy。
"""
import os
import re
import subprocess
import webbrowser
import sys

if __package__:
    from . import file_ops as files
    from .commands import parse_organize_downloads
    from .desktop_apps import launch_douyin
else:
    import file_ops as files
    from commands import parse_organize_downloads
    from desktop_apps import launch_douyin

DESKTOP = files.DESKTOP
DOWNLOADS = files.DOWNLOADS
CATEGORIES = files.DOWNLOAD_CATEGORIES
unique_path = files.unique_path


def log(msg):
    print(msg)
    files.append_brain_log(msg)


def safe_filename(name, fallback="未命名汇报"):
    return files.sanitize_filename(name, default=fallback)


def confirm(msg):
    return input(f"{msg}（输入 y 确认，其他取消）: ").strip().lower() == "y"

def make_ppt(topic):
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
    with out.open("xb") as stream:
        prs.save(stream)
    log(f"已生成 {out}，共 {len(slides)} 页，正在打开…")
    if hasattr(os, "startfile"):
        os.startfile(out)

def organize_downloads():
    plan = files.plan_organize_downloads(DOWNLOADS)
    if not plan:
        print("没有需要整理的文件。")
        return
    print(files.format_organize_preview(plan))
    if not confirm(f"将移动 {len(plan)} 个文件，确认执行？"):
        print("已取消。")
        return
    moved, failures = files.execute_organize_plan(plan)
    print(f"移动成功 {len(moved)} 项，失败 {len(failures)} 项。")


APPS = {"抖音": "douyin.exe", "抖音网页版": "https://www.douyin.com",
        "微信": "WeChat", "记事本": "notepad", "计算器": "calc"}

def open_app(name):
    # 安全层：只打开白名单里的软件/网站，语音听错也不会乱执行命令
    target = APPS.get(name.strip())
    if target is None:
        print(f"还不支持打开「{name}」。目前支持：{'、'.join(APPS)}。")
        return
    if target == "douyin.exe":
        try:
            launch_douyin()
        except OSError:
            print("未能启动抖音客户端，请检查安装位置。")
            return
    elif target.startswith("http"):
        webbrowser.open(target)
    else:
        subprocess.Popen([target], shell=False)
    log(f"已打开 {name}。")

def delete_file(name):
    path = files.desktop_target(name, DESKTOP)
    if not path or not path.is_file() or files.is_protected_name(path.name):
        print("只能删除桌面直属的普通文件，请核对文件名。")
        return
    version = files.file_version(path)
    if not confirm(f"将 {path} 移入回收站？"):
        print("已取消。")
        return
    if files.file_version(path) != version:
        print("文件已变化，取消删除。")
        return
    ok, detail = files.move_to_recycle_bin(path)
    log(f"{path.name}：{detail}" if ok else f"删除失败：{detail}")


def handle(cmd):
    cmd = cmd.strip()
    if m := re.search(r"(?:新建|创建|做).*?PPT[:：]?\s*(.*)", cmd, re.I):
        make_ppt(m.group(1).strip() or "未命名汇报")
    elif parse_organize_downloads(cmd):
        organize_downloads()
    elif m := re.match(r"打开(.+)", cmd):
        open_app(m.group(1).strip())
    elif m := re.match(r"删除(.+)", cmd):
        delete_file(m.group(1).strip())
    elif cmd in ("退出", "停止", "quit", "exit"):
        return False
    else:
        print("没听懂。可以试试：新建PPT 跨境电商选品汇报 / 整理下载文件夹 / 打开抖音")
    return True

def self_test():
    assert safe_filename('北京/旅游:指南?') == "北京旅游指南"
    assert safe_filename("") == "未命名汇报"
    assert files.desktop_target("../秘密.txt") is None
    assert APPS["抖音"] == "douyin.exe" and APPS["抖音网页版"].startswith("https://")
    assert ".pptx" in CATEGORIES["文档"]
    print("自检通过：文件名清理、白名单、分类规则都正常（没有动你的任何文件）。")

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        print("语音桌面助手原型已启动。输入指令，输入「退出」结束。")
        print("试试：新建PPT 跨境电商选品汇报 / 整理下载文件夹 / 打开抖音")
        try:
            while True:
                try:
                    if not handle(input("你说: ")):
                        break
                except (OSError, RuntimeError, ImportError) as exc:
                    print(f"执行失败：{exc}")
        except (EOFError, KeyboardInterrupt):
            print("\n已停止。")
