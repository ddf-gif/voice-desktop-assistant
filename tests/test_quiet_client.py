"""不启动真实抖音、不上传截图、不发送消息的安静模式和客户端回归。"""
import gc
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from prototype import assistant_float as app
from prototype import desktop_apps as desktop
from prototype.commands import Intent, route, split_commands
from prototype.quiet_prompt import ask_inline
from prototype.tasks import Status


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"VOICE_ASSISTANT_LOCAL_ONLY": "0"}))
        self.ui = app.FloatApp.__new__(app.FloatApp)
        self.ui._ensure_concurrency()
        self.ui.say = Mock()
        self.ui.brain_loop = Mock(return_value=Status.SUCCESS)
        self.ui._foreground_title = Mock(return_value="抖音精选 - Microsoft Edge")
        self.client = Path("douyin.exe")
        self.launch = self.enterContext(patch.object(app, "launch_douyin", return_value=self.client))
        self.enterContext(patch.object(app, "activate_client"))
        self.shown = self.enterContext(patch.object(app, "client_visible_behind_taskbar", return_value=False))
        self.active = self.enterContext(patch.object(app, "client_active", return_value=True))
        self.inbox = self.enterContext(patch.object(app, "douyin_inbox", return_value=True))
        self.enterContext(patch.object(app, "inspect_chat", return_value=None))
        self.enterContext(patch.object(app, "visual_window", return_value=(1, 2, (0, 0, 300, 200))))
        self.browser = self.enterContext(patch.object(app.webbrowser, "open"))
        self.enterContext(patch.object(app, "wait_until", side_effect=lambda check, **kw: check()))

    def test_plain_open_and_explicit_web(self):
        for cmd in ("打开抖音", "打开抖音客户端", "打开抖音电脑版"):
            self.assertIs(self.ui.handle(cmd), Status.SUCCESS)
        self.assertEqual(self.launch.call_count, 3)
        self.browser.assert_not_called()
        self.inbox.assert_not_called()
        self.assertIs(self.ui.handle("打开抖音网页版"), Status.SUCCESS)
        self.browser.assert_called_once_with("https://www.douyin.com")

    def test_reopen_is_one_local_launch_no_coordinates_or_permission(self):
        self.ui.ask_yesno = self.ui.hands = self.ui.set_clipboard = Mock(side_effect=AssertionError)
        for cmd in ("我已经关闭抖音了，重新打开抖音", "我已经关闭抖音了，再打开它",
                    "刚才我把抖音关了，再打开它", "我已经把抖音关掉了，帮我重新打开",
                    "重新打开抖音", "把抖音重新打开", "帮我再打开一下电脑上的抖音软件",
                    "直接去开始菜单里搜索抖音", "在开始菜单里搜索抖音并打开"):
            with self.subTest(cmd=cmd):
                self.launch.reset_mock()
                self.assertIs(self.ui.run(cmd), Status.SUCCESS)
                self.launch.assert_called_once()
        self.ui.ask_yesno.assert_not_called()
        self.ui.brain_loop.assert_not_called()
        self.browser.assert_not_called()

    def test_reopen_does_not_consume_an_explicit_close_or_message_body(self):
        self.assertEqual(split_commands("关闭QQ然后打开微信"), ["关闭QQ", "打开微信"])
        text = "我已经关闭抖音了，重新打开抖音"
        cmd = "给小明发消息说" + text
        self.assertEqual([route(p) for p in split_commands(cmd)],
                         [Intent("send_message", ("抖音", "小明", text))])

    def test_menu_requires_unique_full_name(self):
        one = Mock(Name="抖音")
        other = Mock(Name="抖音直播伴侣")
        self.assertIs(desktop._menu_entry([one, other], "抖音"), one)
        self.assertIsNone(desktop._menu_entry([other], "抖音"))
        self.assertIsNone(desktop._menu_entry([one, Mock(Name="抖音")], "抖音"))

    def test_douyin_uses_menu_before_registry(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        exe = folder / "douyin.exe"
        exe.touch()
        with patch.object(desktop, "start_menu_app", return_value=exe) as menu, \
                patch.object(desktop.sys, "platform", "win32"), \
                patch.object(desktop.subprocess, "Popen") as launch:
            self.assertEqual(desktop.launch_douyin(), exe)
        menu.assert_called_once_with("抖音", lookup=True)
        launch.assert_called_once_with([str(exe)], cwd=str(folder), shell=False)

    def test_missing_menu_entry_never_uses_vision_or_keyboard(self):
        self.ui.hands = Mock()
        self.ui.set_clipboard = Mock()
        with patch.object(app, "start_menu_app", return_value=None):
            self.assertIs(self.ui.run("打开不存在的软件"), Status.FAILED)
        self.ui.hands.assert_not_called()
        self.ui.set_clipboard.assert_not_called()
        self.ui.brain_loop.assert_not_called()

    def test_inbox_uses_local_control_without_model(self):
        self.assertIs(self.ui.handle("打开抖音私信"), Status.SUCCESS)
        self.inbox.assert_called_once_with(self.client)
        self.ui.brain_loop.assert_not_called()
        self.browser.assert_not_called()

    def test_missing_client_never_falls_back_to_browser(self):
        self.launch.side_effect = FileNotFoundError()
        self.assertIs(self.ui.handle("给小明发消息说你好"), Status.FAILED)
        self.browser.assert_not_called()
        self.ui.brain_loop.assert_not_called()

    def test_browser_title_is_not_client_identity(self):
        self.active.return_value = False
        self.assertIs(self.ui.handle("打开抖音，给小明发个你好"), Status.PARTIAL)
        self.inbox.assert_not_called()
        self.ui.brain_loop.assert_not_called()

    def test_visible_client_without_focus_cannot_receive_message(self):
        self.active.return_value = False
        self.shown.return_value = True
        self.assertIs(self.ui.handle("重新打开抖音"), Status.SUCCESS)
        self.assertIs(self.ui.handle("打开抖音，给小明发个你好"), Status.FAILED)
        self.inbox.assert_not_called()
        self.ui.brain_loop.assert_not_called()

    def test_missing_content_or_ambiguous_contact(self):
        for cmd in ("打开抖音私信给我的好友小明发条消息", "给小明发消息。",
                    "给他发消息说你好", "抖音给她发消息：收到"):
            self.assertIs(self.ui.handle(cmd), Status.CANCELLED)
        self.launch.assert_not_called()
        self.ui.brain_loop.assert_not_called()

    def test_contact_and_body_are_preserved(self):
        msg = "你好，然后打开微信。"
        for prefix in ("打开抖音私信，给我的好友", "给我的好友", "打开抖音客户端给"):
            parts = split_commands(prefix + "小明发条消息说：" + msg)
            self.assertEqual([route(c) for c in parts], [Intent("send_message", ("抖音", "小明", msg))])
        self.assertIs(self.ui.handle(parts[0]), Status.SUCCESS)
        self.inbox.assert_called_once_with(self.client)
        self.assertEqual(self.ui.brain_loop.call_args.kwargs["client"], self.client)
        self.browser.assert_not_called()

    def test_only_existing_douyin_executable_is_used(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        wrong, exe = folder / "other.exe", folder / "douyin.exe"
        wrong.touch()
        exe.touch()
        candidates = [wrong, folder / "missing" / exe.name, exe]
        with patch.object(desktop, "_douyin_paths", return_value=candidates), \
                patch.object(desktop.subprocess, "Popen") as popen:
            self.assertEqual(desktop.launch_douyin(), exe)
        popen.assert_called_once_with([str(exe)], cwd=str(folder), shell=False)

    def test_switch_away_before_upload(self):
        self.ui.qwen_key = Mock(return_value="test")
        self.ui.ask_yesno = Mock(return_value=True)
        self.ui.hands = Mock()
        self.ui._screenshot = Mock()
        self.ui._screenshot.return_value.size = (300, 200)
        self.active.side_effect = [True, False]
        with patch.object(app, "qwen_chat") as chat:
            status = app.FloatApp.brain_loop(self.ui, "发消息", client=self.client)
        self.assertIs(status, Status.FAILED)
        chat.assert_not_called()

    def test_switch_at_click_position(self):
        self.ui.qwen_key = Mock(return_value="test")
        self.ui.ask_yesno = Mock(return_value=True)
        self.ui.hands = Mock()
        pg = self.ui.hands.return_value
        pg.position.return_value = (150, 100)
        self.ui._screenshot = Mock()
        self.ui._screenshot.return_value.size = (300, 200)
        self.ui._show_click_preview = self.ui._hide_click_preview = self.ui._preview_then = Mock()
        self.ui._yield_to_user = Mock(return_value=True)
        self.active.side_effect = lambda exe, point=None: point is None
        response = {"choices": [{"message": {"content": '{"action":"click","x":500,"y":500}'}}]}
        with patch.object(app, "qwen_chat", return_value=response):
            status = app.FloatApp.brain_loop(self.ui, "发消息", client=self.client)
        self.assertIs(status, Status.FAILED)
        pg.click.assert_not_called()

    def test_search_shortcut_does_not_grant_send(self):
        self.ui.qwen_key = Mock(return_value="test")
        self.ui.ask_yesno = Mock(side_effect=[True, False])
        self.ui.hands = Mock()
        self.ui._screenshot = Mock()
        self.ui._screenshot.return_value.size = (300, 200)
        self.ui._screenshot.return_value.convert.return_value.resize.return_value.tobytes.return_value = b"xyz"
        self.ui._popup_confirm = Mock()
        self.ui._popup_confirm.get.return_value = False
        self.ui._wait_screen_change = Mock()
        replies = [{"choices": [{"message": {"content": '{"action":"hotkey","keys":["' + key + '"]}'}}]}
                   for key in ("ctrl+f", "enter")]
        with patch.object(app, "qwen_chat", side_effect=replies):
            status = app.FloatApp.brain_loop(self.ui, "发消息", client=self.client)
        self.assertIs(status, Status.CANCELLED)
        self.assertIn("enter", self.ui.ask_yesno.call_args.args[1])
        self.ui.hands.return_value.hotkey.assert_called_once_with("ctrl", "f")


@unittest.skipUnless(sys.platform == "win32" and app.tk, "需要 Windows Tk")
class QuietTests(unittest.TestCase):
    def setUp(self):
        self.root = app.tk.Tk()
        self.root.withdraw()
        self.addCleanup(self._close_window)
        with patch.object(app.FloatApp, "start_global_hotkey", return_value=False):
            self.ui = app.FloatApp(self.root)
        self.ui.toggle()
        self.ui.entry.insert(0, "草稿")
        self.dialog = self.enterContext(patch.object(app.messagebox, "askyesno", return_value=False))
        self.enterContext(patch("prototype.quiet_prompt.return_focus"))
        self.enterContext(patch("prototype.quiet_prompt.foreground_window", return_value=0))

    def _close_window(self):
        # Tcl 必须在创建它的主线程回收，不能留到后续的工作线程触发 GC。
        self.root.update_idletasks()
        self.root.destroy()
        self.ui = self.root = None
        gc.collect()

    def test_inline_click_preserves_draft_without_speech(self):
        def approve():
            for frame in self.root.winfo_children():
                for child in frame.winfo_children():
                    if isinstance(child, app.tk.Button) and child.cget("text") == "仅此一次":
                        child.invoke()
                        return
            self.ui.stop()

        self.root.after(10, approve)
        with patch.object(self.ui, "speak") as speak:
            self.assertTrue(self.ui.ask_yesno("测试", "同意一次"))
        speak.assert_not_called()
        self.dialog.assert_not_called()
        self.assertEqual(self.ui.entry.get(), "草稿")

    def test_timeout_and_stop_cancel(self):
        self.assertFalse(ask_inline(self.ui, "测试", "超时", timeout=.01))
        self.root.after(10, self.ui.stop)
        self.assertFalse(self.ui.ask_yesno("测试", "停止"))
        self.dialog.assert_not_called()

    def test_mic_consent_uses_panel_after_previous_stop(self):
        self.ui.stop()
        self.root.after(10, self.ui.stop_listening)
        self.assertFalse(self.ui._voice_consent("语音", "取消"))
        self.dialog.assert_not_called()

    def test_popup_is_optional_and_silent(self):
        self.ui._popup_confirm.set(True)
        with patch.object(self.ui, "speak") as speak:
            self.assertFalse(self.ui.ask_yesno("测试", "确认"))
        speak.assert_not_called()
        self.dialog.assert_called_once_with("测试", "确认", default="no")

    def test_default_speech_is_off(self):
        with patch.object(app.threading, "Thread") as thread:
            self.ui.speak("做完了。")
            thread.assert_not_called()
            self.ui._speak_enabled = True
            self.ui.speak("做完了。")
            thread.return_value.start.assert_called_once()
