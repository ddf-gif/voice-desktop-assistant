"""Windows 文件夹、文件名校验、分类移动和回收站操作。"""
import os
import re
import sys
import time
from pathlib import Path

_KNOWN_FOLDER_GUIDS = {
    "Desktop": "{B4BFCC3A-DB2C-424C-B0D7-7BACEF29D858}",
    "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "Documents": "{FDD39AD0-238F-46AF-ADB4-6C04EBB3247E}",
    "Pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "Music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "Videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}
def known_folder_path(name):
    """桌面/下载等真实路径：Windows 用 SHGetKnownFolderPath（OneDrive 重定向后
    桌面不在 ~/Desktop），失败退回 ~/name。"""
    fallback = Path.home() / name
    if sys.platform != "win32" or name not in _KNOWN_FOLDER_GUIDS:
        return fallback
    try:
        import ctypes
        from ctypes import wintypes
        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]
        guid = GUID()
        ole32, shell32 = ctypes.windll.ole32, ctypes.windll.shell32
        ole32.CLSIDFromString.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(GUID)]
        ole32.CLSIDFromString.restype = ctypes.c_long
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_wchar_p)]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        if ole32.CLSIDFromString(_KNOWN_FOLDER_GUIDS[name],
                                 ctypes.byref(guid)) != 0:
            return fallback
        out = ctypes.c_wchar_p()
        hr = shell32.SHGetKnownFolderPath(
            ctypes.byref(guid), 0, None, ctypes.byref(out))
        try:
            if hr == 0 and out.value:
                return Path(out.value)
        finally:
            if out:
                ole32.CoTaskMemFree(out)
    except Exception:
        pass
    return fallback

DESKTOP = known_folder_path("Desktop")
DOWNLOADS = known_folder_path("Downloads")

_RESERVED_NAMES = ({"con", "prn", "aux", "nul"}
                   | {f"com{i}" for i in range(1, 10)}
                   | {f"lpt{i}" for i in range(1, 10)})
def sanitize_filename(name, default="", limit=60):
    """文件名统一清洗：去路径分隔符/非法字符/控制字符、去尾随点空格、
    保留名加下划线、总长截断到 limit 字（保留扩展名）。"""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", str(name or ""))
    name = name.strip().strip(".").strip()
    name = re.sub(r"[. ]+$", "", name)
    if not name:
        return default
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem or len(ext) > 10 or " " in ext:
        stem, ext = name, ""
    else:
        ext = "." + ext.rstrip(". ")
        stem = stem.rstrip(". ")
    if stem.split(".", 1)[0].rstrip().lower() in _RESERVED_NAMES:
        stem = "_" + stem if "." in stem else stem + "_"
    room = max(1, limit - len(ext))
    stem = stem[:room].rstrip(". ")
    if not stem:
        return default
    return stem + ext

def validate_new_name(name, limit=60):
    """重命名新名校验，返回中文错误或 None：非空、无路径分隔符、非保留名、长度。"""
    raw = str(name or "").strip()
    if not raw or raw in (".", ".."):
        return "新名字不能为空，也不能是 . 或 .."
    if "/" in raw or "\\" in raw:
        return "新名字不能带路径分隔符，只能改桌面上这一项的名字"
    if re.search(r'[:*?"<>|\x00-\x1f]', raw):
        return "新名字里有 Windows 不允许的字符（:*?\"<>|）"
    if raw.rstrip(". ") != raw or not raw.rstrip(". "):
        return "新名字不能以点或空格结尾"
    if len(raw) > limit:
        return f"新名字太长了（最多 {limit} 字）"
    if raw.split(".", 1)[0].rstrip().lower() in _RESERVED_NAMES:
        return f"「{raw}」是 Windows 保留名，不能用"
    return None

def is_link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def desktop_target(name, desktop=None):
    """桌面直属目标路径；空名/./../带分隔符一律拒绝（防逃逸到桌面外）。"""
    raw = str(name or "").strip()
    if not raw or raw in (".", "..") or "/" in raw or "\\" in raw:
        return None
    base = Path(desktop) if desktop is not None else DESKTOP
    target = base / raw
    if target.parent != base or validate_new_name(raw, limit=255):
        return None
    if is_link(target):
        return None
    return target

def find_by_stem(base, name):
    """按主名（去扩展名、不分大小写）在目录顶层找，iterdir 比较不用 glob，
    名字里的 * ? [ ] 不会被当通配符。"""
    stem = Path(str(name or "")).stem.casefold()
    if not stem:
        return []
    try:
        return [f for f in Path(base).iterdir() if not is_link(f) and f.stem.casefold() == stem]
    except OSError:
        return []

def ensure_dir(path):
    Path(path).mkdir(parents=True, exist_ok=True)
    return Path(path)


DEFAULT_LOG = (Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "VoiceDesktopAssistant" / "操作日志.txt"
               if getattr(sys, "frozen", False) else Path(__file__).with_name("操作日志.txt"))


def append_brain_log(message, path=None):
    """大脑日志追加写入带时间戳，不再 write_text 覆盖掉上一条排查线索。
    写日志失败不拖垮任务本身。"""
    log_path = Path(path) if path else DEFAULT_LOG
    message = re.sub(r"(?i)(?:sk-|bearer\s+)[A-Za-z0-9._-]+", "[已隐藏]", str(message))
    message = message.replace("\r", " ").replace("\n", " ")
    try:
        log_path.parent.mkdir(exist_ok=True, parents=True)
        with log_path.open("a", encoding="utf-8", errors="replace") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
    except Exception:
        pass


DOWNLOAD_CATEGORIES = {
    "文档": {".pdf", ".docx", ".doc", ".xlsx", ".pptx", ".txt", ".md"},
    "图片": {".jpg", ".jpeg", ".png", ".gif", ".webp"},
    "视频": {".mp4", ".mov", ".mkv"},
    "压缩包": {".zip", ".rar", ".7z"},
    "安装包": {".exe", ".msi"},
}


def unique_path(path, taken=None, limit=1000):
    """重名自动编号不覆盖：a.pdf 已存在 -> a (1).pdf；taken 是本批已占用的目标。
    用 lexists（断链也算占用）；编号耗尽抛错，绝不返回已存在的路径。"""
    path = Path(path)
    taken = taken or set()
    if not os.path.lexists(path) and str(path) not in taken:
        return path
    for i in range(1, limit + 1):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not os.path.lexists(cand) and str(cand) not in taken:
            return cand
    raise RuntimeError(f"「{path.name}」同名文件太多（编号已用完），没法自动改名")

def plan_organize_downloads(downloads):
    """下载文件夹顶层文件按类型分类 -> [(源, 目标)]，只规划不动文件。
    子文件夹里的文件、认不出类型的文件都不动；目标重名提前编号。"""
    downloads = Path(downloads)
    plan, taken = [], set()
    if not downloads.is_dir():
        return plan
    for f in sorted(downloads.iterdir(), key=lambda p: p.name.lower()):
        if is_link(f) or not f.is_file():
            continue
        for cat, exts in DOWNLOAD_CATEGORIES.items():
            if f.suffix.lower() in exts:
                dst = unique_path(downloads / cat / f.name, taken)
                taken.add(str(dst))
                plan.append((f, dst))
                break
    return plan

def format_organize_preview(plan, limit=20):
    """预览清单：文件名 -> 分类/，太长只列前 limit 个并注明剩余数量。"""
    lines = [f"  {src.name} -> {dst.parent.name}/" for src, dst in plan[:limit]]
    if len(plan) > limit:
        lines.append(f"  ……还有 {len(plan) - limit} 个文件")
    return "\n".join(lines)

def execute_organize_plan(plan, log_path=None, should_stop=None):
    """按计划真移动：建分类子文件夹、逐个移动、每步追加操作日志。
    单个失败不拖垮整批；返回 (已移动列表, [(源, 错误)] 失败列表)。"""
    moved, failures = [], []
    for src, dst in plan:
        if should_stop and should_stop():
            break
        try:
            if (dst.parent.parent != src.parent or dst.parent.name not in DOWNLOAD_CATEGORIES
                    or is_link(src) or is_link(dst.parent) or not src.is_file()):
                raise ValueError("文件或分类目录已变化，跳过此项")
            dst.parent.mkdir(exist_ok=True)
            dst = unique_path(dst)  # 预览到确认之间目标被占了就再编号，仍不覆盖
            if should_stop and should_stop():
                break
            if os.name == "nt":
                src.rename(dst)  # Windows 目标存在时拒绝覆盖
            else:
                os.link(src, dst)
                src.unlink()
        except Exception as e:
            failures.append((src, str(e)))
            append_brain_log(f"整理下载失败：{src.name}（{e}）", path=log_path)
            continue
        moved.append((src, dst))
        append_brain_log(f"整理下载：{src.name} -> {dst.parent.name}/{dst.name}",
                         path=log_path)
    if moved:
        append_brain_log(f"整理下载完成，共移动 {len(moved)} 个文件。", path=log_path)
    return moved, failures


_PROTECTED_NAMES = {"voice-desktop-assistant", "prototype", "desktop", "documents", "downloads"}
def is_protected_name(name):
    return Path(str(name)).name.lower() in _PROTECTED_NAMES


def move_to_recycle_bin(path, platform=None):
    """把文件/文件夹移入回收站（SHFileOperationW + FOF_ALLOWUNDO），可恢复。
    返回 (成功, 说明)。非 Windows 或调用失败明确失败，绝不退回永久删除。"""
    platform = sys.platform if platform is None else platform
    if platform != "win32":
        return False, "当前系统不是 Windows，无法移入回收站，已取消删除（没有永久删除）"
    try:
        import ctypes
        from ctypes import wintypes
        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                        ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                        ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p),
                        ("lpszProgressTitle", wintypes.LPCWSTR)]
        shell32 = ctypes.windll.shell32
        shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
        shell32.SHFileOperationW.restype = ctypes.c_int
        FO_DELETE, FOF_ALLOWUNDO = 0x0003, 0x0040
        FOF_WANTNUKEWARNING = 0x4000  # Windows 无法回收时保留系统警告
        # pFrom 必须双空字符结尾
        from_buf = ctypes.create_unicode_buffer(str(path) + "\x00\x00")
        op = SHFILEOPSTRUCTW(None, FO_DELETE, ctypes.cast(from_buf, wintypes.LPCWSTR),
                             None, FOF_ALLOWUNDO | FOF_WANTNUKEWARNING,
                             False, None, None)
        rc = shell32.SHFileOperationW(ctypes.byref(op))
        if rc != 0:
            return False, f"移入回收站失败（错误码 {rc}），没有永久删除"
        if op.fAnyOperationsAborted:
            return False, "移入回收站被中止，没有永久删除"
        return True, "已移入回收站，可恢复"
    except Exception as e:
        return False, f"移入回收站失败（{e}），没有永久删除"

def file_version(path):
    """用于检查确认弹窗或搜图期间目标文件是否被替换。"""
    if is_link(path):
        raise ValueError("不修改链接或目录联接")
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def backup_document(path, expected):
    import shutil
    if file_version(path) != expected:
        raise RuntimeError("原文稿已变化，请重新确认")
    folder = path.parent / "助手备份"
    if is_link(folder):
        raise ValueError("备份目录不能是链接")
    folder.mkdir(exist_ok=True)
    backup = unique_path(folder / path.name)
    with path.open("rb") as source, backup.open("xb") as dest:
        shutil.copyfileobj(source, dest)
    if file_version(path) != expected:
        raise RuntimeError("备份期间原文稿发生变化")
    return backup


def commit_document(path, expected, save, stop):
    """同卷临时文件、备份、版本复查和原子替换。"""
    import tempfile
    from zipfile import ZipFile
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".assistant-") as tmp:
        output = Path(tmp) / path.name
        save(str(output))
        with ZipFile(output) as archive:
            if "ppt/presentation.xml" not in archive.namelist() or archive.testzip():
                raise ValueError("生成的 PPT 不完整")
        if stop.is_set():
            raise InterruptedError
        backup_document(path, expected)
        if stop.is_set():
            raise InterruptedError
        os.replace(output, path)
