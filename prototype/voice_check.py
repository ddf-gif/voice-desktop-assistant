"""只转写，不向执行队列提交任何命令。"""
import queue
import re
import threading
import time
import tkinter as tk
from tkinter import ttk

from .assistant_float import FloatApp, local_mode, set_dpi_awareness
from .speech import input_devices

PHRASE = "你好，今天我们测试语音识别。"


def normalized(text):
    return re.sub(r"[^一-龥a-z0-9]", "", text.lower())


class Probe(FloatApp):
    """复用正式录音及流式识别，完全替换句末回调和错误回退。"""
    def __init__(self, device, events):
        self._ensure_concurrency()
        self._input_device = device
        self.events = events
        self.total = ""

    def _on_sentence(self, assembler, text, sentence_end, session=None):
        if not self._is_current_listen(session):
            return
        partial, final = assembler.feed(text, sentence_end)
        if final:
            self.total += final
            self.events.put(("final", self.total))
        elif partial:
            self.events.put(("text", self.total + partial))

    def _on_audio_frame(self, frame):
        peak = max(map(abs, memoryview(frame).cast("h")), default=0)
        self.events.put(("level", peak))

    def say(self, who, message):
        if "聆听中" not in message:
            self.events.put(("state", message))

    def _listen_error(self, detail, session=None):
        self.events.put(("error", detail[:150]))

    def listen(self, session, stop):
        try:
            self._listen_loop(session, stop)
        except Exception as exc:
            self.events.put(("error", str(exc)[:150]))
        finally:
            self._end_listen_session(session)
            self.events.put(("end", None))


class CheckWindow:
    def __init__(self, root, selected=None, key_provider=None):
        self.root = root
        self.key_provider = key_provider
        self.probe = None
        root.title("语音自测 · 只识别，不执行")
        root.attributes("-topmost", True)
        root.resizable(False, False)
        box = ttk.Frame(root, padding=24)
        box.pack(fill="both", expand=True)
        def label(text, size=10, bold=False):
            item = ttk.Label(box, text=text, font=("Microsoft YaHei UI", size, "bold" if bold else "normal"),
                             wraplength=470, justify="left")
            item.pack(anchor="w", pady=5)
            return item
        label("麦克风与千问语音自测", 16, True)
        label("点击开始后，音频发给千问实时识别。不会执行指令，不保存录音。")
        options = [(None, "系统默认麦克风"), *input_devices()]
        self.devices = [i for i, _ in options]
        self.combo = ttk.Combobox(box, state="readonly", width=49,
                                  values=[name for _, name in options])
        self.combo.current(self.devices.index(selected) if selected in self.devices else 0)
        self.combo.pack(fill="x", pady=6)
        label("看到“请说话”后，读出下面这句话", 10)
        label(PHRASE, 14, True)
        self.meter = ttk.Progressbar(box, length=460, maximum=100)
        self.meter.pack(fill="x", pady=9)
        self.status = label("准备就绪，点击下方按钮开始。")
        self.result = label("识别结果将在这里显示", 12)
        self.btn = tk.Button(box, text="开始测试", font=("Microsoft YaHei UI", 12, "bold"),
                             bg="#156458", fg="white", relief="flat", pady=9, command=self.toggle)
        self.btn.pack(fill="x", pady=(14,0))
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda e: self.stop())
        root.update_idletasks()
        x = max(8,(root.winfo_screenwidth()-root.winfo_width())//2)
        y = max(8,(root.winfo_screenheight()-root.winfo_height())//2)
        root.geometry(f"+{x}+{y}")

    def stop(self):
        if self.probe:
            self.probe.stop_listening()
            self.btn.configure(state="disabled")
            self.status.configure(text="正在停止测试…")

    def close(self):
        self.stop()
        self.root.destroy()

    def toggle(self):
        if self.probe:
            self.stop()
            return
        if local_mode():
            self.status.configure(text="本地模式禁止云端识别。")
            return
        self.events = queue.Queue()
        self.probe = Probe(self.devices[self.combo.current()], self.events)
        if self.key_provider:
            self.probe.qwen_key = self.key_provider
        self.btn.configure(text="停止测试")
        self.combo.configure(state="disabled")
        self.result.configure(text="等待语音…")
        self.status.configure(text="连接千问中…")
        self.ready = None
        self.error = None
        self.final = ""
        session, stop = self.probe._begin_listen_session()
        threading.Thread(target=self.probe.listen, args=(session,stop), daemon=True).start()
        self.root.after(50, self.poll)

    def poll(self):
        while not self.events.empty():
            kind, val = self.events.get_nowait()
            if kind == "level":
                if self.ready is None:
                    self.ready = time.monotonic()
                self.meter["value"] = min(100, (val/15000)**0.5*100)
            elif kind in ("text", "final"):
                self.result.configure(text=val[-65:])
                if kind == "final":
                    self.final = val
                    if normalized(PHRASE) == normalized(val):
                        self.stop()
            elif kind == "error":
                self.error = val
            elif kind == "state":
                self.status.configure(text=val)
            elif kind == "end":
                matched = normalized(PHRASE) == normalized(self.final)
                message = ("测试通过，整句识别正确。" if matched else
                           "识别到语音，与测试句有差异。" if self.final else
                           "没有识别到完整句子。可以换个麦克风再试。")
                self.status.configure(text=self.error or message)
                self.meter["value"] = 0
                self.btn.configure(text="重新测试", state="normal")
                self.combo.configure(state="readonly")
                self.probe = None
                self.root.attributes("-topmost", False)
                return
        if self.ready is not None and self.btn["state"] != "disabled":
            remain = 20-int(time.monotonic()-self.ready)
            if remain <= 0:
                self.stop()
            else:
                self.status.configure(text=f"请说话，剩余 {remain} 秒。识别正确后自动停止。")
        self.root.after(50,self.poll)


if __name__ == "__main__":
    set_dpi_awareness()
    window = tk.Tk()
    CheckWindow(window)
    window.mainloop()
