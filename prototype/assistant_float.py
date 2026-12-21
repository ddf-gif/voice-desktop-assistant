"""语音桌面助手 · 悬浮球版（阶段6）

桌面右下角一个小圆圈，永远置顶，可拖动。
点它展开小面板：说话（Win+H 语音输入）或打字下指令，
执行步骤在面板里实时显示，做 PPT 先打开 WPS 逐页生成。
形态参考 OpenAI Skydive：语音下令、看着它在你屏幕上动手、可随时打断。
"""
import os, re, subprocess, sys, threading, time, webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import messagebox

DESKTOP = Path.home() / "Desktop"
APPS = {"抖音": "https://www.douyin.com", "微信": "WeChat", "记事本": "notepad",
        "计算器": "calc", "WPS": "wps", "PowerPoint": "powerpnt"}

def find_wps():
    for base in [Path(os.environ.get("LOCALAPPDATA", "")), Path("C:/Program Files (x86)"), Path("C:/Program Files")]:
        for p in list(base.glob("Kingsoft/WPS Office/*/office6/wps.exe")) + list(base.glob("Kingsoft/WPS Office/office6/wps.exe")):
            return str(p)
    return None

class FloatApp:
    def __init__(self, root):
        self.root = root
        self.expanded = False
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try: root.attributes("-transparentcolor", "#010203")
        except tk.TclError: pass
        root.configure(bg="#010203")
        w, h = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"84x84+{w-120}+{h-180}")
        self.canvas = tk.Canvas(root, width=84, height=84, bg="#010203", highlightthickness=0)
        self.canvas.pack()
        try:
            self.mascot = tk.PhotoImage(file=str(Path(__file__).with_name("mascot.png"))).subsample(3, 3)
            self.canvas.create_image(42, 42, image=self.mascot)
        except Exception:
            self.canvas.create_oval(8, 8, 76, 76, fill="#f3e5d3", outline="#e8d5bd", width=2)
            self.canvas.create_text(42, 42, text="🎤", font=("Segoe UI Emoji", 24))
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.panel = None
        self.moved = False

    def press(self, e):
        self.moved = False; self.ox, self.oy = e.x_root, e.y_root
        self.wx, self.wy = self.root.winfo_x(), self.root.winfo_y()

    def drag(self, e):
        dx, dy = e.x_root - self.ox, e.y_root - self.oy
        if abs(dx) + abs(dy) > 4: self.moved = True
        if self.moved: self.root.geometry(f"+{self.wx+dx}+{self.wy+dy}")

    def release(self, e):
        if not self.moved: self.toggle()

    def toggle(self):
        if self.expanded:
            self.panel.destroy(); self.panel = None; self.expanded = False
            x, y = self.root.winfo_x(), self.root.winfo_y()
            self.canvas.place_forget(); self.canvas.pack()
            self.root.geometry(f"84x84+{x+296}+{y+376}")
            return
        self.expanded = True
        x, y = self.root.winfo_x(), self.root.winfo_y()
        self.root.geometry(f"380x460+{max(0,x-300)}+{max(0,y-380)}")
        self.canvas.place(x=296, y=376)
        p = tk.Frame(self.root, bg="#ffffff", highlightbackground="#e8e2d9", highlightthickness=1)
        p.place(x=0, y=0, width=380, height=370)
        self.panel = p
        tk.Label(p, text="我在，说吧 👋", font=("Microsoft YaHei UI", 14, "bold"),
                 fg="#22262e", bg="#ffffff").pack(anchor="w", padx=16, pady=(12, 4))
        self.log = tk.Text(p, font=("Microsoft YaHei UI", 11), bg="#ffffff", fg="#333a45",
                           relief="flat", wrap="word", height=12)
        self.log.pack(fill="both", expand=True, padx=16)
        self.log.configure(state="disabled")
        bar = tk.Frame(p, bg="#ffffff"); bar.pack(fill="x", padx=16, pady=12)
        self.entry = tk.Entry(bar, font=("Microsoft YaHei UI", 12), bg="#f2f0eb", fg="#22262e",
                              insertbackground="#333", relief="flat")
        self.entry.pack(side="left", fill="x", expand=True, ipady=8)
        self.entry.bind("<Return>", lambda e: self.send())
        tk.Button(bar, text="🎤", command=self.voice, font=("Segoe UI Emoji", 13),
                  bg="#f0b429", fg="#fff", relief="flat", padx=10).pack(side="left", padx=(8, 0), ipady=4)
        tk.Button(bar, text="发送", command=self.send, font=("Microsoft YaHei UI", 11),
                  bg="#f0b429", fg="#fff", relief="flat", padx=12).pack(side="left", padx=(8, 0), ipady=6)
        self.say("助手", "点 🎤 说话，或打字。试试：帮我做个选品汇报 PPT")
        self.entry.focus_set()

    def say(self, who, msg):
        if not self.panel: return
        self.log.configure(state="normal")
        self.log.insert("end", f"{who}：{msg}\n"); self.log.see("end")
        self.log.configure(state="disabled")

    def step(self, msg):
        self.say("▶", msg); time.sleep(0.6)

    def voice(self):
        self.entry.focus_set()
        self.say("助手", "正在听…说完点发送")
        try:
            import ctypes
            u = ctypes.windll.user32
            u.keybd_event(0x5B, 0, 0, 0); u.keybd_event(0x48, 0, 0, 0)
            u.keybd_event(0x48, 0, 2, 0); u.keybd_event(0x5B, 0, 2, 0)
        except Exception: pass

    def send(self):
        cmd = self.entry.get().strip()
        if not cmd: return
        self.entry.delete(0, "end"); self.say("你", cmd)
        threading.Thread(target=self.run, args=(cmd,), daemon=True).start()

    def run(self, cmd):
        for part in [p.strip() for p in re.split(r"然后|接着|并|，|,|。", cmd) if p.strip()]:
            self.handle(part)
        self.say("助手", "做完了。")

    def handle(self, cmd):
        if m := re.search(r"(?:新建|创建|做|写).*?PPT[:：]?\s*(.*)", cmd, re.I):
            self.make_ppt(re.sub(r"^(一个|个|的)", "", m.group(1).strip()) or "未命名汇报")
        elif m := re.search(r"给(.+?)发(?:个|条|一条)?(.+)", cmd):
            name, msg = m.group(1), m.group(2)
            if messagebox.askyesno("发送确认", f"给{name}发送「{msg}」？"):
                self.step("打开抖音私信…"); webbrowser.open("https://www.douyin.com")
                self.say("助手", "抖音已打开。自动找到人并点击发送是下一阶段屏幕操控层。")
            else: self.say("助手", "已取消。")
        elif m := re.search(r"打开(.+)", cmd):
            self.open_app(m.group(1).strip())
        else:
            self.say("助手", f"「{cmd}」还没学会，试试做 PPT / 打开抖音。")

    def open_app(self, name):
        target = APPS.get(name)
        if target is None:
            self.say("助手", f"还不支持「{name}」，支持：{'、'.join(APPS)}"); return
        self.step(f"打开{name}…")
        if target.startswith("http"): webbrowser.open(target)
        elif name == "WPS" and find_wps(): subprocess.Popen([find_wps()])
        else: subprocess.Popen([target], shell=False)
        self.say("助手", f"{name}已打开。")

    def make_ppt(self, topic):
        wps = find_wps()
        self.step("先打开 WPS…" if wps else "没找到 WPS…")
        if wps: subprocess.Popen([wps]); time.sleep(2)
        try:
            from pptx import Presentation
        except ImportError:
            self.step("安装 PPT 组件…")
            subprocess.check_call([sys.executable, "-m", "pip", "install", "python-pptx", "-q"])
            from pptx import Presentation
        prs = Presentation()
        slides = [topic, "背景与问题", "市场与机会", "方案与选品", "数据与验证", "总结与下一步"]
        for i, title in enumerate(slides):
            slide = prs.slides.add_slide(prs.slide_layouts[0] if i == 0 else prs.slide_layouts[1])
            slide.shapes.title.text = title
            if i > 0 and len(slide.placeholders) > 1: slide.placeholders[1].text = "（待补充）"
            self.step(f"第{i+1}页：{title}")
        safe = re.sub(r'[\\/:*?"<>|]', "", topic).strip() or "未命名汇报"
        out, n = DESKTOP / f"{safe}.pptx", 1
        while out.exists(): out = DESKTOP / f"{safe} ({n}).pptx"; n += 1
        prs.save(out); self.step(f"保存到桌面：{out.name}")
        if wps: subprocess.Popen([wps, str(out)])
        elif hasattr(os, "startfile"): os.startfile(out)
        self.say("助手", f"PPT 做好了，{len(slides)}页，已在 WPS 打开。")

if __name__ == "__main__":
    root = tk.Tk(); FloatApp(root); root.mainloop()
