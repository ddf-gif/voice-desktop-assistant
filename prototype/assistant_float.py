import pathlib
"""语音桌面助手 · 悬浮球版（阶段6）

桌面右下角一个小圆圈，永远置顶，可拖动。
点它展开小面板：说话（Win+H 语音输入）或打字下指令，
执行步骤在面板里实时显示，做 PPT 先打开 WPS 逐页生成。
形态参考 OpenAI Skydive：语音下令、看着它在你屏幕上动手、可随时打断。
"""
import os, re, subprocess, sys, threading, time, webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import messagebox


CONTENT = {
 "行程概览": "第一天：拙政园、苏州博物馆、平江路\n第二天：虎丘、山塘街、夜游金鸡湖\n第三天：周庄或同里古镇，返程",
 "必去景点": "拙政园：中国四大名园之首\n平江路：水巷老街，适合慢慢逛\n虎丘：云岩寺塔，苏州地标\n金鸡湖：现代苏州夜景",
 "美食推荐": "松鼠桂鱼、响油鳝糊\n苏式汤面：枫镇大肉面\n生煎、海棠糕、桂花糖芋艿\n哑巴生煎、得月楼",
 "住宿与交通": "住观前街或平江路附近，步行方便\n地铁覆盖主要景点\n高铁到苏州站，离老城最近",
 "预算与小贴士": "三天预算约 1200-1800 元/人\n园林提前网上预约\n避开节假日，人少体验好",
 "背景与问题": "目标市场与用户痛点\n现有方案的不足\n本次汇报要解决的问题",
 "市场与机会": "市场规模与增长趋势\n主流价格带与竞品格局\n可切入的差异化机会",
 "方案与选品": "选品标准与候选清单\n差异化卖点设计\n上架与推广节奏",
 "数据与验证": "关键指标：点击率、转化率、退货率\n小规模测试结果\n下一步验证计划",
 "总结与下一步": "核心结论回顾\n下一步行动清单\n需要的支持与时间表",
}


def content_for(topic, title):
    city = topic.replace("旅行指南","").replace("旅游指南","").replace("旅行","").replace("旅游","").replace("攻略","").strip() or topic
    travel = {
     "行程概览": f"第一天：抵达{city}，逛核心老城/市中心\n第二天：{city}代表性景点深度游\n第三天：特色街区与美食，返程",
     "必去景点": f"{city}地标景点（提前预约）\n历史文化街区\n博物馆/美术馆\n夜景打卡地",
     "美食推荐": f"{city}本地招牌菜\n老字号小吃\n夜市/美食街\n避开景区高价店",
     "住宿与交通": f"住{city}市中心或地铁沿线\n公共交通覆盖主要景点\n提前查机场/高铁站到市区路线",
     "预算与小贴士": "三天预算按住宿档次估算\n热门景点提前网上预约\n避开节假日，人少体验好",
    }
    if title in travel: return travel[title]
    return CONTENT.get(title, f"围绕「{topic}」展开：{title}的关键要点与例子。")

DESKTOP = Path.home() / "Desktop"
APPS = {"抖音": "https://www.douyin.com", "微信": "WeChat", "记事本": "notepad",
        "计算器": "calc", "WPS": "wps", "PowerPoint": "powerpnt"}

def parse_send(cmd):
    """「给X发个你好 / 给X发条私信说你好 / 在抖音给X发消息：你好」-> (name, msg) 或 None"""
    cmd = re.sub(r"^在(抖音|微信)(里|上)?", "", cmd.strip())
    m = re.search(r"给(.+?)(?:发送|发)(?:一条|条|个)?(?:私信|消息)?(?:说|：|:)?(.+)$", cmd)
    if not m:
        return None
    name, msg = m.group(1).strip(), m.group(2).strip()
    if msg in ("消息", "私信", "一条消息", "一条私信"):
        return None
    return (name, msg) if name and msg else None

def parse_topic(cmd):
    m = re.search(r"PPT[:：]?\s*(.+)$", cmd, re.I)
    if m and len(m.group(1).strip()) >= 2 and m.group(1).strip() not in ("指南", "汇报", "课件", "演示"):
        topic = m.group(1).strip()
    else:
        topic = re.sub(r"PPT.*$", "", cmd, flags=re.I)
        topic = re.sub(r"^.*?(?:新建|创建|做|写|帮我|请)+", "", topic, flags=re.I)
    topic = re.sub(r"^(一个|个|关于|的|一份|做|写)+", "", topic.strip())
    topic = re.sub(r"(的|了)$", "", topic.strip())
    if topic.endswith(("旅行", "旅游")) and "指南" in cmd:
        topic += "指南"
    return topic or "未命名汇报"

_KEY_ALIASES = {"return": "enter", "escape": "esc", "control": "ctrl",
                "windows": "win", "command": "win", " ": "space"}
def normalize_keys(keys):
    """模型可能输出 ['Enter'] 或 ['ctrl+v']，pyautogui 只认小写单键名。"""
    out = []
    for k in keys or []:
        for part in str(k).lower().split("+"):
            part = _KEY_ALIASES.get(part.strip(), part.strip())
            if part:
                out.append(part)
    return out

def extract_action(txt):
    """从模型回复里抽第一个完整 JSON 对象；带解释文字/代码块也能抽，抽不到返回 None。"""
    import json
    if isinstance(txt, list):
        txt = "".join(p.get("text", "") for p in txt if isinstance(p, dict))
    if not isinstance(txt, str) or "{" not in txt:
        return None
    # 模型偶尔漏引号（"y": 531 写成 y: 531），先修再解析
    txt = re.sub(r'([{,]\s*)([A-Za-z_]+)(\s*:)', r'\1"\2"\3', txt)
    dec = json.JSONDecoder()
    for i, ch in enumerate(txt):
        if ch != "{":
            continue
        try:
            act, _ = dec.raw_decode(txt[i:])
        except Exception:
            continue
        if isinstance(act, dict) and act.get("action"):
            return act
    return None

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

def action_signature(act):
    """动作签名：同动作同位置/同文字算重复。坐标按 20 一档粗化，容忍小抖动。"""
    act = act or {}
    def bucket(v):
        try: return int(float(v)) // 20
        except (TypeError, ValueError): return None
    return (act.get("action"), bucket(act.get("x")), bucket(act.get("y")),
            (act.get("text") or "")[:40], tuple(normalize_keys(act.get("keys"))))

def fingerprint_diff(a, b):
    """两张灰度指纹的平均像素差；长度不同/为空返回大值（当作画面变了）。"""
    if not a or not b or len(a) != len(b):
        return 999.0
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)

class ProgressTracker:
    """无进展检测：重复同一动作或画面几乎不变累计到阈值，先换策略，再停下说明。"""
    def __init__(self, repeat_limit=3, still_limit=3):
        self.repeat_limit, self.still_limit = repeat_limit, still_limit
        self._last_sig, self._repeat = None, 0
        self._last_fp, self._still = None, 0
        self._switched = False
    def observe(self, act, fingerprint=None):
        """返回 'ok' / 'switch'（该换方法）/ 'stop'（换过还不行，停下说明）。"""
        sig = action_signature(act)
        self._repeat = self._repeat + 1 if sig == self._last_sig else 1
        self._last_sig = sig
        if fingerprint is not None:
            if self._last_fp is not None and fingerprint_diff(fingerprint, self._last_fp) < 2.0:
                self._still += 1
            else:
                self._still = 0
            self._last_fp = fingerprint
        stuck = self._repeat >= self.repeat_limit or self._still >= self.still_limit
        if not stuck:
            return "ok"
        if not self._switched:
            self._switched = True
            self._repeat = self._still = 0
            self._last_sig = None
            return "switch"
        return "stop"

_FOLDER_ALIASES = {"桌面": "Desktop", "下载": "Downloads", "文档": "Documents",
                   "图片": "Pictures", "音乐": "Music", "视频": "Videos",
                   "用户目录": "", "主目录": "", "个人文件夹": ""}

def parse_folder_command(cmd, home=None):
    """「打开下载文件夹/打开桌面/打开 D:\\资料」-> 要用 explorer 打开的路径；不是返回 None。"""
    cmd = normalize_command(cmd)
    m = re.search(r"([A-Za-z]:\\[^\s，。；;]*)", cmd)
    if m and re.search(r"打开|进入|去", cmd):
        return m.group(1).rstrip("\\") or m.group(1)
    m = re.search(r"(?:打开|开启|进入|去)(?:我的)?(.+?)(?:文件夹|目录)?$", cmd)
    if not m:
        return None
    name = m.group(1).strip(" 的了。")
    home = Path(home) if home else Path.home()
    if name in _FOLDER_ALIASES:
        sub = _FOLDER_ALIASES[name]
        return str(home / sub) if sub else str(home)
    if re.search(r"文件夹|目录", cmd) and name and name not in ("这个", "那个"):
        # 具名文件夹：在桌面和用户目录下找，找不到也交给 explorer 按桌面路径试
        for base in (home / "Desktop", home, home / "Documents"):
            cand = base / name
            if cand.is_dir():
                return str(cand)
        return str(home / "Desktop" / name)
    return None

def parse_word_command(cmd):
    """「打开Word写一篇关于春天的文章/用Word写一篇游记」-> 文章主题；不是返回 None。"""
    cmd = normalize_command(cmd)
    if re.search(r"PPT|演示文稿|幻灯片", cmd, re.I):
        return None
    if not re.search(r"Word|word|文档|文章|作文|游记|日记|总结|报告", cmd):
        return None
    m = re.search(r"(?:写|创作|生成)(?:一篇|一篇关于|关于|一篇|个|份)?(.+?)(?:的)?(?:文章|作文|游记|日记|总结|报告|文档)?$", cmd)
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
    """带渠道的发消息：-> (渠道, 联系人, 内容)；渠道 微信/抖音；不是返回 None。
    没写渠道默认抖音（保持旧行为）。"""
    cmd = normalize_command(cmd)
    channel = "微信" if "微信" in cmd else "抖音"
    cleaned = re.sub(r"^(打开|开启|启动)?(微信|抖音)(里|上|中)?[，,、]?", "", cmd)
    parsed = parse_send(cleaned)
    if not parsed:
        return None
    return (channel, parsed[0], parsed[1])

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

_SPLIT_VERBS = "打开|开启|启动|运行|关闭|关掉|退出|删除|删掉|移除|新建|创建|建一个|给|做|写|换掉|插入"
def split_commands(cmd):
    """复合指令拆分：「打开微信，然后关闭QQ」-> 两条；消息里的逗号不拆。"""
    cmd = normalize_command(cmd)
    parts = re.split(r"(?:然后|接着|之后|同时|再(?=" + _SPLIT_VERBS + r")|，(?=" + _SPLIT_VERBS + r")|、(?=" + _SPLIT_VERBS + r")|并(?=" + _SPLIT_VERBS + r"))", cmd)
    return [normalize_command(x) for x in parts if x and x.strip(" ，,。")]

def _clean_target(name):
    name = (name or "").strip(" 。，,、")
    name = re.sub(r"^(桌面上的|桌面上|桌面|任务栏的|任务栏|我的|这个|那个)+", "", name)
    name = re.sub(r"(软件|应用|图标|程序)$", "", name).strip(" 。，,")
    return name

def parse_open_command(cmd):
    m = re.search(r"^(?:打开|开启|启动|运行)(.+)$", normalize_command(cmd))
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
    if re.search(r"图片|照片|这张图|那张图", cmd):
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

def parse_open_file_command(cmd):
    m = re.search(r"^(?:打开|开启)(?:桌面上的?)?(.+\.(?:" + _FILE_EXTS + r"))$", normalize_command(cmd), re.I)
    return m.group(1).strip() if m else None

def parse_interrupt(cmd):
    """执行中插话：「停下/别做了」-> stop；「改成打开QQ」-> ('redirect', 新指令)。"""
    cmd = normalize_command(cmd)
    if re.fullmatch(r"(停下|停|停止|别做了|不要做了|取消|算了|停一下)", cmd):
        return ("stop", None)
    m = re.search(r"^(?:改成|换成|改为|不要这个了?)(.+)$", cmd)
    if m and m.group(1).strip():
        return ("redirect", normalize_command(m.group(1)))
    return None

def confirm_text(reason, task=""):
    """确认弹窗强制中文：大脑给英文 reason 时换成中文说明，不把英文甩给用户。"""
    reason = (reason or "").strip()
    zh = len(re.findall(r"[\u4e00-\u9fff]", reason))
    if reason and zh >= 2:
        return reason
    if any(k in task for k in ("发消息", "私信", "发送")):
        return "消息已输入好，现在发送吗？"
    if "删除" in task or "删掉" in task:
        return "确定要删除吗？删掉后不能恢复。"
    if "付款" in task or "支付" in task:
        return "确定要付款吗？"
    return "确定要继续这一步吗？"

def choose_close_targets(found, name):
    """found: [(hwnd, 标题)]。标题完全等于软件名优先；否则包含匹配。
    返回要关的窗口列表，避免一个「QQ」关掉一堆无关窗口。"""
    exact = [f for f in found if f[1].strip().lower() == name.lower()]
    if exact:
        return exact
    return found

_PROTECTED_NAMES = {"voice-desktop-assistant", "prototype", "desktop", "documents", "downloads"}
def is_protected_name(name):
    return Path(str(name)).name.lower() in _PROTECTED_NAMES


def _minimal_ooxml(kind):
    """生成能被 Office 打开的最小空 docx/xlsx/pptx（标准库 zip，不依赖第三方包）。"""
    import io, zipfile
    parts = {
        "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
                 "word/document.xml",
                 '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                 '<w:body><w:p/></w:body></w:document>'),
        "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
                 "xl/workbook.xml",
                 '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                 '<sheets><sheet name="Sheet1" sheetId="1"/></sheets></workbook>'),
        "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
                 "ppt/presentation.xml",
                 '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
                 '<p:sldIdLst/></p:presentation>'),
    }
    ctype, main, xml = parts[kind]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   f'<Default Extension="xml" ContentType="application/xml"/>'
                   f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   f'<Override PartName="/{main}" ContentType="{ctype}"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="{main}"/>'
                   '</Relationships>')
        z.writestr(main, xml)
    return buf.getvalue()


def brain_prompt(task, history, confirmed=False, is_send=False, stuck_hint=False):
    """通用大脑提示词：先规划、逐步验证、找不到换方法、完成总结。"""
    parts = [
        "你是操作 Windows 电脑的超级大脑。先在心里把任务拆成步骤计划，再一步步执行；"
        "每步先看截图验证上一步是否成功，没成功就换方法，不要重复同一个动作。"
        f"任务：{task}。已做步骤：{history[-10:]}。",
        "只输出一个 JSON 对象："
        '{"action":"click|double_click|right_click|type|hotkey|scroll|wait|done|confirm",'
        '"x":0,"y":0,"text":"","keys":[],"dy":0,"reason":""}',
        "坐标 0-1000 相对值，x/y 必须是目标正中心。桌面图标 double_click，窗口内按钮 click，"
        "右键菜单 right_click，页面滚动 scroll（dy 正数向下）。打字先 click 输入框再用 type，"
        "type 必须带输入框中心坐标 x/y 和完整 text。快捷键用 hotkey，如 ctrl+f 查找、win+e 资源管理器，keys 写成列表。",
        "找不到目标时换方法：用应用内搜索框搜名字、用快捷键、用右键菜单、滚动页面找，"
        "不要在同一个位置反复点。弹窗/登录/验证码挡住时 wait 或 confirm 让用户处理，不要乱点。",
        "忽略截图右下角白色悬浮助手面板和输入框文字，不要点它。reason 必须中文简短说明这一步，禁止英文。",
    ]
    if "微信" in task:
        parts.append("微信指引：先确认微信已打开并登录；点左上搜索框输入联系人名字，"
                     "点搜索结果里的联系人进入聊天，点底部输入框输入内容，发送前 confirm，"
                     "确认后按回车或点发送按钮。找不到联系人就换搜索方式，不要点错人。")
    if stuck_hint:
        parts.append("注意：刚才连续几步没有进展，画面没变或动作重复。这一步必须换一种完全不同的方法。")
    if confirmed and is_send:
        parts.append("用户已确认发送，不要再 confirm，直接 hotkey 按 enter 完成发送，然后 done。")
    elif confirmed:
        parts.append("用户已确认，直接执行，不要再 confirm。")
    else:
        parts.append("发送消息/删除/付款前必须先 confirm，输入完文字后 confirm，不要自己按 enter。"
                     "任务真正完成时用 done，reason 用中文总结做完了什么。")
    return "".join(parts)

def coord_to_pixel(v, size):
    """0-1000 相对坐标转像素；模型误输出像素坐标（>1000 且 <=屏幕宽）时按像素处理。"""
    v = float(v)
    if v > 1000:
        return min(v, size) if v <= size * 1.05 else None
    return min(max(v, 0), 1000) / 1000 * size

def normalize_body(v):
    if isinstance(v, list):
        return "\n".join(str(x) for x in v)
    if isinstance(v, dict):
        return "\n".join(f"{k}：{val}" for k, val in v.items())
    return str(v) if v else ""


# ---------- PPT 自动配图（标准库直连搜图，零新依赖） ----------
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
    """从 Bing 图片搜索结果页抽原图 URL 和来源页。返回 [{url, source}]。"""
    import html as _html
    out, seen = [], set()
    for m in re.finditer(r'murl(?:&quot;|")\s*:\s*(?:&quot;|")([^"&]+?)(?:&quot;|")', html or ""):
        url = _html.unescape(m.group(1))
        if url in seen or not url.startswith("http"):
            continue
        seen.add(url)
        # 来源页在同一条结果的 purl 字段里，取 murl 附近一段找
        seg = html[max(0, m.start() - 2000):m.start() + 2000]
        pm = re.search(r'purl(?:&quot;|")\s*:\s*(?:&quot;|")([^"&]+?)(?:&quot;|")', seg)
        out.append({"url": url, "source": _html.unescape(pm.group(1)) if pm else url})
    return out

def parse_wikimedia(data):
    """解析 Wikimedia Commons API 返回，抽缩略图 URL 和文件页。"""
    out = []
    pages = ((data or {}).get("query") or {}).get("pages") or {}
    for page in pages.values():
        for info in page.get("imageinfo") or []:
            url = info.get("thumburl") or info.get("url")
            if url and (info.get("mime") or "").startswith("image/"):
                out.append({"url": url, "source": info.get("descriptionurl") or url})
    return out

def image_query(topic, title, is_cover=False):
    """每页搜图关键词：封面只用主题，内容页主题+页标题。"""
    topic = (topic or "").strip()
    if is_cover or not title or title == topic:
        return topic
    return f"{topic} {title}"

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
    if token.isdigit():
        n = int(token)
    elif token.startswith("十") and len(token) == 2:  # 十一~十九
        n = 10 + _CN_NUM.get(token[1], 0)
    elif token.endswith("十") and len(token) == 2:  # 二十/三十
        n = _CN_NUM.get(token[0], 0) * 10
    else:
        n = _CN_NUM.get(token, 1)
    return max(n, 1) - 1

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

def pick_target_picture(pictures, page):
    """pictures: [{'page': 页下标, ...}]，选目标页第一张图；没有返回 None。"""
    for pic in pictures or []:
        if pic.get("page") == page:
            return pic
    return None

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

def latest_pptx(entries):
    """entries: [(路径, 修改时间)]，选最近修改的 .pptx（跳过 Office 锁文件 ~$ 开头）。"""
    valid = [(path, mtime) for path, mtime in entries or []
             if str(path).lower().endswith(".pptx")
             and not Path(str(path)).name.startswith("~$")]
    if not valid:
        return None
    return max(valid, key=lambda e: e[1])[0]

def picture_box(page_w, page_h, is_cover=False):
    """图片排版框（与 page_w/page_h 同单位）：内容页右侧、封面下半区，不遮标题正文。
    返回 (left, top, width, height)。"""
    if is_cover:
        return (page_w * 0.25, page_h * 0.52, page_w * 0.50, page_h * 0.40)
    return (page_w * 0.56, page_h * 0.20, page_w * 0.40, page_h * 0.68)

def fit_picture(box, pic_w, pic_h):
    """把图片按比例放进框里居中，返回 (left, top, width, height)，不拉伸变形。"""
    left, top, bw, bh = box
    if not pic_w or not pic_h:
        return box
    scale = min(bw / pic_w, bh / pic_h)
    w, h = pic_w * scale, pic_h * scale
    return (left + (bw - w) / 2, top + (bh - h) / 2, w, h)

_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                     "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"}

def _http_get(url, timeout=10):
    import urllib.request
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(9 * 1024 * 1024)

def search_images(query):
    """搜图：Bing 图片搜索优先，失败/无结果退 Wikimedia Commons。返回 [{url, source}]。"""
    import json, urllib.parse
    q = urllib.parse.quote(query)
    for host in ("cn.bing.com", "www.bing.com"):
        try:
            html = _http_get(f"https://{host}/images/search?q={q}&form=HDRSC2", timeout=8)
            found = parse_bing_images(html.decode("utf-8", "ignore"))
            if found:
                return found
        except Exception:
            continue
    try:
        api = ("https://commons.wikimedia.org/w/api.php?action=query&generator=search"
               f"&gsrsearch={q}&gsrnamespace=6&gsrlimit=10&prop=imageinfo"
               "&iiprop=url%7Cmime&iiurlwidth=1200&format=json")
        return parse_wikimedia(json.loads(_http_get(api, timeout=8)))
    except Exception:
        return []

def find_wps():
    for base in [Path(os.environ.get("LOCALAPPDATA", "")), Path("C:/Program Files (x86)"), Path("C:/Program Files")]:
        for p in list(base.glob("Kingsoft/WPS Office/*/office6/wps.exe")) + list(base.glob("Kingsoft/WPS Office/office6/wps.exe")):
            return str(p)
    return None


class SentenceAssembler:
    """流式识别句子拼接：中间结果覆盖显示，sentence_end 时产出整句并清空。
    同一句重复的结束事件只产出一次，避免重复执行。"""
    def __init__(self):
        self.current = ""
        self._last_final = ""
    def feed(self, text, sentence_end):
        text = (text or "").strip()
        if not sentence_end:
            if text:
                self.current = text
            return self.current, None
        final = text or self.current
        self.current = ""
        if not final or final == self._last_final:
            return "", None
        self._last_final = final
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
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                break
            resp += chunk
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
        """返回 (opcode, payload bytes)；关闭帧返回 (8, b'')。"""
        frag_op, frag = None, bytearray()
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
                    return opcode, payload
                frag_op, frag = opcode, bytearray(payload); continue
            if opcode == 0x0:
                frag += payload
                if fin:
                    return frag_op or 0x1, bytes(frag)
    def close(self):
        try: self.send(b"", 0x8)
        except Exception: pass
        try: self.sock.close()
        except Exception: pass

class WinMMMic:
    """ctypes 调 Windows winmm waveIn 采集 PCM 16k 单声道，零第三方依赖。"""
    def __init__(self, rate=16000, chunk=3200):
        import ctypes
        self.ctypes = ctypes
        self.winmm = ctypes.windll.winmm
        self.chunk = chunk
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
        fmt = WAVEFORMATEX(1, 1, rate, rate * 2, 2, 16, 0)
        self.handle = ctypes.c_void_p()
        # WAVE_MAPPER = -1, CALLBACK_NULL = 0
        r = self.winmm.waveInOpen(ctypes.byref(self.handle), ctypes.c_uint(0xFFFFFFFF),
                                  ctypes.byref(fmt), 0, 0, 0)
        if r != 0:
            raise RuntimeError(f"麦克风打开失败（waveInOpen={r}），检查麦克风权限")
        self.buffers = []
        for _ in range(4):
            data = ctypes.create_string_buffer(chunk)
            hdr = WAVEHDR(ctypes.cast(data, ctypes.c_void_p).value, chunk, 0, 0, 0, 0, None, 0)
            self.winmm.waveInPrepareHeader(self.handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.winmm.waveInAddBuffer(self.handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self.buffers.append((data, hdr))
        self.winmm.waveInStart(self.handle)
    def read(self, timeout=0.5):
        """轮询已填满的缓冲，返回 PCM bytes 或 None。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            for data, hdr in self.buffers:
                if hdr.dwFlags & 0x00000001:  # WHDR_DONE
                    out = data.raw[:hdr.dwBytesRecorded]
                    hdr.dwFlags &= ~0x00000001
                    hdr.dwBytesRecorded = 0
                    self.winmm.waveInAddBuffer(self.handle, self.ctypes.byref(hdr),
                                               self.ctypes.sizeof(hdr))
                    if out:
                        return out
            time.sleep(0.02)
        return None
    def close(self):
        try:
            self.winmm.waveInStop(self.handle)
            self.winmm.waveInReset(self.handle)
            for data, hdr in self.buffers:
                self.winmm.waveInUnprepareHeader(self.handle, self.ctypes.byref(hdr),
                                                 self.ctypes.sizeof(hdr))
            self.winmm.waveInClose(self.handle)
        except Exception:
            pass


class _PictureEditDone(Exception):
    """换图/删图/插图已明确处理完（提示或取消），不要再退回改文件。"""

class FloatApp:
    def __init__(self, root):
        self.root = root
        self.expanded = False
        self.entry = None
        self._status = ""  # 输入框里当前显示的状态占位文字（不是用户输入）
        try:  # 高 DPI 缩放下截图坐标与鼠标坐标对齐，否则点击会偏
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try: root.attributes("-transparentcolor", "#010203")
        except tk.TclError: pass
        root.configure(bg="#010203")
        w, h = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"84x84+{w-120}+{h-180}")
        self.canvas = tk.Canvas(root, width=84, height=84, bg="#010203", highlightthickness=0)
        self.canvas.pack()
        try:
            self.mascot = tk.PhotoImage(file=str(Path(__file__).with_name("mascot.png"))).subsample(3, 3)
            self.canvas.create_image(42, 42, image=self.mascot)
        except Exception:
            self.canvas.create_oval(8, 8, 76, 76, fill="#f3e5d3", outline="#e8d5bd", width=2)
            self.canvas.create_text(42, 42, text="🎤", font=("Segoe UI Emoji", 24))
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        self.panel = None
        self.moved = False
        self._stop = threading.Event()
        self._running = False
        self._orb_pos = None
        self._listening = False
        self._listen_stop = threading.Event()
        self._pending_cmd = None
        self._last_ppt = None  # 最近生成/打开的 PPT 路径，换图删图定位用
        self._used_image_urls = set()  # 已放进 PPT 的图片 URL，换图时避开
        root.bind("<Escape>", lambda e: (self.stop_listening(), self.stop()))

    def press(self, e):
        self.moved = False; self.ox, self.oy = e.x_root, e.y_root
        self.wx, self.wy = self.root.winfo_x(), self.root.winfo_y()

    def drag(self, e):
        dx, dy = e.x_root - self.ox, e.y_root - self.oy
        if abs(dx) + abs(dy) > 4: self.moved = True
        if self.moved: self.root.geometry(f"+{self.wx+dx}+{self.wy+dy}")

    def release(self, e):
        if not self.moved: self.toggle()

    def stop(self):
        if self._running:
            self._stop.set()
            self.say("助手", "正在停下…")

    def toggle(self):
        if self._running:
            self.stop(); return
        if self.expanded:
            self.panel.destroy(); self.panel = None; self.entry = None
            self._status = ""; self.expanded = False
            self.canvas.place_forget(); self.canvas.pack()
            if self._orb_pos:
                self.root.geometry(f"84x84+{self._orb_pos[0]}+{self._orb_pos[1]}")
            return
        self.expanded = True
        x, y = self.root.winfo_x(), self.root.winfo_y()
        self._orb_pos = (x, y)
        self.root.geometry(f"420x150+{max(0,x-340)}+{max(0,y-70)}")
        self.canvas.place(x=336, y=66)
        p = tk.Frame(self.root, bg="#ffffff", highlightbackground="#e8e2d9", highlightthickness=1)
        p.place(x=0, y=0, width=420, height=64)
        self.panel = p
        self.entry = tk.Entry(p, font=("Microsoft YaHei UI", 13), bg="#f7f5f1", fg="#22262e",
                              insertbackground="#333", relief="flat")
        self.entry.place(x=14, y=12, width=270, height=40)
        self.entry.bind("<Return>", lambda e: self.send())
        self.entry.bind("<KeyPress>", lambda e: self._clear_status())
        self.entry.bind("<Button-1>", lambda e: self._clear_status())
        tk.Button(p, text="🎤", command=self.voice, font=("Segoe UI Emoji", 15),
                  bg="#f0b429", fg="#fff", relief="flat").place(x=292, y=12, width=48, height=40)
        tk.Button(p, text="➤", command=self.send, font=("Microsoft YaHei UI", 14),
                  bg="#22262e", fg="#fff", relief="flat").place(x=348, y=12, width=56, height=40)
        self.entry.focus_set()

    def _clear_status(self):
        # 状态文字只是占位：用户一打字/点击就清掉，绝不混进指令
        if self.entry is not None and self._status and self.entry.get() == self._status:
            self.entry.delete(0, "end")
            self.entry.configure(fg="#22262e")
        self._status = ""

    def say(self, who, msg):
        # 只在输入条里闪一句状态，不显示日志；用户正在输入时不覆盖
        def show():
            try:
                if self.entry is None or not self.entry.winfo_exists():
                    return
            except Exception:
                return
            cur = self.entry.get()
            if cur and cur != self._status:
                return
            self._status = msg[:28]
            self.entry.delete(0, "end")
            self.entry.insert(0, self._status)
            self.entry.configure(fg="#8a8378")
        try:
            self.root.after(0, show)
        except Exception: pass

    def _ui_call(self, fn):
        """Tkinter 只能在主线程用：把弹窗/剪贴板切回主线程执行并等结果。
        之前在子线程直接弹确认框，是卡住没反应的高概率原因。"""
        if threading.current_thread() is threading.main_thread():
            return fn()
        box, done = {}, threading.Event()
        def run():
            try: box["v"] = fn()
            except Exception as e: box["e"] = e
            done.set()
        self.root.after(0, run)
        done.wait()
        if "e" in box:
            raise box["e"]
        return box.get("v")

    def ask_yesno(self, title, msg):
        return self._ui_call(lambda: messagebox.askyesno(title, msg))

    def show_error(self, title, msg):
        self._ui_call(lambda: messagebox.showerror(title, msg))

    def show_info(self, title, msg):
        self._ui_call(lambda: messagebox.showinfo(title, msg))

    def set_clipboard(self, text):
        def do():
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update()
        self._ui_call(do)

    def step(self, msg):
        time.sleep(0.4)

    def voice(self):
        """点语音按钮：开始/停止实时聆听。说完一句自动执行，继续听下一句。"""
        if self._listening:
            self.stop_listening(); return
        self._clear_status()
        self.entry.delete(0, "end")
        self.entry.configure(fg="#22262e")
        self.entry.focus_set()
        self._listening = True
        self._listen_stop.clear()
        self.say("助手", "● 聆听中…说完自动执行")
        threading.Thread(target=self._listen_loop, daemon=True).start()

    def stop_listening(self):
        if self._listening:
            self._listening = False
            self._listen_stop.set()
            self.say("助手", "已停止聆听。")

    def _voice_winh(self):
        """实时识别不可用时的回退：Win+H 听写进输入框，手动点发送。"""
        def do():
            self._clear_status()
            if self.entry is not None:
                self.entry.delete(0, "end")
                self.entry.configure(fg="#22262e")
                self.entry.focus_set()
            try:
                import ctypes
                u = ctypes.windll.user32
                u.keybd_event(0x5B, 0, 0, 0); u.keybd_event(0x48, 0, 0, 0)
                u.keybd_event(0x48, 0, 2, 0); u.keybd_event(0x5B, 0, 2, 0)
            except Exception: pass
        try: self.root.after(0, do)
        except Exception: pass

    def _show_interim(self, text):
        def show():
            if self.entry is None: return
            self._status = ""
            self.entry.delete(0, "end")
            self.entry.insert(0, text)
            self.entry.configure(fg="#22262e")
        try: self.root.after(0, show)
        except Exception: pass

    def _on_sentence(self, assembler, text, sentence_end):
        display, final = assembler.feed(text, sentence_end)
        if display:
            self._show_interim(display)
        if final and should_auto_execute(final, self._listening):
            self._show_interim(final)
            interrupt = parse_interrupt(final)
            if self._running and interrupt and interrupt[0] == "stop":
                self.stop(); self.say("助手", "好，已停下。继续听你说。")
            elif self._running and interrupt and interrupt[0] == "redirect":
                self.stop(); self._pending_cmd = interrupt[1]
                self.say("助手", "好，改做新的。")
            elif self._running:
                self._pending_cmd = final
                self.say("助手", "听到了，做完这件接着做。")
            else:
                self._stop.clear()
                threading.Thread(target=self.run, args=(final,), daemon=True).start()

    def _listen_loop(self):
        """零依赖 Paraformer WebSocket + 麦克风采集。失败弹窗说明并回退 Win+H。"""
        import json as json_mod, uuid
        ws = None
        try:
            key = self.qwen_key()
            if not key:
                raise RuntimeError("还没配置千问 Key（key.txt 为空）")
            ws = StdlibWS("dashscope.aliyuncs.com", "/api-ws/v1/inference", key)
            task_id = uuid.uuid4().hex
            ws.send_text(json_mod.dumps(build_run_task(task_id)))
            assembler = SentenceAssembler()
            started = threading.Event()
            recv_error = []
            def receiver():
                try:
                    while not self._listen_stop.is_set():
                        try:
                            opcode, payload = ws.recv_message()
                        except Exception as e:
                            import socket as _sock
                            if isinstance(e, (_sock.timeout, TimeoutError)):
                                continue  # 静默超时不是错误，继续听
                            raise
                        if opcode == 8:
                            break
                        if opcode != 0x1:
                            continue
                        try:
                            msg = json_mod.loads(payload.decode("utf-8", "ignore"))
                        except Exception:
                            continue
                        event, text, sentence_end, err = parse_asr_event(msg)
                        if event == "task-started":
                            started.set()
                        elif event == "result-generated":
                            self._on_sentence(assembler, text, sentence_end)
                        elif event == "task-failed":
                            recv_error.append(err or "识别任务失败")
                            started.set()
                            break
                        elif event == "task-finished":
                            break
                except Exception as e:
                    if not self._listen_stop.is_set():
                        recv_error.append(str(e))
                    started.set()
            threading.Thread(target=receiver, daemon=True).start()
            if not started.wait(timeout=15):
                raise RuntimeError("语音识别服务启动超时")
            if recv_error:
                raise RuntimeError(f"识别服务报错：{recv_error[0]}")
            self._pump_mic(ws)
            try:
                ws.send_text(json_mod.dumps(build_finish_task(task_id)))
            except Exception:
                pass
            if recv_error and not self._listen_stop.is_set():
                raise RuntimeError(f"识别服务报错：{recv_error[0]}")
        except Exception as e:
            self._listen_error(str(e))
        finally:
            if ws is not None:
                ws.close()

    def _listen_error(self, detail):
        if not self._listening and self._listen_stop.is_set():
            return
        self._listening = False
        self._listen_stop.set()
        hint = ""
        try:
            if self.qwen_key().startswith("sk-sp-"):
                hint = "\n你的 Key 是套餐专属（sk-sp-），可能不适用于语音识别；可在百炼控制台另建通用 API Key 放进 key.txt。"
        except Exception: pass
        try:
            self.show_error("实时语音没启动", f"{detail[:300]}{hint}\n已回退到 Win+H 听写，说完点发送。")
        except Exception: pass
        self._voice_winh()

    def _pump_mic(self, ws):
        """麦克风 PCM 16k 单声道 -> WebSocket 二进制帧。
        已装 sounddevice/pyaudio 就用，没有就 winmm，绝不 pip 安装。"""
        import queue as queue_mod
        frames = queue_mod.Queue()
        stream = None; pa = None; mic = None
        try:
            import sounddevice as sd
            stream = sd.RawInputStream(samplerate=16000, channels=1, dtype="int16",
                                       blocksize=3200,
                                       callback=lambda data, n, t, status: frames.put(bytes(data)))
            stream.start()
        except Exception:
            stream = None
            try:
                import pyaudio
                pa = pyaudio.PyAudio()
                stream = pa.open(format=pyaudio.paInt16, channels=1, rate=16000,
                                 input=True, frames_per_buffer=3200)
            except Exception:
                pa = None; stream = None
                mic = WinMMMic()  # Windows 自带，零依赖
        try:
            while not self._listen_stop.is_set():
                if mic is not None:
                    data = mic.read(timeout=0.5)
                    if data:
                        ws.send(data, 0x2)
                elif pa is not None:
                    ws.send(stream.read(3200, exception_on_overflow=False), 0x2)
                else:
                    try:
                        ws.send(frames.get(timeout=0.5), 0x2)
                    except queue_mod.Empty:
                        pass
        finally:
            if mic is not None:
                mic.close()
            try:
                if stream is not None:
                    stream.stop_stream() if pa is not None else stream.stop()
            except Exception: pass
            try:
                if stream is not None:
                    stream.close()
            except Exception: pass
            if pa is not None:
                try: pa.terminate()
                except Exception: pass

    def send(self):
        if self.entry is None: return
        cmd = self.entry.get().strip()
        if not cmd or cmd == self._status: return
        if self._running:
            self.say("助手", "正在做上一件，点小助手或按 Esc 停下。"); return
        self._stop.clear()
        self._status = ""
        self.entry.delete(0, "end")
        self.say("助手", "收到，正在做…")
        threading.Thread(target=self.run, args=(cmd,), daemon=True).start()

    def run(self, cmd):
        # 任何异常都要让用户看见原因，不再悄悄停住
        self._running = True
        try:
            for part in split_commands(cmd):
                if self._stop.is_set():
                    self.say("助手", "已停下。"); break
                self.handle(part)
            else:
                if not self._stop.is_set():
                    self.say("助手", f"做完了：{normalize_command(cmd)[:16]}")
        except Exception as e:
            if type(e).__name__ == "FailSafeException":
                self.say("助手", "已急停。")
            else:
                self.say("助手", "出错了，看弹窗。")
                try: self.show_error("执行出错", str(e)[:400])
                except Exception: pass
        finally:
            self._running = False
            if self._pending_cmd:
                pending, self._pending_cmd = self._pending_cmd, None
                self._stop.clear()
                threading.Thread(target=self.run, args=(pending,), daemon=True).start()

    def handle(self, cmd):
        cmd = normalize_command(cmd)
        if pic_cmd := parse_picture_command(cmd):
            self.edit_ppt_picture(*pic_cmd)
        elif re.search(r"PPT|演示文稿|幻灯片", cmd, re.I) and not (
                parse_create_command(cmd) and parse_create_command(cmd)[1] == "新建演示文稿"):
            self.make_ppt(parse_topic(cmd))
        elif topic := parse_word_command(cmd):
            self.write_word_article(topic)
        elif sent := parse_channel_send(cmd):
            channel, name, msg = sent
            # 只在真正发送前确认一次（大脑输入完会 confirm），不再先弹一次
            if channel == "微信":
                self.open_app("微信"); time.sleep(3)
                self.brain_loop(f"在微信里给{name}发消息：用搜索框找到{name}，打开聊天，"
                                f"在输入框输入「{msg}」，发送前先 confirm")
            else:
                webbrowser.open("https://www.douyin.com"); time.sleep(5)
                self.brain_loop(f"在抖音网页里打开私信，找到{name}，在输入框输入「{msg}」，发送前先 confirm")
        elif created := parse_create_command(cmd):
            self.create_desktop_item(*created)
        elif renamed := parse_rename_command(cmd):
            self.rename_desktop_item(*renamed)
        elif deleted := parse_delete_command(cmd):
            self.delete_desktop_item(deleted)
        elif closed := parse_close_command(cmd):
            self.close_app(closed)
        elif folder := parse_folder_command(cmd):
            self.open_folder(folder)
        elif open_file := parse_open_file_command(cmd):
            self.open_desktop_file(open_file)
        elif opened := parse_open_command(cmd):
            self.open_app(opened)
        else:
            self.brain_loop(cmd)

    def create_desktop_item(self, kind, name):
        """在桌面新建文件夹/文本文档/Word/Excel/PPT 空文件，重名自动编号，建完打开。"""
        ext = {"folder": "", "txt": ".txt", "docx": ".docx", "xlsx": ".xlsx", "pptx": ".pptx"}[kind]
        name = re.sub(r'[\\/:*?"<>|]', "", name).strip(" 。，,") or "新建文件"
        if ext and not name.lower().endswith(ext):
            name += ext
        out, n = DESKTOP / name, 1
        while out.exists():
            stem = Path(name).stem if ext else name
            out = DESKTOP / (f"{stem} ({n}){ext}"); n += 1
        try:
            if kind == "folder":
                out.mkdir(parents=True)
            elif kind == "txt":
                out.write_text("", encoding="utf-8")
            else:
                out.write_bytes(_minimal_ooxml(kind))
        except Exception as e:
            self.show_error("新建失败", str(e)[:300]); return
        self._last_file = out
        self.say("助手", f"已在桌面新建 {out.name}。")
        try: os.startfile(out)
        except Exception: pass

    def create_text_file(self, name=""):
        self.create_desktop_item("txt", name or "新建文本文档")

    def delete_desktop_item(self, name):
        """删除桌面文件或文件夹：确认一次（中文），只删桌面本身，保护项目目录。"""
        if name == "last":
            last = getattr(self, "_last_file", None)
            if not last:
                self.say("助手", "刚才没新建过文件，不知道删哪个。"); return
            name = Path(last).name
        target = DESKTOP / Path(name).name
        if is_protected_name(target.name):
            self.say("助手", f"「{target.name}」是重要目录，我不删。"); return
        if not target.exists():
            # 没带扩展名时按主名找桌面文件
            cands = [f for f in DESKTOP.glob(Path(name).name + ".*") if f.is_file()]
            if len(cands) == 1:
                target = cands[0]
            else:
                self.say("助手", f"桌面上没找到 {name}。"); return
        kind = "文件夹" if target.is_dir() else "文件"
        if not self.ask_yesno("确认删除", f"删除桌面上的{kind}「{target.name}」吗？删掉后不能恢复。"):
            self.say("助手", "已取消删除。"); return
        try:
            if target.is_dir():
                import shutil; shutil.rmtree(target)
            else:
                target.unlink()
        except Exception as e:
            self.show_error("删除失败", f"{target.name} 可能正被打开，先关掉它再删。\n{e}"); return
        self.say("助手", f"已删除 {target.name}。")

    def delete_desktop_file(self, name):
        self.delete_desktop_item(name)

    def rename_desktop_item(self, old, new):
        target = DESKTOP / Path(old).name
        if not target.exists():
            cands = [f for f in DESKTOP.glob(Path(old).name + ".*")]
            if len(cands) == 1:
                target = cands[0]
            else:
                self.say("助手", f"桌面上没找到 {old}。"); return
        new_name = re.sub(r'[\\/:*?"<>|]', "", new).strip()
        if target.is_file() and "." not in new_name:
            new_name += target.suffix
        dest = DESKTOP / new_name
        if dest.exists():
            self.say("助手", f"桌面上已经有 {new_name} 了，没改。"); return
        target.rename(dest)
        self._last_file = dest
        self.say("助手", f"已改名为 {dest.name}。")

    def open_desktop_file(self, name):
        target = DESKTOP / Path(name).name
        if not target.is_file():
            self.say("助手", f"桌面上没找到 {name}。"); return
        self._last_file = target
        self.say("助手", f"打开 {target.name}…")
        try: os.startfile(target)
        except Exception as e:
            self.show_error("文件打不开", str(e)[:300])

    def open_folder(self, folder):
        """确定性打开文件夹：explorer 直达，不靠大脑点图标。"""
        self.say("助手", f"打开文件夹 {folder}…")
        try:
            subprocess.Popen(["explorer", folder])
            self.say("助手", "文件夹已打开。")
        except Exception as e:
            self.show_error("文件夹打不开", f"{folder}\n{e}")

    def llm_article(self, topic):
        """千问生成文章段落列表；强模型失败回退；全失败返回空列表走本地提纲。"""
        import json, urllib.request
        key = self.qwen_key()
        if not key: return []
        prompt = (f"写一篇关于「{topic}」的中文文章，600-900字，分5-7段，"
                  "第一行是标题，段落之间空一行，只输出文章本身，不要解释。")
        model = BRAIN_MODELS[0]
        while model:
            body = json.dumps({"model": model, "enable_thinking": False,
                "messages": [{"role": "user", "content": prompt}]}).encode()
            req = urllib.request.Request(endpoint_for(key), data=body,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=90) as r:
                    txt = json.loads(r.read())["choices"][0]["message"]["content"]
                paras = [p.strip() for p in re.split(r"\n\s*\n", txt.strip()) if p.strip()]
                if paras: return paras
            except Exception:
                pass
            model = next_brain_model(model)
        return []

    def write_word_article(self, topic):
        """打开 Word/WPS 现场逐段写文章并保存到桌面，过程看得见。"""
        self.say("助手", f"正在写《{topic}》…")
        paras = self.llm_article(topic)
        if not paras:
            paras = [topic, f"围绕「{topic}」展开：背景与由来。",
                     "核心内容与具体例子。", "自己的感受与思考。", "总结与展望。"]
            self.say("助手", "内容生成没连上，先写提纲版。")
        # COM 现场写：Word 优先，WPS 文字退回
        try:
            win32com_client = self._import_win32()
        except Exception:
            win32com_client = None
        if win32com_client is not None:
            for prog in ("Word.Application", "kwps.Application"):
                try:
                    app = win32com_client.Dispatch(prog)
                    app.Visible = True
                    doc = app.Documents.Add()
                    for i, para in enumerate(paras):
                        if self._stop.is_set():
                            self.say("助手", "已停下。"); return
                        rng = doc.Content
                        rng.Collapse(0)  # wdCollapseEnd
                        rng.InsertAfter(para + "\n\n")
                        if i == 0:
                            try:
                                doc.Paragraphs(1).Range.Font.Size = 18
                                doc.Paragraphs(1).Range.Font.Bold = True
                            except Exception: pass
                        self.say("助手", f"正在写第{i+1}段…")
                        if self._stop.wait(0.7):
                            self.say("助手", "已停下。"); return
                    safe = re.sub(r'[\\/:*?"<>|]', "", topic).strip() or "未命名文章"
                    out, n = DESKTOP / f"{safe}.docx", 1
                    while out.exists():
                        out = DESKTOP / f"{safe} ({n}).docx"; n += 1
                    doc.SaveAs(str(out))
                    self.say("助手", f"文章写好，已保存到桌面《{out.name}》。")
                    return
                except Exception:
                    continue
        # COM 不可用：不假装现场写，存文本并明确说明
        safe = re.sub(r'[\\/:*?"<>|]', "", topic).strip() or "未命名文章"
        out = DESKTOP / f"{safe}.txt"
        out.write_text("\n\n".join(paras), encoding="utf-8")
        self.show_info("Word 没连上", f"没能现场打开 Word 写，文章已存到桌面《{out.name}》，"
                       "打开 Word 后把内容粘进去即可。")
        self.say("助手", "文章已存桌面文本版。")


    def close_app(self, name):
        """直接找标题含软件名的窗口发关闭消息，不靠大脑猜坐标。"""
        import ctypes
        from ctypes import wintypes
        name = _clean_target(name)
        user32 = ctypes.windll.user32
        found = []
        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def enum_proc(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                buf = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, buf, 256)
                if buf.value and name.lower() in buf.value.lower():
                    found.append((hwnd, buf.value))
            return True
        user32.EnumWindows(enum_proc, 0)
        if not found:
            self.say("助手", f"没找到打开着的{name}窗口。"); return
        found = choose_close_targets(found, name)
        if len(found) > 1 and not self.ask_yesno(
                "确认关闭", f"找到 {len(found)} 个含「{name}」的窗口，全部关闭吗？"):
            self.say("助手", "已取消关闭。"); return
        for hwnd, title in found:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        self.say("助手", f"已关闭{name}。")

    def hands(self):
        try:
            import pyautogui
        except ImportError:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-i", "https://pypi.tuna.tsinghua.edu.cn/simple", "pyautogui", "pillow", "-q"])
            import pyautogui
        pyautogui.FAILSAFE = True
        return pyautogui

    def qwen_key(self):
        k = os.environ.get("DASHSCOPE_API_KEY", "").strip()
        if not k:
            f = pathlib.Path(__file__).with_name("key.txt")
            k = f.read_text(encoding="utf-8", errors="ignore") if f.exists() else ""
        return extract_key(k)

    def brain_loop(self, task, max_steps=25):
        """千问视觉大脑：截图 -> 判断 -> 鼠标键盘 -> 再截图，Skydive 式循环。"""
        import base64, io, json, urllib.request
        key = self.qwen_key()
        if not key:
            self.say("助手", "还没配置千问 Key，看我发你的步骤。")
            self.show_info("配置千问视觉大脑",
                "1. 打开阿里云百炼控制台，开通并创建 API Key\n"
                "2. 在 prototype 文件夹新建 key.txt，把 Key 粘进去保存\n"
                "3. 重新运行助手再下指令\nKey 只存在你自己电脑，不要发到聊天里。")
            return
        try:
            import ctypes; ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception: pass
        self.say("助手", "大脑思考中…")
        try:
            pg = self.hands()
        except Exception as e:
            self.show_error("鼠标控制组件没装上", str(e)[:300]); return
        history = []
        confirmed = False
        is_send = any(k in task for k in ("私信", "发送", "发消息", "输入「", "发个", "发条"))
        step = 0
        bad_replies = 0
        model = BRAIN_MODELS[0]
        tracker = ProgressTracker()
        stuck_hint = False
        while step < max_steps:
            if self._stop.is_set():
                self.say("助手", "已停下。"); return
            step += 1
            shot = pg.screenshot()
            w, h = shot.size
            try:
                fingerprint = shot.convert("L").resize((64, 36)).tobytes()
            except Exception:
                fingerprint = None
            small = shot.copy(); small.thumbnail((1280, 1280))
            buf = io.BytesIO(); small.save(buf, format="JPEG", quality=70)
            b64 = base64.b64encode(buf.getvalue()).decode()
            prompt = brain_prompt(task, history, confirmed, is_send, stuck_hint)
            body = json.dumps({"model": model, "temperature": 0, "max_tokens": 400, "enable_thinking": False,
                "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                {"type": "text", "text": prompt}]}]}).encode()
            req = urllib.request.Request(
                endpoint_for(key),
                data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    resp = json.loads(r.read())
                raw = resp["choices"][0]["message"]["content"]
                act = extract_action(raw)
                if act is None or act.get("action") not in ("click","double_click","right_click","type","hotkey","scroll","wait","done","confirm"):
                    bad_replies += 1
                    pathlib.Path(__file__).with_name("操作日志.txt").write_text(f"raw reply: {raw}", encoding="utf-8")
                    if bad_replies >= 3:
                        self.show_error("大脑调用失败", "大脑连续 3 次没按格式回复，已停下。"); return
                    history.append("上次回复不是JSON，这次只输出JSON对象，不要解释")
                    step -= 1  # 格式重试不耗任务步数
                    continue
                bad_replies = 0
            except Exception as e:
                detail = str(e)
                try: detail += " " + e.read().decode("utf-8", "ignore")[:300]
                except Exception: pass
                pathlib.Path(__file__).with_name("操作日志.txt").write_text(f"brain error: {detail}", encoding="utf-8")
                fallback = next_brain_model(model)
                if fallback:
                    model = fallback
                    self.say("助手", "强模型没连上，换备用大脑继续…")
                    step -= 1
                    continue
                self.show_error("大脑调用失败", detail[:400]); return
            history.append(act.get("reason", act.get("action", "")))
            a = act.get("action")
            if a == "done":
                self.say("助手", (act.get("reason") or "做完了。")[:60]); return
            if a == "confirm":
                if confirmed and is_send:  # 发送类已确认过就不再弹窗，直接回车
                    pg.press("enter"); self.say("助手", "已发送。"); return
                if confirmed:
                    history.append("用户已确认，直接执行动作，不要再confirm")
                    continue
                if not self.ask_yesno("确认", confirm_text(act.get("reason"), task)):
                    self.say("助手", "已取消。"); return
                confirmed = True
                continue
            progress = tracker.observe(act, fingerprint)
            if progress == "switch":
                stuck_hint = True
                history.append("连续无进展，下一步必须换完全不同的方法（搜索框/快捷键/右键/滚动）")
                self.say("助手", "这条路走不通，换个方法…")
                continue
            if progress == "stop":
                self.say("助手", "试了两种方法都没进展，先停下。")
                self.show_info("没做完", "连续几步画面没变或动作重复，换过方法仍无进展，已停下。"
                               "你可以手动打开目标界面，或换个说法再让我试。")
                return
            stuck_hint = False
            if a in ("click", "double_click", "right_click"):
                try:
                    x = coord_to_pixel(act["x"], w)
                    y = coord_to_pixel(act["y"], h)
                except (KeyError, TypeError, ValueError):
                    x = y = None
                if x is None or y is None:
                    history.append("上次坐标无效，给出0-1000相对坐标")
                    continue
                pg.moveTo(x, y, duration=0.6)
                if a == "double_click": pg.doubleClick()
                elif a == "right_click": pg.rightClick()
                else: pg.click()
            elif a == "type":
                # 先点大脑给的输入框坐标再粘贴，焦点不在目标时字不会打进别的窗口
                try:
                    tx = coord_to_pixel(act["x"], w); ty = coord_to_pixel(act["y"], h)
                except (KeyError, TypeError, ValueError):
                    tx = ty = None
                if tx is not None and ty is not None:
                    pg.moveTo(tx, ty, duration=0.4); pg.click(); time.sleep(0.4)
                text = act.get("text", "")
                try:
                    self.set_clipboard(text)
                    pg.hotkey("ctrl", "v")
                except Exception:
                    pg.typewrite(text, interval=0.02)
            elif a == "hotkey":
                keys = normalize_keys(act.get("keys", []))
                if not confirmed and "enter" in keys and (
                        is_send or any(k in task for k in ("删除", "删掉", "付款", "支付"))):
                    if not self.ask_yesno("确认", confirm_text("", task)):
                        self.say("助手", "已取消。"); return
                    confirmed = True
                if keys:
                    pg.hotkey(*keys)
            elif a == "scroll":
                try: dy = int(act.get("dy") or 500)
                except (TypeError, ValueError): dy = 500
                pg.scroll(-dy)  # pyautogui 正数向上，约定 dy 正数向下
            elif a == "wait":
                time.sleep(2)
            self.say("助手", act.get("reason", "操作中…")[:28])
            if self._stop.wait(1.2):
                self.say("助手", "已停下。"); return
        self.say("助手", "25步还没做完，先停下。")

    def _foreground_title(self):
        try:
            import ctypes
            u = ctypes.windll.user32
            hwnd = u.GetForegroundWindow()
            buf = ctypes.create_unicode_buffer(256)
            u.GetWindowTextW(hwnd, buf, 256)
            return buf.value or ""
        except Exception:
            return ""

    def open_app(self, name):
        name = re.sub(r"^(桌面上的|桌面上|桌面|任务栏的|任务栏|帮我|请)", "", name.strip(" 。，,"))
        name = re.sub(r"(图标|软件|应用)$", "", name)
        key = next((k for k in APPS if k.lower() in name.lower() and k != "微信"), None)
        if key is None:
            # 不认识的软件走 Windows 搜索：按 Win 键打名字回车，比看图标点更稳
            try:
                pg = self.hands()
                self.say("助手", f"搜索打开{name}…")
                for attempt in range(2):
                    pg.hotkey("win", "s"); time.sleep(1.2)
                    # 焦点验证：前台不是搜索界面就不粘贴，避免字打进文件夹搜索框
                    title = self._foreground_title()
                    if title and not any(k in title for k in ("搜索", "开始", "Search", "Start")):
                        time.sleep(0.8)
                        title = self._foreground_title()
                    self.set_clipboard(name); pg.hotkey("ctrl", "v"); time.sleep(1.5)
                    pg.press("enter"); time.sleep(2)
                    after = self._foreground_title()
                    if not after or name.lower() in after.lower() or "搜索" not in after:
                        self.say("助手", f"{name}已打开。"); return
                    pg.press("esc"); time.sleep(0.5)
                self.say("助手", f"搜索没打开{name}，换大脑试试…")
                self.brain_loop(f"打开{name}"); return
            except Exception as e:
                if type(e).__name__ == "FailSafeException": raise
                self.brain_loop(f"打开{name}"); return
        target = APPS[key]
        self.say("助手", f"打开{key}…")
        try:
            if target.startswith("http"): webbrowser.open(target)
            elif key == "WPS" and find_wps(): subprocess.Popen([find_wps()])
            else: subprocess.Popen([target], shell=False)
        except Exception:
            self.brain_loop(f"打开{name}"); return
        self.say("助手", f"{key}已打开。")


    # ---------- PPT 图片确定性编辑：换图/删图/插图，不走视觉大脑 ----------
    def _import_win32(self):
        import site
        for base in site.getsitepackages():
            for sub in ("win32", "win32/lib", "pywin32_system32"):
                d = os.path.join(base, sub)
                if os.path.isdir(d):
                    if d not in sys.path: sys.path.insert(0, d)
                    try: os.add_dll_directory(d)
                    except Exception: pass
        import win32com.client
        return win32com.client

    def find_ppt_file(self):
        """最近生成/打开的 PPT；没有记录就扫描桌面最近修改的 .pptx。"""
        if self._last_ppt and Path(self._last_ppt).exists():
            return Path(self._last_ppt)
        entries = []
        try:
            for f in DESKTOP.glob("*.pptx"):
                try: entries.append((str(f), f.stat().st_mtime))
                except Exception: pass
        except Exception:
            pass
        found = latest_pptx(entries)
        return Path(found) if found else None

    def download_new_image(self, query):
        """按关键词搜一张没用过的新图下载到临时目录。返回 (本地路径, 来源) 或 None。
        先打开浏览器 Bing 图片搜索页让用户看见搜索过程，停留几秒展示；
        下载和插入仍走确定性路径，不让大脑在浏览器里点。"""
        import tempfile
        self.say("助手", f"正在浏览器搜索图片：{query}…")
        try:
            webbrowser.open(bing_image_search_url(query))
        except Exception:
            pass  # 浏览器打不开不影响确定性下载
        for _ in range(30):  # 停留约 3 秒展示搜索结果，可被 Esc 打断
            if self._stop.is_set():
                return None
            time.sleep(0.1)
        self.say("助手", f"正在下载图片：{query}…")
        try:
            candidates = search_images(query)
        except Exception:
            candidates = []
        tmp = Path(tempfile.mkdtemp(prefix="ppt_images_"))
        tried = set()
        while True:
            cand = choose_new_image(candidates, self._used_image_urls | tried)
            if cand is None:
                return None
            tried.add(cand["url"])
            try:
                data = _http_get(cand["url"], timeout=10)
            except Exception:
                continue
            ext = validate_image(data)
            if not ext or ext == ".webp":
                continue
            path = tmp / f"new_image{ext}"
            try:
                path.write_bytes(data)
            except Exception:
                continue
            self._used_image_urls.add(cand["url"])
            return (str(path), cand["source"])

    def edit_ppt_picture(self, action, page, keyword=None):
        """换图/删图/插图入口：COM 改当前打开的演示文稿，退回 python-pptx 改文件。"""
        label = {"replace": "换图", "delete": "删图", "insert": "插图"}[action]
        # 先试 COM：用户正看着的那份演示文稿
        try:
            if self._edit_picture_com(action, page, keyword):
                return
        except _PictureEditDone:
            return
        except Exception:
            pass  # COM 不可用/没打开的演示文稿，退回改文件
        ppt = self.find_ppt_file()
        if ppt is None:
            self.say("助手", "没找到 PPT，先让我做一个 PPT。")
            self.show_info("没找到 PPT", "桌面上没有找到 .pptx 文件。\n先说「帮我做个XX PPT」，做好后再让我换图、删图或插图。")
            return
        self._edit_picture_file(action, page, keyword, ppt)

    def _confirm_picture_edit(self, action, page, name):
        verb = {"replace": "换掉", "delete": "删掉", "insert": "插入一张新图到"}[action]
        where = "封面（第1页）" if page == 0 else f"第{page+1}页"
        target = f"{where}的图片" if action != "insert" else where
        return self.ask_yesno("确认", f"要把《{name}》{target}{verb}吗？" if action != "insert"
                              else f"要往《{name}》{where}插入一张新图吗？")

    def _edit_picture_com(self, action, page, keyword):
        """COM 路径。返回 True=已处理；False=没有打开的演示文稿，退回改文件。
        已明确提示用户（页不存在/该页没图/取消/搜不到图）时抛 _PictureEditDone，不再退回。"""
        client = self._import_win32()
        pres = None
        for prog in ("PowerPoint.Application", "kwpp.Application"):
            try:
                app = client.GetActiveObject(prog)
                if app.Presentations.Count > 0:
                    pres = app.ActivePresentation
                    break
            except Exception:
                continue
        if pres is None:
            return False
        name = re.sub(r"\.pptx?$", "", pres.Name, flags=re.I)
        if page >= pres.Slides.Count:
            self.say("助手", f"这个 PPT 只有 {pres.Slides.Count} 页，没有第{page+1}页。")
            raise _PictureEditDone
        slide = pres.Slides(page + 1)
        pictures = []
        for i in range(1, slide.Shapes.Count + 1):
            shape = slide.Shapes(i)
            try:
                if shape.Type in (13, 11):  # msoPicture / msoLinkedPicture
                    pictures.append({"page": page, "shape": shape,
                                     "left": shape.Left, "top": shape.Top,
                                     "width": shape.Width, "height": shape.Height})
            except Exception:
                continue
        target = pick_target_picture(pictures, page)
        if action in ("replace", "delete") and target is None:
            self.say("助手", f"第{page+1}页没有图片，没法{'换' if action == 'replace' else '删'}。")
            raise _PictureEditDone
        if not self._confirm_picture_edit(action, page, name):
            self.say("助手", "已取消。")
            raise _PictureEditDone
        try: slide.Select()
        except Exception: pass
        if action == "delete":
            target["shape"].Delete()
            self._save_com(pres)
            self.say("助手", f"第{page+1}页的图片删掉了。")
            return True
        # replace / insert 都先搜新图，搜不到保留原样
        title = ""
        try:
            if slide.Shapes.Title is not None:
                title = slide.Shapes.Title.TextFrame.TextRange.Text.strip()
        except Exception:
            pass
        topic = re.sub(r"\s*\(\d+\)$", "", name)
        query = keyword or image_query(topic, title, is_cover=(page == 0))
        got = self.download_new_image(query)
        if got is None:
            self.say("助手", "没找到合适的图，原样保留。")
            raise _PictureEditDone
        path, source = got
        if action == "replace":
            box = (target["left"], target["top"], target["width"], target["height"])
            target["shape"].Delete()
        else:
            pw, ph = pres.PageSetup.SlideWidth, pres.PageSetup.SlideHeight
            box = picture_box(pw, ph, is_cover=(page == 0))
            if page > 0:
                try: slide.Shapes.Placeholders(2).Width = pw * 0.48
                except Exception: pass
        self.say("助手", f"正在把图片插入第{page+1}页…")
        pic = slide.Shapes.AddPicture(path, False, True, box[0], box[1], box[2], -1)
        if pic.Height > box[3]:
            ratio = box[3] / pic.Height
            pic.Width, pic.Height = pic.Width * ratio, box[3]
            pic.Left = box[0] + (box[2] - pic.Width) / 2
        pic.Top = box[1] + (box[3] - pic.Height) / 2
        try:
            notes = slide.NotesPage.Shapes.Placeholders(2).TextFrame.TextRange
            notes.Text = (notes.Text + f"\n第{page+1}页图片来源：{source}").strip()
        except Exception:
            pass
        self._save_com(pres)
        self.say("助手", f"第{page+1}页的图片{'换好了' if action == 'replace' else '插好了'}。")
        return True

    def _save_com(self, pres):
        try:
            pres.Save()
            if pres.FullName:
                self._last_ppt = pres.FullName
        except Exception:
            pass  # 未保存过的新演示文稿 Save 会失败，改动已在窗口里可见

    def _edit_picture_file(self, action, page, keyword, ppt):
        """python-pptx 路径：改文件后重新打开给用户看。"""
        try:
            from pptx import Presentation
            from pptx.enum.shapes import MSO_SHAPE_TYPE
        except ImportError:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-i",
                                   "https://pypi.tuna.tsinghua.edu.cn/simple", "python-pptx", "-q"])
            from pptx import Presentation
            from pptx.enum.shapes import MSO_SHAPE_TYPE
        prs = Presentation(str(ppt))
        name = ppt.stem
        if page >= len(prs.slides):
            self.say("助手", f"这个 PPT 只有 {len(prs.slides)} 页，没有第{page+1}页。")
            return
        slide = prs.slides[page]
        pictures = [{"page": page, "shape": sh, "left": sh.left, "top": sh.top,
                     "width": sh.width, "height": sh.height}
                    for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
        target = pick_target_picture(pictures, page)
        if action in ("replace", "delete") and target is None:
            self.say("助手", f"第{page+1}页没有图片，没法{'换' if action == 'replace' else '删'}。")
            return
        if not self._confirm_picture_edit(action, page, name):
            self.say("助手", "已取消。")
            return
        if action == "delete":
            el = target["shape"]._element
            el.getparent().remove(el)
        else:
            title = ""
            try:
                if slide.shapes.title is not None:
                    title = slide.shapes.title.text.strip()
            except Exception:
                pass
            topic = re.sub(r"\s*\(\d+\)$", "", name)
            query = keyword or image_query(topic, title, is_cover=(page == 0))
            got = self.download_new_image(query)
            if got is None:
                self.say("助手", "没找到合适的图，原样保留。")
                return
            path, source = got
            if action == "replace":
                box = (target["left"], target["top"], target["width"], target["height"])
                el = target["shape"]._element
                el.getparent().remove(el)
            else:
                box = picture_box(prs.slide_width, prs.slide_height, is_cover=(page == 0))
                if page > 0 and len(slide.placeholders) > 1:
                    slide.placeholders[1].width = int(prs.slide_width * 0.48)
            self.say("助手", f"正在把图片插入第{page+1}页…")
            pic = slide.shapes.add_picture(path, int(box[0]), int(box[1]), width=int(box[2]))
            if pic.height > box[3]:
                ratio = box[3] / pic.height
                pic.width, pic.height = int(pic.width * ratio), int(box[3])
                pic.left = int(box[0] + (box[2] - pic.width) / 2)
            pic.top = int(box[1] + (box[3] - pic.height) / 2)
            try:
                notes = slide.notes_slide.notes_text_frame
                notes.text = (notes.text + f"\n第{page+1}页图片来源：{source}").strip()
            except Exception:
                pass
        try:
            prs.save(str(ppt))
        except PermissionError:
            self.show_error("文件被占用", f"《{name}》正打开着，保存不了。\n先关掉这个 PPT，再让我{'换图' if action == 'replace' else '删图' if action == 'delete' else '插图'}。")
            return
        self._last_ppt = str(ppt)
        done = {"replace": "换好了", "delete": "删掉了", "insert": "插好了"}[action]
        self.say("助手", f"第{page+1}页的图片{done}，重新打开看。")
        wps = find_wps()
        if wps:
            subprocess.Popen([wps, str(ppt)])
        elif hasattr(os, "startfile"):
            os.startfile(ppt)

    def llm_bodies(self, topic, slides):
        """用千问按主题生成每页真实内容；失败返回空 dict 走本地模板。"""
        import json, urllib.request
        key = self.qwen_key()
        if not key: return {}
        prompt = (f"为PPT《{topic}》写内容，页标题依次是{slides[1:]}。"
                  "每页3-4条短句，内容必须贴合主题本身，不要套其他城市/主题。"
                  '只输出JSON对象，键是页标题，值是多行字符串。')
        body = json.dumps({"model": "qwen4-35b-a3b", "messages": [{"role": "user", "content": prompt}]}).encode()
        req = urllib.request.Request(endpoint_for(key),
            data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                txt = json.loads(r.read())["choices"][0]["message"]["content"]
            data = json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
            return {k: normalize_body(v) for k, v in data.items()} if isinstance(data, dict) else {}
        except Exception:
            return {}

    def fetch_slide_images(self, topic, slides):
        """按主题+页标题逐页搜图下载到临时目录。返回 {页下标: (本地路径, 来源链接)}。
        某页搜不到/下载失败就跳过该页，不中断建页。"""
        import tempfile
        images, used = {}, set()
        tmp = Path(tempfile.mkdtemp(prefix="ppt_images_"))
        for i, title in enumerate(slides):
            if self._stop.is_set():
                break
            self.say("助手", f"正在找图：第{i+1}页 {title}…")
            try:
                candidates = search_images(image_query(topic, title, is_cover=(i == 0)))
            except Exception:
                candidates = []
            for cand in candidates[:6]:
                if cand["url"] in used:
                    continue
                try:
                    data = _http_get(cand["url"], timeout=10)
                except Exception:
                    continue
                ext = validate_image(data)
                if not ext or ext == ".webp":
                    continue  # webp 老版 Office 放不进去，换下一张
                path = tmp / f"slide_{i+1}{ext}"
                try:
                    path.write_bytes(data)
                except Exception:
                    continue
                used.add(cand["url"])
                self._used_image_urls.add(cand["url"])
                images[i] = (str(path), cand["source"])
                break
        return images

    def make_ppt(self, topic):
        if any(k in topic for k in ("旅游", "旅行", "攻略", "指南")):
            slides = [topic, "行程概览", "必去景点", "美食推荐", "住宿与交通", "预算与小贴士"]
        elif any(k in topic for k in ("选品", "电商", "汇报", "运营")):
            slides = [topic, "背景与问题", "市场与机会", "方案与选品", "数据与验证", "总结与下一步"]
        else:
            slides = [topic, "背景介绍", "核心内容", "重点分析", "案例分享", "总结与展望"]
        self.say("助手", f"正在写《{topic}》内容…")
        bodies = self.llm_bodies(topic, slides)
        images = self.fetch_slide_images(topic, slides)
        if images:
            self.say("助手", f"找到 {len(images)} 张图，开始做 PPT…")
        sources = [f"第{i+1}页图片来源：{src}" for i, (_path, src) in sorted(images.items())]
        # 优先用 COM 在 WPS/PowerPoint 里现场一页页建，你看着它做
        def import_win32():
            import site
            for base in site.getsitepackages():
                for sub in ("win32", "win32/lib", "pywin32_system32"):
                    d = os.path.join(base, sub)
                    if os.path.isdir(d):
                        if d not in sys.path: sys.path.insert(0, d)
                        try: os.add_dll_directory(d)
                        except Exception: pass
            import win32com.client
            return win32com.client
        try:
            win32com_client = import_win32()
        except ImportError:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-i", "https://pypi.tuna.tsinghua.edu.cn/simple", "pywin32", "-q"])
            win32com_client = import_win32()
        for prog in ("PowerPoint.Application", "kwpp.Application"):
            pres = None
            try:
                app = win32com_client.Dispatch(prog)
                app.Visible = True
                try: app.WindowState = 2
                except Exception: pass
                try: app.Activate()
                except Exception: pass
                pres = app.Presentations.Add()
                for i, title in enumerate(slides):
                    if self._stop.is_set():
                        self.say("助手", "已停下，PPT 未保存。"); return
                    self.say("助手", f"正在做第{i+1}页：{title}")
                    slide = pres.Slides.Add(i + 1, 1 if i == 0 else 2)
                    if slide.Shapes.Title is not None:
                        slide.Shapes.Title.TextFrame.TextRange.Text = title
                    if i > 0:
                        body = bodies.get(title) or content_for(topic, title)
                        try: slide.Shapes.Placeholders(2).TextFrame.TextRange.Text = body
                        except Exception: pass
                    if i in images:
                        self.say("助手", f"正在放图：第{i+1}页…")
                        try:
                            pw, ph = pres.PageSetup.SlideWidth, pres.PageSetup.SlideHeight
                            box = picture_box(pw, ph, is_cover=(i == 0))
                            if i > 0:  # 正文缩到左半边，不被图片遮住
                                try: slide.Shapes.Placeholders(2).Width = pw * 0.48
                                except Exception: pass
                            pic = slide.Shapes.AddPicture(images[i][0], False, True,
                                                          box[0], box[1], box[2], -1)
                            if pic.Height > box[3]:  # 太高就等比缩小居中
                                ratio = box[3] / pic.Height
                                pic.Width, pic.Height = pic.Width * ratio, box[3]
                                pic.Left = box[0] + (box[2] - pic.Width) / 2
                            pic.Top = box[1] + (box[3] - pic.Height) / 2
                        except Exception:
                            pass  # 放图失败跳过，不中断建页
                    try: slide.Select()
                    except Exception: pass
                    time.sleep(1.2)
                if sources:
                    try:
                        notes = pres.Slides(pres.Slides.Count).NotesPage
                        notes.Shapes.Placeholders(2).TextFrame.TextRange.Text = "\n".join(sources)
                    except Exception:
                        pass
                safe = re.sub(r'[\\/:*?"<>|]', "", topic).strip() or "未命名汇报"
                out, n = DESKTOP / f"{safe}.pptx", 1
                while out.exists(): out = DESKTOP / f"{safe} ({n}).pptx"; n += 1
                pres.SaveAs(str(out))
                self._last_ppt = str(out)
                self.say("助手", "PPT 做完了。")
                return
            except Exception:
                if pres is not None:
                    raise  # 已经建了一半就报错说清，不再换个软件重复建一份
                continue
        # COM 不可用时退回生成文件再打开
        wps = find_wps()
        if wps: subprocess.Popen([wps]); time.sleep(2)
        try:
            from pptx import Presentation
        except ImportError:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-i", "https://pypi.tuna.tsinghua.edu.cn/simple", "python-pptx", "-q"])
            from pptx import Presentation
        prs = Presentation()
        for i, title in enumerate(slides):
            slide = prs.slides.add_slide(prs.slide_layouts[0] if i == 0 else prs.slide_layouts[1])
            slide.shapes.title.text = title
            if i > 0 and len(slide.placeholders) > 1: slide.placeholders[1].text = bodies.get(title) or content_for(topic, title)
            if i in images:
                self.say("助手", f"正在放图：第{i+1}页…")
                try:
                    box = picture_box(prs.slide_width, prs.slide_height, is_cover=(i == 0))
                    if i > 0 and len(slide.placeholders) > 1:
                        slide.placeholders[1].width = int(prs.slide_width * 0.48)
                    pic = slide.shapes.add_picture(images[i][0], int(box[0]), int(box[1]), width=int(box[2]))
                    if pic.height > box[3]:
                        ratio = box[3] / pic.height
                        pic.width, pic.height = int(pic.width * ratio), int(box[3])
                        pic.left = int(box[0] + (box[2] - pic.width) / 2)
                    pic.top = int(box[1] + (box[3] - pic.height) / 2)
                except Exception:
                    pass  # 放图失败跳过，不中断建页
        if sources:
            try:
                last = prs.slides[-1]
                last.notes_slide.notes_text_frame.text = "\n".join(sources)
            except Exception:
                pass
        safe = re.sub(r'[\\/:*?"<>|]', "", topic).strip() or "未命名汇报"
        out, n = DESKTOP / f"{safe}.pptx", 1
        while out.exists(): out = DESKTOP / f"{safe} ({n}).pptx"; n += 1
        prs.save(out)
        self._last_ppt = str(out)
        self.say("助手", "PPT 做完了。")
        if wps: subprocess.Popen([wps, str(out)])
        elif hasattr(os, "startfile"): os.startfile(out)


def self_test():
    """自检：不碰真实桌面，跑关键解析/内容/格式路径，输出每项结果。"""
    cases = []
    def check(name, got, want):
        cases.append((name, got == want, got, want))
    check("主题-北京", parse_topic("帮我做个北京旅行指南PPT"), "北京旅行指南")
    check("主题-选品", parse_topic("新建PPT 跨境电商选品汇报"), "跨境电商选品汇报")
    check("内容-北京不套苏州", "苏州" in content_for("北京旅行指南", "必去景点"), False)
    check("发消息解析", parse_send("给李佳乐发条私信说你好"), ("李佳乐", "你好"))
    check("大脑JSON", extract_action('{"action":"click","x":1,"y":2}')["action"], "click")
    check("大脑空回复", extract_action(""), None)
    check("按键规范", normalize_keys(["Enter", "ctrl+v"]), ["enter", "ctrl", "v"])
    check("主题-PPT指南后缀", parse_topic("做个关于北京旅行的PPT指南"), "北京旅行指南")
    check("主题-成都", parse_topic("帮我做个成都攻略PPT"), "成都攻略")
    check("发消息-无内容不误判", parse_send("给李佳乐发消息"), None)
    check("发消息-带逗号", parse_send("给李佳乐发个你好，最近怎么样"), ("李佳乐", "你好，最近怎么样"))
    check("大脑JSON带解释", extract_action('好的 {"action":"click","x":1,"y":2} 就这样 }')["action"], "click")
    check("大脑JSON代码块", extract_action('```json\n{"action":"done"}\n```')["action"], "done")
    check("Key提取带标签", extract_key("API Key: sk-abc123.xyz\n备注"), "sk-abc123.xyz")
    check("接口-套餐Key", "coding." in endpoint_for("sk-sp-abc"), True)
    check("接口-通用Key", "compatible-mode" in endpoint_for("sk-abc"), True)
    check("坐标-相对", coord_to_pixel(500, 1920), 960.0)
    check("坐标-像素误输出", coord_to_pixel(1500, 1920), 1500)
    check("坐标-越界", coord_to_pixel(9999, 1920), None)
    check("PPT内容-列表规范", normalize_body(["a", "b"]), "a\nb")
    check("内容-成都美食不套苏州", "苏州" in content_for("成都攻略", "美食推荐"), False)
    asm = SentenceAssembler()
    check("语音-中间结果", asm.feed("打开", False), ("打开", None))
    check("语音-中间覆盖", asm.feed("打开QQ", False), ("打开QQ", None))
    check("语音-句末产出", asm.feed("打开QQ", True), ("", "打开QQ"))
    check("语音-重复句末不重发", asm.feed("打开QQ", True), ("", None))
    check("语音-下一句", asm.feed("打开微信", True), ("", "打开微信"))
    check("语音-空句不执行", SentenceAssembler().feed("", True), ("", None))
    check("语音-自动执行条件", should_auto_execute("打开QQ", True), True)
    check("语音-停听不执行", should_auto_execute("打开QQ", False), False)
    _f = ws_encode_frame(b"hello", 0x2, mask_key=b"\x01\x02\x03\x04")
    check("WS帧-掩码往返", ws_decode_frame(_f)[2], b"hello")
    check("WS帧-半包等待", ws_decode_frame(_f[:3]), None)
    _big = ws_encode_frame(b"x" * 300, 0x2, mask_key=b"abcd")
    check("WS帧-长帧往返", ws_decode_frame(_big)[2], b"x" * 300)
    _srv = bytes([0x81, 0x05]) + b"hello"  # 服务端无掩码文本帧
    check("WS帧-服务端帧", ws_decode_frame(_srv)[1:3], (0x1, b"hello"))
    _rt = build_run_task("tid123")
    check("ASR-run-task模型", _rt["payload"]["model"], "paraformer-realtime-v2")
    check("ASR-run-task参数", (_rt["payload"]["parameters"]["format"],
          _rt["payload"]["parameters"]["sample_rate"]), ("pcm", 16000))
    check("ASR-finish-task", build_finish_task("tid123")["header"]["task_id"], "tid123")
    check("ASR-中间结果解析", parse_asr_event({"header": {"event": "result-generated"},
          "payload": {"output": {"sentence": {"text": "打开", "sentence_end": False}}}}),
          ("result-generated", "打开", False, ""))
    check("ASR-句末解析", parse_asr_event({"header": {"event": "result-generated"},
          "payload": {"output": {"sentence": {"text": "打开QQ", "sentence_end": True}}}})[2], True)
    check("ASR-heartbeat跳过", parse_asr_event({"header": {"event": "result-generated"},
          "payload": {"output": {"sentence": {"text": "", "heartbeat": True}}}})[1], "")
    check("ASR-失败解析", parse_asr_event({"header": {"event": "task-failed",
          "error_message": "bad key"}, "payload": {}})[3], "bad key")
    _jpg = b"\xff\xd8\xff\xe0" + b"x" * 6000
    check("图片校验-jpg", validate_image(_jpg), ".jpg")
    check("图片校验-png", validate_image(b"\x89PNG\r\n\x1a\n" + b"x" * 6000), ".png")
    check("图片校验-假图片拒绝", validate_image(b"<html>" + b"x" * 6000), None)
    check("图片校验-太小拒绝", validate_image(b"\xff\xd8\xff" + b"x" * 100), None)
    _bing = ('{"murl":"https://img.example.com/a.jpg","purl":"https://site.example.com/p1"}'
             '{&quot;murl&quot;:&quot;https://img.example.com/b.png&quot;,&quot;purl&quot;:&quot;https://site.example.com/p2&quot;}'
             '{"murl":"https://img.example.com/a.jpg"}')
    _found = parse_bing_images(_bing)
    check("Bing解析-数量去重", len(_found), 2)
    check("Bing解析-原图与来源", (_found[0]["url"], _found[0]["source"]),
          ("https://img.example.com/a.jpg", "https://site.example.com/p1"))
    _wiki = {"query": {"pages": {"1": {"imageinfo": [{"thumburl": "https://upload.wikimedia.org/t.jpg",
             "url": "https://upload.wikimedia.org/f.jpg", "mime": "image/jpeg",
             "descriptionurl": "https://commons.wikimedia.org/wiki/File:T.jpg"}]},
             "2": {"imageinfo": [{"url": "https://x/v.mp4", "mime": "video/mp4"}]}}}}
    check("Wikimedia解析", parse_wikimedia(_wiki),
          [{"url": "https://upload.wikimedia.org/t.jpg",
            "source": "https://commons.wikimedia.org/wiki/File:T.jpg"}])
    check("搜图词-封面", image_query("北京旅行指南", "北京旅行指南", True), "北京旅行指南")
    check("搜图词-内容页", image_query("北京旅行指南", "必去景点"), "北京旅行指南 必去景点")
    _box = picture_box(960, 540)
    check("排版-内容页右侧不遮正文", _box[0] > 960 * 0.5 and _box[0] + _box[2] <= 960, True)
    check("排版-封面下半区", picture_box(960, 540, True)[1] > 540 * 0.5, True)
    _fit = fit_picture((0, 0, 400, 300), 800, 400)
    check("排版-等比不拉伸", (_fit[2], _fit[3]), (400, 200))
    check("排版-居中", _fit[1], 50)
    check("换图-第一张", parse_picture_command("把第一张图片给换掉"), ("replace", 0, None))
    check("换图-换一张图", parse_picture_command("换一张图"), ("replace", 0, None))
    check("换图-第二页", parse_picture_command("把第二页的图片换掉"), ("replace", 1, None))
    check("删图-不要这张", parse_picture_command("不要这张图片给我删掉"), ("delete", 0, None))
    check("删图-第三页", parse_picture_command("删除第三页图片"), ("delete", 2, None))
    check("插图-搜索插入第一页", parse_picture_command("去浏览器搜索河南老君山的图片，插入到第一页"),
          ("insert", 0, "河南老君山"))
    check("插图-给第一页加一张", parse_picture_command("给第一页加一张河南老君山的图片"),
          ("insert", 0, "河南老君山"))
    check("插图-插入一张图", parse_picture_command("插入一张老君山图"), ("insert", 0, "老君山"))
    check("插图-第二页黄河", parse_picture_command("给第二页插入一张黄河的图片"),
          ("insert", 1, "黄河"))
    check("图片指令-打开QQ不误判", parse_picture_command("打开QQ"), None)
    check("图片指令-做PPT不误判", parse_picture_command("帮我做个北京旅行指南PPT"), None)
    check("页码-封面", parse_page_ref("换掉封面的图片"), 0)
    check("页码-第十一页", parse_page_ref("换掉第十一页的图片"), 10)
    check("页码-数字页", parse_page_ref("删除第3页图片"), 2)
    check("页码-没说默认封面", parse_page_ref("删掉这张图片"), 0)
    _pics = [{"page": 0, "id": "a"}, {"page": 1, "id": "b"}, {"page": 1, "id": "c"}]
    check("目标图-选该页第一张", pick_target_picture(_pics, 1)["id"], "b")
    check("目标图-该页没图", pick_target_picture(_pics, 2), None)
    _cands = [{"url": "u1"}, {"url": "u2"}, {"url": "u3"}]
    check("新图-避开已用", choose_new_image(_cands, {"u1", "u2"})["url"], "u3")
    check("新图-全用过", choose_new_image(_cands, {"u1", "u2", "u3"}), None)
    check("最近PPT-选最新跳过锁文件",
          latest_pptx([("C:/d/旧.pptx", 100), ("C:/d/~$新.pptx", 300), ("C:/d/新.pptx", 200)]),
          "C:/d/新.pptx")
    check("最近PPT-没有", latest_pptx([("C:/d/a.txt", 100)]), None)
    check("浏览器搜图页-关键词编码", bing_image_search_url("河南老君山"),
          "https://cn.bing.com/images/search?q=%E6%B2%B3%E5%8D%97%E8%80%81%E5%90%9B%E5%B1%B1")
    check("大脑-强模型优先", BRAIN_MODELS[0], "qwen4-max")
    check("大脑-失败回退", next_brain_model("qwen4-max"), "qwen4-35b-a3b")
    check("大脑-回退到底", next_brain_model("qwen4-35b-a3b"), None)
    check("无进展-重复动作换策略", [ProgressTracker().observe({"action": "click", "x": 1, "y": 1})], ["ok"])
    _t = ProgressTracker(); _act = {"action": "click", "x": 500, "y": 500}
    check("无进展-第三次换方法", [_t.observe(_act, bytes(100)) for _ in range(3)][-1], "switch")
    check("无进展-换后仍卡停下", [_t.observe(_act, bytes(100)) for _ in range(3)][-1], "stop")
    _t2 = ProgressTracker()
    check("无进展-画面在变不误判",
          [_t2.observe({"action": "click", "x": i * 100, "y": 0}, bytes([i * 50]) * 100) for i in range(3)],
          ["ok", "ok", "ok"])
    check("指纹-相同为零", fingerprint_diff(b"\x01\x02", b"\x01\x02"), 0.0)
    check("文件夹-下载", parse_folder_command("打开下载文件夹", home="/home/u"), "/home/u/Downloads")
    check("文件夹-桌面", parse_folder_command("打开桌面", home="/home/u"), "/home/u/Desktop")
    check("文件夹-指定路径", parse_folder_command(r"打开 D:\资料", home="/home/u"), r"D:\资料")
    check("文件夹-打开QQ不误判", parse_folder_command("打开QQ", home="/home/u"), None)
    check("Word-春天文章", parse_word_command("打开Word写一篇关于春天的文章"), "春天")
    check("Word-苏州游记", parse_word_command("用Word写一篇苏州游记"), "苏州游记")
    check("Word-PPT不误判", parse_word_command("帮我做个北京旅行指南PPT"), None)
    check("微信发消息解析", parse_channel_send("打开微信给李佳乐发消息说你好"), ("微信", "李佳乐", "你好"))
    check("默认抖音发消息", parse_channel_send("给李佳乐发个你好"), ("抖音", "李佳乐", "你好"))
    check("提示词-含规划", "拆成步骤" in brain_prompt("打开微信发消息", []), True)
    check("提示词-微信指引", "微信指引" in brain_prompt("在微信里给李佳乐发消息", []), True)
    check("提示词-换方法", "换一种完全不同的方法" in brain_prompt("x", [], stuck_hint=True), True)

    # ---- 举一反三：说法变体泛化 ----
    check("归一化-礼貌前缀语气", normalize_command("麻烦你帮我打开QQ吧，谢谢"), "打开QQ")
    check("归一化-请给我", normalize_command("请给我关闭微信。"), "关闭微信")
    check("拆分-然后", split_commands("打开微信，然后关闭QQ"), ["打开微信", "关闭QQ"])
    check("拆分-逗号动词", split_commands("关闭微信，关闭QQ"), ["关闭微信", "关闭QQ"])
    check("拆分-再", split_commands("打开QQ再打开微信"), ["打开QQ", "打开微信"])
    check("拆分-消息逗号不拆", split_commands("给李佳乐发个你好，最近怎么样"), ["给李佳乐发个你好，最近怎么样"])
    check("拆分-新建后删除", split_commands("新建文本文档然后删除它"), ["新建文本文档", "删除它"])
    check("打开-启动软件后缀", parse_open_command("启动酷狗音乐软件"), "酷狗音乐")
    check("打开-开启应用后缀", parse_open_command("开启微信应用"), "微信")
    check("打开-运行桌面图标", parse_open_command("运行桌面上的QQ图标"), "QQ")
    check("打开-帮我前缀", parse_open_command("帮我打开酷狗音乐软件。"), "酷狗音乐")
    check("关闭-退出", parse_close_command("退出QQ"), "QQ")
    check("关闭-关掉软件", parse_close_command("关掉酷狗音乐软件吧"), "酷狗音乐")
    check("关闭-任务栏前缀", parse_close_command("关闭任务栏的微信"), "微信")
    check("新建-文件夹叫", parse_create_command("新建文件夹叫学习项目"), ("folder", "学习项目"))
    check("新建-桌面建Excel", parse_create_command("在桌面建一个Excel表格"), ("xlsx", "新建表格"))
    check("新建-Word文档", parse_create_command("创建Word文档"), ("docx", "新建文档"))
    check("新建-文本文档", parse_create_command("帮我新建一个文本文档"), ("txt", "新建文本文档"))
    check("新建-PPT空文件", parse_create_command("新建PPT文件"), ("pptx", "新建演示文稿"))
    check("新建-PPT主题不建空文件", parse_create_command("新建PPT 跨境电商选品汇报"), None)
    check("删除-桌面文件", parse_delete_command("删除桌面上的新建文本文档.txt"), "新建文本文档.txt")
    check("删除-移除文件夹", parse_delete_command("移除学习项目文件夹"), "学习项目")
    check("删除-它", parse_delete_command("删掉它"), "last")
    check("删除-图片不走文件", parse_delete_command("删除这张图片"), None)
    check("删除-微信好友不误删", parse_delete_command("删除微信好友"), None)
    check("重命名", parse_rename_command("把新建文本文档.txt改名为笔记"), ("新建文本文档.txt", "笔记"))
    check("重命名-重命名为", parse_rename_command("把学习项目重命名为资料"), ("学习项目", "资料"))
    check("打开文件-桌面txt", parse_open_file_command("打开桌面上的笔记.txt"), "笔记.txt")
    check("打开文件-软件不误判", parse_open_file_command("打开QQ"), None)
    check("文件夹-开启下载", parse_folder_command("开启下载文件夹", home="/home/u"), "/home/u/Downloads")
    check("文件夹-帮我打开桌面", parse_folder_command("帮我打开桌面吧", home="/home/u"), "/home/u/Desktop")
    check("Word-麻烦前缀", parse_word_command("麻烦你用Word写一篇关于春天的文章"), "春天")
    check("微信-启动前缀发消息", parse_channel_send("启动微信给李佳乐发消息说你好"), ("微信", "李佳乐", "你好"))
    check("删图-把图片删了", parse_picture_command("把第一页的图片删了"), ("delete", 0, None))
    check("插话-停下", parse_interrupt("别做了"), ("stop", None))
    check("插话-改成", parse_interrupt("改成打开QQ"), ("redirect", "打开QQ"))
    check("插话-普通指令不误判", parse_interrupt("打开QQ"), None)
    check("确认-英文换中文", confirm_text("The user wants to delete the image.", "删除图片"), "确定要删除吗？删掉后不能恢复。")
    check("确认-中文保留", confirm_text("现在发送这条消息吗？", "发消息"), "现在发送这条消息吗？")
    check("确认-发送类", confirm_text("", "给李佳乐发消息"), "消息已输入好，现在发送吗？")
    check("关窗-完全匹配优先", choose_close_targets([(1, "QQ"), (2, "QQ音乐")], "QQ"), [(1, "QQ")])
    check("关窗-包含匹配", len(choose_close_targets([(1, "微信"), (2, "企业微信")], "微信")), 1)
    check("保护目录", is_protected_name("voice-desktop-assistant"), True)
    check("普通文件不保护", is_protected_name("笔记.txt"), False)
    import zipfile as _zf, io as _io
    check("空docx是zip包", _zf.is_zipfile(_io.BytesIO(_minimal_ooxml("docx"))), True)
    check("空xlsx含workbook", "xl/workbook.xml" in _zf.ZipFile(_io.BytesIO(_minimal_ooxml("xlsx"))).namelist(), True)
    check("空pptx含presentation", "ppt/presentation.xml" in _zf.ZipFile(_io.BytesIO(_minimal_ooxml("pptx"))).namelist(), True)
    failed = [c for c in cases if not c[1]]
    for name, ok, got, want in cases:
        print(("PASS" if ok else "FAIL"), name, "" if ok else f"got={got!r} want={want!r}")
    print(f"自检完成：{len(cases)-len(failed)}/{len(cases)} 通过")
    return 0 if not failed else 1

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        raise SystemExit(self_test())
    root = tk.Tk(); FloatApp(root); root.mainloop()
