"""Office COM 兼容层和文档模板。"""
from pathlib import Path
import time


class PresentationBusy(RuntimeError):
    """Office 可能已新建文稿，不能继续尝试 Add。"""


def wait_for_slides(pres, stop, notify, timeout=12):
    """WPS 在弹窗或初始化期间会拒绝访问 Slides。只重试读取，避免重复新建。"""
    start = time.monotonic()
    notified = False
    while not stop.is_set():
        try:
            return int(pres.Slides.Count)
        except Exception as exc:
            # pywin32 动态代理可能将 RPC_E_CALL_REJECTED 映射为 AttributeError。
            if not isinstance(exc, AttributeError) and getattr(exc, "hresult", None) not in (
                    -2147418111, -2147417846):
                raise
            elapsed = time.monotonic() - start
            if elapsed >= timeout:
                raise PresentationBusy("Office 仍未就绪，已停止重复新建。") from exc
            if elapsed >= 1 and not notified:
                notify("正在等待 Office 响应，请检查 WPS 或 PowerPoint 是否有弹窗。")
                notified = True
            stop.wait(min(0.25, timeout - elapsed))
    raise InterruptedError("已停止等待文稿")

def com_dispatch(client, prog):
    """动态分发优先：绕开 pywin32 gen_py 早期绑定缓存（WPS 劫持
    PowerPoint.Application 时缓存类型库与实际对象对不上会报怪错）。"""
    dynamic = getattr(client, "dynamic", None)
    if dynamic is not None:
        try:
            return dynamic.Dispatch(prog)
        except Exception:
            pass
    return client.Dispatch(prog)

def com_get_active(client, prog):
    dynamic = getattr(client, "dynamic", None)
    if dynamic is not None:
        try:
            return dynamic.GetActiveObject(prog)
        except Exception:
            pass
    return client.GetActiveObject(prog)

def com_count(collection):
    try:
        return int(collection.Count)
    except Exception:
        try:
            return len(collection)
        except Exception:
            return 0

def com_item(collection, index):
    """集合取元素：WPS/PowerPoint 有的认 coll(i)，有的只认 coll.Item(i)。"""
    errors = []
    for getter in (lambda: collection.Item(index), lambda: collection(index)):
        try:
            item = getter()
            if item is not None:
                return item
        except Exception as e:
            errors.append(str(e))
    raise RuntimeError(f"集合取第{index}项失败：{'；'.join(errors)[:200]}")

def com_custom_layout(pres, layout_no):
    """取 CustomLayout 对象（AddSlide 的正经参数）；取不到返回 None。
    路径差异：SlideMaster.CustomLayouts / Designs(1).SlideMaster.CustomLayouts。"""
    masters = []
    try: masters.append(pres.SlideMaster)
    except Exception: pass
    try: masters.append(com_item(pres.Designs, 1).SlideMaster)
    except Exception: pass
    for master in masters:
        try:
            layouts = master.CustomLayouts
            count = com_count(layouts)
            if count:
                return com_item(layouts, min(max(1, layout_no), count))
        except Exception:
            continue
    return None

def com_add_slide(pres, layout_no):
    """新建一页，多签名兼容。layout_no: 1=标题页 2=标题+正文（PpSlideLayout）。
    索引一律 Count+1（新建演示文稿在 WPS 里可能已自带 1 页，不能写死 i+1
    往中间插）。某签名抛错但页数已增加，说明其实建成了，取新页返回不重建。"""
    slides = pres.Slides
    before = com_count(slides)
    index = before + 1
    custom = com_custom_layout(pres, layout_no)
    attempts = [("Slides.Add(索引,版式枚举)", lambda: slides.Add(index, layout_no))]
    if custom is not None:
        attempts.append(("Slides.AddSlide(索引,CustomLayout)",
                         lambda: slides.AddSlide(index, custom)))
    attempts += [
        ("Slides.AddSlide(索引,版式枚举)", lambda: slides.AddSlide(index, layout_no)),
        ("Slides.Add(索引)", lambda: slides.Add(index)),
        ("Slides.AddSlide(索引)", lambda: slides.AddSlide(index)),
    ]
    if custom is not None:
        attempts.append(("Slides.Add(索引,CustomLayout)",
                         lambda: slides.Add(index, custom)))
    errors = []
    for name, attempt in attempts:
        try:
            slide = attempt()
            if slide is not None:
                return slide
            if com_count(slides) > before:
                return com_item(slides, index)
            errors.append(f"{name}: 返回空")
        except Exception as e:
            if com_count(slides) > before:
                return com_item(slides, index)  # 抛错但已建页，别再建一页重复的
            errors.append(f"{name}: {e}")
    raise RuntimeError("建页失败（" + "；".join(errors)[:300] + "）")

def _com_text_range(shape):
    try:
        if shape is not None and shape.HasTextFrame:
            return shape.TextFrame.TextRange
    except Exception:
        pass
    try:
        return shape.TextFrame.TextRange
    except Exception:
        return None

def _shape_key(shape):
    """WPS 会为同一个占位符创建多个 Python 代理，形状 ID 在同一页唯一。"""
    for field in ("Id", "Name"):
        try:
            value = getattr(shape, field)
            if isinstance(value, (int, str)) and value:
                return field, value
        except Exception:
            continue
    return "proxy", id(shape)


def com_set_slide_text(slide, title, body=None):
    """写标题/正文：Shapes.Title、Placeholders(1/2)、按序找文本框，依次兜底。
    写不进去不抛错（版式差异不该拖垮整份 PPT），返回 (标题写成, 正文写成)。"""
    title_done = False
    body_done = body is None
    shapes = slide.Shapes
    candidates = []
    try: candidates.append(shapes.Title)
    except Exception: pass
    for idx in (1, 2):
        try: candidates.append(com_item(shapes.Placeholders, idx))
        except Exception: pass
    text_shapes = []
    for i in range(1, com_count(shapes) + 1):
        try:
            shape = com_item(shapes, i)
            if _com_text_range(shape) is not None:
                text_shapes.append(shape)
        except Exception:
            continue
    candidates += text_shapes
    seen = set()
    for shape in candidates:
        key = _shape_key(shape)
        if shape is None or key in seen:
            continue
        seen.add(key)
        rng = _com_text_range(shape)
        if rng is None:
            continue
        try:
            if not title_done:
                rng.Text = title
                title_done = rng.Text.strip() == title.strip()
            elif not body_done:
                rng.Text = "\r".join(body.splitlines())
                body_done = rng.Text.split() == body.split()
            else:
                break
        except Exception:
            continue
    return title_done, body_done

def verify_presentation(path, expected):
    """从磁盘独立读取幻灯片，检查每一页的标题与正文是否分别保留。"""
    from pptx import Presentation
    prs = Presentation(str(path))
    if len(prs.slides) != len(expected):
        raise ValueError(f"期望 {len(expected)} 页，实际保存 {len(prs.slides)} 页")
    for number, (slide, (title, body)) in enumerate(zip(prs.slides, expected), 1):
        texts = [shape.text.split() for shape in slide.shapes if shape.has_text_frame]
        for role, value in (("标题", title), ("正文", body)):
            if value is None:
                continue
            if value.split() not in texts:
                raise ValueError(f"第 {number} 页{role}保存不完整，请检查文稿。")
            texts.remove(value.split())


def com_add_picture(slide, path, box):
    """插图多签名：LinkToFile/SaveWithDocument 的布尔在 WPS 要 MsoTriState
    （msoFalse=0 / msoTrue=-1），PowerPoint 认 Python True/False，都试一遍。"""
    left, top, width, height = box
    attempts = [
        lambda: slide.Shapes.AddPicture(path, False, True, left, top, width, -1),
        lambda: slide.Shapes.AddPicture(path, 0, -1, left, top, width, height),
        lambda: slide.Shapes.AddPicture(path, 0, -1, left, top, width),
        lambda: slide.Shapes.AddPicture(path, False, True, left, top),
    ]
    errors = []
    for attempt in attempts:
        try:
            pic = attempt()
            if pic is not None:
                return pic
        except Exception as e:
            errors.append(str(e))
    raise RuntimeError("插图失败：" + "；".join(errors)[:200])

def com_save_as(obj, out, file_format=None):
    """SaveAs 多签名：纯路径 / 带格式枚举（pptx=24，docx 默认=16）/ SaveAs2。"""
    attempts = [lambda: obj.SaveAs(str(out))]
    if file_format is not None:
        attempts.append(lambda: obj.SaveAs(str(out), file_format))
    attempts.append(lambda: obj.SaveAs2(str(out)))
    if file_format is not None:
        attempts.append(lambda: obj.SaveAs2(str(out), file_format))
    errors = []
    for attempt in attempts:
        try:
            attempt()
            return True
        except Exception as e:
            errors.append(str(e))
    raise RuntimeError("保存失败：" + "；".join(errors)[:200])

def com_close_pres(pres):
    """只自动关闭确认没有页面的文稿。无法读取页数时保留现场。"""
    if pres is None:
        return
    try:
        if pres.Slides.Count != 0:
            return
        pres.Saved = True
        pres.Close()
    except Exception:
        pass

def com_set_window_maximized(app):
    """窗口最大化多路径：Application.WindowState / ActiveWindow.WindowState，
    枚举 3=最大化（2 是最小化，别写反）。失败不抛错。"""
    for setter in (lambda: setattr(app, "WindowState", 3),
                   lambda: setattr(app.ActiveWindow, "WindowState", 3)):
        try:
            setter()
            return True
        except Exception:
            continue
    return False

def com_new_presentation(app):
    """新建演示文稿多签名：Presentations.Add() / Add(True=带窗口)。"""
    errors = []
    collection = app.Presentations
    before = com_count(collection)
    for attempt in (lambda: collection.Add(),
                    lambda: collection.Add(True),
                    lambda: collection.Add(WithWindow=True)):
        try:
            pres = attempt()
            if pres is not None:
                return pres
        except Exception as e:
            errors.append(str(e))
        if com_count(collection) > before:
            raise PresentationBusy("Office 已新建文稿但未返回对象，已停止重复新建。")
    raise RuntimeError("新建演示文稿失败：" + "；".join(errors)[:200])

def com_new_document(app):
    """新建 Word 文档多签名：Documents.Add() / Add(Visible=True)。"""
    errors = []
    for attempt in (lambda: app.Documents.Add(),
                    lambda: app.Documents.Add(Visible=True)):
        try:
            doc = attempt()
            if doc is not None:
                return doc
        except Exception as e:
            errors.append(str(e))
    raise RuntimeError("新建文档失败：" + "；".join(errors)[:200])

def com_select_slide(slide):
    try:
        slide.Select()
        return True
    except Exception:
        return False

def _minimal_ooxml(kind):
    """空白 PPT 使用标准母版，Excel 必须包含工作表和工作簿关系。"""
    import io, zipfile
    if kind == "pptx":
        from pptx import Presentation
        buffer = io.BytesIO()
        Presentation().save(buffer)
        return buffer.getvalue()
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
                 '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1" '
                 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></sheets></workbook>'),
    }
    ctype, main, xml = parts[kind]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        extra = ""
        if kind == "xlsx":
            extra = ('<Override PartName="/xl/worksheets/sheet1.xml" '
                     'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
            z.writestr("xl/worksheets/sheet1.xml",
                       '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       '<sheetData/></worksheet>')
            z.writestr("xl/_rels/workbook.xml.rels",
                       '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Id="rId1" Target="worksheets/sheet1.xml" '
                       'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet"/>'
                       '</Relationships>')
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   f'<Default Extension="xml" ContentType="application/xml"/>'
                   f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   f'<Override PartName="/{main}" ContentType="{ctype}"/>{extra}</Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="{main}"/>'
                   '</Relationships>')
        z.writestr(main, xml)
    return buf.getvalue()
