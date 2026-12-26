"""把操作确认放在现有悬浮球面板内，不另开窗口，也不接管其他程序的键盘。"""
import time

from .desktop_apps import foreground_window, return_focus


def ask_inline(app, title, message, timeout=90, *, voice=False):
    """在 Tk 线程调用。按钮只对这一项操作有效，超时或急停均按取消处理。"""
    import tkinter as tk
    generation = app._listen_session if voice else app._run_gen

    def cancelled():
        if voice:
            return app._closing or generation != app._listen_session or not app.expanded
        return app._closing or app._stop.is_set() or generation != app._run_gen

    if cancelled() or getattr(app, "_confirming", False):
        return False
    target = foreground_window()
    if not app.expanded:
        app._expand_panel(focus=False)
    root = app.root
    answer = tk.BooleanVar(root, value=False)
    card = tk.Frame(root, bg="#f6faf9", highlightbackground="#85b4a9", highlightthickness=1)
    card.place(x=0, y=0, relwidth=1, height=148)
    timer = None
    deadline = time.monotonic() + timeout

    def watch():
        nonlocal timer
        if cancelled() or time.monotonic() >= deadline:
            answer.set(False)
        else:
            timer = root.after(100, watch)

    try:
        app._confirming = True
        tk.Label(card, text=title, anchor="w", fg="#164c41", bg="#f6faf9",
                 font=("Microsoft YaHei UI", -14, "bold")).place(x=11, y=4, width=394, height=22)
        details = tk.Text(card, wrap="char", bg="#f6faf9", fg="#253c37", bd=0,
                          highlightthickness=0, font=("Microsoft YaHei UI", -13), takefocus=False)
        scroll = tk.Scrollbar(card, command=details.yview)
        details.configure(yscrollcommand=scroll.set)
        details.insert("1.0", message)
        details.configure(state="disabled")
        details.place(x=12, y=29, width=374, height=72)
        scroll.place(x=390, y=29, width=15, height=72)
        tk.Label(card, text="Esc 取消 · 超时自动取消", fg="#536c65", bg="#f6faf9",
                 font=("Microsoft YaHei UI", -12)).place(x=10, y=108, height=30)
        for choice, label, x, bg, fg in (
                (False, "取消", 193, "#e2ece9", "#213f39"),
                (True, "启用" if voice else "仅此一次", 296, "#116459", "white")):
            tk.Button(card, text=label, relief="flat", bg=bg, fg=fg, takefocus=False,
                      font=("Microsoft YaHei UI", -13, "bold"),
                      command=lambda value=choice: answer.set(value)).place(x=x, y=106, width=96, height=32)
        card.lift()
        timer = root.after(100, watch)
        root.wait_variable(answer)
        accepted = answer.get() and not cancelled() and time.monotonic() < deadline
    finally:
        app._confirming = False
        if timer:
            root.after_cancel(timer)
        card.destroy()
    if accepted and not voice:
        return_focus(target)
        app._last_mouse_pos = None
    return accepted
