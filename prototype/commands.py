"""不调用桌面或网络的中文指令解析。"""
import re
from pathlib import Path
from dataclasses import dataclass

if __package__:
    from .file_ops import DESKTOP, known_folder_path
else:
    from file_ops import DESKTOP, known_folder_path

_NON_PERSON_TARGETS = {"我", "电脑", "手机", "桌面", "邮箱", "邮件", "微信", "抖音", "平板", "笔记本"}
_NON_DM_MESSAGES = ("邮件", "邮箱", "文件", "图片", "照片", "红包", "位置", "短信")
_CHAT_PREFIX = (
    r"(?:(?:打开|开启|启动|在|用|通过)?\s*(?P<app>微信|抖音)(?:客户端|电脑版|桌面版)?"
    r"(?:里|上|中)?(?:的?私信)?[ ，,、]*(?:(?:然后|接着|再|并且|并)[ ，,、]*)?)?")
_MESSAGE_HEADER = (
    r"给\s*(?P<name>[^，,。！？；;]{1,30}?)(?:发送|发)\s*(?:一条|条|一个|个)?\s*"
    r"(?P<channel>企业微信|微\s*信|抖\s*音|Q\s*Q|钉钉|飞书|短信|快手|微博|小红书|支付宝)?\s*(?P<kind>私信|消息)?")
_MESSAGE = re.compile(_CHAT_PREFIX + _MESSAGE_HEADER + r"[ ，,：:]*(?:(?P<say>说)[ ，,：:]*)?", re.I)
_REVOKE = re.compile(r"(?:算了|取消(?:发送)?|撤销发送|(?:先|暂时)?(?:别|不要|不用|不准|不许|停止|不)再?发(?:送)?(?:了|出去|这条消息|消息)?)"
                     r"[吧啊呀啦呢嘛。！？!?，, ]*$")


def _message_text(cmd):
    # 礼貌词只从开头去掉，保留“给我的好友”和正文中的标点、语气词。
    raw = (cmd or "").strip()
    while raw.startswith(_CMD_PREFIXES) and not re.match(r"给我[^，,。]{0,29}?发", raw):
        raw = next(raw[len(p):].lstrip(" ，,") for p in _CMD_PREFIXES if raw.startswith(p))
    return raw


def _looks_like_message(text):
    return _MESSAGE.search(text) or re.search(r"发(?:送)?(?:一条|条|个)?(?:微信|消息|私信)?给|私信给", text)


def _contact(name):
    return re.sub(r"^(?:我的好友|我的朋友|好友)(?=.+)", "", name.strip()).strip()


def parse_send(cmd):
    sent = parse_channel_send(cmd)
    return sent[1:] if sent else None


def parse_topic(cmd):
    cmd = re.sub(r"^(?:用|打开)\s*(?:WPS|PowerPoint|PPT)\s*(?:来)?(?=制作|做|生成|写|设计|新建|创建)", "", cmd, flags=re.I)
    cmd = re.sub(r"^(?:制作|生成|设计)", "做", cmd)
    m = re.search(r"PPT[\s，,：:]*(.+)$", cmd, re.I)
    if m and len(m.group(1).strip()) >= 2 and m.group(1).strip() not in ("指南", "汇报", "课件", "演示"):
        topic = m.group(1).strip()
    else:
        topic = re.sub(r"PPT.*$", "", cmd, flags=re.I)
        topic = re.sub(r"^.*?(?:新建|创建|做|写|帮我|请)+", "", topic, flags=re.I)
    topic = re.sub(r"^主题(?:是|为|[：:])\s*", "", topic.strip())
    topic = re.sub(r"^(?:(?:一个|个|关于|的|一份|做|写)\s*)+", "", topic.strip())
    topic = re.sub(r"(的|了)$", "", topic.strip())
    if topic.endswith(("旅行", "旅游")) and "指南" in cmd:
        topic += "指南"
    return topic or "未命名汇报"


_FOLDER_ALIASES = {"桌面": "Desktop", "下载": "Downloads", "文档": "Documents",
                   "图片": "Pictures", "音乐": "Music", "视频": "Videos",
                   "用户目录": "", "主目录": "", "个人文件夹": ""}
# 明确规则：桌面/下载等系统位置不带「文件夹」也算文件夹；音乐/图片/视频/文档
# 同时是软件名（酷狗音乐、QQ音乐、图片查看器），只有带「文件夹/目录」才算文件夹，
# 否则按软件名打开。「打开我的音乐」-> 软件；「打开我的音乐文件夹」-> Music。
_BARE_FOLDER_NAMES = {"桌面", "下载", "用户目录", "主目录", "个人文件夹"}

def parse_folder_command(cmd, home=None):
    """「打开下载文件夹/打开桌面/打开我的音乐文件夹/打开 D:\\资料」-> explorer 路径；不是返回 None。"""
    cmd = normalize_command(cmd)
    m = re.search(r"([A-Za-z]:\\[^\s，。；;]*)", cmd)
    if m and re.search(r"打开|进入|去", cmd):
        return str(Path(m.group(1))) if Path(m.group(1)).is_absolute() else m.group(1)
    m = re.search(r"(?:打开|开启|进入|去)(?:我的)?(.+?)(?:文件夹|目录)?$", cmd)
    if not m:
        return None
    name = m.group(1).strip(" 的了。")
    has_folder_word = bool(re.search(r"文件夹|目录", cmd))
    explicit_home = home is not None
    home = Path(home) if home else Path.home()
    if name in _FOLDER_ALIASES and (has_folder_word or name in _BARE_FOLDER_NAMES):
        sub = _FOLDER_ALIASES[name]
        if not sub:
            return str(home)
        # 没传 home 时用 SHGetKnownFolderPath 真实路径（OneDrive 重定向）
        return str(home / sub) if explicit_home else str(known_folder_path(sub))
    if has_folder_word and name and name not in ("这个", "那个"):
        # 具名文件夹：在桌面和用户目录下找，找不到也交给 explorer 按桌面路径试
        if name in (".", "..") or "/" in name or "\\" in name:
            return None
        desktop = home / "Desktop" if explicit_home else DESKTOP
        for base in (desktop, home, home / "Documents"):
            cand = base / name
            if cand.is_dir():
                return str(cand)
        return str(desktop / name)
    return None

def parse_word_command(cmd):
    """「打开Word写一篇关于春天的文章/用Word写一篇游记」-> 文章主题；不是返回 None。"""
    cmd = normalize_command(cmd)
    if re.search(r"PPT|演示文稿|幻灯片", cmd, re.I):
        return None
    if not re.search(r"Word|word|文档|文章|作文|游记|日记|总结|报告", cmd):
        return None
    m = re.search(r"(?:写|创作|生成)(?:一篇关于|一个关于|一篇|一个|关于|个|份)?(.+?)(?:的)?(?:文章|作文|游记|日记|总结|报告|文档)?$", cmd)
    if not m:
        return None
    topic = m.group(1)
    topic = re.sub(r"^(打开|用)?\s*(Word|word|WPS)?\s*(里|中)?", "", topic)
    topic = re.sub(r"^(关于|一篇|的)+", "", topic.strip(" ，,。"))
    topic = re.sub(r"(的文章|文章|作文)$", "", topic).strip()
    if re.search(r"游记$", cmd) and not topic.endswith("游记"): topic += "游记"
    if not topic or topic.lower() in ("word", "wps"):
        return "未命名文章" if re.search(r"写", cmd) else None
    return topic

def parse_channel_send(cmd):
    """仅从完整指令头确定渠道。明确指定的渠道不能被默认值或正文覆盖。"""
    raw = _message_text(cmd)
    m = _MESSAGE.match(raw)
    if not m or parse_interrupt(raw):
        return None
    app = m["app"]
    channel = "".join((m["channel"] or "").split())
    if app and channel and app != channel:
        return None
    channel = channel or app or "抖音"
    name, msg = _contact(m["name"]), raw[m.end():].strip()
    if not m["kind"] and not m["say"] and re.match(r"[^，,。]{1,10}(?:消息|私信)(?:说|[：:]|$)", msg):
        return None
    if (channel not in ("微信", "抖音") or not name or name in _NON_PERSON_TARGETS
            or re.search(r"和|以及|还有|或者|、|不要|先别|别给|别$|不$|微信|抖音|QQ", name, re.I)
            or msg.startswith(_NON_DM_MESSAGES) or not msg.strip("。！？!?，,：: ")
            or msg in ("消息", "私信", "一条消息", "一条私信")):
        return None
    return channel, name, msg


# ---------- 指令泛化：说法变体统一归一化，不等用户逐个报案例 ----------
_CMD_PREFIXES = ("麻烦你", "麻烦", "请你", "请", "帮我", "给我", "你帮我", "你给我", "你", "帮忙")
def normalize_command(cmd):
    """去掉礼貌前缀和语气后缀，让各种说法走同一条解析路径。
    「麻烦你帮我打开QQ吧，谢谢」->「打开QQ」。"""
    cmd = (cmd or "").strip(" \t，。；;！!？?")
    changed = True
    while changed:
        changed = False
        for pre in _CMD_PREFIXES:
            if cmd.startswith(pre) and len(cmd) > len(pre):
                cmd = cmd[len(pre):].lstrip(" ，,")
                changed = True
    cmd = re.sub(r"(谢谢你|谢谢|辛苦了)$", "", cmd).strip(" ，,。")
    cmd = re.sub(r"(吧|啊|呀|啦|呢|嘛)$", "", cmd).strip(" ，,。")
    return cmd

_LAUNCH = r"(?:打开|开启|启动|运行|开一下)"
_APP_NAME = r"[\w.+·()（） -]{1,60}?"
_MENU = r"(?:直接)?(?:去|到|从|在|通过|用)?(?:Windows\s*)?(?:开始菜单|开始栏|菜单|任务栏|系统搜索)(?:里|中|上)?(?:面)?(?:去)?"
_RETRY = r"(?:(?:请|你|帮我|给我|麻烦|现在|再次|再|重新|重|直接|尝试|试着)\s*){0,6}"


def normalize_launch_request(command):
    """将“已关闭，重新打开”和“去菜单搜”归为一次启动，保留真正的复合操作。"""
    cmd = normalize_command(command)
    if not cmd or len(cmd) > 180 or re.search(r"发消息|发私信|给.+发|不要|别打开|不想", cmd):
        return cmd
    closed = re.fullmatch(
        r"(?=[^，,。；;]*(?:已|了|刚))我?(?:刚才|刚刚|刚)?我?(?:已经|已)?把?"
        rf"(?:(?:关闭|关掉|退出|关)了?({_APP_NAME})|({_APP_NAME})(?:我)?(?:已经|已)?(?:关闭|关掉|退出|关))"
        rf"了?[，,。；; ]*(?:然后|接着|之后)?{_RETRY}{_LAUNCH}(?:一下)?\s*({_APP_NAME})?", cmd)
    if closed:
        target = closed[3] or closed[1] or closed[2]
        if target.strip() in ("它", "这个软件", "它了"):
            target = closed[1] or closed[2]
        return "打开" + target.strip()
    menu = re.fullmatch(
        rf"{_RETRY}{_MENU}\s*(?:搜索|搜|查找|找到)(?:一下)?\s*(?:并?打开)?\s*"
        rf"({_APP_NAME})(?:[，, ]*(?:然后|并|再)?(?:打开|启动)(?:它)?)?", cmd, re.I)
    if menu:
        return "打开" + menu[1].strip()
    flipped = re.fullmatch(rf"{_RETRY}把({_APP_NAME}){_RETRY}{_LAUNCH}(?:一下)?", cmd)
    if flipped:
        return "打开" + flipped[1].strip()
    return re.sub(rf"^{_RETRY}(?:{_MENU})?{_LAUNCH}(?:一下)?\s*", "打开", cmd, count=1)


_SPLIT_VERBS = "打开|开启|启动|运行|关闭|关掉|退出|删除|删掉|移除|新建|创建|建一个|给|做|写|换掉|插入|整理"
def split_commands(cmd):
    """复合指令拆分：「打开微信，然后关闭QQ」-> 两条；消息里的逗号不拆。"""
    # 消息内容保留原文。先分离指令头，消息后的连接词不能再启动桌面动作。
    raw = _message_text(cmd)
    # 在拆分前拒绝跨平台或不明确的消息，避免拆掉否定词或把正文当成第二条命令。
    if parse_interrupt(raw) or _looks_like_message(raw):
        return [raw]
    cmd = normalize_launch_request(raw)
    parts = re.split(r"(?:然后|接着|之后|同时|再(?=" + _SPLIT_VERBS + r")|，(?=" + _SPLIT_VERBS + r")|、(?=" + _SPLIT_VERBS + r")|并且(?=" + _SPLIT_VERBS + r")|并(?=" + _SPLIT_VERBS + r"))", cmd)
    return [normalize_command(x) for x in parts if x and x.strip(" ，,。")]

def _clean_target(name):
    name = (name or "").strip(" 。，,、")
    name = re.sub(r"^(?:桌面上的|桌面上|桌面|任务栏的|任务栏|我的|这个|那个|电脑上的?|本机的?|系统里的?)+", "", name)
    name = re.sub(r"(软件|应用|图标|程序)$", "", name).strip(" 。，,")
    return name

def parse_open_command(cmd):
    m = re.search(r"^打开(.+)$", normalize_launch_request(cmd))
    return _clean_target(m.group(1)) if m else None

def parse_close_command(cmd):
    m = re.search(r"^(?:关闭|关掉|关上|退出)(.+)$", normalize_command(cmd))
    if not m:
        return None
    name = _clean_target(m.group(1))
    return name or None

_CREATE_KINDS = [("文件夹|目录", "folder", "新建文件夹"), ("文本文档|文本文件|txt文件|记事本文件", "txt", "新建文本文档"),
                 ("Word文档|word文档|文档", "docx", "新建文档"), ("Excel表格|excel表格|电子表格|表格", "xlsx", "新建表格"),
                 ("PPT文件|ppt文件|演示文稿", "pptx", "新建演示文稿"), ("文件", "txt", "新建文件")]
def parse_create_command(cmd):
    """「新建文件夹叫学习项目/在桌面建一个Excel表格」-> (类型, 名字)；不是返回 None。
    做 PPT 内容不走这里（handle 先判 PPT 主题），这里只建空文件。"""
    cmd = normalize_command(cmd)
    cmd = re.sub(r"^在桌面上?", "", cmd)
    for pat, kind, default in _CREATE_KINDS:
        m = re.search(r"^(?:新建|创建|建一个|建个|新增)(?:一个|个)?(?:" + pat + r")(.*)$", cmd, re.I)
        if m:
            name = m.group(1).strip(" 。，,")
            name = re.sub(r"^(叫|名为|名字是|名称是)", "", name).strip()
            return (kind, name or default)
    return None

_FILE_EXTS = "txt|docx|doc|xlsx|xls|pptx|ppt|png|jpg|jpeg|gif|pdf|zip|mp3|mp4"
def parse_delete_command(cmd):
    """删桌面文件/文件夹 -> 名字；'last'=刚才新建的那个；图片指令不走这里。"""
    cmd = normalize_command(cmd)
    if re.search(r"图片|照片|这张图|那张图", cmd) and not re.search(r"\.(?:" + _FILE_EXTS + r")$", cmd, re.I):
        return None
    m = re.search(r"^(?:删除|删掉|移除|去掉)(.+)$", cmd)
    if not m:
        return None
    rest = m.group(1).strip(" 。，,")
    if re.fullmatch(r"(它|刚才那个|刚才的|这个|那个)(文本文档|文件|文件夹)?", rest):
        return "last"
    explicit = bool(re.search(r"桌面", rest))
    name = re.sub(r"^桌面上的?", "", rest).strip()
    if re.search(r"\.(?:" + _FILE_EXTS + r")$", name, re.I):
        return name
    if name.endswith(("文件夹", "目录")):
        return re.sub(r"(文件夹|目录)$", "", name).strip() or name
    if name.endswith("文本文档"):
        return name + ".txt"
    if explicit and name:
        return name
    return None  # 「删除微信好友」这类交给大脑，不误删

def parse_rename_command(cmd):
    m = re.search(r"^把(.+?)(?:重命名为|改名为|改成|换成)(.+)$", normalize_command(cmd))
    if not m:
        return None
    old = re.sub(r"^桌面上的?", "", m.group(1).strip(" 。，,"))
    new = m.group(2).strip(" 。，,")
    return (old, new) if old and new else None

_KNOWN_FILE_EXTS = set(_FILE_EXTS.split("|")) | {
    "md", "csv", "json", "py", "html", "htm", "log", "ini", "bat", "exe", "msi",
    "7z", "rar", "gz", "tar", "webp", "bmp", "wav", "flac", "mov", "avi", "mkv",
    "epub", "rtf", "odt", "wps", "et", "dps"}
def renamed_file_name(new_name, old_suffix):
    """重命名后的文件名：新名带已知扩展名（或与原扩展名相同）按用户写的来；
    否则补回原扩展名。「笔记.txt 改名为 v1.0」-> v1.0.txt，不丢 .txt。"""
    new_name = (new_name or "").rstrip(".")
    if not old_suffix:
        return new_name
    suffix = Path(new_name).suffix.lower()
    if suffix == old_suffix.lower() or suffix[1:] in _KNOWN_FILE_EXTS:
        return new_name
    return new_name + old_suffix

def parse_open_file_command(cmd):
    m = re.search(r"^(?:打开|开启)(?:桌面上的?)?(.+\.(?:" + _FILE_EXTS + r"))$", normalize_command(cmd), re.I)
    return m.group(1).strip() if m else None

# ---------- 整理下载文件夹（自阶段4 assistant.py 迁移） ----------


def parse_organize_downloads(cmd):
    """「整理下载文件夹/整理下载/把下载文件夹整理一下」-> True；不是返回 False。
    只认整句：打开/删除下载文件夹、整理桌面、整理下载里的图片都不走这里，
    分别交给文件夹/删除/通用大脑，绝不误判成批量移动。"""
    cmd = normalize_command(cmd)
    return bool(
        re.fullmatch(r"(?:整理|清理|归类)(?:一下)?(?:我的)?下载(?:文件夹|目录)?(?:一下)?", cmd)
        or re.fullmatch(r"把(?:我的)?下载(?:文件夹|目录)?(?:整理|清理|归类)(?:一下)?", cmd))


def parse_interrupt(cmd):
    """执行中插话：「停下/别做了」-> stop；「改成打开QQ」-> ('redirect', 新指令)。"""
    raw = _message_text(cmd)
    cmd = normalize_command(cmd)
    message = _MESSAGE.search(raw)
    head = raw[:message.end()] if message else raw
    # 只在正文中查找撤回发送的短语，其他“别迟到”“不要打开微信”仍按原文发送。
    body = raw[message.end():] if message else ""
    if (re.match(r"^(?:先|暂时|现在|还是)?(?:别|不要(?!这个了)|不用|不必|不想|不需要|取消发送|停止发送|不给|不发)", head)
            or re.search(r"(?:^|[，,。；;！!\s]|然后|算了)(?:先|暂时|还是|现在)?"
                  r"(?:(?:别|不要|不用|不必|停止|不)再?发(?:送)?(?:了|出去|给|这条消息|消息|[，,。；;！!\s]|$)|取消发送|撤销发送)", body)
            or re.search(r"(?:不要|别|不用|不需要|不许|不准|禁止|无需|不想|不必|不能|不可以|停止|取消)\s*(?:再|去|帮我|替我|马上|直接|先|继续)*"
                  r"(?:给|发|向|在|用|打开|启动|关闭|退出|删|移除|点击|点|输入|执行|操作|修改|提交|支付|转账|把|动)", head)
            or _REVOKE.search(raw)):
        return ("stop", None)
    if re.fullmatch(r"(停下|停|停止|别做了|不要做了|取消|算了|停一下|等一下|先停一下|先等等)", cmd):
        return ("stop", None)
    m = re.search(r"^(?:改成|换成|改为|不要这个了?)(.+)$", cmd)
    if m and m.group(1).strip():
        return ("redirect", normalize_command(m.group(1)))
    return None


_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
           "七": 7, "八": 8, "九": 9, "十": 10}

def parse_page_ref(cmd):
    """「第N页/第N张/封面」-> 0 起页下标；没说页码默认 0（封面图）。"""
    cmd = cmd or ""
    if "封面" in cmd:
        return 0
    m = re.search(r"第\s*(\d+|[一二两三四五六七八九十]+)\s*(?:页|张)", cmd)
    if not m:
        return 0
    token = m.group(1)
    if len(token) > 4:
        return -1
    if token.isdigit():
        n = int(token)
    elif token.startswith("十") and len(token) == 2:  # 十一~十九
        n = 10 + _CN_NUM.get(token[1], 0)
    elif len(token) == 3 and token[1] == "十":
        n = 10 * _CN_NUM[token[0]] + _CN_NUM[token[2]]
    elif token.endswith("十") and len(token) == 2:  # 二十/三十
        n = _CN_NUM.get(token[0], 0) * 10
    else:
        n = _CN_NUM.get(token, 0)
    return n - 1

def parse_picture_command(cmd):
    """PPT 图片指令 -> (动作, 页下标, 关键词或None)；不是这类指令返回 None。
    换图/删图/插图都走确定性路径，不进视觉大脑点插入对话框。"""
    cmd = (cmd or "").strip()
    if not re.search(r"图片|照片|这张图|那张图|一张图|换图|删图|插图|一张.+图", cmd):
        return None
    page = parse_page_ref(cmd)
    if re.search(r"(删掉|删除|去掉|移除|不要).{0,12}(图片|照片|图)|(图片|照片|这张图|那张图).{0,6}(删掉|删除|去掉|移除|删了)", cmd):
        return ("delete", page, None)
    if re.search(r"(换掉|换一张|换个|换|替换).{0,12}(图片|照片|图)|(图片|照片|这张图|那张图).{0,6}(换掉|替换|换)", cmd):
        return ("replace", page, None)
    if re.search(r"插入|加一张|加个|添加|放一张|放进|放上", cmd):
        return ("insert", page, extract_image_keyword(cmd))
    return None

def extract_image_keyword(cmd):
    """从插图指令抽搜图关键词：「搜索河南老君山的图片插入到第一页」-> 河南老君山。
    抽不到返回空串，调用方退回用 PPT 主题搜。"""
    cmd = (cmd or "").strip()
    patterns = [
        r"(?:搜索|搜一下|搜|查找|找一下|找)(.+?)(?:的)?(?:图片|照片|图)(?:插入|放|加|到|$|，|,)",
        r"(?:加一张|加个|添加|插入|放一张|放上)(?:一张|个)?(.+?)(?:的)?(?:图片|照片|图)(?:到|进|在|$|，|,)",
        r"(.+?)(?:的)(?:图片|照片)(?:插入|放进|加到)",
    ]
    for pat in patterns:
        m = re.search(pat, cmd)
        if m:
            kw = m.group(1)
            kw = re.sub(r"第\s*(\d+|[一二两三四五六七八九十]+)\s*(?:页|张)", "", kw)
            kw = re.sub(r"^(去浏览器|在浏览器里?|浏览器里?|帮我|请|给|到|进|在|的)+", "", kw.strip())
            kw = re.sub(r"(的|了)$", "", kw.strip(" ，,。"))
            if kw and kw not in ("一张", "个", "图片", "图"):
                return kw
    return ""


@dataclass(frozen=True)
class Intent:
    action: str
    args: tuple = ()


def route(command):
    """先识别消息、文件和动作，PPT 关键词本身不触发创建。"""
    if parse_interrupt(command):
        return Intent("interrupt", (command,))
    if sent := parse_channel_send(command):
        return Intent("send_message", sent)
    if _looks_like_message(command):
        return Intent("incomplete_message")
    cmd = normalize_launch_request(command)
    # 仅导航按钮和搜索框走本机控件路径，提交、发送、删除不在此列。
    button = re.fullmatch(r"(?:点击|单击|点一下|点开|点)\s*[「“]?\s*(上一页|下一页|首页|返回|前进|后退|刷新|搜索|查找|消息|设置|帮助)\s*[」”]?(?:按钮)?", cmd)
    if button:
        return Intent("native_control", (button[1], False))
    edit = re.fullmatch(r"(?:点击|单击|点一下|聚焦|选中|点)\s*(搜索框|查找框)", cmd)
    if edit:
        return Intent("native_control", (edit[1], True))
    if name := parse_open_file_command(cmd):
        return Intent("open_desktop_file", (name,))
    if name := parse_delete_command(cmd):
        return Intent("delete_desktop_item", (name,))
    if renamed := parse_rename_command(cmd):
        if not parse_picture_command(cmd) or "改名" in cmd or "重命名" in cmd:
            return Intent("rename_desktop_item", renamed)
    # 只有明确指定主题时才把“新建演示文稿”转成内容生成，保留命名空文件的语义。
    themed = re.match(
        r"^(?:(?:用|打开)\s*(WPS|PowerPoint|PPT)\s*(?:来)?)?(?:在桌面上?)?"
        r"(?:新建|创建|建一个|建个|新增|制作|做|生成|写|设计)\s*(?:一个|个|一份)?\s*"
        r"(?:演示文稿|PPT(?:文件)?|幻灯片)[\s，,：:]*(?:主题\s*(?:是|为|[：:])|关于)"
        r"[\s，,：:]*(\S.*)$", cmd, re.I)
    if themed:
        return Intent("make_ppt", (themed[2], True) if (themed[1] or "").upper() == "WPS" else (themed[2],))
    if created := parse_create_command(cmd):
        return Intent("create_desktop_item", created)
    if closed := parse_close_command(cmd):
        return Intent("close_app", (closed,))
    if pic := parse_picture_command(cmd):
        return Intent("edit_ppt_picture", pic)
    if parse_organize_downloads(cmd):
        return Intent("organize_downloads")
    if topic := parse_word_command(cmd):
        return Intent("write_word_article", (topic,))
    ppt_cmd = re.sub(r"(?<![a-z])W\s+P\s+S(?![a-z])", "WPS", cmd, flags=re.I)
    ppt_cmd = re.sub(r"P\s+P\s+T(?![a-z])", "PPT", ppt_cmd, flags=re.I)
    if (re.search(r"PPT(?![a-z])|演示文稿|幻灯片", ppt_cmd, re.I)
            and re.search(r"^(?:新建|创建|制作|做|生成|写|设计|PPT[ ，,：:]|(?:用|打开)\s*(?:WPS|PPT|PowerPoint).*?(?:制作|做|生成|写|设计|新建|创建))", ppt_cmd, re.I)):
        topic = parse_topic(re.sub(r"演示文稿|幻灯片", "PPT", ppt_cmd))
        prefer_wps = re.match(r"^(?:用|打开)\s*WPS", ppt_cmd, re.I)
        return Intent("make_ppt", (topic, True) if prefer_wps else (topic,))
    if folder := parse_folder_command(cmd):
        return Intent("open_folder", (folder,))
    if opened := parse_open_command(cmd):
        if re.fullmatch(r"抖音(?:客户端|电脑版|桌面版)?(?:的?私信|的?消息列表)", opened):
            return Intent("open_app", ("抖音私信",))
        if re.fullmatch(r"抖音(?:客户端|电脑版|桌面版|PC版)?(?:一下)?", opened, re.I):
            return Intent("open_app", ("抖音",))
        if opened in ("抖音网页版", "网页版抖音"):
            return Intent("open_app", ("抖音网页版",))
        return Intent("open_app", (opened,))
    if cmd == "打开" or re.search(r"重新打开|重新启动|菜单.{0,6}搜|打开.{0,8}抖音", cmd):
        return Intent("incomplete_launch")
    return Intent("brain_loop", (cmd,))
