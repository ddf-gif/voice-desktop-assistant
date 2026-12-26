"""悬浮球菜单和 Windows 实例管理，不操作用户正在运行的助手。"""
import gc
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from prototype import assistant_float as app
from prototype.instance import assistant_instance
import windows_entry


class StartupTests(unittest.TestCase):
    def test_packaged_launcher_uses_same_entry_as_source(self):
        with patch.object(sys, "argv", ["VoiceDesktopAssistant.exe"]), \
                patch.object(app, "run_desktop") as launch:
            windows_entry.main()
        launch.assert_called_once_with()

    @unittest.skipUnless(sys.platform == "win32", "Windows 命名事件")
    def test_cross_process_duplicate_only_signals_owner_and_allows_restart(self):
        name = rf"Local\VoiceDesktopAssistant.Test.{os.getpid()}"
        code = (
            "import sys\n"
            "from prototype.instance import assistant_instance\n"
            "with assistant_instance(sys.argv[1]) as requested:\n"
            "    assert requested is None\n"
        )
        with assistant_instance(name) as requested:
            self.assertFalse(requested())
            subprocess.run([sys.executable, "-c", code, name], check=True, timeout=10,
                           creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertTrue(requested())
            self.assertFalse(requested())
        with assistant_instance(name) as restarted:
            self.assertFalse(restarted())

    @unittest.skipUnless(app.tk, "需要 Tk")
    def test_duplicate_does_not_create_window(self):
        with patch("prototype.instance.assistant_instance") as instance, \
                patch.object(app, "_run_window") as window:
            instance.return_value.__enter__.return_value = None
            app.run_desktop()
        window.assert_not_called()


@unittest.skipUnless(sys.platform == "win32" and app.tk, "需要 Windows Tk")
class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.root = app.tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.cleanup_window)
        self.enterContext(patch.object(app.FloatApp, "start_global_hotkey", return_value=False))
        self.enterContext(patch.object(app, "input_devices", return_value=[]))
        self.ui = app.FloatApp(self.root)
        self.root.update_idletasks()

    def cleanup_window(self):
        try:
            self.root.destroy()
        except app.tk.TclError:
            pass
        self.ui = self.root = None
        gc.collect()

    def open_menu(self):
        # Windows 的命令回调可能晚于 tk_popup 返回，不能在返回时销毁菜单。
        with patch.object(app.tk.Menu, "tk_popup", autospec=True) as popup:
            self.ui._show_menu(SimpleNamespace(x_root=100, y_root=120))
        return popup.call_args.args[0]

    def test_exit_callback_survives_popup_and_destroys_root(self):
        menu = self.open_menu()
        self.assertEqual(menu.entrycget("end", "label"), "退出助手")
        menu.invoke("end")
        self.assertTrue(self.ui._closing)
        self.assertTrue(self.ui._stop.is_set())
        self.assertIsNone(self.ui._poll_id)
        with self.assertRaises(app.tk.TclError):
            self.root.winfo_exists()

    def test_stop_is_not_exit_and_menu_is_replaced(self):
        first = self.open_menu()
        first.invoke("停止任务和聆听")
        self.assertTrue(self.ui._stop.is_set())
        self.assertFalse(self.ui._closing)
        second = self.open_menu()
        self.assertFalse(first.winfo_exists())
        second.invoke("使用逐步确认弹窗")
        self.assertTrue(self.ui._popup_confirm.get())
        self.assertEqual(sum(isinstance(child, app.tk.Menu) for child in self.root.winfo_children()), 1)

    def test_shutdown_stops_listening_empties_queue_and_waits_for_cleanup(self):
        _, listen_stop = self.ui._begin_listen_session()
        self.ui._submit_cmd("执行中的任务")
        self.ui._submit_cmd("等待中的任务")
        self.ui._restore_clipboard = restore = Mock()
        self.ui.shutdown()
        self.ui.shutdown()
        self.assertTrue(listen_stop.is_set())
        self.assertFalse(self.ui._pending_cmds)
        self.assertEqual(self.root.state(), "withdrawn")
        restore.assert_not_called()
        self.ui._running = False
        self.ui._on_hotkey()
        self.assertFalse(self.ui.expanded)
        self.root.after(1200, self.root.quit)
        self.root.mainloop()
        restore.assert_called_once_with()
        self.assertIsNone(self.ui._poll_id)

    def test_exit_while_waiting_for_confirmation(self):
        self.root.after(10, self.ui.shutdown)
        self.assertFalse(self.ui.ask_yesno("测试", "等待退出"))
        self.root.after(1200, self.root.quit)
        self.root.mainloop()
        self.assertFalse(self.ui._confirming)
        self.assertIsNone(self.ui._poll_id)

    def test_reopen_keeps_draft_and_never_interrupts_work(self):
        self.ui._reveal_existing()
        self.assertTrue(self.ui.expanded)
        self.ui.entry.insert(0, "未执行的草稿")
        self.ui._reveal_existing()
        self.assertEqual(self.ui.entry.get(), "未执行的草稿")
        self.ui._running = True
        self.ui._reveal_existing()
        self.assertFalse(self.ui._stop.is_set())
