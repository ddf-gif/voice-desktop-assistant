"""抖音会话回归。模拟窗口、键盘、鼠标和模型，不访问真实联系人。"""
import json
import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from prototype import assistant_float as app
from prototype import desktop_apps as desktop
from prototype import douyin_chat as chat
from prototype.tasks import Status


class OpenChatTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"VOICE_ASSISTANT_LOCAL_ONLY": "0"}))
        ui = self.ui = app.FloatApp.__new__(app.FloatApp)
        ui._ensure_concurrency()
        ui.say = Mock()
        ui.hands = Mock()
        self.pg = ui.hands.return_value
        ui._yield_to_user = Mock(return_value=True)
        ui.ask_yesno = Mock(return_value=True)
        ui._stop.wait = Mock(side_effect=lambda timeout: ui._stop.is_set())
        ui.open_app = Mock(return_value=Status.SUCCESS)
        ui._douyin_exe = Path("douyin.exe")
        ui.brain_loop = Mock(return_value=Status.SUCCESS)
        self.active = self.enterContext(patch.object(app, "client_active", return_value=True))
        self.window = self.enterContext(patch.object(app, "visual_window", return_value=(31, 2, (0, 0, 1200, 800))))
        self.editor = self.enterContext(patch.object(app, "inspect_chat"))
        self.type_text = self.enterContext(patch.object(app, "input_message", return_value=True))
        self.inbox = self.enterContext(patch.object(app, "douyin_inbox"))
        self.model = self.enterContext(patch.object(app, "qwen_chat"))
        self.empty = chat.ChatEditor(31, (1040, 710), "empty", True)
        self.matched = replace(self.empty, state="matched")

    def send(self):
        return self.ui.handle("给小明发消息说你好")

    def enable_direct(self):
        self.ui._direct_chat = Mock()
        self.ui._direct_chat.get.return_value = True
        self.ui._popup_confirm = Mock()
        self.ui._popup_confirm.get.return_value = False
        self.ui._review_voice = True
        self.ui.speak = Mock()
        self.ui._launch = self.ui._run_claimed

    def test_opt_in_skips_prompt_only_for_reviewed_command(self):
        self.enable_direct()
        self.editor.side_effect = [self.empty, self.empty, self.matched, self.empty]
        self.ui._send_text("给小明发消息说你好")
        self.ui.ask_yesno.assert_not_called()
        self.pg.press.assert_called_once_with("enter")
        self.assertFalse(self.ui._reviewed_command)

    def test_opt_in_never_skips_contact_recheck(self):
        self.enable_direct()
        self.editor.side_effect = [self.empty, replace(self.empty, state="different")]
        self.ui._send_text("给小明发消息说你好")
        self.type_text.assert_not_called()
        self.pg.press.assert_not_called()

    def test_auto_submitted_command_and_strict_mode_require_confirmation(self):
        self.enable_direct()
        self.ui.ask_yesno.return_value = False
        self.editor.return_value = self.empty
        self.ui.run("给小明发消息说你好")
        self.ui._popup_confirm.get.return_value = True
        self.ui._send_text("给小明发消息说你好")
        self.ui._popup_confirm.get.return_value = False
        self.ui._review_voice = False
        self.ui._send_text("给小明发消息说你好")
        self.assertEqual(self.ui.ask_yesno.call_count, 3)
        self.type_text.assert_not_called()

    def test_review_does_not_transfer_to_queued_command(self):
        self.enable_direct()
        self.ui._submit_cmd("给小明发消息说你好")
        self.ui._submit_cmd("给小明发消息说再见")
        self.editor.side_effect = [self.empty, self.empty, self.matched, self.empty, self.empty]
        self.ui.ask_yesno.return_value = False
        self.ui._run_claimed("给小明发消息说你好", reviewed=True)
        self.ui.ask_yesno.assert_called_once()
        self.assertIn("再见", self.ui.ask_yesno.call_args.args[1])
        self.type_text.assert_called_once_with("你好")
        self.pg.press.assert_called_once_with("enter")

    def test_reuse_chat_without_toggling_inbox_or_upload(self):
        self.editor.side_effect = [self.empty, self.empty, self.matched, self.empty]
        self.assertIs(self.send(), Status.SUCCESS)
        self.inbox.assert_not_called()
        self.ui.brain_loop.assert_not_called()
        self.model.assert_not_called()
        self.ui.hands.assert_called_once_with(check_screen=False)
        self.ui.ask_yesno.assert_called_once()
        self.assertIn("小明", self.ui.ask_yesno.call_args.args[1])
        self.assertIn("你好", self.ui.ask_yesno.call_args.args[1])
        self.pg.click.assert_not_called()
        self.type_text.assert_called_once_with("你好")
        self.assertEqual(self.editor.call_args_list[2].args, (self.ui._douyin_exe, "小明", "你好"))
        self.pg.press.assert_called_once_with("enter")

    def test_does_not_relaunch_foreground_client(self):
        with patch.object(desktop, "find_douyin", return_value=self.ui._douyin_exe), \
                patch.object(desktop, "client_active", return_value=True), \
                patch.object(desktop.subprocess, "Popen") as launch:
            self.assertEqual(desktop.launch_douyin(), self.ui._douyin_exe)
            launch.assert_not_called()

    def test_wrapped_text_rechecks_new_center_without_clicking(self):
        expanded = replace(self.matched, point=(1040, 660))
        self.editor.side_effect = [self.empty, self.empty, expanded, self.empty]
        self.assertIs(self.send(), Status.SUCCESS)
        self.assertIn((expanded.point,), [call.args for call in self.window.call_args_list])
        self.pg.click.assert_not_called()
        self.pg.press.assert_called_once_with("enter")

    def test_wrapped_text_covered_by_other_window_stops(self):
        expanded = replace(self.matched, point=(1040, 660))
        self.window.side_effect = lambda point: None if point == expanded.point else (31, 2, (0, 0, 1200, 800))
        self.editor.side_effect = [self.empty, self.empty, expanded]
        self.assertIs(self.send(), Status.PARTIAL)
        self.pg.press.assert_not_called()

    def test_native_focus_and_recheck_an_unfocused_editor(self):
        unfocused = replace(self.empty, focused=False)
        self.editor.side_effect = [unfocused, unfocused, self.empty, self.empty, self.matched, self.empty]
        self.assertIs(self.send(), Status.SUCCESS)
        self.pg.click.assert_not_called()
        self.assertEqual(self.editor.call_args_list[2].kwargs, {"focus_window": 31})
        self.pg.press.assert_called_once_with("enter")

    def test_lost_focus_after_native_focus_never_types(self):
        self.editor.return_value = replace(self.empty, focused=False)
        self.assertIs(self.send(), Status.FAILED)
        self.pg.click.assert_not_called()
        self.type_text.assert_not_called()
        self.pg.press.assert_not_called()

    def test_relocate_after_window_move_requires_stable_second_read(self):
        moved = replace(self.empty, point=(940, 610))
        initial = self.window.return_value
        active = (31, 2, (-100, -100, 1100, 700))
        self.window.side_effect = lambda point: initial if point == self.empty.point else active
        self.editor.side_effect = [self.empty, moved, moved, replace(moved, state="matched"), moved]
        self.assertIs(self.send(), Status.SUCCESS)
        self.type_text.assert_called_once_with("你好")
        self.pg.press.assert_called_once_with("enter")
        self.pg.click.assert_not_called()

    def test_relocated_editor_cannot_change_contact(self):
        moved = replace(self.empty, point=(940, 610))
        initial = self.window.return_value
        self.window.side_effect = lambda point: initial if point == self.empty.point else (31, 2, (-100, -100, 1100, 700))
        self.editor.side_effect = [self.empty, moved, replace(moved, state="different")]
        self.assertIs(self.send(), Status.FAILED)
        self.type_text.assert_not_called()
        self.pg.press.assert_not_called()

    def test_wechat_requires_review_and_no_model_body(self):
        self.enable_direct()
        self.ui._reviewed_command = True
        with patch.object(app, "wechat_executable", return_value=Path("Weixin.exe")):
            self.editor.side_effect = [self.empty, self.empty, self.matched, self.empty]
            self.assertIs(self.ui.handle("给小明发一条微信消息说你好"), Status.SUCCESS)
            self.ui.open_app.assert_called_once_with("微信")
            self.ui.ask_yesno.assert_called_once()
            self.pg.press.assert_called_once_with("enter")
            self.editor.side_effect = [None]
            self.ui.handle("给小明发一条微信消息说测试正文")
            args, kw = self.ui.brain_loop.call_args
            self.assertNotIn("测试正文", args[0] + kw["summary"])
            self.assertEqual(kw["chat"], ("小明", "测试正文"))
            self.inbox.assert_not_called()

    def test_other_app_covers_input(self):
        self.editor.return_value = self.empty
        self.window.return_value = None
        self.assertIs(self.send(), Status.FAILED)
        self.ui.ask_yesno.assert_not_called()
        self.type_text.assert_not_called()

    def test_existing_draft_is_untouched(self):
        self.editor.return_value = replace(self.empty, state="draft")
        self.assertIs(self.send(), Status.CANCELLED)
        self.ui.ask_yesno.assert_not_called()
        self.ui.hands.assert_not_called()
        self.inbox.assert_not_called()
        self.type_text.assert_not_called()

    def test_cancel_before_input(self):
        self.ui.ask_yesno.return_value = False
        self.editor.return_value = self.empty
        self.assertIs(self.send(), Status.CANCELLED)
        self.type_text.assert_not_called()
        self.pg.press.assert_not_called()

    def test_target_changes_before_typing(self):
        for change in (None, replace(self.empty, state="different"), replace(self.empty, state="draft"),
                       replace(self.empty, window=32), replace(self.empty, point=(300, 607))):
            with self.subTest(change=change):
                self.editor.side_effect = [self.empty, change]
                self.assertIs(self.send(), Status.FAILED)
                self.type_text.assert_not_called()
                self.pg.press.assert_not_called()

    def test_no_enter_on_mismatch_or_lost_focus(self):
        for change in (None, self.empty, replace(self.matched, state="draft"),
                       replace(self.matched, state="different"), replace(self.matched, focused=False),
                       replace(self.matched, window=55)):
            with self.subTest(change=change):
                self.editor.side_effect = [self.empty, self.empty, change]
                self.assertIs(self.send(), Status.PARTIAL)
                self.pg.press.assert_not_called()

    def test_incomplete_input_is_never_sent(self):
        self.editor.return_value = self.empty
        self.type_text.return_value = False
        self.assertIs(self.send(), Status.PARTIAL)
        self.pg.press.assert_not_called()

    def test_stop_after_input(self):
        self.editor.return_value = self.empty
        self.type_text.side_effect = lambda text: self.ui._stop.set() or True
        self.assertIs(self.send(), Status.STOPPED)
        self.pg.press.assert_not_called()

    def test_no_retry_when_submission_uncertain(self):
        self.editor.side_effect = [self.empty, self.empty, self.matched, None]
        self.assertIs(self.send(), Status.PARTIAL)
        self.type_text.assert_called_once()
        self.pg.press.assert_called_once_with("enter")

    def test_other_chat_search_keeps_body_out_of_prompt(self):
        self.editor.return_value = replace(self.empty, state="different")
        self.assertIs(self.send(), Status.SUCCESS)
        self.inbox.assert_not_called()
        args, kwargs = self.ui.brain_loop.call_args
        self.assertNotIn("你好", args[0] + kwargs["summary"])
        self.assertEqual(kwargs["chat"], ("小明", "你好"))
        self.type_text.assert_not_called()

    def navigate(self, action):
        self.ui.qwen_key = Mock(return_value="offline")
        self.ui._screen_allowed = True
        self.ui._foreground_title = Mock(return_value="抖音")
        self.ui._screenshot = Mock()
        self.ui._screenshot.return_value.size = (1200, 800)
        self.model.return_value = {"choices": [{"message": {"content": json.dumps(action)}}]}
        return app.FloatApp.brain_loop(self.ui, "查找小明", max_steps=1, client=self.ui._douyin_exe,
                                       chat=("小明", "你好"))

    def test_chat_opens_while_model_is_thinking_discard_old_click(self):
        self.editor.side_effect = [None, self.empty]
        self.ui._send_to_open_chat = Mock(return_value=Status.SUCCESS)
        self.assertIs(self.navigate(dict(action="click", x=500, y=500)), Status.SUCCESS)
        self.ui._send_to_open_chat.assert_called_once_with(self.ui._douyin_exe, "小明", "你好", self.empty)
        self.pg.click.assert_not_called()

    def test_model_cannot_declare_success_type_body_or_send(self):
        self.editor.return_value = None
        for action, status in ((dict(action="done"), Status.PARTIAL),
                               (dict(action="type", text="你好"), Status.FAILED),
                               (dict(action="hotkey", keys=["return"]), Status.FAILED)):
            self.assertIs(self.navigate(action), status)
        self.type_text.assert_not_called()
        self.pg.press.assert_not_called()
        self.pg.hotkey.assert_not_called()


class PanelTests(unittest.TestCase):
    def setUp(self):
        ui = self.ui = app.FloatApp.__new__(app.FloatApp)
        ui._ensure_concurrency()
        ui._hide_bubble = Mock()
        ui._virtual_bounds = Mock(return_value=(0, 0, 2560, 1600))
        self.pos = (2104, 1314)
        ui.root = Mock()
        ui.root.winfo_x.side_effect = lambda: self.pos[0]
        ui.root.winfo_y.side_effect = lambda: self.pos[1]
        ui.root.winfo_width.return_value = 420
        ui.root.winfo_height.return_value = 190
        ui.root.geometry.side_effect = lambda xy: setattr(self, "pos", tuple(map(int, xy[1:].split("+"))))

    def test_panel_moves_before_hit_test_and_restores_on_error(self):
        original = self.pos

        def run(*args):
            self.ui._clear_action_point((2070, 1328))
            self.assertLess(self.pos[1] + 190, 1328)
            raise RuntimeError("interrupted")

        self.ui.send_message = run
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.ui.handle("给小明发消息说你好")
        self.assertEqual(self.pos, original)

    def test_leave_user_drag_in_place(self):
        self.ui._clear_action_point((200, 300))
        self.ui.root.geometry.assert_not_called()
        self.ui._clear_action_point((2222, 1330))
        self.pos = (400, 500)
        self.ui._restore_action_panel()
        self.assertEqual(self.pos, (400, 500))


@unittest.skipUnless(sys.platform == "win32", "Windows 桌面接口")
class WindowsAdapterTests(unittest.TestCase):
    def test_read_only_check_uses_stdin_and_rejects_stale_window(self):
        with patch.object(chat, "foreground_window", side_effect=[31, 31, 31, 31, 31, 32]), \
                patch.object(chat, "client_active", return_value=True), \
                patch.object(chat.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = b'{"x":100,"y":250,"state":"matched","focused":true}'
            body = '测试"$x"'
            self.assertEqual(chat.inspect_chat("app", "小明", body), chat.ChatEditor(31, (100, 250), "matched", True))
            args, kwargs = run.call_args
            self.assertNotIn(body, str(args))
            self.assertNotIn("小明", str(args))
            self.assertEqual(json.loads(kwargs["input"]), dict(window=31, contact="小明", expected=body))
            self.assertIsNone(chat.inspect_chat("app", "小明", body))

    def test_unicode_text_never_generates_key_shortcuts_or_enter(self):
        events = []

        def record(count, inputs, size):
            for entry in inputs:
                key = entry.payload.key
                events.append((entry.kind, key.vk, key.scan, key.flags))
            return count

        with patch("ctypes.windll.user32.SendInput", side_effect=record) as sender:
            for invalid in ("", "   ", "测试\n", "a\rb", "a\tb", "字" * 501):
                self.assertFalse(chat.input_message(invalid))
            sender.assert_not_called()
            self.assertTrue(chat.input_message("好🌷"))
            sender.assert_called_once()
        self.assertEqual(events, [(1, 0, code, flag) for code in (ord("好"), 0xD83C, 0xDF37)
                                  for flag in (4, 6)])
