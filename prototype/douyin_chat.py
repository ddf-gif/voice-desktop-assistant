"""通过原生控件核对当前会话。不读取聊天历史，不按联系人列表中的名字猜会话。"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess

from .desktop_apps import client_active, foreground_window
from .native_controls import _FOREGROUND


@dataclass(frozen=True)
class ChatEditor:
    window: int
    point: tuple[int, int]
    state: str
    focused: bool


# 仅检查同一私信面板中的标题和编辑控件。参数经标准输入传递，不拼入脚本。
# 返回状态和坐标，不返回联系人或编辑器中的实际文字。
_ROOT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$request = [Console]::ReadLine() | ConvertFrom-Json
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]([long]$request.window))
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$scope = [System.Windows.Automation.TreeScope]::Descendants
function Find-ChatControl($parent, $class) {
    $condition = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::ClassNameProperty, $class)
    foreach ($node in $parent.FindAll($scope, $condition)) {
        if (!$node.Current.IsOffscreen -and $node.Current.ProcessId -eq $root.Current.ProcessId) { $node }
    }
}
"""


_DOUYIN = r"""
$headers = @(Find-ChatControl $root 'StackLayoutStackChatHeaderuser')
if ($headers.Count -ne 1) { exit 1 }
$header = $headers[0]
$panel = $walker.GetParent($header)
$editors = @(Find-ChatControl $panel 'messageEditorimChatEditorContainer')
if ($editors.Count -ne 1) { exit 1 }
$editor = $walker.GetFirstChild($editors[0])
$props = $editor.Current
if ($props.ClassName -notmatch '\bmessageEditorinputArea\b' -or !$props.IsKeyboardFocusable -or
    !$props.IsEnabled -or $props.IsOffscreen -or $props.ProcessId -ne $root.Current.ProcessId) { exit 1 }
$box = $props.BoundingRectangle
if ($box.Width -le 0 -or $box.Height -le 0 -or $box.Top -le $header.Current.BoundingRectangle.Bottom) { exit 1 }
$name = [System.Windows.Automation.PropertyCondition]::new(
    [System.Windows.Automation.AutomationElement]::NameProperty, [string]$request.contact)
$state = 'different'
$matchesInHeader = $header.FindAll($scope, $name)
if ($matchesInHeader.Count -eq 1 -and !$matchesInHeader[0].Current.IsOffscreen -and
    $matchesInHeader[0].Current.ProcessId -eq $root.Current.ProcessId) {
    $pattern = $editor.GetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern)
    $raw = $pattern.DocumentRange.GetText(1024)
    $text = $raw.Trim([char[]]@([char]0x200B, [char]10, [char]13))
    $first = $walker.GetFirstChild($editor)
    $state = 'draft'
    if ($raw -match '^发送消息[\r\n]+\u200B\z' -and $first.Current.Name -ceq '发送消息') {
        $state = 'empty'
    } elseif ($request.expected -and [string]::Equals($text, [string]$request.expected,
               [System.StringComparison]::Ordinal)) {
        $state = 'matched'
    }
}
"""


# 微信的 UIA 支持因版本而异。仅接受专用聊天编辑器且其可访问名称与联系人完全相同。
# 普通 Edit、搜索结果、标题文字均不能代替此证据。
_WECHAT = r"""
$editors = @(Find-ChatControl $root 'mmui::ChatInputField')
if ($editors.Count -ne 1) { exit 1 }
$editor = $editors[0]
$props = $editor.Current
$box = $props.BoundingRectangle
if (!$props.IsKeyboardFocusable -or !$props.IsEnabled -or $props.IsPassword -or
    $box.Width -le 0 -or $box.Height -le 0) { exit 1 }
$state = 'different'
if ([string]::Equals($props.Name, [string]$request.contact, [System.StringComparison]::Ordinal)) {
    $value = $null
    if ($editor.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$value)) {
        if ($value.Current.IsReadOnly) { exit 1 }
        $text = $value.Current.Value
    } else {
        $pattern = $editor.GetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern)
        $text = $pattern.DocumentRange.GetText(1024).TrimEnd([char[]]@(10,13))
    }
    $state = 'draft'
    if ($null -eq $text) { exit 1 }
    if ($text.Length -eq 0) { $state = 'empty' }
    elseif ($request.expected -and [string]::Equals($text, [string]$request.expected,
              [System.StringComparison]::Ordinal)) { $state = 'matched' }
}
"""


_RESULT = r"""
if ($request.focus -and $state -eq 'empty') {
    if ($root.Current.NativeWindowHandle -ne $request.window -or
        [Desktop.Active]::GetForegroundWindow().ToInt64() -ne $request.window) { exit 1 }
    $editor.SetFocus()
    $props = $editor.Current
}
@{x=[int]($box.Left+$box.Width/2); y=[int]($box.Top+$box.Height/2);
  state=$state; focused=$props.HasKeyboardFocus} | ConvertTo-Json -Compress
"""


def inspect_chat(exe, contact, expected="", *, focus_window=None):
    """没有唯一的会话标题和编辑框时返回 None。"""
    hwnd = foreground_window()
    if not hwnd or not client_active(exe) or hwnd != foreground_window():
        return None
    try:
        powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        data = dict(window=hwnd, contact=contact, expected=expected)
        wechat = Path(exe).name.casefold() in ("wechat.exe", "weixin.exe")
        script = _ROOT + (_WECHAT if wechat else _DOUYIN) + _RESULT
        if focus_window is not None:
            if hwnd != focus_window:
                return None
            data["focus"] = True
            script = _FOREGROUND + script
        args = json.dumps(data, ensure_ascii=True)
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                                input=args.encode("ascii") + b"\n", timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if result.returncode or not client_active(exe) or hwnd != foreground_window():
            return None
        data = json.loads(result.stdout)
        if data["state"] not in ("empty", "draft", "different", "matched"):
            return None
        return ChatEditor(hwnd, (int(data["x"]), int(data["y"])), data["state"], data["focused"] is True)
    except (KeyError, OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        return None


def input_message(text):
    """按 Unicode 输入单行正文，避免修改剪贴板。这里不生成回车或快捷键。"""
    import ctypes as ct
    from ctypes import wintypes as wt

    class Keyboard(ct.Structure):
        _fields_ = [("vk", wt.WORD), ("scan", wt.WORD), ("flags", wt.DWORD),
                    ("time", wt.DWORD), ("extra", ct.c_size_t)]

    class Mouse(ct.Structure):
        _fields_ = [("x", wt.LONG), ("y", wt.LONG), ("data", wt.DWORD),
                    ("flags", wt.DWORD), ("time", wt.DWORD), ("extra", ct.c_size_t)]

    class Payload(ct.Union):
        _fields_ = [("key", Keyboard), ("mouse", Mouse)]

    class Input(ct.Structure):
        _fields_ = [("kind", wt.DWORD), ("payload", Payload)]

    if not text.strip() or len(text) > 500 or not text.isprintable():
        return False
    units = memoryview(text.encode("utf-16-le")).cast("H")
    events = (Input * (2 * len(units)))()
    for i, code in enumerate(units):
        for j, flags in enumerate((0x4, 0x4 | 0x2)):  # KEYEVENTF_UNICODE / KEYUP
            event = events[2 * i + j]
            event.kind = 1
            event.payload.key = Keyboard(0, code, flags, 0, 0)
    return ct.windll.user32.SendInput(len(events), events, ct.sizeof(Input)) == len(events)
