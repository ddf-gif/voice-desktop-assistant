"""源码版和便携版共用一个 Windows 会话内的唤起事件。"""
from contextlib import contextmanager
import sys


@contextmanager
def assistant_instance(name=r"Local\VoiceDesktopAssistant.FloatApp.v1"):
    """首个进程持有事件并轮询。重复启动只发信号，不创建 Tk 窗口或注册热键。"""
    if sys.platform != "win32":
        yield lambda: False
        return

    import win32api
    import win32event
    from winerror import ERROR_ALREADY_EXISTS

    # 创建是原子的。最后一个句柄随进程退出而释放，异常退出也不留下锁文件。
    event = win32event.CreateEvent(None, False, False, name)
    try:
        if win32api.GetLastError() == ERROR_ALREADY_EXISTS:
            win32event.SetEvent(event)
            yield None
        else:
            def requested():
                return win32event.WaitForSingleObject(event, 0) == win32event.WAIT_OBJECT_0

            yield requested
    finally:
        event.Close()
