"""新版主题、语音核对与便携版配置的离线回归。"""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from pptx import Presentation
from prototype import assistant_float as app
from prototype.deck_design import slide_titles, theme_for


class PortableTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"VOICE_ASSISTANT_LOCAL_ONLY": "0", "DASHSCOPE_API_KEY": ""}))
        self.ui = app.FloatApp.__new__(app.FloatApp)
        self.ui._ensure_concurrency()
        self.ui.say = Mock()

    def test_frozen_key_uses_exe_folder_not_temp_folder(self):
        with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(self.folder / "demo.exe")):
            self.assertEqual(self.ui.qwen_key(), "")
            (self.folder / "key.txt").write_text("sk-demo", "utf8")
            self.assertEqual(self.ui.qwen_key(), "sk-demo")
            self.ui._session_key = "sk-session"
            self.assertEqual(self.ui.qwen_key(), "sk-session")
            with patch.dict(os.environ, {"VOICE_ASSISTANT_LOCAL_ONLY": "1"}):
                self.assertEqual(self.ui.qwen_key(), "")

    def test_frozen_missing_dependency_never_relaunches_exe_as_pip(self):
        with patch.object(sys, "frozen", True, create=True), \
                patch.dict(os.environ, {"VOICE_ASSISTANT_AUTO_INSTALL": "1"}), \
                patch.object(app.subprocess, "Popen") as start:
            with self.assertRaisesRegex(RuntimeError, "便携版"):
                app.ensure_package(["missing"])
            start.assert_not_called()

    def test_review_ends_session_without_running_command(self):
        session, stop = self.ui._begin_listen_session()
        self.ui._review_voice = True
        self.ui.expanded = True
        self.ui.entry = Mock()
        self.ui.entry.get.return_value = ""
        self.ui._submit_cmd = Mock()
        for text in ("打开记事本", "关闭记事本"):
            self.ui._on_sentence(app.SentenceAssembler(), text, True, session)
        self.ui.entry.insert.assert_called_once_with(0, "打开记事本")
        self.ui._submit_cmd.assert_not_called()
        self.assertTrue(stop.is_set())
        self.assertFalse(self.ui._listening)

    def test_cancelling_review_preserves_typed_draft(self):
        self.ui.expanded = True
        self.ui.entry = Mock()
        self.ui.entry.get.return_value = "未发草稿"
        self.ui._send_text = Mock()
        with patch("tkinter.simpledialog.askstring", return_value=None):
            self.ui.root = Mock()
            self.ui._review_sentence("打开计算器", self.ui._listen_session)
        self.ui._send_text.assert_not_called()
        self.ui.entry.delete.assert_not_called()
        self.ui.entry.insert.assert_not_called()

    def test_continuous_mode_submits_only_final(self):
        session, stop = self.ui._begin_listen_session()
        self.ui._review_voice = False
        self.ui._launch = Mock()
        assembler = app.SentenceAssembler()
        for text, final in (("打开", False), ("打开计算器", True), ("打开计算器。", True)):
            self.ui._on_sentence(assembler, text, final, session)
        self.ui._launch.assert_called_once_with("打开计算器")
        self.assertFalse(stop.is_set())

    def test_widescreen_themes_preserve_editable_text_and_images(self):
        image = Path(app.__file__).with_name("mascot.png")
        names = set()
        for title in ("行程概览", "市场与机会", "背景介绍"):
            slides = ["第一季度工作计划", title, "下一步"]
            names.add(theme_for(slides).label)
            bodies = {title: "说明目标\n检查结果", "下一步": "继续跟进"}
            with patch.object(app, "DESKTOP", self.folder), patch.object(app, "find_wps", return_value=None), \
                    patch.object(app.os, "startfile", create=True):
                self.ui._make_ppt_file(title, slides, bodies, {1: (str(image), "")}, [])
            prs = Presentation(self.ui._last_ppt)
            self.assertAlmostEqual(prs.slide_width / prs.slide_height, 16/9)
            self.assertEqual(prs.slides[1].placeholders[1].text, bodies[title])
            pic, = [s for s in prs.slides[1].shapes if s.shape_type == 13]
            self.assertGreaterEqual(pic.left, prs.slides[1].placeholders[1].left + prs.slides[1].placeholders[1].width)
            self.assertAlmostEqual(pic.width / pic.height, 1)
            for page in prs.slides:
                for s in page.shapes:
                    self.assertLessEqual(s.left+s.width, prs.slide_width)
                    self.assertLessEqual(s.top+s.height, prs.slide_height)
        self.assertEqual(len(names), 3)

    def test_five_day_outline_does_not_assume_three_days(self):
        for title in ("行程概览", "预算与小贴士"):
            self.assertNotIn("三天", app.content_for("苏州五日旅行指南", title))

    def test_guide_and_progress_report_do_not_use_travel_or_product_selection(self):
        self.assertIn("操作步骤", slide_titles("软件使用指南"))
        self.assertIn("主要进展", slide_titles("项目进度汇报"))
        self.assertIn("方案与选品", slide_titles("电商运营汇报"))
        self.assertIn("行程概览", slide_titles("杭州三日游"))

    def test_oversize_model_page_retried_and_itinerary_wording(self):
        titles = ["行程概览", "背景介绍"]
        result = app.parse_slide_bodies('{"行程概览":"末日留园赏景后返程","背景介绍":"' +
                                        "内容"*100 + '"}', titles)
        self.assertEqual(result, {"行程概览": "最后一天留园赏景后返程"})
