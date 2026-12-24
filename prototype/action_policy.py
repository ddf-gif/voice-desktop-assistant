"""视觉动作的本地校验、分类及逐次确认文案。"""
import re

_KEY_ALIASES = {"return": "enter", "escape": "esc", "control": "ctrl",
                "windows": "win", "command": "win", " ": "space"}
def normalize_keys(keys):
    """模型可能输出 ['Enter'] 或 ['ctrl+v']，pyautogui 只认小写单键名。"""
    out = []
    if isinstance(keys, str):
        keys = [keys]
    if not isinstance(keys, (list, tuple)) or not all(isinstance(k, str) for k in keys):
        return []
    for k in keys:
        for part in str(k).lower().split("+"):
            part = "space" if part == " " else _KEY_ALIASES.get(part.strip(), part.strip())
            if part:
                out.append(part)
    return out

def _action_desc(act):
    """动作的中文描述（程序拼装，不照抄模型 reason）。"""
    a = (act or {}).get("action")
    if a in ("click", "double_click"):
        return "双击" if a == "double_click" else "单击"
    if a == "right_click":
        return "右键点击屏幕上的目标"
    if a == "type":
        text = str((act or {}).get("text") or "")
        return f"点击并输入文字「{text}」" + ("（含换行，可能直接发送）" if "\n" in text or "\r" in text else "")
    if a == "hotkey":
        return "按下快捷键 " + "+".join(normalize_keys((act or {}).get("keys")))
    if a == "scroll":
        return "滚动页面"
    return "执行下一步操作"

def confirm_text(reason, task="", act=None):
    """确认文案由程序拼装（含任务与动作），绝不照抄模型 reason，
    防模型用误导性 reason 骗用户点确认。"""
    task = (task or "").strip() or "当前任务"
    if act:
        desc = _action_desc(act)
    elif any(k in task for k in ("发消息", "私信", "发送")):
        desc = "发送消息"
    elif "删除" in task or "删掉" in task:
        desc = "删除（删掉后可能不能恢复）"
    elif any(k in task for k in ("付款", "支付", "转账")):
        desc = "付款"
    else:
        desc = "执行下一步操作"
    return f"任务：{task}\n下一步：{desc}\n确定要继续吗？"

_RISKY_WORDS = ("发送", "删除", "删掉", "付款", "支付", "转账", "下单", "购买",
                "提交订单", "确认订单", "清空", "移除", "注销", "退出登录")
def is_send_task(task):
    """是不是发送类任务。收紧判定：只因任务里含「输入「」不成立——
    「在输入框输入「你好」」只是打字，不授权回车发送。"""
    task = task or ""
    return bool(re.search(r"发消息|发私信|私信|发送|发个|发条|发一条|发给", task))

def is_risky_reason(text):
    return any(k in (text or "") for k in _RISKY_WORDS)

def is_enter_hotkey(keys):
    """keys 规范化后含 enter 即回车类（含 ctrl+enter，不能绕过确认）。"""
    return "enter" in normalize_keys(keys)

def is_risky_task(task):
    """发送/删除/付款类任务：这类任务里的点击一律确认，不只看模型 reason。"""
    task = task or ""
    return is_send_task(task) or is_risky_reason(task)

def is_risky_action(act, task=""):
    """执行前需二次确认：发送/删除/付款类任务的所有 click/double_click、
    reason 含风险词的点击、type 含换行或在发送类任务里打字、
    风险快捷键（回车/删除/空格/ctrl+d/alt+f4/ctrl+w/win 组合等）。"""
    act = act or {}
    a = act.get("action")
    if a in ("click", "double_click"):
        return is_risky_task(task) or is_risky_reason(act.get("reason"))
    if a == "right_click":
        return is_risky_task(task) or is_risky_reason(act.get("reason"))
    if a == "type":
        text = str(act.get("text") or "")
        return "\n" in text or "\r" in text or is_risky_task(task)
    if a == "hotkey":
        keys = normalize_keys(act.get("keys"))
        keyset = set(keys)
        if keyset & {"delete", "del"}:
            return True
        if keys == ["space"]:
            return True  # 空格会触发当前聚焦按钮/播放暂停
        if {"ctrl", "d"} <= keyset or {"alt", "f4"} <= keyset or {"ctrl", "w"} <= keyset:
            return True
        if "win" in keyset and len(keyset) > 1:
            return True  # win 组合可能锁屏/关机菜单/切桌面
        if "enter" in keyset:
            return is_risky_task(task) or is_risky_reason(act.get("reason"))
    return False

def coord_to_pixel(v, size):
    """0-1000 相对坐标转像素；模型误输出像素坐标（>1020 且不超屏幕太多）按像素处理。
    1000 是相对最大值、1000<v<=1020 是模型把边缘写过头，都钳到 size-1（屏幕内
    最后一个像素），不能按像素理解成屏幕中间，也不能点到 size 这个屏外位置。"""
    v = float(v)
    if v <= 1000:
        return min(min(max(v, 0), 1000) / 1000 * size, size - 1)
    if v <= 1020:
        return size - 1
    return min(v, size - 1) if v <= size * 1.05 else None


def action_prompt(task, act, width, height, foreground):
    """只显示本次具体动作。无效坐标或不完整的输入不能申请授权。"""
    if len(task) > 600:
        raise ValueError("任务过长，请拆分")
    kind = act.get("action")
    if kind == "hotkey":
        keys = normalize_keys(act.get("keys"))
        if not 1 <= len(keys) <= 5 or any(not re.fullmatch(r"[a-z0-9_]{1,18}", k) for k in keys):
            raise ValueError("快捷键格式无效")
        target = ""
    elif kind in ("click", "double_click", "right_click", "type"):
        for axis in ("x", "y"):
            value = act.get(axis)
            if type(value) not in (int, float) or not 0 <= value <= 1000:
                raise ValueError("坐标无效，未输入或点击")
        if kind == "type":
            text = act.get("text")
            if not isinstance(text, str) or not text or len(text) > 500:
                raise ValueError("请一次输入 1 至 500 字")
        x = int(coord_to_pixel(act["x"], width))
        y = int(coord_to_pixel(act["y"], height))
        target = f"主屏像素位置 ({x}, {y})\n"
    else:
        raise ValueError("无法确认未知动作")
    warning = "此操作可能发送、删除或提交内容。\n" if is_risky_action(act, task) else ""
    return f"{warning}当前窗口：{foreground or '未识别'}\n{target}{confirm_text('', task, act)}"
