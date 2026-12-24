"""语音桌面助手 · 可视化界面版（阶段5）

Skydive 式体验：说话/打字下指令，窗口里实时显示执行步骤，
做 PPT 时先打开 WPS，生成过程一步步看得见。
复合指令自动拆分，如「打开抖音，给李佳乐发个你好」。
"""
import os, re, subprocess, sys, threading, time, webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, scrolledtext

if __package__:
    from .file_ops import DESKTOP, sanitize_filename, unique_path
    from .commands import split_commands, route
else:
    from file_ops import DESKTOP, sanitize_filename, unique_path
    from commands import split_commands, route
APPS = {"抖音": "https://www.douyin.com", "微信": "WeChat", "记事本": "notepad",
        "计算器": "calc", "WPS": "wps", "PowerPoint": "powerpnt"}

def find_wps():
    for base in [Path(os.environ.get("LOCALAPPDATA", "")), Path("C:/Program Files (x86)"), Path("C:/Program Files")]:
        for p in base.glob("Kingsoft/WPS Office/*/office6/wps.exe"):
            return str(p)
        for p in base.glob("Kingsoft/WPS Office/office6/wps.exe"):
            return str(p)
    return None

class App:
    def __init__(self, root):
        self.root = root
        root.title("语音桌面助手")
        root.geometry("720x640")
        root.configure(bg="#10131a")
        tk.Label(root, text="语音桌面助手", font=("Microsoft YaHei UI", 20, "bold"),
                 fg="#ffffff", bg="#10131a").pack(anchor="w", padx=20, pady=(16, 2))
        tk.Label(root, text="说话或打字下指令，我一步步做给你看", font=("Microsoft YaHei UI", 11),
                 fg="#9aa4b2", bg="#10131a").pack(anchor="w", padx=20)
        self.log = scrolledtext.ScrolledText(root, font=("Microsoft YaHei UI", 12),
                    bg="#171b24", fg="#e8ecf2", relief="flat", wrap="word")
        self.log.pack(fill="both", expand=True, padx=20, pady=14)
        self.log.configure(state="disabled")
        bar = tk.Frame(root, bg="#10131a"); bar.pack(fill="x", padx=20, pady=(0, 18))
        self.entry = tk.Entry(bar, font=("Microsoft YaHei UI", 13), bg="#1d222d", fg="#fff",
                              insertbackground="#fff", relief="flat")
        self.entry.pack(side="left", fill="x", expand=True, ipady=10)
        self.entry.bind("<Return>", lambda e: self.send())
        for text, cmd in [("🎤 说话", self.voice), ("发送", self.send)]:
            tk.Button(bar, text=text, command=cmd, font=("Microsoft YaHei UI", 12),
                      bg="#3b82f6", fg="#fff", relief="flat", padx=16).pack(side="left", padx=(10, 0), ipady=8)
        self.say("助手", "你好，我在。试试说：帮我做个跨境电商选品汇报 PPT，或者：打开抖音，给李佳乐发个你好。")

    def say(self, who, msg):
        if threading.current_thread() is not threading.main_thread():
            self.root.after(0, self.say, who, msg)
            return
        self.log.configure(state="normal")
        self.log.insert("end", f"{who}：{msg}\n")
        self.log.see("end"); self.log.configure(state="disabled")

    def step(self, msg):
        self.say("▶", msg); time.sleep(0.6)

    def voice(self):
        self.say("助手", "请对着麦克风说话…（用 Windows 语音输入：按 Win+H 后说话，文字会进输入框，再点发送）")
        self.entry.focus_set()
        try:
            import ctypes
            # Win+H 唤起 Windows 语音输入
            ctypes.windll.user32.keybd_event(0x5B, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x48, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x48, 0, 2, 0)
            ctypes.windll.user32.keybd_event(0x5B, 0, 2, 0)
        except Exception:
            pass

    def send(self):
        if getattr(self, "_busy", False):
            self.say("助手", "上一条还未完成，请稍候。")
            return
        cmd = self.entry.get().strip()
        if not cmd: return
        self.entry.delete(0, "end")
        self.say("你", cmd)
        self._busy = True
        threading.Thread(target=self.run, args=(cmd,), daemon=True).start()

    def run(self, cmd):
        try:
            for part in split_commands(cmd):
                if not self.handle(part):
                    break
        except Exception as exc:
            self.say("助手", f"执行失败：{exc}")
        finally:
            self._busy = False

    def handle(self, cmd):
        intent = route(cmd)
        if intent.action == "make_ppt":
            self.make_ppt(*intent.args)
            return True
        if intent.action == "send_message":
            channel, name, msg = intent.args
            self.say("助手", f"{channel}草稿，收件人{name}，内容「{msg}」。未发送。")
            if channel == "抖音":
                done = threading.Event()
                answer = []
                def ask():
                    try:
                        answer.append(messagebox.askyesno("打开抖音", "只打开网页，不发送消息。继续吗？", default="no"))
                    finally:
                        done.set()
                self.root.after(0, ask)
                done.wait()
                if answer and answer[0]:
                    webbrowser.open("https://www.douyin.com")
            return False
        if intent.action == "open_app":
            return self.open_app(*intent.args)
        self.say("助手", "该操作请在悬浮球版使用。")
        return False

    def open_app(self, name):
        target = APPS.get(name)
        if target is None:
            self.say("助手", f"还不支持打开「{name}」。目前支持：{'、'.join(APPS)}。"); return
        self.step(f"打开{name}…")
        if target.startswith("http"): webbrowser.open(target)
        elif name == "WPS" and find_wps(): subprocess.Popen([find_wps()])
        else: subprocess.Popen([target], shell=False)
        self.say("助手", f"已请求打开{name}。")
        return True

    def make_ppt(self, topic):
        wps = find_wps()
        self.step("先打开 WPS…" if wps else "没找到 WPS，用默认程序打开…")
        if wps: subprocess.Popen([wps]); time.sleep(2)
        self.step(f"新建演示文稿：{topic}")
        from pptx import Presentation
        prs = Presentation()
        slides = [topic, "背景与问题", "市场与机会", "方案与选品", "数据与验证", "总结与下一步"]
        for i, title in enumerate(slides):
            slide = prs.slides.add_slide(prs.slide_layouts[0] if i == 0 else prs.slide_layouts[1])
            slide.shapes.title.text = title
            if i > 0 and len(slide.placeholders) > 1:
                slide.placeholders[1].text = "（待补充）"
            self.step(f"第 {i+1} 页：{title}")
        safe = sanitize_filename(topic, default="未命名汇报")
        out = unique_path(DESKTOP / f"{safe}.pptx")
        with out.open("xb") as stream:
            prs.save(stream)
        self.step(f"保存到桌面：{out.name}")
        if wps: subprocess.Popen([wps, str(out)])
        elif hasattr(os, "startfile"): os.startfile(out)
        self.say("助手", f"PPT 做好了，共 {len(slides)} 页，已保存到桌面。")

if __name__ == "__main__":
    root = tk.Tk(); App(root); root.mainloop()
