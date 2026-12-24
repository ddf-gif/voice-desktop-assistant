"""WPS 和文件生成共用的 16:9 版式。所有文字与图片仍可单独编辑。"""
from dataclasses import dataclass
import unicodedata

from .office import com_item

FONT = "Microsoft YaHei"


@dataclass(frozen=True)
class Theme:
    label: str
    ink: str
    paper: str
    accent: str
    tint: str


def slide_titles(topic):
    if any(word in topic for word in ("旅游", "旅行", "自由行", "自驾游", "游玩", "日游", "天游")):
        return [topic, "行程概览", "必去景点", "美食推荐", "住宿与交通", "预算与小贴士"]
    if any(word in topic for word in ("选品", "电商", "带货")):
        return [topic, "背景与问题", "市场与机会", "方案与选品", "数据与验证", "总结与下一步"]
    if any(word in topic for word in ("汇报", "运营", "复盘", "工作总结", "工作计划", "进度报告")):
        return [topic, "工作目标", "主要进展", "成果与验证", "问题与风险", "总结与下一步"]
    if any(word in topic for word in ("指南", "教程", "攻略", "入门")):
        return [topic, "使用场景", "准备工作", "操作步骤", "常见问题", "检查清单"]
    return [topic, "背景介绍", "核心内容", "重点分析", "案例分享", "总结与展望"]


def theme_for(slides):
    if "行程概览" in slides:
        return Theme("旅行手册", "103D3C", "FBF8F0", "EE855A", "DAE9DE")
    if "市场与机会" in slides or "工作目标" in slides:
        return Theme("业务汇报", "132942", "F7F9FC", "46B8D0", "DFEAF5")
    return Theme("主题分享", "292443", "FAF8F6", "F2A249", "E9E4F3")


def units(text):
    return sum(1 if unicodedata.east_asian_width(c) in ("W", "F") else .57 for c in text)


def picture_rect(width, height, cover=False):
    x, y, w, h = (462, 34, 466, 472) if cover else (512, 84, 408, 372)
    return (width*x/960, height*y/540, width*w/960, height*h/540)


def design(page, slides, index, body, illustrated):
    theme = theme_for(slides)
    cover = index == 0
    dark = cover or index == len(slides)-1
    bg, fg = (theme.ink, theme.paper) if dark else (theme.paper, theme.ink)
    faint = theme.tint if dark else theme.ink
    page.background(bg)
    if illustrated:
        page.rect((600 if cover else 636, 0, 360 if cover else 324, 540),
                  theme.accent if cover else theme.tint)
    page.rect((48, 43, 26, 5), theme.accent)
    page.label((85, 33, 180, 26), theme.label, 13, fg, True)
    page.label((48, 472, 90, 26), f"{index+1:02}  /  {len(slides):02}", 13, fg, True)
    if cover:
        width = 390 if illustrated else 850
        size = min(48, max(17, int(width * .96 / max(1, units(slides[0])))))
        if size < 31:
            size = min(40, max(14, int(1.8*width / max(1, units(slides[0])))))
        page.text(page.title, (46, 108, width, 174), size, fg, True)
        page.rect((48, 307, 64, 3), theme.accent)
        sections = slides[1:]
        agenda = "   /   ".join(sections)
        if units(agenda)*15 > width and len(sections) > 2:
            mid = (len(sections)+1)//2
            agenda = "   /   ".join(sections[:mid]) + "\n" + "   /   ".join(sections[mid:])
        page.label((48, 325, width, 90), agenda, 16, faint)
        return
    page.text(page.title, (46, 82, 446, 74), 36, fg, True)
    page.rect((48, 175, 42, 4), theme.accent)
    width = 445 if illustrated else 840
    points = (body or "").splitlines()
    size = min(21, max(15, int((width-10) / max([units(s) for s in points]+[1]))))
    gap = 26 if len(points) <= 3 else 14
    page.text(page.body, (48, 208, width, 245), size, fg, False, gap)
    topic = slides[0] if units(slides[0]) <= 25 else slides[0][:23] + "…"
    page.label((147, 472, 360, 26), topic, 12, faint)


def _bgr(color):
    return int.from_bytes(bytes.fromhex(color), "little")


class OfficePage:
    def __init__(self, slide, width, height, cover):
        self.slide = slide
        self.sx, self.sy = width / 960, height / 540
        self.title = slide.Shapes.Title
        if not cover:
            self.body = com_item(slide.Shapes.Placeholders, 2)

    def box(self, box):
        x, y, w, h = box
        return x*self.sx, y*self.sy, w*self.sx, h*self.sy

    def background(self, color):
        self.slide.FollowMasterBackground = 0
        fill = self.slide.Background.Fill
        fill.Solid()
        fill.ForeColor.RGB = _bgr(color)

    def rect(self, box, color):
        item = self.slide.Shapes.AddShape(1, *self.box(box))
        item.Line.Visible = 0
        item.Fill.Solid()
        item.Fill.ForeColor.RGB = _bgr(color)

    def label(self, box, value, size, color, bold=False):
        shape = self.slide.Shapes.AddTextbox(1, *self.box(box))
        shape.TextFrame.TextRange.Text = value
        self.text(shape, box, size, color, bold)

    def text(self, shape, box, size, color, bold, gap=0):
        frame = shape.TextFrame
        frame.AutoSize = 0
        frame.WordWrap = -1
        frame.MarginLeft = frame.MarginRight = frame.MarginTop = frame.MarginBottom = 0
        frame.VerticalAnchor = 1 if gap else 3
        shape.Left, shape.Top, shape.Width, shape.Height = self.box(box)
        text = frame.TextRange
        fmt = text.ParagraphFormat
        fmt.Alignment = 1
        fmt.Bullet.Visible = 0
        fmt.LineRuleBefore = fmt.LineRuleAfter = 0
        fmt.SpaceBefore = 0
        fmt.SpaceAfter = gap*self.sy
        font = text.Font
        font.Name = FONT
        font.NameFarEast = FONT
        font.Size = size*min(self.sx, self.sy)
        font.Bold = -1 if bold else 0
        font.Color.RGB = _bgr(color)


class FilePage:
    def __init__(self, slide, cover):
        self.slide = slide
        self.title = slide.shapes.title
        if not cover:
            self.body = slide.placeholders[1]

    @staticmethod
    def box(box):
        from pptx.util import Pt
        return tuple(Pt(v) for v in box)

    def background(self, color):
        from pptx.dml.color import RGBColor
        fill = self.slide.background.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor.from_string(color)

    def rect(self, box, color):
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        item = self.slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *self.box(box))
        item.line.fill.background()
        item.fill.solid()
        item.fill.fore_color.rgb = RGBColor.from_string(color)

    def label(self, box, value, size, color, bold=False):
        shape = self.slide.shapes.add_textbox(*self.box(box))
        shape.text = value
        self.text(shape, box, size, color, bold)

    def text(self, shape, box, size, color, bold, gap=0):
        from pptx.dml.color import RGBColor
        from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
        from pptx.oxml.xmlchemy import OxmlElement
        from pptx.util import Pt
        shape.left, shape.top, shape.width, shape.height = self.box(box)
        frame = shape.text_frame
        frame.auto_size = MSO_AUTO_SIZE.NONE
        frame.word_wrap = True
        frame.vertical_anchor = MSO_ANCHOR.TOP if gap else MSO_ANCHOR.MIDDLE
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        for p in frame.paragraphs:
            p.alignment = PP_ALIGN.LEFT
            p.space_before, p.space_after = Pt(0), Pt(gap)
            props = p._p.get_or_add_pPr()
            props.set("marL", "0")
            props.set("indent", "0")
            props.append(OxmlElement("a:buNone"))
            for run in p.runs:
                font = run.font
                font.size, font.bold, font.name = Pt(size), bold, FONT
                font.color.rgb = RGBColor.from_string(color)
                east = OxmlElement("a:ea")
                east.set("typeface", FONT)
                run._r.get_or_add_rPr().append(east)
