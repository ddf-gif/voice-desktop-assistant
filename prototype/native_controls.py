"""小范围 Windows UI Automation 导航。参数只经 stdin 传入，不执行模型生成的脚本。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from .desktop_apps import same_instance, visual_window


_FOREGROUND = r"""
Add-Type -Namespace Desktop -Name Active -MemberDefinition '
[System.Runtime.InteropServices.DllImport("user32.dll")]
public static extern System.IntPtr GetForegroundWindow();'
"""


# 成功和失败都不自动重试。超时可能发生在 Invoke 已生效之后。
_CONTROL = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
""" + _FOREGROUND + r"""
$r = [Console]::ReadLine() | ConvertFrom-Json
$hwnd = [IntPtr]([long]$r.hwnd)
if ([Desktop.Active]::GetForegroundWindow() -ne $hwnd) { exit 1 }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
if ($root.Current.ProcessId -ne $r.process) { exit 1 }
$condition = [System.Windows.Automation.PropertyCondition]::new(
    [System.Windows.Automation.AutomationElement]::NameProperty, [string]$r.label)
$scope = [System.Windows.Automation.TreeScope]::Descendants
$kind = if ($r.focus) { 'ControlType.Edit' } else { 'ControlType.Button' }
function Test-Target($element) {
    $p = $element.Current
    $b = $p.BoundingRectangle
    return ($p.Name -ceq $r.label -and $p.ProcessId -eq $r.process -and
        $p.ControlType.ProgrammaticName -eq $kind -and !$p.IsOffscreen -and
        !$p.IsPassword -and $p.IsEnabled -and $b.Width -gt 0 -and $b.Height -gt 0 -and
        $root.Current.BoundingRectangle.Contains($b))
}
$targets = @($root.FindAll($scope,$condition) | Where-Object { Test-Target $_ })
if ($targets.Count -ne 1) { exit 2 }
$target = $targets[0]
if (!$r.focus) {
    $invoke = $target.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
}
if (!(Test-Target $target) -or [Desktop.Active]::GetForegroundWindow() -ne $hwnd) { exit 1 }
if ($r.focus) {
    if (!$target.Current.IsKeyboardFocusable) { exit 1 }
    $target.SetFocus()
    if (!$target.Current.HasKeyboardFocus) { exit 1 }
} else { $invoke.Invoke() }
exit 0
"""


def operate_control(window, label, focus, stop):
    """只允许在原前台窗口中调用唯一可用的具名按钮或聚焦搜索框。"""
    if sys.platform != "win32" or stop.is_set() or not same_instance(window, visual_window()):
        return False
    try:
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        data = dict(hwnd=window[0], process=window[1], label=label, focus=focus)
        with subprocess.Popen([str(shell), "-NoProfile", "-NonInteractive", "-Command", _CONTROL],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            try:
                proc.stdin.write(json.dumps(data, ensure_ascii=True).encode("ascii") + b"\n")
                proc.stdin.close()
                deadline = time.monotonic() + 5
                while proc.poll() is None:
                    if stop.wait(0.05) or time.monotonic() >= deadline:
                        return False
                return proc.returncode == 0 and not stop.is_set()
            finally:
                if proc.poll() is None:
                    proc.kill()
    except (OSError, KeyError, ValueError):
        return False
