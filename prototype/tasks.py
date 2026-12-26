"""串行任务执行、急停、过期结果和结果状态。"""
from collections import deque
from enum import Enum
import threading
import time

if __package__:
    from .commands import parse_interrupt, split_commands
else:
    from commands import parse_interrupt, split_commands


class Status(Enum):
    SUCCESS = "成功"
    FAILED = "失败"
    CANCELLED = "已取消"
    STOPPED = "已停止"
    PARTIAL = "部分完成"
    BUSY = "已有任务"


class PptPartialError(Exception):
    """PPT 用 COM 建到一半出错：已建内容保留在窗口里，不自动保存、不重建。"""


class TaskRunner:
    # ---- HTTP 过期响应丢弃：喊停递增代次，回来先对代次 ----
    def _begin_http(self):
        self._ensure_concurrency()
        return self._http_gen

    def _http_stale(self, gen):
        self._ensure_concurrency()
        return gen != self._http_gen or self._stop.is_set()

    def _is_running(self):
        self._ensure_concurrency()
        with self._run_lock:
            return self._running

    _PENDING_LIMIT = 5
    _PENDING_TTL = 120.0
    def _submit_cmd(self, cmd):
        """原子提交：没在跑占位返回 'started'（调用方必须用 _launch 起线程），
        在跑进队列返回 'queued'（上限 5 条、120 秒过期），满了返回 'full'。
        队列条目 (指令, 入队时刻, 代次)，出队与代次校验在同一把锁内。"""
        self._ensure_concurrency()
        with self._run_lock:
            now = time.monotonic()
            self._pending_cmds = deque(
                it for it in self._pending_cmds
                if now - it[1] <= self._PENDING_TTL and it[2] == self._run_gen)
            if self._running:
                if len(self._pending_cmds) >= self._PENDING_LIMIT:
                    return "full"
                self._pending_cmds.append((cmd, now, self._run_gen))
                return "queued"
            self._stop.clear()
            self._running = True
            return "started"

    def _launch(self, cmd, *, reviewed=False):
        """started 后必须起线程；起线程失败释放 _running 并尝试跑下一条，
        绝不卡死在 _running=True。返回是否成功启动。"""
        self._ensure_concurrency()
        try:
            threading.Thread(target=self._run_claimed, args=(cmd,), kwargs={"reviewed": reviewed},
                             daemon=True).start()
            return True
        except Exception:
            with self._run_lock:
                now = time.monotonic()
                nxt = None
                while self._pending_cmds:
                    item = self._pending_cmds.popleft()
                    if now - item[1] <= self._PENDING_TTL and item[2] == self._run_gen:
                        self._stop.clear()
                        nxt = item[0]; break
                if nxt is None:
                    self._running = False
            if nxt is not None:
                return self._launch(nxt)
            try: self.say("助手", "没能启动执行线程，请再说一次。")
            except Exception: pass
            return False

    def stop(self):
        self._ensure_concurrency()
        with self._run_lock:
            running = self._running
            self._http_gen += 1
            self._run_gen += 1
            self._pending_cmds.clear()
            self._stop.set()
        if running:
            self.say("助手", "正在停下…")

    def run(self, cmd):
        """同步入口，已有任务时由同一工作线程排队处理。"""
        interrupt = parse_interrupt(cmd)
        if interrupt:
            self.stop()
            if interrupt[0] == "stop":
                return Status.STOPPED
            cmd = interrupt[1]
        if self._submit_cmd(cmd) == "started":
            return self._run_claimed(cmd)
        return Status.BUSY

    def _execute(self, cmd):
        parts = split_commands(cmd)
        if not parts:
            return Status.FAILED
        self._screen_allowed = False
        for part in parts:
            if self._stop.is_set():
                return Status.STOPPED
            result = self.handle(part)
            if self._stop.is_set():
                return Status.STOPPED
            if result is not Status.SUCCESS:
                return result if isinstance(result, Status) else Status.FAILED
        return Status.SUCCESS

    def _run_claimed(self, cmd, *, reviewed=False):
        """从占位到释放只有一个消费者。换代和清除停止标志必须在同一把锁内。"""
        self._ensure_concurrency()
        first = None
        while True:
            result = Status.FAILED
            try:
                # 手动提交的状态仅属于本条指令，绝不能传给队列中的下一条。
                self._reviewed_command = reviewed
                result = self._execute(cmd)
                if result is Status.SUCCESS:
                    self.speak("做完了。")
                elif result is Status.STOPPED:
                    self.say("助手", "已停下。")
            except PptPartialError as exc:
                result = Status.PARTIAL
                self.say("助手", str(exc) or "PPT 已建内容保留在窗口里，请手动查看保存。")
            except Exception as exc:
                if type(exc).__name__ == "FailSafeException":
                    self.stop()
                    result = Status.STOPPED
                    self.say("助手", "已急停。")
                elif not self._stop.is_set() and not getattr(exc, "_shown_to_user", False):
                    try:
                        self.show_error("执行出错", str(exc)[:400])
                    except Exception:
                        pass
            finally:
                self._reviewed_command = reviewed = False
                with self._run_lock:
                    cmd = None
                    now = time.monotonic()
                    while self._pending_cmds:
                        candidate, queued, generation = self._pending_cmds.popleft()
                        if generation == self._run_gen and now - queued <= self._PENDING_TTL:
                            cmd = candidate
                            self._stop.clear()
                            break
                    if cmd is None:
                        self._running = False
            if first is None:
                first = result
            if cmd is None:
                return first
