"""识别文本到演示文稿的离线回归测试。"""
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from prototype import assistant_float as app
from prototype.commands import Intent, route
from prototype.model_client import parse_slide_bodies


def response(text):
    return {"choices": [{"message": {"content": text}}]}


class PresentationCommands(unittest.TestCase):
    def test_wps_request_survives_asr_punctuation(self):
        for phrase in ("用 WPS 做一份关于苏州的 PPT。",
                       "帮我用WPS制作一个关于苏州的演示文稿。",
                       "用WPS做PPT，主题是苏州。"):
            with self.subTest(phrase=phrase):
                self.assertEqual(route(phrase), Intent("make_ppt", ("苏州", True)))
        self.assertEqual(route("新建PPT，主题是苏州。"), Intent("make_ppt", ("苏州",)))

    def test_local_travel_outline_and_food_image_use_destination(self):
        topic = "苏州三日旅行指南"
        self.assertIn("抵达苏州，", app.content_for(topic, "行程概览"))
        query = app.image_query(topic, "美食推荐")
        self.assertIn("苏州", query)
        self.assertIn("美食", query)
        self.assertNotIn("三日旅行", query)
        self.assertEqual(query, "苏州特色美食")
        self.assertEqual(app.image_query("苏州3日旅行指南", "住宿与交通"), "苏州火车站")

    def test_repeated_generation_reuses_candidates_but_not_duplicate_content(self):
        ui = app.FloatApp.__new__(app.FloatApp)
        ui.say = Mock()
        def search(query):
            return [{"url": f"https://img.example.org/{query}/{part}", "source": query}
                    for part in ("same", "unique")]
        def download(url, timeout):
            suffix = b"same" if url.endswith("/same") else url.encode()
            return b"\xff\xd8\xff" + b"x" * 6000 + suffix
        with patch.object(app, "search_images", search), patch.object(app, "_http_get", download):
            for _ in range(2):
                images = ui.fetch_slide_images("春天", ["春天", "风景", "活动"])
                files = [Path(pair[0]) for pair in images.values()]
                for folder in {p.parent for p in files}:
                    self.addCleanup(app._cleanup_temp_dir, folder)
                self.assertEqual(len({p.read_bytes() for p in files}), 3)


class SlideBodies(unittest.TestCase):
    def setUp(self):
        self.ui = app.FloatApp.__new__(app.FloatApp)
        self.ui.qwen_key = Mock(return_value="dummy")
        self.ui.say = Mock()
        self.slides = ["春天", "景色", "活动"]

    def test_legacy_newlines_and_trailing_text(self):
        value = '说明\n{"景色": "桃花开\n柳树绿"}\n附言{}'
        self.assertEqual(parse_slide_bodies(value, self.slides[1:]), {"景色": "桃花开\n柳树绿"})

    def test_content_parts_drop_non_text_and_unknown_pages(self):
        parts = [{"text": '{"景色":["- 花开",null, "• 柳绿"],'}, {"text": '"封面":"春天","活动":{}}'}]
        self.assertEqual(parse_slide_bodies(parts, self.slides[1:]), {"景色": "花开\n柳绿"})

    @patch.object(app, "qwen_chat")
    def test_retry_keeps_supported_pages_and_requests_only_missing_titles(self, chat):
        chat.side_effect = [response('{"景色":["桃花开"], "活动":[]}'),
                            response('{"景色":"不应覆盖","活动":"踏青"}')]
        actual = self.ui.llm_bodies("春天", self.slides)
        self.assertEqual(actual, {"景色": "桃花开", "活动": "踏青"})
        retry = chat.call_args.args[1]["messages"][0]["content"]
        self.assertIn("活动", retry)
        self.assertNotIn("景色", retry)
        self.assertNotIn("本地提纲", app.ppt_completion(self.slides, actual))

    @patch.object(app, "qwen_chat")
    def test_fallback_reports_exact_count(self, chat):
        chat.side_effect = [response("格式错误"), response('{"活动": "放风筝"}')]
        actual = self.ui.llm_bodies("春天", self.slides)
        self.assertEqual(actual, {"活动": "放风筝"})
        self.assertIn("1 页正文使用本地提纲", app.ppt_completion(self.slides, actual))

    @patch.object(app, "qwen_chat")
    def test_stop_discards_both_partial_and_late_reply(self, chat):
        def generate(*args, **kwargs):
            if chat.call_count == 1:
                return response('{"景色": "花海"}')
            self.ui.stop()
            return response('{"活动": "踏青"}')

        chat.side_effect = generate
        self.assertEqual(self.ui.llm_bodies("春天", self.slides), {})
        self.assertEqual(chat.call_count, 2)
