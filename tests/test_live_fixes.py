"""本机联调故障的离线复现。使用模拟 COM 代理、内存音频和临时文稿。"""
import queue
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

from PIL import Image
from pptx import Presentation

from prototype import assistant_float as app
from prototype.office import com_set_slide_text, verify_presentation
from prototype.speech import SentenceAssembler
from prototype.voice_check import Probe


class Shapes:
    """每次读取都创建新代理，但同一个占位符共用底层文本。"""
    def __init__(self, count=2):
        self.Count = count
        self.texts = [SimpleNamespace(Text="") for _ in range(count)]
        self.Placeholders = self

    def Item(self, index):
        frame = SimpleNamespace(TextRange=self.texts[index - 1])
        return SimpleNamespace(Id=index, HasTextFrame=True, TextFrame=frame)

    @property
    def Title(self):
        return self.Item(1)


class WpsRegressionTests(unittest.TestCase):
    def test_busy_wps_reuses_first_presentation(self):
        busy = RuntimeError("被呼叫方拒绝接收呼叫")
        busy.hresult = -2147418111
        slides = PropertyMock(side_effect=[AttributeError("Add.Slides"), busy, SimpleNamespace(Count=1)])
        class BusyPresentation:
            Slides = slides
        pres = BusyPresentation()
        stop = Mock()
        stop.is_set.return_value = False
        notify = Mock()
        with patch("prototype.office.time.monotonic", side_effect=[0, 1, 2]):
            self.assertEqual(app.wait_for_slides(pres, stop, notify), 1)
        self.assertEqual(slides.call_count, 3)
        notify.assert_called_once()

    def test_wait_can_be_cancelled(self):
        stop = threading.Event()
        with patch.object(stop, "wait", side_effect=lambda _: stop.set()):
            with self.assertRaises(InterruptedError):
                app.wait_for_slides(SimpleNamespace(), stop, Mock())

    def test_add_that_created_document_before_error_is_not_repeated(self):
        collection = SimpleNamespace(Count=0)
        def add():
            collection.Count += 1
            raise RuntimeError("拒绝请求")
        collection.Add = Mock(side_effect=add)
        with self.assertRaises(app.PresentationBusy):
            app.com_new_presentation(SimpleNamespace(Presentations=collection))
        collection.Add.assert_called_once()

    def test_busy_timeout_falls_back_once_without_second_com_window(self):
        from contextlib import nullcontext
        ui = app.FloatApp.__new__(app.FloatApp)
        ui.say = ui.show_error = Mock()
        ui.fetch_slide_images = ui.llm_bodies = Mock(return_value={})
        ui._make_ppt_file = Mock(return_value=app.Status.SUCCESS)
        office = SimpleNamespace(Presentations=SimpleNamespace(Count=0, Add=Mock(return_value=SimpleNamespace())))
        client = SimpleNamespace(Dispatch=Mock(return_value=office))
        with patch.object(app, "_import_win32", return_value=client), \
                patch.object(app, "com_session", nullcontext), \
                patch.object(app, "append_brain_log"), \
                patch("prototype.office.time.monotonic", side_effect=[0, 15]):
            self.assertIs(ui._make_ppt_impl("汇报", True), app.Status.SUCCESS)
        client.Dispatch.assert_called_once_with("kwpp.Application")
        office.Presentations.Add.assert_called_once()
        ui._make_ppt_file.assert_called_once()

    def test_cover_writes_title_without_body(self):
        slide = SimpleNamespace(Shapes=Shapes())
        self.assertEqual(com_set_slide_text(slide, "封面"), (True, True))
        self.assertEqual([t.Text for t in slide.Shapes.texts], ["封面", ""])

    def test_multiple_proxies_cannot_overwrite_title(self):
        slide = SimpleNamespace(Shapes=Shapes())
        result = com_set_slide_text(slide, "行程", "第一天\n第二天")
        self.assertEqual(result, (True, True))
        self.assertEqual([t.Text for t in slide.Shapes.texts], ["行程", "第一天\r第二天"])

    def test_missing_body_placeholder_reports_failure(self):
        slide = SimpleNamespace(Shapes=Shapes(1))
        self.assertEqual(com_set_slide_text(slide, "标题", "正文"), (True, False))
        self.assertEqual(slide.Shapes.Title.TextFrame.TextRange.Text, "标题")

    def test_saved_presentation_rejects_missing_title_or_page(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "旅行.pptx"
        deck = Presentation()
        deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "封面"
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = "行程"
        slide.placeholders[1].text = "第一天\n第二天"
        deck.save(path)
        expected = [("封面", None), ("行程", "第一天\r第二天")]
        verify_presentation(path, expected)
        with self.assertRaisesRegex(ValueError, "实际保存 2 页"):
            verify_presentation(path, expected + [("总结", None)])
        slide.shapes.title.text = slide.placeholders[1].text
        deck.save(path)
        with self.assertRaisesRegex(ValueError, "第 2 页标题"):
            verify_presentation(path, expected)

    def test_one_shape_cannot_count_as_both_title_and_body(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "测试.pptx"
        deck = Presentation()
        deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "测试"
        deck.save(path)
        with self.assertRaisesRegex(ValueError, "正文"):
            verify_presentation(path, [("测试", "测试")])

    def test_stretched_com_picture_uses_original_dimensions(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "source.png"
        Image.new("RGB", (120, 60)).save(path)
        pic = SimpleNamespace(Width=100, Height=100)
        app.fit_com_picture(pic, (10, 20, 100, 100), path)
        self.assertEqual((pic.Left, pic.Top, pic.Width, pic.Height), (10, 45, 100, 50))
        self.assertEqual(pic.LockAspectRatio, -1)


class VoiceProbeTests(unittest.TestCase):
    def setUp(self):
        self.events = queue.Queue()
        self.probe = Probe(0, self.events)
        self.session, self.stop = self.probe._begin_listen_session()

    def test_test_mode_transcribes_commands_without_submitting_them(self):
        self.probe._submit_cmd = Mock()
        self.probe.stop = Mock()
        assembler = SentenceAssembler()
        self.probe._on_sentence(assembler, "打开", False, self.session)
        self.probe._on_sentence(assembler, "打开记事本", True, self.session)
        self.probe._on_sentence(assembler, "停止", True, self.session)
        self.assertEqual(self.events.get_nowait(), ("text", "打开"))
        self.assertEqual(self.events.get_nowait(), ("final", "打开记事本"))
        self.assertEqual(self.events.get_nowait(), ("final", "打开记事本停止"))
        self.probe._submit_cmd.assert_not_called()
        self.probe.stop.assert_not_called()

    def test_stale_transcript_ignored_after_restart(self):
        self.probe._end_listen_session(self.session)
        self.probe._begin_listen_session()
        self.probe._on_sentence(SentenceAssembler(), "旧录音", True, self.session)
        self.assertTrue(self.events.empty())

    def test_emergency_hotkey_stops_test_instead_of_expanding(self):
        ui = app.FloatApp.__new__(app.FloatApp)
        ui._voice_check = Mock(probe=self.probe)
        ui._voice_check.stop.side_effect = self.probe.stop_listening
        ui.toggle = Mock()
        ui._on_hotkey()
        self.assertTrue(self.stop.is_set())
        ui.toggle.assert_not_called()

    @patch.object(app, "WinMMMic")
    def test_device_zero_and_meter_only_after_successful_send(self, microphone):
        connection_stop = threading.Event()
        ws = Mock()
        pcm = b"\x01\x00\x00\x80"
        microphone.return_value.read.side_effect = [None, pcm]

        def send(data, opcode):
            self.assertTrue(self.events.empty())
            connection_stop.set()

        ws.send.side_effect = send
        self.probe._pump_mic(ws, self.stop, connection_stop)
        microphone.assert_called_once_with(device=0)
        microphone.return_value.close.assert_called_once()
        ws.send.assert_called_once_with(pcm, 2)
        self.assertEqual(self.events.get_nowait(), ("level", 32768))

    @patch.object(app, "WinMMMic")
    def test_send_failure_releases_device_without_ready_signal(self, microphone):
        ws = Mock()
        ws.send.side_effect = OSError("连接中断")
        microphone.return_value.read.return_value = b"\x01\x00"
        with self.assertRaises(OSError):
            self.probe._pump_mic(ws, self.stop)
        microphone.return_value.close.assert_called_once()
        self.assertTrue(self.events.empty())
