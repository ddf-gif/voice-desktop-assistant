"""图片查询、来源解析和下载限制。"""
import re
import time


def is_safe_image_url(url):
    """图片 URL 只许 https，拒绝 localhost 与私网/回环/链路本地等 IP 字面量。"""
    import ipaddress, urllib.parse
    try:
        parts = urllib.parse.urlparse(str(url or ""))
    except Exception:
        return False
    if parts.scheme != "https" or not parts.hostname:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    host = parts.hostname.lower().rstrip(".")
    if host in ("localhost",) or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True  # 域名（DNS 解析结果不在此校验）
    return not (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_multicast or ip.is_reserved or ip.is_unspecified)

def image_ext(data):
    """按魔数判断真图片格式，返回扩展名；不是图片返回 None。"""
    if not data or len(data) < 12:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:2] == b"BM":
        return ".bmp"
    return None

def validate_image(data, min_bytes=5000, max_bytes=8 * 1024 * 1024):
    """下载校验：大小合理且魔数是真图片，返回扩展名否则 None。"""
    if not data or not (min_bytes <= len(data) <= max_bytes):
        return None
    return image_ext(data)

def parse_bing_images(html):
    """从 Bing 图片搜索结果页抽原图 URL 和来源页。返回 [{url, source}]。
    按单条结果容器配对 murl/purl：旧写法在 murl 前后 ±2000 字里找第一个 purl，
    会把上一条的来源页串到这一条上。"""
    import html as _html
    html = html or ""
    def _field(chunk, name):
        m = re.search(name + r'(?:&quot;|")\s*:\s*(?:&quot;|")([^"&]+?)(?:&quot;|")', chunk)
        return _html.unescape(m.group(1)) if m else None
    out, seen = [], set()
    def _add(url, source):
        if url and is_safe_image_url(url) and url not in seen:
            seen.add(url)
            out.append({"url": url, "source": source or url})
    containers = re.split(r"\biusc\b", html)
    if len(containers) > 1:
        # 每条结果一个 iusc 容器，容器内第一个 murl 与第一个 purl 是同一条
        for chunk in containers[1:]:
            _add(_field(chunk, "murl"), _field(chunk, "purl"))
        if out:
            return out
    # 没有容器标记（脚本里的 JSON 等）：按字段出现顺序配对，
    # 每条 murl 只认相邻的 purl（同条内 purl 可能在 murl 前也可能在后），取更近的。
    tokens = []
    for m in re.finditer(r'(murl|purl)(?:&quot;|")\s*:\s*(?:&quot;|")([^"&]+?)(?:&quot;|")', html):
        tokens.append((m.start(), m.group(1), _html.unescape(m.group(2))))
    claimed = set()
    for i, (pos, kind, url) in enumerate(tokens):
        if kind != "murl":
            continue
        neighbours = [(j, tokens[j]) for j in (i - 1, i + 1)
                      if 0 <= j < len(tokens) and tokens[j][1] == "purl" and j not in claimed]
        source = None
        if neighbours:
            nearest_j, nearest = min(neighbours, key=lambda jt: abs(jt[1][0] - pos))
            if abs(nearest[0] - pos) <= 2000:
                source = nearest[2]
                claimed.add(nearest_j)
        _add(url, source)
    return out

def parse_wikimedia(data):
    """解析 Wikimedia Commons API 返回，抽缩略图 URL 和文件页。"""
    out = []
    pages = ((data or {}).get("query") or {}).get("pages") or {}
    for page in pages.values():
        for info in page.get("imageinfo") or []:
            url = info.get("thumburl") or info.get("url")
            if url and is_safe_image_url(url) and (info.get("mime") or "").startswith("image/"):
                out.append({"url": url, "source": info.get("descriptionurl") or url})
    return out

_DURATION = r"[一二两三四五六七八九十\d]+\s*[天日]"
_TRAVEL = r"旅行|旅游|自由行|自驾游|游玩"


def is_travel_topic(topic):
    return bool(re.search(rf"{_TRAVEL}|{_DURATION}游", topic))


def travel_destination(topic):
    """去掉行程时长和旅行类型，保留目的地名。"""
    city = re.sub(rf"^{_DURATION}\s*的?\s*", "", topic.strip())
    city = re.sub(rf"(?:{_TRAVEL}|指南|攻略|{_DURATION}游?|\s)+$", "", city)
    return city or topic


def image_query(topic, title, is_cover=False):
    """封面只用主题。细分旅行页用目的地和具体对象，避免全是城市风景。"""
    topic = (topic or "").strip()
    if is_cover or not title or title == topic:
        return topic
    # “地铁”搜索结果常含过期的线路图，优先使用交通枢纽外观。
    detail = {"美食推荐": "特色美食", "住宿与交通": "火车站",
              "行程概览": "历史街区", "预算与小贴士": "城市夜景"}
    if title in detail and is_travel_topic(topic):
        return f"{travel_destination(topic)}{detail[title]}"
    return f"{topic} {title}"

def choose_new_image(candidates, used_urls):
    """从搜图候选里挑第一张没用过的；都用过返回 None。"""
    used = set(used_urls or [])
    for cand in candidates or []:
        if cand.get("url") and cand["url"] not in used:
            return cand
    return None

def bing_image_search_url(query):
    """浏览器里展示给用户看的 Bing 图片搜索结果页。"""
    import urllib.parse
    return "https://cn.bing.com/images/search?q=" + urllib.parse.quote(query or "")

_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}

def _http_get(url, timeout=10, max_bytes=9 * 1024 * 1024):
    """下载限长：只许安全 https、Content-Length 超限直接跳过、实读超限抛错。"""
    import urllib.request
    if not is_safe_image_url(url):
        raise ValueError(f"不安全的图片地址，已跳过：{str(url)[:80]}")
    class SafeRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not is_safe_image_url(newurl):
                raise ValueError("图片跳转地址不受支持")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.build_opener(SafeRedirect).open(req, timeout=timeout) as r:
        try:
            declared = int(r.headers.get("Content-Length") or 0)
        except (TypeError, ValueError, AttributeError):
            declared = 0
        if declared > max_bytes:
            raise ValueError(f"文件太大（{declared} 字节），已跳过")
        data = r.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("文件太大，已跳过")
        return data

def search_images(query):
    """搜图：Bing 图片搜索优先，失败/无结果退 Wikimedia Commons。
    候选上限 6 个、总时限约 20 秒。返回 [{url, source}]。"""
    import json, urllib.parse
    q = urllib.parse.quote(query)
    deadline = time.monotonic() + 20
    for host in ("cn.bing.com", "www.bing.com"):
        if time.monotonic() >= deadline:
            break
        try:
            html = _http_get(f"https://{host}/images/search?q={q}&form=HDRSC2", timeout=8)
            found = parse_bing_images(html.decode("utf-8", "ignore"))
            if found:
                return found[:6]
        except Exception:
            continue
    try:
        api = ("https://commons.wikimedia.org/w/api.php?action=query&generator=search"
               f"&gsrsearch={q}&gsrnamespace=6&gsrlimit=10&prop=imageinfo"
               "&iiprop=url%7Cmime&iiurlwidth=1200&format=json")
        return parse_wikimedia(json.loads(_http_get(api, timeout=8)))[:6]
    except Exception:
        return []
