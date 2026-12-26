"""本地模式、界面和语音边界。"""
import os
import sys
import unittest
from unittest.mock import Mock, patch

from prototype import assistant_float as app
from prototype.tasks import Status


class LocalModeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"VOICE_ASSISTANT_LOCAL_ONLY": "1"}))
        self.ui = app.FloatApp.__new__(app.FloatApp)
        self.ui._ensure_concurrency()
        self.ui.say = Mock()
        self.ui.speak = Mock()

    def test_no_key_or_cloud_access(self):
        with patch.object(app.Path, "read_bytes", side_effect=AssertionError), \
                patch.object(app, "qwen_chat", side_effect=AssertionError), \
                patch.object(app, "search_images", side_effect=AssertionError), \
                patch.object(app.webbrowser, "open", side_effect=AssertionError):
            self.assertEqual(self.ui.qwen_key(), "")
            self.assertEqual(self.ui.llm_bodies("汇报", ["汇报", "内容"]), {})
            self.assertEqual(self.ui.llm_article("汇报"), [])
            self.assertIsNone(self.ui.download_new_image("课件"))
            self.assertEqual(self.ui.fetch_slide_images("文稿", ["封面"]), {})
            self.assertIs(self.ui.send_message("微信", "小明", "你好"), Status.FAILED)
            self.assertIs(self.ui.brain_loop("查看屏幕"), Status.FAILED)
            self.assertIs(self.ui.open_app("抖音"), Status.FAILED)

    def test_microphone_stays_off(self):
        self.ui._begin_listen_session = Mock()
        self.ui.voice()
        self.ui._begin_listen_session.assert_not_called()

    def test_runtime_does_not_install_by_default(self):
        with patch.dict(os.environ, {"VOICE_ASSISTANT_AUTO_INSTALL": "0"}), \
                patch.object(app.subprocess, "Popen") as popen:
            with self.assertRaisesRegex(RuntimeError, "安装依赖"):
                app.ensure_package(["pywin32"])
            popen.assert_not_called()

    def test_microphone_denied(self):
        self.ui._ui_call = Mock(return_value=False)
        with patch.dict(os.environ, {"VOICE_ASSISTANT_LOCAL_ONLY": "0"}):
            self.ui.voice()
        self.ui._ui_call.assert_called_once()
        self.assertFalse(self.ui._listening)

    def test_no_audio_after_stop_during_read(self):
        stop = self.ui._listen_stop
        mic = Mock()
        ws = Mock()

        def read(timeout):
            stop.set()
            return b"buffer"

        mic.read.side_effect = read
        with patch.dict(sys.modules, {"sounddevice": None, "pyaudio": None}), \
                patch.object(app, "WinMMMic", return_value=mic):
            self.ui._pump_mic(ws)
        ws.send.assert_not_called()
        mic.close.assert_called_once()

    def test_no_application_permission_from_idle_stop(self):
        self.ui.stop()
        self.ui._ui_call = Mock()
        self.assertFalse(self.ui.ask_yesno("确认", "继续吗"))
        self.ui._ui_call.assert_not_called()

    def test_repeated_pastes_restore_original_text(self):
        root = self.ui.root = Mock()
        callbacks = []
        clipboard = ["原文"]
        root.clipboard_get.side_effect = lambda: clipboard[0]
        root.clipboard_clear.side_effect = clipboard.clear
        root.clipboard_append.side_effect = clipboard.append
        root.after.side_effect = lambda delay, fn: callbacks.append(fn)
        self.assertTrue(self.ui.set_clipboard("第一次"))
        self.assertTrue(self.ui.set_clipboard("第二次"))
        for fn in callbacks:
            fn()
        self.assertEqual(clipboard, ["原文"])


@unittest.skipUnless(sys.platform == "win32" and app.tk is not None, "需要 Windows Tk")
class WindowTests(unittest.TestCase):
    def test_hidden_window_lifecycle(self):
        root = app.tk.Tk()
        root.withdraw()
        try:
            with patch.object(app.FloatApp, "start_global_hotkey", return_value=False):
                ui = app.FloatApp(root)
                self.assertIsNotNone(ui.mascot)
                ui.toggle()
                ui.entry.insert(0, "未发送的草稿")
                ui._set_status_text("正在处理")
                self.assertEqual(ui.entry.get(), "未发送的草稿")
                ui.toggle()
                self.assertFalse(ui.expanded)
        finally:
            root.update_idletasks()
            root.destroy()
