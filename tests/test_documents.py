"""文件操作均位于临时目录。不启动 Office，不调用系统删除接口。"""
import io
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree import ElementTree
from zipfile import ZipFile

from pptx import Presentation

from prototype import assistant as cli, assistant_float as app, file_ops
from prototype.office import _minimal_ooxml
from prototype.tasks import Status


class FileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(app, "DESKTOP", self.root))
        self.enterContext(patch.object(cli, "DESKTOP", self.root))
        self.enterContext(patch.object(file_ops, "DEFAULT_LOG", self.root / "test.log"))
        self.ui = app.FloatApp.__new__(app.FloatApp)
        self.ui._ensure_concurrency()
        self.ui.say = Mock()
        self.ui.show_error = Mock()
        self.ui.speak = Mock()
        self.ui.ask_yesno = Mock(return_value=True)
        self.start = self.enterContext(patch.object(os, "startfile", create=True))
        self.enterContext(patch.object(app, "find_wps", return_value=None))
        self.recycle = self.enterContext(patch.object(app, "move_to_recycle_bin"))
        self.enterContext(patch.object(file_ops, "move_to_recycle_bin", self.recycle))

    def test_protected_names_and_invalid_paths(self):
        for value in ("", ".", "..", "nul.txt", "CON.a.txt", "foo:bar", "a*",
                      "a\\b", "c:foo", "文件.", "../秘密.txt", "\\目录"):
            with self.subTest(name=value):
                self.assertIsNone(file_ops.desktop_target(value, self.root))
        self.ui.delete_desktop_item("prototype")
        self.ui.ask_yesno.assert_not_called()

    def test_never_substitute_wrong_extension(self):
        (self.root / "汇报.docx").touch()
        self.ui.delete_desktop_item("汇报.pptx")
        self.ui.rename_desktop_item("汇报.pptx", "新文件")
        self.ui.ask_yesno.assert_not_called()
        self.recycle.assert_not_called()
        self.assertTrue((self.root / "汇报.docx").exists())

    def test_cancel_if_changed_during_confirmation(self):
        file = self.root / "笔记.txt"
        file.touch()
        self.ui.ask_yesno.side_effect = lambda *_: bool(file.write_bytes(b"changed"))
        self.assertIs(self.ui.delete_desktop_item(file.name), Status.CANCELLED)
        self.recycle.assert_not_called()

    def test_cli_file_only_deletion(self):
        file = self.root / "文件.txt"
        file.touch()
        self.recycle.return_value = False, "回收站不可用"
        with patch.object(cli, "confirm", return_value=True) as confirm:
            cli.delete_file("../文件.txt")
            confirm.assert_not_called()
            cli.delete_file("文件.txt")
        self.recycle.assert_called_once_with(file)
        self.assertTrue(file.exists())

    def test_organize_collision_after_preview(self):
        src = self.root / "文件.pdf"
        src.write_bytes(b"new")
        plan = file_ops.plan_organize_downloads(self.root)
        dst = plan[0][1]
        dst.parent.mkdir()
        dst.write_bytes(b"old")
        moved, errors = file_ops.execute_organize_plan(plan)
        self.assertFalse(errors)
        self.assertEqual(dst.read_bytes(), b"old")
        self.assertEqual(moved[0][1].read_bytes(), b"new")

    def test_organize_interrupt(self):
        src = self.root / "图片.jpg"
        src.touch()
        result = file_ops.execute_organize_plan(file_ops.plan_organize_downloads(self.root),
                                                 should_stop=lambda: True)
        self.assertEqual(result, ([], []))
        self.assertTrue(src.exists())

    def test_log_redaction(self):
        file_ops.append_brain_log("Bearer dummy123\nsk-abc123")
        output = (self.root / "test.log").read_text("utf8")
        self.assertEqual(len(output.splitlines()), 1)
        self.assertNotIn("dummy", output)
        self.assertNotIn("abc123", output)

    def test_workbook_relationship(self):
        with ZipFile(io.BytesIO(_minimal_ooxml("xlsx"))) as archive:
            sheet = ElementTree.fromstring(archive.read("xl/workbook.xml")).find(".//{*}sheet")
            rel = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))[0]
            self.assertEqual(sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"),
                             rel.get("Id"))
            self.assertIn("xl/" + rel.get("Target"), archive.namelist())

    def test_blank_ppt_supports_adding_slides_and_reopening(self):
        prs = Presentation(io.BytesIO(_minimal_ooxml("pptx")))
        prs.slides.add_slide(prs.slide_layouts[0]).shapes.title.text = "封面"
        out = io.BytesIO()
        prs.save(out)
        self.assertEqual(Presentation(out).slides[0].shapes.title.text, "封面")

    def test_create_twice_keeps_both(self):
        for _ in range(2):
            self.assertIs(self.ui.run("新建PPT文件叫课堂"), Status.SUCCESS)
        self.assertEqual(len(list(self.root.glob("*.pptx"))), 2)

    def test_atomic_replace_with_backup(self):
        ppt = self.root / "课件.pptx"
        ppt.write_bytes(b"unchanged")
        file_ops.commit_document(ppt, file_ops.file_version(ppt),
                                 Presentation().save, threading.Event())
        self.assertEqual((self.root / "助手备份" / ppt.name).read_bytes(), b"unchanged")
        self.assertEqual(len(Presentation(str(ppt)).slides), 0)

    def test_changed_document_never_overwritten(self):
        ppt = self.root / "课件.pptx"
        ppt.touch()
        before = file_ops.file_version(ppt)
        ppt.write_bytes(b"other edit")
        with self.assertRaises(RuntimeError):
            file_ops.commit_document(ppt, before, Presentation().save, threading.Event())
        self.assertEqual(ppt.read_bytes(), b"other edit")

    def test_cancellation_during_save(self):
        ppt = self.root / "课件.pptx"
        ppt.write_bytes(b"original")
        stop = threading.Event()

        def save(tmp):
            Presentation().save(tmp)
            stop.set()

        with self.assertRaises(InterruptedError):
            file_ops.commit_document(ppt, file_ops.file_version(ppt), save, stop)
        self.assertEqual(ppt.read_bytes(), b"original")
        self.assertEqual(list(self.root.iterdir()), [ppt])

    def test_com_failure_does_not_try_another_file(self):
        self.ui._edit_picture_com = Mock(side_effect=RuntimeError("插入失败"))
        self.ui.find_ppt_file = Mock()
        self.assertIs(self.ui.edit_ppt_picture("replace", 0), Status.FAILED)
        self.ui.find_ppt_file.assert_not_called()

    def test_com_failure_preserves_old_image(self):
        old = SimpleNamespace(Type=13, Left=0, Top=0, Width=10, Height=10, Delete=Mock())
        slide = SimpleNamespace(Shapes=SimpleNamespace(Count=1, Item=lambda i: old))
        pres = SimpleNamespace(Name="课件", Slides=SimpleNamespace(Count=1, Item=lambda i: slide))
        office = SimpleNamespace(Presentations=SimpleNamespace(Count=1), ActivePresentation=pres)
        self.ui.download_new_image = Mock(return_value=("file.jpg", "来源"))
        with patch.object(app, "com_get_active", return_value=office), \
                patch.object(app, "com_add_picture", side_effect=RuntimeError("插入失败")), \
                self.assertRaisesRegex(RuntimeError, "插入失败"):
            self.ui._edit_picture_com_inner("replace", 0, "旅行", Mock())
        old.Delete.assert_not_called()

    def test_fallback_builds_real_pptx(self):
        result = self.ui._make_ppt_file("汇报", ["汇报", "内容"], {"内容": "示例文字"}, {}, [])
        self.assertIs(result, Status.SUCCESS)
        prs = Presentation(str(self.root / "汇报.pptx"))
        self.assertEqual(len(prs.slides), 2)
        self.assertEqual(prs.slides[1].placeholders[1].text, "示例文字")
