"""离线工作流回归测试。通过模拟界面、模型和系统接口避免真实桌面操作。"""
import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from prototype import assistant_float as app
from prototype.action_policy import action_prompt
from prototype.commands import Intent, route, split_commands
from prototype.tasks import Status


def fake_app():
    ui = app.FloatApp.__new__(app.FloatApp)
    ui._ensure_concurrency()
    ui.say = Mock()
    ui.speak = Mock()
    ui.ask_yesno = Mock(return_value=False)
    ui.show_info = Mock()
    ui.show_error = Mock()
    ui._foreground_title = Mock(return_value="文档")
    ui.qwen_key = Mock(return_value="test-only")
    ui.hands = Mock()
    ui._wait_screen_change = Mock()
    ui._yield_to_user = Mock(return_value=True)
    ui._preview_then = Mock()
    ui._show_click_preview = Mock()
    ui._hide_click_preview = Mock()
    ui._show_interim = Mock()
    ui.set_clipboard = Mock(return_value=True)
    return ui


class RoutingTests(unittest.TestCase):
    def test_ppt_is_an_object(self):
        for text, expected in {
            "打开桌面上的汇报.pptx": Intent("open_desktop_file", ("汇报.pptx",)),
            "删除桌面上的汇报.pptx": Intent("delete_desktop_item", ("汇报.pptx",)),
            "删除图片.png": Intent("delete_desktop_item", ("图片.png",)),
            "把周报.PPTX改名为计划": Intent("rename_desktop_item", ("周报.PPTX", "计划")),
            "关闭PPT": Intent("close_app", ("PPT",)),
            "新建PPT文件叫作业": Intent("create_desktop_item", ("pptx", "作业")),
            "制作关于南京的PPT": Intent("make_ppt", ("南京",)),
            "打开PPT": Intent("open_app", ("PPT",)),
            "删除第十二页的图片": Intent("edit_ppt_picture", ("delete", 11, None)),
            "删掉第二十一页的图片": Intent("edit_ppt_picture", ("delete", 20, None)),
        }.items():
            with self.subTest(text=text):
                self.assertEqual(route(text), expected)

    def test_message_content_is_not_an_instruction(self):
        for prefix in ("用微信", "打开微信，然后", "打开微信，", "在微信里"):
            text = "明天讲PPT，然后删除汇报.pptx，打开微信吧！"
            cmd = prefix + "给小明发消息：" + text
            with self.subTest(prefix=prefix):
                self.assertEqual([route(x) for x in split_commands(cmd)],
                                 [Intent("send_message", ("微信", "小明", text))])

    def test_sequence(self):
        self.assertEqual(split_commands("打开QQ然后关闭微信，再打开下载文件夹"),
                         ["打开QQ", "关闭微信", "打开下载文件夹"])

    def test_dispatch(self):
        ui = fake_app()
        ui.make_ppt = Mock()
        ui.open_desktop_file = Mock(return_value=Status.SUCCESS)
        self.assertIs(ui.run("打开桌面上的汇报.pptx"), Status.SUCCESS)
        ui.open_desktop_file.assert_called_once_with("汇报.pptx")
        ui.make_ppt.assert_not_called()


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.ui = fake_app()

    def test_cancel_prevents_further_steps_and_false_success(self):
        with TemporaryDirectory() as d, patch.object(app, "DESKTOP", Path(d)), \
                patch.object(app, "move_to_recycle_bin") as recycle:
            target = Path(d) / "汇报.pptx"
            target.write_bytes(b"unchanged")
            self.ui.open_app = Mock()
            status = self.ui.run("删除汇报.pptx然后打开微信")
            self.assertIs(status, Status.CANCELLED)
            self.ui.open_app.assert_not_called()
            self.ui.speak.assert_not_called()
            recycle.assert_not_called()
            self.assertEqual(target.read_bytes(), b"unchanged")

    def test_missing_file_never_means_success(self):
        with TemporaryDirectory() as d, patch.object(app, "DESKTOP", Path(d)):
            self.assertIs(self.ui.run("打开桌面上的不存在.txt"), Status.FAILED)
            self.ui.speak.assert_not_called()

    def test_stop_between_claim_and_launch(self):
        ui = self.ui
        ui.handle = Mock()
        ui._submit_cmd("打开微信")
        ui._submit_cmd("打开记事本")
        ui.stop()
        self.assertIs(ui._run_claimed("打开微信"), Status.STOPPED)
        ui.handle.assert_not_called()
        self.assertFalse(ui._is_running())

    def test_stop_while_another_thread_waits(self):
        started, release = threading.Event(), threading.Event()
        ui = self.ui

        def delayed(cmd):
            started.set()
            release.wait(3)
            return Status.SUCCESS

        ui.handle = Mock(side_effect=delayed)
        worker = threading.Thread(target=ui.run, args=("打开QQ",))
        worker.start()
        try:
            self.assertTrue(started.wait(2))
            self.assertIs(ui.run("打开微信"), Status.BUSY)
            self.assertIs(ui.run("停止"), Status.STOPPED)
        finally:
            release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        ui.handle.assert_called_once_with("打开QQ")
        ui.speak.assert_not_called()
        self.assertFalse(ui._is_running())

    def test_redirect_cancels_old_generation_only(self):
        ui = self.ui
        ui.handle = Mock(return_value=Status.SUCCESS)
        ui._submit_cmd("打开微信")
        ui._submit_cmd("关闭QQ")
        ui.run("改成打开记事本")
        ui._run_claimed("打开微信")
        ui.handle.assert_called_once_with("打开记事本")

    def test_idle_voice_stop_does_not_launch_a_task(self):
        ui = self.ui
        ui._launch = Mock()
        session, _ = ui._begin_listen_session()
        ui._on_sentence(app.SentenceAssembler(), "停止", True, session)
        ui._launch.assert_not_called()

    def test_failsafe_also_cancels_queue(self):
        class FailSafeException(Exception):
            pass

        ui = self.ui
        ui._submit_cmd("打开微信")
        ui._submit_cmd("打开QQ")
        ui.handle = Mock(side_effect=FailSafeException)
        self.assertIs(ui._run_claimed("打开微信"), Status.STOPPED)
        self.assertEqual(ui.handle.call_count, 1)
        self.assertFalse(ui._is_running())

    def test_stop_during_app_search(self):
        pg = self.ui.hands.return_value
        with patch.object(app, "start_menu_app", side_effect=lambda *a, **k: self.ui.stop()):
            self.assertIs(self.ui.run("打开微信"), Status.STOPPED)
        self.ui.hands.assert_not_called()
        self.ui.set_clipboard.assert_not_called()
        pg.press.assert_not_called()

    def test_unconfirmed_window_cannot_receive_message(self):
        self.ui.open_app = Mock(return_value=Status.SUCCESS)
        self.ui.brain_loop = Mock()
        with patch.object(app, "wait_until", return_value=False):
            self.assertIs(self.ui.run("用微信给小明发消息测试"), Status.FAILED)
        self.ui.brain_loop.assert_not_called()


class VisionTests(unittest.TestCase):
    click = {"action": "click", "x": 500, "y": 500}
    typing = {"action": "type", "x": 500, "y": 500, "text": "消息"}

    def setUp(self):
        self.ui = fake_app()
        self.window = self.enterContext(patch.object(app, "visual_window", return_value=(1, 2, (0, 0, 100, 100))))
        self.pg = self.ui.hands.return_value
        self.pg.position.return_value = (50, 50)
        self.ui._screenshot = Mock()
        self.ui._screenshot.return_value.size = (100, 100)
        self.ui._screenshot.return_value.convert.return_value.resize.return_value.tobytes.return_value = b"abc"
        self.ui.ask_yesno.return_value = True
        self.chat = self.enterContext(patch.object(app, "qwen_chat"))
        self.enterContext(patch.object(app, "append_brain_log"))

    @staticmethod
    def response(action):
        return {"choices": [{"message": {"content": json.dumps(action)}}]}

    def simulate(self, *actions):
        self.chat.side_effect = [self.response(item) for item in actions]
        return self.ui.brain_loop("发送消息", max_steps=len(actions))

    def test_refuse_upload(self):
        self.ui.ask_yesno.return_value = False
        self.assertIs(self.simulate(self.click), Status.CANCELLED)
        self.ui.hands.assert_not_called()
        self.ui._screenshot.assert_not_called()
        self.chat.assert_not_called()

    def test_routine_steps_use_task_permission_only(self):
        self.chat.side_effect = [self.response(self.click),
                                 self.response({"action": "hotkey", "keys": ["ctrl", "f"]}),
                                 self.response(dict(self.typing, text="苏州")), self.response({"action": "done"})]
        self.assertIs(self.ui.brain_loop("在页面查找苏州"), Status.SUCCESS)
        self.ui.ask_yesno.assert_called_once()
        self.assertIn("识屏", self.ui.ask_yesno.call_args.args[0])
        self.ui.set_clipboard.assert_called_once_with("苏州")
        self.assertEqual(self.pg.click.call_count, 2)
        self.ui._show_click_preview.assert_not_called()

    def test_strict_mode_can_be_reenabled(self):
        self.ui._popup_confirm = Mock()
        self.ui._popup_confirm.get.return_value = True
        self.ui.ask_yesno.side_effect = [True, False]
        self.chat.return_value = self.response(self.click)
        self.assertIs(self.ui.brain_loop("查找搜索框"), Status.CANCELLED)
        self.pg.click.assert_not_called()

    def test_window_moved_or_replaced_never_clicks_old_position(self):
        initial = (1, 2, (0, 0, 100, 100))
        for changed in (None, (1, 2, (1, 1, 101, 101)), (3, 4, (0, 0, 100, 100))):
            with self.subTest(changed=changed):
                # 同窗口移动会重新截屏。模拟每次模型返回时窗口又发生了移动。
                calls = 0
                def moving(point=None):
                    nonlocal calls
                    calls += 1
                    if calls <= 2 or changed is None or changed[:2] != initial[:2]:
                        return initial if calls <= 2 else changed
                    offset = calls - 2
                    return (1, 2, (offset, offset, 100 + offset, 100 + offset))
                self.window.side_effect = moving
                self.chat.return_value = self.response(dict(self.click, action="double_click"))
                self.assertIs(self.ui.brain_loop("浏览内容"), Status.FAILED)
        self.pg.doubleClick.assert_not_called()

    def test_model_cannot_launch_by_run_dialog(self):
        for act in (dict(self.typing, text=r"X:\示例应用\douyin.exe"),
                    {"action": "hotkey", "keys": ["win", "r"]}):
            self.ui.ask_yesno.reset_mock()
            self.chat.return_value = self.response(act)
            self.assertIs(self.ui.brain_loop("浏览内容"), Status.FAILED)
            self.ui.ask_yesno.assert_called_once()
        self.pg.click.assert_not_called()
        self.pg.hotkey.assert_not_called()
        self.ui.set_clipboard.assert_not_called()

    def test_stop_during_network(self):
        def reply(*args, **kwargs):
            self.ui.stop()
            return self.response(self.click)
        self.chat.side_effect = reply
        self.ui.run("查看屏幕")
        self.pg.click.assert_not_called()
        self.ui.speak.assert_not_called()

    def test_stop_during_mouse_move(self):
        self.pg.moveTo.side_effect = lambda *args, **kwargs: self.ui.stop()
        self.assertIs(self.simulate(self.click), Status.STOPPED)
        self.pg.click.assert_not_called()

    def test_stop_after_clipboard_change(self):
        self.ui.set_clipboard.side_effect = lambda text: self.ui.stop()
        self.assertIs(self.simulate(self.typing), Status.STOPPED)
        self.pg.hotkey.assert_not_called()

    def test_model_confirm_cannot_grant_next_step(self):
        self.ui.ask_yesno.side_effect = [True, False]
        result = self.simulate({"action": "confirm"}, {"action": "hotkey", "keys": ["enter"]})
        self.assertIs(result, Status.CANCELLED)
        self.assertIn("enter", self.ui.ask_yesno.call_args.args[1])
        self.pg.hotkey.assert_not_called()

    def test_no_reuse_of_permission(self):
        self.ui.ask_yesno.side_effect = [True, True, False]
        self.assertIs(self.simulate(self.click, self.click), Status.CANCELLED)
        self.pg.click.assert_called_once()

    def test_changed_window(self):
        self.ui._foreground_title.side_effect = ["文档", "聊天"]
        self.assertIs(self.simulate(self.typing), Status.FAILED)
        self.pg.click.assert_not_called()
        self.ui.set_clipboard.assert_not_called()

    def test_invalid_model_action(self):
        for action in (dict(self.click, y=-1), dict(self.typing, x=None),
                       dict(self.click, x=float("nan")), {"action": "hotkey", "keys": []}):
            with self.subTest(action=action), self.assertRaises(ValueError):
                action_prompt("测试", action, 100, 100, "文档")

    def test_invalid_position_never_pastes(self):
        self.simulate(dict(self.typing, x=2000))
        self.ui.set_clipboard.assert_not_called()
        self.pg.hotkey.assert_not_called()
