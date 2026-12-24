"""语音分句、流式协议和 Windows 音频采集。"""
import os
import re
import sys
import time
import threading

def _normalize_sentence(text):
    """去重规范化：去标点/空白/语气词差异，同一句不同标点算同一句。"""
    return re.sub(r"[\s，。！？、；：,.!?;:\"'“”‘’（）()]+", "", str(text or "")).lower()

class SentenceAssembler:
    """流式识别句子拼接：中间结果覆盖显示，sentence_end 时产出整句并清空。
    同一句短时间窗（3 秒）内重复结束事件只产出一次（标点规范化后比较），
    过了窗口用户真重复说同一句照常执行；静音/长时间无中间结果重置。"""
    def __init__(self, dedup_window=3.0, silence_reset=10.0):
        self.current = ""
        self._last_final = ""
        self._last_final_at = 0.0
        self._last_feed_at = None
        self.dedup_window = dedup_window
        self.silence_reset = silence_reset
    def reset(self):
        self.current = ""
        self._last_feed_at = None
    def feed(self, text, sentence_end, now=None):
        now = time.monotonic() if now is None else now
        if (self._last_feed_at is not None
                and now - self._last_feed_at > self.silence_reset):
            self.current = ""  # 长时间静音后旧中间结果作废
        self._last_feed_at = now
        text = (text or "").strip()
        if not sentence_end:
            if text:
                self.current = text
            return self.current, None
        final = text or self.current
        self.current = ""
        if not final:
            return "", None
        if (_normalize_sentence(final) == _normalize_sentence(self._last_final)
                and now - self._last_final_at <= self.dedup_window):
            return "", None
        self._last_final = final
        self._last_final_at = now
        return "", final

def should_auto_execute(final_text, listening):
    """一句说完自动执行的条件：有内容且仍在聆听（用户没中途停掉）。"""
    return bool(listening and (final_text or "").strip())


# ---- 零依赖 Paraformer WebSocket（标准库 socket+ssl，不装 dashscope SDK）----
def ws_encode_frame(payload, opcode=0x2, mask_key=None):
    """客户端帧：必须掩码。payload bytes，opcode 1=文本 2=二进制 8=关闭 9=ping 10=pong。"""
    import os as _os
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    mask_key = mask_key or _os.urandom(4)
    n = len(payload)
    head = bytearray([0x80 | opcode])
    if n < 126:
        head.append(0x80 | n)
    elif n < 65536:
        head.append(0x80 | 126); head += n.to_bytes(2, "big")
    else:
        head.append(0x80 | 127); head += n.to_bytes(8, "big")
    masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return bytes(head) + mask_key + masked

def ws_decode_frame(buf):
    """从缓冲区解一帧，返回 (fin, opcode, payload, consumed)；数据不够返回 None。"""
    if len(buf) < 2:
        return None
    fin = bool(buf[0] & 0x80); opcode = buf[0] & 0x0F
    masked = bool(buf[1] & 0x80); n = buf[1] & 0x7F
    pos = 2
    if n == 126:
        if len(buf) < pos + 2: return None
        n = int.from_bytes(buf[pos:pos+2], "big"); pos += 2
    elif n == 127:
        if len(buf) < pos + 8: return None
        n = int.from_bytes(buf[pos:pos+8], "big"); pos += 8
    mask = None
    if masked:
        if len(buf) < pos + 4: return None
        mask = buf[pos:pos+4]; pos += 4
    if n > 1024 * 1024:
        raise ValueError("WebSocket 帧太大（超过 1MiB），已断开")
    if len(buf) < pos + n:
        return None
    payload = bytes(buf[pos:pos+n])
    if mask:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return fin, opcode, payload, pos + n

def build_run_task(task_id):
    return {"header": {"action": "run-task", "task_id": task_id, "streaming": "duplex"},
            "payload": {"task_group": "audio", "task": "asr", "function": "recognition",
                        "model": "paraformer-realtime-v2",
                        "parameters": {"format": "pcm", "sample_rate": 16000,
                                       "language_hints": ["zh", "en"], "heartbeat": True},
                        "input": {}}}

def build_finish_task(task_id):
    return {"header": {"action": "finish-task", "task_id": task_id, "streaming": "duplex"},
            "payload": {"input": {}}}

def parse_asr_event(msg):
    """返回 (event, text, sentence_end, error)。heartbeat 包 text 为空。"""
    if not isinstance(msg, dict):
        return "", "", False, ""
    header = msg.get("header") or {}
    event = header.get("event", "")
    payload = msg.get("payload") or {}
    if event == "task-failed":
        err = header.get("error_message") or payload.get("message") or str(msg)[:200]
        return event, "", False, err
    sentence = ((payload.get("output") or {}).get("sentence") or {})
    if sentence.get("heartbeat"):
        return event, "", False, ""
    return event, sentence.get("text", "") or "", bool(sentence.get("sentence_end")), ""

class StdlibWS:
    """最小 WebSocket 客户端：握手、掩码帧、分片重组、ping 自动 pong。"""
    def __init__(self, host, path, key, timeout=15):
        import socket, ssl, base64, hashlib, os as _os
        self._buf = b""
        raw = socket.create_connection((host, 443), timeout=timeout)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        self.sock.settimeout(timeout)
        ws_key = base64.b64encode(_os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {ws_key}\r\n"
               f"Sec-WebSocket-Version: 13\r\nAuthorization: Bearer {key}\r\n\r\n")
        self.sock.sendall(req.encode())
        self._frag_op, self._frag = None, bytearray()
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                break
            resp += chunk
            if len(resp) > 64 * 1024:
                raise RuntimeError("语音服务握手响应太大，已断开")
        head, _, rest = resp.partition(b"\r\n\r\n")
        if b" 101" not in head.split(b"\r\n")[0]:
            raise RuntimeError(f"语音服务连接被拒：{head.splitlines()[0].decode('utf-8','ignore') if head else '无响应'}")
        expect = base64.b64encode(hashlib.sha1(
            (ws_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        if expect.encode() not in head:
            raise RuntimeError("语音服务握手校验失败")
        self._buf = rest
        self.sock.settimeout(5)  # 接收线程靠超时轮询停止标记
        self._send_lock = threading.Lock()
    def send(self, payload, opcode=0x2):
        with self._send_lock:
            self.sock.sendall(ws_encode_frame(payload, opcode))
    def send_text(self, text):
        self.send(text.encode("utf-8"), 0x1)
    def recv_message(self):
        """返回 (opcode, payload bytes)；关闭帧返回 (8, b'')。
        分片状态放实例上：超时中断后下次调用能接着拼；整条消息上限 1MiB。"""
        while True:
            frame = ws_decode_frame(self._buf)
            if frame is None:
                chunk = self.sock.recv(65536)
                if not chunk:
                    return 8, b""
                self._buf += chunk
                continue
            fin, opcode, payload, used = frame
            self._buf = self._buf[used:]
            if opcode == 0x9:  # ping -> pong
                self.send(payload, 0xA); continue
            if opcode == 0xA:
                continue
            if opcode == 0x8:
                return 8, payload
            if opcode in (0x1, 0x2):
                if fin:
                    if len(payload) > 1024 * 1024:
                        raise ValueError("语音消息太大（超过 1MiB），已断开")
                    return opcode, payload
                self._frag_op, self._frag = opcode, bytearray(payload); continue
            if opcode == 0x0:
                self._frag += payload
                if len(self._frag) > 1024 * 1024:
                    self._frag_op, self._frag = None, bytearray()
                    raise ValueError("语音消息太大（超过 1MiB），已断开")
                if fin:
                    op, data = self._frag_op or 0x1, bytes(self._frag)
                    self._frag_op, self._frag = None, bytearray()
                    return op, data
    def close(self):
        try: self.send(b"", 0x8)
        except Exception: pass
        try: self.sock.close()
        except Exception: pass

def input_devices():
    """按 WinMM 设备编号列出录音源。每次启动重新读取，适应耳机热插拔。"""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    class Caps(ctypes.Structure):
        _fields_ = [("mid", wintypes.WORD), ("pid", wintypes.WORD),
                    ("version", wintypes.DWORD), ("name", ctypes.c_wchar * 32),
                    ("formats", wintypes.DWORD), ("channels", wintypes.WORD),
                    ("reserved", wintypes.WORD)]

    api = ctypes.WinDLL("winmm")
    devices = []
    for index in range(api.waveInGetNumDevs()):
        caps = Caps()
        if api.waveInGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            devices.append((index, caps.name))
    return devices


class WinMMMic:
    """ctypes 调 Windows winmm waveIn 采集 PCM 16k 单声道，零第三方依赖。
    所有 winmm 函数显式 argtypes/restype（64 位句柄不被截断）；
    连续多次读不到数据判定麦克风断开，报错退出而不是无限空转。"""
    MAX_EMPTY_READS = 10  # 每次 read 超时 0.5s，连续约 5 秒无数据 = 断开
    def __init__(self, rate=16000, chunk=3200, device=None):
        if sys.platform != "win32":
            raise RuntimeError("WinMM 麦克风只支持 Windows")
        import ctypes
        self.ctypes = ctypes
        self.winmm = ctypes.WinDLL("winmm")
        self._index = 0
        self.chunk = chunk
        self._empty_reads = 0
        class WAVEFORMATEX(ctypes.Structure):
            _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort),
                        ("nSamplesPerSec", ctypes.c_uint), ("nAvgBytesPerSec", ctypes.c_uint),
                        ("nBlockAlign", ctypes.c_ushort), ("wBitsPerSample", ctypes.c_ushort),
                        ("cbSize", ctypes.c_ushort)]
        class WAVEHDR(ctypes.Structure):
            _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", ctypes.c_uint),
                        ("dwBytesRecorded", ctypes.c_uint), ("dwUser", ctypes.c_size_t),
                        ("dwFlags", ctypes.c_uint), ("dwLoops", ctypes.c_uint),
                        ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]
        self.WAVEHDR = WAVEHDR
        mm = self.winmm
        mm.waveInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint,
                                  ctypes.POINTER(WAVEFORMATEX), ctypes.c_size_t,
                                  ctypes.c_size_t, ctypes.c_uint]
        mm.waveInOpen.restype = ctypes.c_uint
        for fn in ("waveInPrepareHeader", "waveInAddBuffer", "waveInUnprepareHeader"):
            getattr(mm, fn).argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), ctypes.c_uint]
            getattr(mm, fn).restype = ctypes.c_uint
        for fn in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
            getattr(mm, fn).argtypes = [ctypes.c_void_p]
            getattr(mm, fn).restype = ctypes.c_uint
        fmt = WAVEFORMATEX(1, 1, rate, rate * 2, 2, 16, 0)
        self.handle = ctypes.c_void_p()
        # WAVE_MAPPER = -1, CALLBACK_NULL = 0
        device_id = 0xFFFFFFFF if device is None else device
        r = mm.waveInOpen(ctypes.byref(self.handle), ctypes.c_uint(device_id),
                          ctypes.byref(fmt), 0, 0, 0)
        if r != 0:
            raise RuntimeError(f"麦克风打开失败（waveInOpen={r}），检查麦克风权限")
        self.buffers = []
        try:
            for _ in range(4):
                data = ctypes.create_string_buffer(chunk)
                hdr = WAVEHDR(ctypes.cast(data, ctypes.c_void_p).value, chunk, 0, 0, 0, 0, None, 0)
                r = mm.waveInPrepareHeader(self.handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
                if r != 0:
                    raise RuntimeError(f"麦克风缓冲准备失败（waveInPrepareHeader={r}）")
                self.buffers.append((data, hdr))
                r = mm.waveInAddBuffer(self.handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
                if r != 0:
                    raise RuntimeError(f"麦克风缓冲提交失败（waveInAddBuffer={r}）")
            r = mm.waveInStart(self.handle)
            if r != 0:
                raise RuntimeError(f"麦克风启动失败（waveInStart={r}）")
        except Exception:
            self.close()
            raise
    def read(self, timeout=0.5):
        """轮询已填满的缓冲，返回 PCM bytes；单次超时返回 None，
        连续 MAX_EMPTY_READS 次无数据抛 RuntimeError（设备断开/被占用）。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            data, hdr = self.buffers[self._index]
            if hdr.dwFlags & 0x00000001:  # WHDR_DONE，按录制顺序消费积压的缓冲区
                out = data.raw[:hdr.dwBytesRecorded]
                hdr.dwFlags &= ~0x00000001
                hdr.dwBytesRecorded = 0
                r = self.winmm.waveInAddBuffer(self.handle, self.ctypes.byref(hdr),
                                               self.ctypes.sizeof(hdr))
                if r != 0:
                    raise RuntimeError(f"麦克风已断开（waveInAddBuffer={r}），已停止聆听")
                self._index = (self._index + 1) % len(self.buffers)
                if out:
                    self._empty_reads = 0
                    return out
            time.sleep(0.02)
        self._empty_reads += 1
        if self._empty_reads >= self.MAX_EMPTY_READS:
            raise RuntimeError("麦克风连续无数据，可能已断开或被其他软件占用，已停止聆听")
        return None
    def close(self):
        if not self.handle:
            return
        try:
            self.winmm.waveInStop(self.handle)
            self.winmm.waveInReset(self.handle)
            for data, hdr in self.buffers:
                self.winmm.waveInUnprepareHeader(self.handle, self.ctypes.byref(hdr),
                                                 self.ctypes.sizeof(hdr))
            self.winmm.waveInClose(self.handle)
            self.handle = None
        except Exception:
            pass
