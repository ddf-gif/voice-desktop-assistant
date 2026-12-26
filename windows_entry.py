"""Windows portable application entry. Do not collect files beside this module."""
import multiprocessing
import os
from pathlib import Path
import sys


def diagnose(root):
    """打包后检查实际导入、Tk 资源、COM 与文稿读写，不录音、不联网。"""
    import tempfile
    from unittest.mock import patch
    import pyautogui
    import pyscreeze
    import win32com.client
    from pptx import Presentation
    from prototype import assistant_float as app
    from prototype.voice_check import CheckWindow
    with patch.object(app.FloatApp, "start_global_hotkey", return_value=False):
        ui = app.FloatApp(root)
        if not ui.mascot or not ui.mascot.width():
            raise RuntimeError("缺少悬浮球图片")
        ui.toggle()
        ui.toggle()
    with app.com_session():
        app._import_win32()
    with tempfile.TemporaryDirectory() as folder:
        dest = Path(folder) / "检查.pptx"
        deck = Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[0])
        slide.shapes.title.text = "中文标题"
        app.design(app.FilePage(slide, True), ["中文标题", "内容"], 0, None, False)
        deck.save(dest)
        app.verify_presentation(dest, [("中文标题", None)])


def main():
    if "--local" in sys.argv:
        os.environ["VOICE_ASSISTANT_LOCAL_ONLY"] = "1"
    from prototype import assistant_float as app
    if "--diagnose" not in sys.argv and "--voice-check" not in sys.argv:
        return app.run_desktop()
    app.set_dpi_awareness()
    root = app.tk.Tk()
    if "--diagnose" in sys.argv:
        root.withdraw()
        try:
            diagnose(root)
        finally:
            root.destroy()
        return
    from prototype.voice_check import CheckWindow
    CheckWindow(root)
    root.mainloop()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
