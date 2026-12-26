"""手动运行 python -m tests.windows_controls_smoke。仅操作专用测试窗，不使用鼠标键盘。"""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import threading
import time


# WPF 公开真实的 UIA InvokePattern 和键盘焦点，避免用模拟对象自证。
_FIXTURE = r"""
using System;
using System.Windows.Interop;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Automation.Peers;
class TestEditor: TextBox {
    protected override AutomationPeer OnCreateAutomationPeer() { return new TestPeer(this); }
}
class TestPeer: TextBoxAutomationPeer {
    public TestPeer(TextBox owner) : base(owner) {}
    protected override string GetClassNameCore() { return "mmui::ChatInputField"; }
}
class Fixture {
    [STAThread] static void Main() {
        var stack = new StackPanel();
        var w = new Window { Title="助手控件测试", Width=360, Height=225, Left=80, Top=100, Content=stack };
        foreach(var text in new[]{"下一页","返回","返回","搜索框"}) {
            Control c;
            if(text=="搜索框") c = new TextBox();
            else {
                var button = new Button { Content=text };
                button.Click += (o,e) => w.Title="已调用";
                c=button;
            }
            AutomationProperties.SetName(c,text);
            c.Height=34;
            stack.Children.Add(c);
        }
        var chat = new TestEditor { Height=32 };
        AutomationProperties.SetName(chat, "测试联系人");
        stack.Children.Add(chat);
        w.Show();
        w.Activate();
        Console.WriteLine(new WindowInteropHelper(w).Handle);
        new Application().Run(w);
    }
}
"""


def run():
    base = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"
    with TemporaryDirectory() as folder:
        src = Path(folder) / "Fixture.cs"
        src.write_text(_FIXTURE, encoding="utf-8-sig")
        refs = ["PresentationFramework", "PresentationCore", "WindowsBase", "UIAutomationTypes","UIAutomationProvider"]
        subprocess.run([str(base / "csc.exe"), "/nologo", "/r:System.Xaml.dll",
                        *[f"/r:{base}/WPF/{name}.dll" for name in refs], src.name],
                       cwd=folder, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        verify(src.with_suffix(".exe"))


def verify_editor(hwnd, *, focus=True):
    # 独立测试控件仅模拟微信的无障碍属性，不启动真实微信。
    from prototype.douyin_chat import _ROOT, _RESULT, _WECHAT
    from prototype.native_controls import _FOREGROUND
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    for contact, expected in (("其他人", "different"), ("测试联系人", "empty")):
        args = dict(window=hwnd, contact=contact, expected="", focus=focus)
        result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command",
                                 _FOREGROUND + _ROOT + _WECHAT + _RESULT],
                                input=json.dumps(args).encode("ascii") + b"\n", stdout=subprocess.PIPE,
                                check=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
        state = json.loads(result.stdout)
        assert state["state"] == expected
        assert state["focused"] == (focus and expected == "empty")


def verify(exe):
    import win32gui as gui
    from prototype.desktop_apps import visual_window
    from prototype.native_controls import operate_control
    with subprocess.Popen([str(exe)], stdout=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            hwnd = int(child.stdout.readline())
            if gui.GetForegroundWindow() != hwnd:
                verify_editor(hwnd, focus=False)
                print("独立会话控件已验证，等待前台焦点。")
            for _ in range(50):
                if gui.GetForegroundWindow() == hwnd:
                    break
                time.sleep(.05)
            target = visual_window()
            assert target and target[:2] == (hwnd, child.pid), "测试窗没有前台焦点"
            stop = threading.Event()
            assert operate_control(target, "下一页", False, stop), "未调用唯一按钮"
            assert gui.GetWindowText(hwnd) == "已调用"
            assert not operate_control(target, "返回", False, stop), "未拒绝同名按钮"
            assert not operate_control(target, "查找", False, stop), "未拒绝缺失控件"
            gui.MoveWindow(hwnd, 130, 160, 360, 225, True)
            assert operate_control(target, "搜索框", True, stop), "移动后未聚焦搜索框"
            verify_editor(hwnd)
            stop.set()
            assert not operate_control(target, "下一页", False, stop)
            print("原生控件检查通过，唯一按钮、重名、缺失、移动后聚焦、模拟会话核对、停止均符合预期。")
        finally:
            if child.poll() is None:
                child.terminate()


if __name__ == "__main__":
    run()
