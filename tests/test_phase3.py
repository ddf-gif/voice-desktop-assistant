"""第三阶段回归，模型、输入和私信只走测试替身。"""
import json
import unittest

from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from prototype import assistant_float as app
from prototype.commands import Intent, parse_channel_send, parse_interrupt, route, split_commands
from prototype.desktop_apps import same_instance, target_changed
from prototype.tasks import Status
from tests.test_workflows import fake_app


class MessageTests(unittest.TestCase):
    def test_veto_before_dispatch(self):
        for cmd in ("不要给小明发消息说你好", "别在抖音给小明发个你好", "先别发",
                    "先不要打开微信", "给小明发消息说你好，算了别发了",
                    "微信给小明发消息说在吗，先别发送", "给小明发消息说你好然后取消发送",
                    "不需要给小明发消息", "先别动", "给小明发消息说你好，先不要发，等我确认",
                    "给小明发条消息，先别发送给他", "不要删除第2页图片", "不要打开微信然后给小明发消息说你好"):
            with self.subTest(cmd=cmd):
                ui = fake_app()
                ui.handle = Mock()
                self.assertEqual(parse_interrupt(cmd), ("stop", None))
                self.assertIsNone(parse_channel_send(cmd))
                self.assertEqual(route(cmd).action, "interrupt")
                self.assertIs(ui.run(cmd), Status.STOPPED)
                ui.handle.assert_not_called()

    def test_channel_bound_to_header(self):
        body = "晚上见，别迟到，然后打开抖音。"
        for header in ("给小明发一条 微 信 消息说", "给小明发一条微信消息说", "帮我给小明发条微信：", "给小明发送一个微信消息说",
                       "打开微信，然后给小明发消息说", "用微信给小明发条消息说",
                       "在微信里给小明发消息说", "微信，给小明发个消息说"):
            with self.subTest(header=header):
                self.assertEqual([route(c) for c in split_commands(header + body)],
                                 [Intent("send_message", ("微信", "小明", body))])
        self.assertEqual(parse_channel_send("给小明发消息说不要打开微信"), ("抖音", "小明", "不要打开微信"))

    def test_unknown_or_conflicting_channel_cannot_fall_through(self):
        for cmd in ("用QQ给小明发消息说你好", "企业微信给小明发消息说你好", "打开QQ，然后给小明发消息说你好",
                    "抖音给小明发微信说你好", "打开微信，然后给小明发抖音私信说你好",
                    "给我发消息说你好", "给小明发条快手私信说你好", "给小明发条QQ消息说你好", "如果给小明发消息说你好", "给小明和小红发消息说你好"):
            with self.subTest(cmd=cmd):
                self.assertIsNone(parse_channel_send(cmd))
                ui = fake_app()
                ui.open_app = ui.brain_loop = ui.send_message = Mock()
                self.assertIs(ui.run(cmd), Status.CANCELLED)
                ui.send_message.assert_not_called()


    def test_stop_clears_queued_message(self):
        ui = fake_app()
        ui._submit_cmd("打开计算器")
        ui._submit_cmd("给小明发消息说你好")
        ui._send_text("先别发了")
        self.assertTrue(ui._stop.is_set())
        self.assertFalse(ui._pending_cmds)

    def test_wechat_title_in_browser_does_not_authorize(self):
        ui = fake_app()
        ui._foreground_title.return_value = "微信 - Microsoft Edge"
        ui.open_app = Mock(return_value=Status.SUCCESS)
        ui.brain_loop = Mock()
        with patch.object(app, "wechat_executable", return_value="Weixin.exe"), \
                patch.object(app, "client_active", return_value=False), \
                patch.object(app, "wait_until", side_effect=lambda fn, **kw: fn()), \
                patch.object(app, "input_message") as send:
            self.assertIs(ui.run("给小明发一条微信消息说你好"), Status.FAILED)
            ui.brain_loop.assert_not_called()
            send.assert_not_called()


class WindowTests(unittest.TestCase):
    original = (10, 11, (0, 0, 400, 200), 1234)
    moved = (10, 11, (60, 0, 460, 200), 1234)

    def setUp(self):
        self.ui = fake_app()
        self.ui._screen_allowed = True
        self.pg = self.ui.hands.return_value
        self.pg.position.return_value = (300, 100)
        self.window = self.enterContext(patch.object(app, "visual_window", return_value=self.original))
        self.model = self.enterContext(patch.object(app, "qwen_chat"))
        self.blank = Image.new("RGB", (400, 200), "white")
        self.changed = self.blank.copy()
        ImageDraw.Draw(self.changed).rectangle((75, 89, 125, 111), fill="black")
        self.ui._screenshot = Mock(return_value=self.blank)

    def test_only_local_changes_count(self):
        self.assertTrue(target_changed(self.blank, self.changed, (100, 100)))
        self.assertFalse(target_changed(self.blank, self.changed, (300, 100)))
        self.assertTrue(same_instance(self.original, self.moved))
        self.assertFalse(same_instance(self.original, (*self.original[:3], 5678)))

    def test_named_control_never_uses_cloud_or_retries(self):
        with patch.object(app, "operate_control", side_effect=[True, False]) as control:
            self.assertIs(self.ui.run("点击下一页按钮"), Status.SUCCESS)
            control.assert_called_once_with(self.original, "下一页", False, self.ui._stop)
            self.assertIs(self.ui.run("聚焦搜索框"), Status.FAILED)
            self.assertEqual(control.call_count, 2)
        self.ui.hands.assert_not_called()
        self.model.assert_not_called()
        for action in ("点击发送按钮", "点击删除", "点击支付"):
            self.assertNotEqual(route(action).action, "native_control")

    def test_native_control_obeys_strict_confirmation(self):
        self.ui._popup_confirm = Mock()
        self.ui._popup_confirm.get.return_value = True
        with patch.object(app, "operate_control") as control:
            self.assertIs(self.ui.run("点击搜索"), Status.CANCELLED)
            control.assert_not_called()

    def simulate(self, change):
        replies = iter([dict(action="click", x=250, y=500), dict(action="click", x=750, y=500),
                        dict(action="done")])

        def reply(*args, **kwargs):
            if self.model.call_count == 1:
                change()
            return {"choices": [{"message": {"content": json.dumps(next(replies))}}]}

        self.model.side_effect = reply
        return self.ui.brain_loop("查看下一页", max_steps=3)

    def test_move_causes_new_plan_only_new_position_clicked(self):
        result = self.simulate(lambda: setattr(self.window, "return_value", self.moved))
        self.assertIs(result, Status.SUCCESS)
        self.assertEqual(self.model.call_count, 3)
        self.pg.moveTo.assert_called_once_with(300, 100, duration=0.6)
        self.pg.click.assert_called_once()

    def test_pixel_change_discards_click_even_when_bounds_identical(self):
        result = self.simulate(lambda: setattr(self.ui._screenshot, "return_value", self.changed))
        self.assertIs(result, Status.SUCCESS)
        self.pg.moveTo.assert_called_once_with(300, 100, duration=0.6)
        self.pg.click.assert_called_once()

    def test_process_reuse_stops_without_replan(self):
        other = (*self.original[:3], 9999)
        self.assertIs(self.simulate(lambda: setattr(self.window, "return_value", other)), Status.FAILED)
        self.model.assert_called_once()
        self.pg.click.assert_not_called()

    def test_switch_during_capture_never_uploads(self):
        self.ui._screenshot.side_effect = lambda pg: setattr(self.window, "return_value", None) or self.blank
        self.assertIs(self.ui.brain_loop("查看下一页"), Status.FAILED)
        self.model.assert_not_called()
