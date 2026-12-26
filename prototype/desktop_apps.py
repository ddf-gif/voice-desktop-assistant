"""Windows 客户端查找与窗口校验。私信只交给已安装的客户端。"""
import os
from pathlib import Path
import re
import subprocess
import sys


def _menu_entry(items, name):
    """只匹配开始菜单中的完整名称。重名应用不猜测。"""
    matches = [item for item in items if item.Name.strip().casefold() == name.strip().casefold()]
    return matches[0] if len(matches) == 1 else None


def start_menu_app(name, *, lookup=False, stop=None):
    """直接查询 Windows 开始菜单的应用目录，在当前线程内完成 COM 操作。"""
    if sys.platform != "win32" or not name or (stop and stop.is_set()):
        return None
    try:
        import pythoncom
        from win32com.client import Dispatch
        pythoncom.CoInitialize()
        try:
            folder = Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
            entry = _menu_entry(folder.Items(), name)
            if entry is None or (stop and stop.is_set()):
                return None
            if lookup:
                return Path(entry.Path) if entry.Path else None
            # 由 Windows 启动匹配项，不拼命令行，也不模拟键盘或鼠标。
            entry.InvokeVerb()
            return True
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        # 个别系统的 Shell 目录可能不可用或返回 COM 错误。
        return None


def menu_executable(name, allowed):
    """AppsFolder 可能用已知文件夹 GUID 代替盘符。只接受本机存在的目标程序。"""
    path = start_menu_app(name, lookup=True)
    if not path or path.name.casefold() not in allowed:
        return None
    if re.fullmatch(r"\{[0-9A-Fa-f-]{36}\}", path.parts[0]):
        try:
            import pywintypes
            from win32com.shell import shell
            root = shell.SHGetKnownFolderPath(pywintypes.IID(path.parts[0]), 0, None)
            path = Path(root, *path.parts[1:])
        except Exception:
            return None
    if path.is_absolute() and not str(path).startswith("\\\\") and path.is_file():
        return path
    return None


def wechat_executable():
    return menu_executable("微信", {"wechat.exe", "weixin.exe"})


def _douyin_paths():
    if sys.platform != "win32":
        return
    menu = menu_executable("抖音", {"douyin.exe"})
    if menu:
        yield menu
    import winreg
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            for subkey, value in ((r"App Paths\douyin.exe", ""),
                                  (r"Uninstall\douyin", "InstallLocation"),
                                  (r"Uninstall\douyin", "DisplayIcon")):
                try:
                    with winreg.OpenKey(hive, base + "\\" + subkey, 0, winreg.KEY_READ | view) as key:
                        raw, kind = winreg.QueryValueEx(key, value)
                    if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        continue
                    path = Path(os.path.expandvars(re.sub(r",\s*-?\d+$", "", raw.strip()).strip('"')))
                    yield path / "douyin.exe" if value == "InstallLocation" else path
                except OSError:
                    continue
    for var in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        if root := os.environ.get(var):
            for folder in ("Douyin", "Programs/Douyin", "ByteDance/Douyin"):
                yield Path(root) / folder / "douyin.exe"


def find_douyin():
    for path in _douyin_paths():
        if (path.is_absolute() and not str(path).startswith("\\\\")
                and path.name.casefold() == "douyin.exe" and path.is_file()):
            return path
    return None


def launch_douyin(*, stop=None):
    path = find_douyin()
    if path is None:
        raise FileNotFoundError("未找到抖音客户端，请检查安装位置。")
    # 重复启动有些版本会切回首页，丢失已经打开的会话。
    if not (stop and stop.is_set()) and not client_active(path):
        subprocess.Popen([str(path)], cwd=str(path.parent), shell=False)
    return path


def foreground_window():
    try:
        import win32gui
        return win32gui.GetForegroundWindow()
    except Exception:
        return 0


def visual_window(point=None):
    """记录真实前台及边界。拒绝桌面、任务栏、启动器和指向其他窗口的坐标。"""
    try:
        import win32gui as gui
        import win32process
        hwnd = foreground_window()
        if not hwnd or gui.IsIconic(hwnd):
            return None
        if gui.GetClassName(hwnd) in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman",
                                     "WorkerW", "ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
            return None
        exe = _window_exe(hwnd)
        if not exe or exe.name.casefold() in {
                "searchhost.exe", "searchapp.exe", "startmenuexperiencehost.exe",
                "cmd.exe", "pwsh.exe", "powershell.exe", "windowsterminal.exe"}:
            return None
        if gui.GetClassName(hwnd) == "#32770" and exe.name.casefold() == "explorer.exe":
            return None
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        if pid == os.getpid():
            return None
        if point is not None:
            hit = gui.WindowFromPoint(point)
            if not hit or gui.GetAncestor(hit, 2) != hwnd:  # GA_ROOT
                return None
        import win32api
        import win32con
        process = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        try:
            started = win32process.GetProcessTimes(process)["CreationTime"]
        finally:
            process.Close()
        if hwnd != foreground_window() or win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
            return None
        return hwnd, pid, gui.GetWindowRect(hwnd), started
    except Exception:
        return None


def _window_exe(hwnd):
    try:
        import win32api
        import win32process
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        handle = win32api.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        try:
            return Path(win32process.GetModuleFileNameEx(handle, 0))
        finally:
            handle.Close()
    except Exception:
        return None


def client_active(exe, point=None):
    """标题可被网页仿冒。校验前台进程路径，点击时也核对坐标下的进程。"""
    if not exe or _window_exe(foreground_window()) != exe:
        return False
    if point is None:
        return True
    try:
        import win32gui
        return _window_exe(win32gui.WindowFromPoint(point)) == exe
    except Exception:
        return False


def activate_client(exe, stop):
    """恢复已在运行的客户端，不使用任务栏图标或窗口标题猜测。"""
    if stop.is_set() or client_active(exe):
        return
    try:
        import win32con as c
        import win32gui as gui
        candidates = []

        def collect(hwnd, _):
            if (gui.IsWindowVisible(hwnd) and not gui.GetWindow(hwnd, c.GW_OWNER)
                    and not gui.GetWindowLong(hwnd, c.GWL_EXSTYLE) & c.WS_EX_TOOLWINDOW
                    and _window_exe(hwnd) == exe):
                candidates.append(hwnd)
            return True

        gui.EnumWindows(collect, None)
        if len(candidates) != 1 or stop.is_set():
            return
        hwnd = candidates[0]
        if gui.IsIconic(hwnd):
            gui.ShowWindow(hwnd, c.SW_RESTORE)
        if not stop.is_set() and _window_exe(hwnd) == exe:
            try:
                gui.SetForegroundWindow(hwnd)
            finally:
                if not stop.is_set() and gui.GetClassName(foreground_window()) in (
                        "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                    # 任务栏可能保留键盘焦点。仅提升已验证的窗口，不模拟按键。
                    if _window_exe(hwnd) == exe:
                        gui.SetWindowPos(hwnd, c.HWND_TOP, 0, 0, 0, 0,
                                         c.SWP_NOMOVE | c.SWP_NOSIZE | c.SWP_NOACTIVATE)
    except Exception:
        # Windows 可能拒绝后台进程切换焦点，调用方仍须检查真实前台。
        return


def client_visible_behind_taskbar(exe):
    """仅用于报告窗口已显示。私信操作仍须通过前台进程校验。"""
    try:
        import win32gui as gui
        if gui.GetClassName(foreground_window()) not in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return False
        visible = []

        def check(hwnd, _):
            if gui.IsWindowVisible(hwnd) and not gui.IsIconic(hwnd) and _window_exe(hwnd) == exe:
                l, t, r, b = gui.GetWindowRect(hwnd)
                if r - l > 200 and b - t > 200:
                    center = ((l + r) // 2, (t + b) // 2)
                    visible.append(_window_exe(gui.WindowFromPoint(center)) == exe)
            return True

        gui.EnumWindows(check, None)
        return any(visible)
    except Exception:
        return False


def assistant_in_front():
    try:
        import win32process
        return win32process.GetWindowThreadProcessId(foreground_window())[1] == os.getpid()
    except Exception:
        return False


def return_focus(window):
    """用户点击面板后只恢复刚才的窗口，不抢占用户主动切换的其他应用。"""
    if not window or window == foreground_window():
        return
    try:
        import win32gui
        import win32process
        if (win32process.GetWindowThreadProcessId(foreground_window())[1] == os.getpid()
                and win32gui.IsWindowVisible(window) and not win32gui.IsIconic(window)):
            win32gui.SetForegroundWindow(window)
    except Exception:
        pass  # 执行前的前台校验会拦截切换失败的情况


# 只允许调用抖音顶栏中唯一的“消息”按钮。不向脚本传入联系人、正文或模型输出。
_INBOX = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]__HANDLE__)
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$condition = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::NameProperty, '消息')
$screen = $root.Current.BoundingRectangle
for ($attempt=0; $attempt -lt 4; $attempt++) {
    $labels = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
    if ($labels.Count -gt 0) { break }
    Start-Sleep -Milliseconds 200
}
# 消息入口是开关。会话编辑器或消息列表的专用搜索框已出现时，保持面板打开。
$scope = [System.Windows.Automation.TreeScope]::Descendants
foreach ($class in @('messageEditorimChatEditorContainer', 'semi-input semi-input-default')) {
    $byClass = [System.Windows.Automation.PropertyCondition]::new(
        [System.Windows.Automation.AutomationElement]::ClassNameProperty, $class)
    foreach ($control in $root.FindAll($scope, $byClass)) {
        $p = $control.Current
        if ($class -ne 'messageEditorimChatEditorContainer' -and
            $walker.GetParent($control).Current.ClassName -notmatch '\bsearchSearchInput\b') { continue }
        if ($p.ProcessId -eq $root.Current.ProcessId -and !$p.IsOffscreen -and
            $p.BoundingRectangle.Width -gt 0 -and $p.BoundingRectangle.Height -gt 0) { exit 0 }
    }
}
$targets = @()
foreach ($label in $labels) {
    if ($label.Current.ControlType.ProgrammaticName -ne 'ControlType.Text') { continue }
    $button = $walker.GetParent($label)
    if (!$button -or $button.Current.ControlType.ProgrammaticName -ne 'ControlType.Group') { continue }
    $item = $walker.GetParent($button)
    if (!$item -or $item.Current.ControlType.ProgrammaticName -ne 'ControlType.ListItem') { continue }
    $props = $button.Current
    $box = $props.BoundingRectangle
    if ($props.ProcessId -ne $root.Current.ProcessId -or $props.IsOffscreen -or !$props.IsEnabled) { continue }
    if ($box.Top -lt $screen.Top -or $box.Bottom -gt ($screen.Top + $screen.Height * .15)) { continue }
    if ($box.Left -lt ($screen.Left + $screen.Width * .5) -or $box.Right -gt $screen.Right) { continue }
    $targets += $button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
}
if ($targets.Count -ne 1) { exit 1 }
if (__INVOKE__) { $targets[0].Invoke() }
exit 0
"""


def douyin_inbox(exe, *, probe=False):
    """使用系统无障碍接口打开消息列表，找不到控件时不猜测坐标。"""
    hwnd = foreground_window()
    if not hwnd or not client_active(exe) or hwnd != foreground_window():
        return False
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = _INBOX.replace("__HANDLE__", str(int(hwnd))).replace("__INVOKE__", "$false" if probe else "$true")
    try:
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                                creationflags=subprocess.CREATE_NO_WINDOW, timeout=5,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def same_instance(first, current):
    """坐标允许变化，窗口句柄、进程和启动时刻必须相同。"""
    return bool(first and current and first[:2] == current[:2] and first[3:] == current[3:])


def target_changed(before, after, point):
    """只比较目标附近的像素。周围的视频或通知不应触发重新定位。"""
    if before is after:
        return False
    if before.size != after.size:
        return True
    from PIL import ImageChops
    x, y = point
    w, h = before.size
    if not (0 <= x < w and 0 <= y < h):
        return True
    box = (max(0, x - 48), max(0, y - 20), min(w, x + 48), min(h, y + 20))
    # 忽略压缩噪声、小光标和轻微悬停变色，检测按钮消失、文字或布局变化。
    a, b = (shot.crop(box).convert("L") for shot in (before, after))
    histogram = ImageChops.difference(a, b).histogram()
    return sum(histogram[40:]) > sum(histogram) * 0.045
