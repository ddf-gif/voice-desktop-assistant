"""指令分流、迟到语音和 Office 失败路径的离线回归。"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from pptx import Presentation

from prototype import assistant_float as app
from prototype.commands import Intent, route
from prototype.deck_design import slide_titles
from prototype.image_search import image_query, travel_destination
from prototype.office import com_close_pres


class CommandTests(unittest.TestCase):
    def test_ppt_with_topic(self):
        for cmd in ("新建演示文稿，主题是苏州三日游", "创建PPT文件，主题为苏州三日游",
                    "在桌面上建一个演示文稿，关于苏州三日游"):
            with self.subTest(cmd=cmd):
                self.assertEqual(route(cmd), Intent("make_ppt", ("苏州三日游",)))
        self.assertEqual(route("用 WPS 创建PPT文件，主题为苏州三日游"),
                         Intent("make_ppt", ("苏州三日游", True)))

    def test_blank_and_named_ppt(self):
        for cmd, name in (("新建演示文稿", "新建演示文稿"), ("新建演示文稿叫作业", "作业"),
                          ("创建PPT文件名为关于旅行", "关于旅行")):
            self.assertEqual(route(cmd), Intent("create_desktop_item", ("pptx", name)))

    def test_travel_topic(self):
        for topic, city in (("苏州2天自由行", "苏州"), ("杭州三日游", "杭州"),
                            ("5天的成都自驾游攻略", "成都")):
            with self.subTest(topic=topic):
                self.assertEqual(travel_destination(topic), city)
                self.assertEqual(image_query(topic, "美食推荐"), city + "特色美食")
                self.assertIn("抵达" + city + "，", app.content_for(topic, "行程概览"))
        self.assertNotIn("行程概览", slide_titles("今日游戏行业报告"))


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"VOICE_ASSISTANT_LOCAL_ONLY": "0"}))
        self.ui = app.FloatApp.__new__(app.FloatApp)
        self.ui.root = Mock()
        self.ui.expanded = True
        self.ui.entry = Mock()
        self.ui.say = self.ui.show_error = Mock()
        self.ui._voice_winh = Mock()
        self.ui.qwen_key = Mock(return_value="")
        self.session, self.event = self.ui._begin_listen_session()

    def test_restart_signals_old_recorder(self):
        _, new = self.ui._begin_listen_session()
        self.assertTrue(self.event.is_set())
        self.assertFalse(new.is_set())

    @patch.object(app.threading, "Timer")
    @patch.object(app, "WinMMMic")
    def test_review_timeout_survives_reconnect(self, microphone, timer):
        self.ui._review_voice = True
        self.ui._input_device = 0
        microphone.return_value.read.return_value = b"\x01\x00"
        for _ in range(2):
            ws = Mock()
            connection = app.threading.Event()
            ws.send.side_effect = lambda *_: connection.set()
            self.ui._pump_mic(ws, self.event, connection)
        timer.assert_called_once()
        seconds, expire = timer.call_args.args
        self.assertEqual(seconds, 20)
        timer.return_value.start.assert_called_once()
        expire()
        self.assertTrue(self.event.is_set())
        self.assertFalse(self.ui._listening)

    @patch.object(app.threading, "Timer")
    def test_late_timeout_cannot_stop_new_recording(self, timer):
        self.ui._start_review_timer(self.session)
        _, new = self.ui._begin_listen_session()
        timer.return_value.cancel.assert_called_once()
        timer.call_args.args[1]()
        self.assertFalse(new.is_set())
        self.assertTrue(self.ui._listening)

    def test_stop_during_review_cancels_submission(self):
        self.ui._review_voice = True
        self.ui._send_text = Mock()
        self.ui.entry.get.return_value = "原有草稿"

        def stop(*args, **kwargs):
            self.ui.stop_listening()
            return "打开计算器"

        with patch("tkinter.simpledialog.askstring", side_effect=stop) as dialog:
            self.ui._on_sentence(app.SentenceAssembler(), "打开计算器", True, self.session)
        dialog.assert_called_once()
        self.ui._send_text.assert_not_called()

    def test_dictation_requires_consent(self):
        with patch.object(app.sys, "platform", "win32"), \
                patch.object(app.messagebox, "askyesno", return_value=False) as ask:
            self.ui._listen_error("连接失败", self.session)
        self.ui._voice_winh.assert_not_called()
        ask.assert_called_once()
        self.assertEqual(ask.call_args.kwargs["default"], "no")

    def test_old_consent_cannot_start_dictation(self):
        def restart(*args, **kwargs):
            self.ui._begin_listen_session()
            return True

        with patch.object(app.sys, "platform", "win32"), \
                patch.object(app.messagebox, "askyesno", side_effect=restart) as ask:
            self.ui._listen_error("连接失败", self.session)
        ask.assert_called_once()
        self.ui._voice_winh.assert_not_called()
        self.assertTrue(self.ui._listening)

    def test_approved_dictation(self):
        with patch.object(app.sys, "platform", "win32"), \
                patch.object(app.messagebox, "askyesno", return_value=True):
            self.ui._listen_error("连接失败", self.session)
        self.ui._voice_winh.assert_called_once()


class OfficeTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(app, "DESKTOP", self.folder))
        self.enterContext(patch.object(app, "find_wps", return_value=None))
        self.open = self.enterContext(patch.object(app.os, "startfile", create=True))
        self.ui = app.FloatApp.__new__(app.FloatApp)
        self.ui._ensure_concurrency()
        self.ui.say = Mock()

    def test_cleanup_only_closes_verified_empty_presentation(self):
        for count in (1, None, 0):
            pres = Mock(Saved=False)
            pres.Slides.Count = count
            com_close_pres(pres)
            self.assertEqual(pres.Close.call_count, int(count == 0))
            self.assertEqual(pres.Saved, count == 0)

    def test_missing_viewers_do_not_prevent_saving(self):
        self.open.side_effect = OSError("无关联应用")
        with patch.object(app, "find_wps", return_value="missing.exe"), \
                patch.object(app.subprocess, "Popen", side_effect=FileNotFoundError):
            result = self.ui._make_ppt_file("汇报", ["汇报"], {}, {})
        self.assertEqual(result, app.Status.PARTIAL)
        self.assertEqual(len(Presentation(self.ui._last_ppt).slides), 1)

    def test_broken_wps_uses_file_association_once(self):
        with patch.object(app, "find_wps", return_value="missing.exe"), \
                patch.object(app.subprocess, "Popen", side_effect=FileNotFoundError) as launch:
            result = self.ui._make_ppt_file("汇报", ["汇报"], {}, {})
        self.assertEqual(result, app.Status.SUCCESS)
        launch.assert_called_once_with(["missing.exe", self.ui._last_ppt])
        self.open.assert_called_once_with(Path(self.ui._last_ppt))

    def test_notes_only_cite_inserted_images(self):
        image = Path(app.__file__).with_name("mascot.png")
        images = {0: (str(image), "来源甲"), 1: (str(self.folder / "missing.png"), "来源乙")}
        result = self.ui._make_ppt_file("汇报", ["汇报", "正文"], {}, images)
        notes = Presentation(self.ui._last_ppt).slides[-1].notes_slide.notes_text_frame.text
        self.assertIn("来源甲", notes)
        self.assertNotIn("来源乙", notes)
        self.assertEqual(result, app.Status.PARTIAL)
