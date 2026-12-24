"""千问模型选择、凭据解析和请求重试。"""
import json
import re
import time


def parse_slide_bodies(content, titles):
    """只提取请求的页，兼容代码围栏、数组和旧版多行字符串。"""
    if isinstance(content, list):
        content = "".join(part["text"] for part in content
                          if isinstance(part, dict) and isinstance(part.get("text"), str))
    if not isinstance(content, str) or "{" not in content:
        return {}
    try:
        obj, _ = json.JSONDecoder(strict=False).raw_decode(content, content.index("{"))
    except (ValueError, RecursionError):
        return {}
    result = {}
    for key, value in obj.items():
        title = key.strip()
        if title not in titles:
            continue
        lines = []
        for item in (value if isinstance(value, list) else [value]):
            if isinstance(item, str):
                for line in item.splitlines():
                    line = re.sub(r"^[•●·*-]\s*", "", line.strip()).strip()
                    if line and not re.search(r"[\x00-\x08\x0e-\x1f\ud800-\udfff]", line):
                        lines.append(line)
        if title == "行程概览":
            lines = [re.sub(r"^末日(?=[^游记]|$)", "最后一天", s) for s in lines]
        # 超长页交给备用模型重试，避免字号过小或正文跑到页脚。
        if lines and len(lines) <= 4 and all(len(s) <= 28 for s in lines):
            result[title] = "\n".join(lines)
    return result


def extract_key(text):
    m = re.search(r"sk-[A-Za-z0-9_.\-]+", text or "")
    return m.group(0) if m else (text or "").strip()

def endpoint_for(key):
    if key.startswith("sk-sp-"):
        return "https://coding.dashscope.aliyuncs.com/v1/chat/completions"
    return "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"


# ---------- 通用大脑：模型、规划、无进展检测、通用任务解析 ----------
BRAIN_MODELS = ["qwen4-max", "qwen4-35b-a3b"]  # 强模型优先，失败回退

def next_brain_model(current):
    """当前模型失败时下一个可用模型；没有返回 None。"""
    try:
        i = BRAIN_MODELS.index(current)
    except ValueError:
        return BRAIN_MODELS[0]
    return BRAIN_MODELS[i + 1] if i + 1 < len(BRAIN_MODELS) else None

QWEN_RESPONSE_LIMIT = 2 * 1024 * 1024
def read_limited(resp, limit=QWEN_RESPONSE_LIMIT):
    """响应体限长读取，超限抛中文错，不让超大响应吃内存。"""
    data = resp.read(limit + 1)
    if data is not None and len(data) > limit:
        raise RuntimeError(f"服务响应太大（超过 {limit // (1024 * 1024)}MB），已丢弃")
    return data or b""

def http_error_action(code):
    """HTTP 状态处置：400/401 不换模型直接报错；429/5xx 退避重试；其余换模型。"""
    try: code = int(code)
    except (TypeError, ValueError): return "fallback"
    if code in (400, 401):
        return "fatal"
    if code == 429 or 500 <= code <= 599:
        return "retry"
    return "fallback"

class QwenHttpError(RuntimeError):
    def __init__(self, code, detail=""):
        self.code = code
        super().__init__(f"千问服务返回 {code}" + (f"：{detail[:300]}" if detail else ""))

def qwen_chat(key, body, timeout=60, stop_event=None, retries=2, sleep=None):
    """千问 chat 调用统一入口：响应限 2MiB、错误体只读 4096、
    429/5xx 退避重试（1s/2s，可被喊停打断），400/401 直接抛 QwenHttpError。"""
    import urllib.error, urllib.request
    data = json.dumps(body).encode()
    attempt = 0
    while True:
        if stop_event is not None and stop_event.is_set():
            raise InterruptedError("已停下")
        req = urllib.request.Request(
            endpoint_for(key), data=data,
            headers={"Content-Type": "application/json"})
        req.add_unredirected_header("Authorization", f"Bearer {key}")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(read_limited(r))
        except urllib.error.HTTPError as e:
            try:
                detail = e.read(4096).decode("utf-8", "ignore")
            except Exception:
                detail = ""
            if http_error_action(e.code) == "retry" and attempt < retries:
                attempt += 1
                wait = float(attempt)  # 1s, 2s 退避
                if sleep is not None:
                    sleep(wait)
                elif stop_event is not None:
                    if stop_event.wait(wait):
                        raise RuntimeError("已停下")
                else:
                    time.sleep(wait)
                continue
            raise QwenHttpError(e.code, detail)

def decode_key_bytes(data):
    """key.txt 编码嗅探：UTF-16 BOM / UTF-8 BOM / 普通 UTF-8。"""
    data = data or b""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "ignore")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", "ignore")
    return data.decode("utf-8", "ignore")
