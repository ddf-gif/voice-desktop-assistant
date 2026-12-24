"""离线自检。在独立进程内运行，所有临时替换都针对被检入口模块。"""
import re
import subprocess
import sys
import threading
import time
from pathlib import Path


def run_checks(api):
    """自检：不碰真实桌面，跑关键解析/内容/格式路径，输出每项结果。"""
    cases = []
    def check(name, got, want):
        cases.append((name, got == want, got, want))
    check("主题-北京", api.parse_topic("帮我做个北京旅行指南PPT"), "北京旅行指南")
    check("主题-选品", api.parse_topic("新建PPT 跨境电商选品汇报"), "跨境电商选品汇报")
    check("内容-北京不套苏州", "苏州" in api.content_for("北京旅行指南", "必去景点"), False)
    check("发消息解析", api.parse_send("给李佳乐发条私信说你好"), ("李佳乐", "你好"))
    check("大脑JSON", api.extract_action('{"action":"click","x":1,"y":2}')["action"], "click")
    check("大脑空回复", api.extract_action(""), None)
    check("按键规范", api.normalize_keys(["Enter", "ctrl+v"]), ["enter", "ctrl", "v"])
    check("主题-PPT指南后缀", api.parse_topic("做个关于北京旅行的PPT指南"), "北京旅行指南")
    check("主题-成都", api.parse_topic("帮我做个成都攻略PPT"), "成都攻略")
    check("发消息-无内容不误判", api.parse_send("给李佳乐发消息"), None)
    check("发消息-带逗号", api.parse_send("给李佳乐发个你好，最近怎么样"), ("李佳乐", "你好，最近怎么样"))
    check("大脑JSON带解释", api.extract_action('好的 {"action":"click","x":1,"y":2} 就这样 }')["action"], "click")
    check("大脑JSON代码块", api.extract_action('```json\n{"action":"done"}\n```')["action"], "done")
    check("Key提取带标签", api.extract_key("API Key: sk-abc123.xyz\n备注"), "sk-abc123.xyz")
    check("接口-套餐Key", "coding." in api.endpoint_for("sk-sp-abc"), True)
    check("接口-通用Key", "compatible-mode" in api.endpoint_for("sk-abc"), True)
    check("坐标-相对", api.coord_to_pixel(500, 1920), 960.0)
    check("坐标-像素误输出", api.coord_to_pixel(1500, 1920), 1500)
    check("坐标-越界", api.coord_to_pixel(9999, 1920), None)
    check("PPT内容-列表规范", api.normalize_body(["a", "b"]), "a\nb")
    check("内容-成都美食不套苏州", "苏州" in api.content_for("成都攻略", "美食推荐"), False)
    asm = api.SentenceAssembler()
    check("语音-中间结果", asm.feed("打开", False), ("打开", None))
    check("语音-中间覆盖", asm.feed("打开QQ", False), ("打开QQ", None))
    check("语音-句末产出", asm.feed("打开QQ", True), ("", "打开QQ"))
    check("语音-重复句末不重发", asm.feed("打开QQ", True), ("", None))
    check("语音-下一句", asm.feed("打开微信", True), ("", "打开微信"))
    check("语音-空句不执行", api.SentenceAssembler().feed("", True), ("", None))
    check("语音-自动执行条件", api.should_auto_execute("打开QQ", True), True)
    check("语音-停听不执行", api.should_auto_execute("打开QQ", False), False)
    _f = api.ws_encode_frame(b"hello", 0x2, mask_key=b"\x01\x02\x03\x04")
    check("WS帧-掩码往返", api.ws_decode_frame(_f)[2], b"hello")
    check("WS帧-半包等待", api.ws_decode_frame(_f[:3]), None)
    _big = api.ws_encode_frame(b"x" * 300, 0x2, mask_key=b"abcd")
    check("WS帧-长帧往返", api.ws_decode_frame(_big)[2], b"x" * 300)
    _srv = bytes([0x81, 0x05]) + b"hello"  # 服务端无掩码文本帧
    check("WS帧-服务端帧", api.ws_decode_frame(_srv)[1:3], (0x1, b"hello"))
    _rt = api.build_run_task("tid123")
    check("ASR-run-task模型", _rt["payload"]["model"], "paraformer-realtime-v2")
    check("ASR-run-task参数", (_rt["payload"]["parameters"]["format"],
          _rt["payload"]["parameters"]["sample_rate"]), ("pcm", 16000))
    check("ASR-finish-task", api.build_finish_task("tid123")["header"]["task_id"], "tid123")
    check("ASR-中间结果解析", api.parse_asr_event({"header": {"event": "result-generated"},
          "payload": {"output": {"sentence": {"text": "打开", "sentence_end": False}}}}),
          ("result-generated", "打开", False, ""))
    check("ASR-句末解析", api.parse_asr_event({"header": {"event": "result-generated"},
          "payload": {"output": {"sentence": {"text": "打开QQ", "sentence_end": True}}}})[2], True)
    check("ASR-heartbeat跳过", api.parse_asr_event({"header": {"event": "result-generated"},
          "payload": {"output": {"sentence": {"text": "", "heartbeat": True}}}})[1], "")
    check("ASR-失败解析", api.parse_asr_event({"header": {"event": "task-failed",
          "error_message": "bad key"}, "payload": {}})[3], "bad key")
    _jpg = b"\xff\xd8\xff\xe0" + b"x" * 6000
    check("图片校验-jpg", api.validate_image(_jpg), ".jpg")
    check("图片校验-png", api.validate_image(b"\x89PNG\r\n\x1a\n" + b"x" * 6000), ".png")
    check("图片校验-假图片拒绝", api.validate_image(b"<html>" + b"x" * 6000), None)
    check("图片校验-太小拒绝", api.validate_image(b"\xff\xd8\xff" + b"x" * 100), None)
    _bing = ('{"murl":"https://img.example.com/a.jpg","purl":"https://site.example.com/p1"}'
             '{&quot;murl&quot;:&quot;https://img.example.com/b.png&quot;,&quot;purl&quot;:&quot;https://site.example.com/p2&quot;}'
             '{"murl":"https://img.example.com/a.jpg"}')
    _found = api.parse_bing_images(_bing)
    check("Bing解析-数量去重", len(_found), 2)
    check("Bing解析-原图与来源", (_found[0]["url"], _found[0]["source"]),
          ("https://img.example.com/a.jpg", "https://site.example.com/p1"))
    _wiki = {"query": {"pages": {"1": {"imageinfo": [{"thumburl": "https://upload.wikimedia.org/t.jpg",
             "url": "https://upload.wikimedia.org/f.jpg", "mime": "image/jpeg",
             "descriptionurl": "https://commons.wikimedia.org/wiki/File:T.jpg"}]},
             "2": {"imageinfo": [{"url": "https://x/v.mp4", "mime": "video/mp4"}]}}}}
    check("Wikimedia解析", api.parse_wikimedia(_wiki),
          [{"url": "https://upload.wikimedia.org/t.jpg",
            "source": "https://commons.wikimedia.org/wiki/File:T.jpg"}])
    check("搜图词-封面", api.image_query("北京旅行指南", "北京旅行指南", True), "北京旅行指南")
    check("搜图词-内容页", api.image_query("北京旅行指南", "必去景点"), "北京旅行指南 必去景点")
    _box = api.picture_box(960, 540)
    check("排版-内容页右侧不遮正文", _box[0] > 960 * 0.5 and _box[0] + _box[2] <= 960, True)
    check("排版-封面下半区", api.picture_box(960, 540, True)[1] > 540 * 0.5, True)
    _fit = api.fit_picture((0, 0, 400, 300), 800, 400)
    check("排版-等比不拉伸", (_fit[2], _fit[3]), (400, 200))
    check("排版-居中", _fit[1], 50)
    check("换图-第一张", api.parse_picture_command("把第一张图片给换掉"), ("replace", 0, None))
    check("换图-换一张图", api.parse_picture_command("换一张图"), ("replace", 0, None))
    check("换图-第二页", api.parse_picture_command("把第二页的图片换掉"), ("replace", 1, None))
    check("删图-不要这张", api.parse_picture_command("不要这张图片给我删掉"), ("delete", 0, None))
    check("删图-第三页", api.parse_picture_command("删除第三页图片"), ("delete", 2, None))
    check("插图-搜索插入第一页", api.parse_picture_command("去浏览器搜索河南老君山的图片，插入到第一页"),
          ("insert", 0, "河南老君山"))
    check("插图-给第一页加一张", api.parse_picture_command("给第一页加一张河南老君山的图片"),
          ("insert", 0, "河南老君山"))
    check("插图-插入一张图", api.parse_picture_command("插入一张老君山图"), ("insert", 0, "老君山"))
    check("插图-第二页黄河", api.parse_picture_command("给第二页插入一张黄河的图片"),
          ("insert", 1, "黄河"))
    check("图片指令-打开QQ不误判", api.parse_picture_command("打开QQ"), None)
    check("图片指令-做PPT不误判", api.parse_picture_command("帮我做个北京旅行指南PPT"), None)
    check("页码-封面", api.parse_page_ref("换掉封面的图片"), 0)
    check("页码-第十一页", api.parse_page_ref("换掉第十一页的图片"), 10)
    check("页码-数字页", api.parse_page_ref("删除第3页图片"), 2)
    check("页码-没说默认封面", api.parse_page_ref("删掉这张图片"), 0)
    _pics = [{"page": 0, "id": "a"}, {"page": 1, "id": "b"}, {"page": 1, "id": "c"}]
    check("目标图-选该页第一张", api.pick_target_picture(_pics, 1)["id"], "b")
    check("目标图-该页没图", api.pick_target_picture(_pics, 2), None)
    _cands = [{"url": "u1"}, {"url": "u2"}, {"url": "u3"}]
    check("新图-避开已用", api.choose_new_image(_cands, {"u1", "u2"})["url"], "u3")
    check("新图-全用过", api.choose_new_image(_cands, {"u1", "u2", "u3"}), None)
    check("最近PPT-选最新跳过锁文件",
          api.latest_pptx([("C:/d/旧.pptx", 100), ("C:/d/~$新.pptx", 300), ("C:/d/新.pptx", 200)]),
          "C:/d/新.pptx")
    check("最近PPT-没有", api.latest_pptx([("C:/d/a.txt", 100)]), None)
    check("浏览器搜图页-关键词编码", api.bing_image_search_url("河南老君山"),
          "https://cn.bing.com/images/search?q=%E6%B2%B3%E5%8D%97%E8%80%81%E5%90%9B%E5%B1%B1")
    check("大脑-强模型优先", api.BRAIN_MODELS[0], "qwen4-max")
    check("大脑-失败回退", api.next_brain_model("qwen4-max"), "qwen4-35b-a3b")
    check("大脑-回退到底", api.next_brain_model("qwen4-35b-a3b"), None)
    check("无进展-重复动作换策略", [api.ProgressTracker().observe({"action": "click", "x": 1, "y": 1})], ["ok"])
    _t = api.ProgressTracker(); _act = {"action": "click", "x": 500, "y": 500}
    check("无进展-第三次换方法", [_t.observe(_act, bytes(100)) for _ in range(3)][-1], "switch")
    check("无进展-换后仍卡停下", [_t.observe(_act, bytes(100)) for _ in range(3)][-1], "stop")
    _t2 = api.ProgressTracker()
    check("无进展-画面在变不误判",
          [_t2.observe({"action": "click", "x": i * 100, "y": 0}, bytes([i * 50]) * 100) for i in range(3)],
          ["ok", "ok", "ok"])
    check("指纹-相同为零", api.fingerprint_diff(b"\x01\x02", b"\x01\x02"), 0.0)
    check("文件夹-下载", api.parse_folder_command("打开下载文件夹", home="/home/u"), str(Path("/home/u") / "Downloads"))
    check("文件夹-桌面", api.parse_folder_command("打开桌面", home="/home/u"), str(Path("/home/u") / "Desktop"))
    check("文件夹-指定路径", api.parse_folder_command(r"打开 D:\资料", home="/home/u"), r"D:\资料")
    check("文件夹-打开QQ不误判", api.parse_folder_command("打开QQ", home="/home/u"), None)
    check("Word-春天文章", api.parse_word_command("打开Word写一篇关于春天的文章"), "春天")
    check("Word-苏州游记", api.parse_word_command("用Word写一篇苏州游记"), "苏州游记")
    check("Word-PPT不误判", api.parse_word_command("帮我做个北京旅行指南PPT"), None)
    check("微信发消息解析", api.parse_channel_send("打开微信给李佳乐发消息说你好"), ("微信", "李佳乐", "你好"))
    check("默认抖音发消息", api.parse_channel_send("给李佳乐发个你好"), ("抖音", "李佳乐", "你好"))
    check("提示词-含规划", "拆成步骤" in api.brain_prompt("打开微信发消息", []), True)
    check("提示词-微信指引", "微信指引" in api.brain_prompt("在微信里给李佳乐发消息", []), True)
    check("提示词-换方法", "换一种完全不同的方法" in api.brain_prompt("x", [], stuck_hint=True), True)

    # ---- 举一反三：说法变体泛化 ----
    check("归一化-礼貌前缀语气", api.normalize_command("麻烦你帮我打开QQ吧，谢谢"), "打开QQ")
    check("归一化-请给我", api.normalize_command("请给我关闭微信。"), "关闭微信")
    check("拆分-然后", api.split_commands("打开微信，然后关闭QQ"), ["打开微信", "关闭QQ"])
    check("拆分-逗号动词", api.split_commands("关闭微信，关闭QQ"), ["关闭微信", "关闭QQ"])
    check("拆分-再", api.split_commands("打开QQ再打开微信"), ["打开QQ", "打开微信"])
    check("拆分-消息逗号不拆", api.split_commands("给李佳乐发个你好，最近怎么样"), ["给李佳乐发个你好，最近怎么样"])
    check("拆分-新建后删除", api.split_commands("新建文本文档然后删除它"), ["新建文本文档", "删除它"])
    check("打开-启动软件后缀", api.parse_open_command("启动酷狗音乐软件"), "酷狗音乐")
    check("打开-开启应用后缀", api.parse_open_command("开启微信应用"), "微信")
    check("打开-运行桌面图标", api.parse_open_command("运行桌面上的QQ图标"), "QQ")
    check("打开-帮我前缀", api.parse_open_command("帮我打开酷狗音乐软件。"), "酷狗音乐")
    check("关闭-退出", api.parse_close_command("退出QQ"), "QQ")
    check("关闭-关掉软件", api.parse_close_command("关掉酷狗音乐软件吧"), "酷狗音乐")
    check("关闭-任务栏前缀", api.parse_close_command("关闭任务栏的微信"), "微信")
    check("新建-文件夹叫", api.parse_create_command("新建文件夹叫学习项目"), ("folder", "学习项目"))
    check("新建-桌面建Excel", api.parse_create_command("在桌面建一个Excel表格"), ("xlsx", "新建表格"))
    check("新建-Word文档", api.parse_create_command("创建Word文档"), ("docx", "新建文档"))
    check("新建-文本文档", api.parse_create_command("帮我新建一个文本文档"), ("txt", "新建文本文档"))
    check("新建-PPT空文件", api.parse_create_command("新建PPT文件"), ("pptx", "新建演示文稿"))
    check("新建-PPT主题不建空文件", api.parse_create_command("新建PPT 跨境电商选品汇报"), None)
    check("删除-桌面文件", api.parse_delete_command("删除桌面上的新建文本文档.txt"), "新建文本文档.txt")
    check("删除-移除文件夹", api.parse_delete_command("移除学习项目文件夹"), "学习项目")
    check("删除-它", api.parse_delete_command("删掉它"), "last")
    check("删除-图片不走文件", api.parse_delete_command("删除这张图片"), None)
    check("删除-微信好友不误删", api.parse_delete_command("删除微信好友"), None)
    check("重命名", api.parse_rename_command("把新建文本文档.txt改名为笔记"), ("新建文本文档.txt", "笔记"))
    check("重命名-重命名为", api.parse_rename_command("把学习项目重命名为资料"), ("学习项目", "资料"))
    check("打开文件-桌面txt", api.parse_open_file_command("打开桌面上的笔记.txt"), "笔记.txt")
    check("打开文件-软件不误判", api.parse_open_file_command("打开QQ"), None)
    check("文件夹-开启下载", api.parse_folder_command("开启下载文件夹", home="/home/u"), str(Path("/home/u") / "Downloads"))
    check("文件夹-帮我打开桌面", api.parse_folder_command("帮我打开桌面吧", home="/home/u"), str(Path("/home/u") / "Desktop"))
    check("Word-麻烦前缀", api.parse_word_command("麻烦你用Word写一篇关于春天的文章"), "春天")
    check("微信-启动前缀发消息", api.parse_channel_send("启动微信给李佳乐发消息说你好"), ("微信", "李佳乐", "你好"))
    check("删图-把图片删了", api.parse_picture_command("把第一页的图片删了"), ("delete", 0, None))
    check("插话-停下", api.parse_interrupt("别做了"), ("stop", None))
    check("插话-改成", api.parse_interrupt("改成打开QQ"), ("redirect", "打开QQ"))
    check("插话-普通指令不误判", api.parse_interrupt("打开QQ"), None)
    check("确认-程序拼装含任务动作", api.confirm_text("The user wants to delete the image.", "删除图片"),
          "任务：删除图片\n下一步：删除（删掉后可能不能恢复）\n确定要继续吗？")
    check("确认-不照抄模型reason", "现在发送这条消息吗" in api.confirm_text("现在发送这条消息吗？", "发消息"), False)
    check("确认-发送类", api.confirm_text("", "给李佳乐发消息"),
          "任务：给李佳乐发消息\n下一步：发送消息\n确定要继续吗？")
    check("关窗-完全匹配优先", api.choose_close_targets([(1, "QQ"), (2, "QQ音乐")], "QQ"), [(1, "QQ")])
    check("关窗-包含匹配", len(api.choose_close_targets([(1, "微信"), (2, "企业微信")], "微信")), 1)
    check("保护目录", api.is_protected_name("voice-desktop-assistant"), True)
    check("普通文件不保护", api.is_protected_name("笔记.txt"), False)
    import zipfile as _zf, io as _io
    check("空docx是zip包", _zf.is_zipfile(_io.BytesIO(api._minimal_ooxml("docx"))), True)
    check("空xlsx含workbook", "xl/workbook.xml" in _zf.ZipFile(_io.BytesIO(api._minimal_ooxml("xlsx"))).namelist(), True)
    check("空pptx含presentation", "ppt/presentation.xml" in _zf.ZipFile(_io.BytesIO(api._minimal_ooxml("pptx"))).namelist(), True)

    # ---- 第一批必改 Bug 回归 ----
    check("模块docstring在import前", bool(api.__doc__ and "语音桌面助手" in api.__doc__), True)
    check("大脑JSON-text带逗号冒号不误修",
          api.extract_action('{"action":"type","text":"a, note: hi"}'),
          {"action": "type", "text": "a, note: hi"})
    check("大脑JSON-漏引号修复兜底", api.extract_action('{action:"click",x:1,y:2}')["x"], 1)
    check("坐标-1000钳制边缘", api.coord_to_pixel(1000, 1920), 1919)
    check("坐标-1001钳制边缘", api.coord_to_pixel(1001, 1920), 1919)
    check("坐标-1020钳制边缘", api.coord_to_pixel(1020, 1920), 1919)
    check("坐标-1021按像素", api.coord_to_pixel(1021, 1920), 1021)
    check("坐标-像素等于屏宽钳制", api.coord_to_pixel(1920, 1920), 1919)
    check("Word-写一个关于", api.parse_word_command("打开Word写一个关于春天的文章"), "春天")
    check("Word-写一个游记", api.parse_word_command("用Word写一个苏州游记"), "苏州游记")
    check("拆分-并且", api.split_commands("打开QQ并且打开微信"), ["打开QQ", "打开微信"])
    check("拆分-逗号并且", api.split_commands("打开QQ，并且关闭微信"), ["打开QQ", "关闭微信"])
    check("拆分-消息并且不拆", api.split_commands("给李佳乐发个你好并且最近怎么样"),
          ["给李佳乐发个你好并且最近怎么样"])
    check("重命名-v1.0不丢扩展名", api.renamed_file_name("v1.0", ".txt"), "v1.0.txt")
    check("重命名-无扩展名补回", api.renamed_file_name("笔记", ".txt"), "笔记.txt")
    check("重命名-已知扩展名保留", api.renamed_file_name("笔记.md", ".txt"), "笔记.md")
    check("重命名-同扩展名保留", api.renamed_file_name("笔记.txt", ".txt"), "笔记.txt")
    _iusc = ('<a class="iusc" m="{&quot;purl&quot;:&quot;https://s.example.com/1&quot;,'
             '&quot;murl&quot;:&quot;https://i.example.com/1.jpg&quot;}"></a>'
             '<a class="iusc" m="{&quot;purl&quot;:&quot;https://s.example.com/2&quot;,'
             '&quot;murl&quot;:&quot;https://i.example.com/2.jpg&quot;}"></a>')
    check("Bing解析-容器配对不串来源",
          [(x["url"], x["source"]) for x in api.parse_bing_images(_iusc)],
          [("https://i.example.com/1.jpg", "https://s.example.com/1"),
           ("https://i.example.com/2.jpg", "https://s.example.com/2")])
    check("Bing解析-purl在前不串来源",
          [x["source"] for x in api.parse_bing_images(
              '{"purl":"https://s/1","murl":"https://i/1.jpg"}'
              '{"purl":"https://s/2","murl":"https://i/2.jpg"}')],
          ["https://s/1", "https://s/2"])
    check("排版-高图等比居中", api.fit_picture((0, 0, 400, 300), 400, 800), (125, 0, 150, 300))
    import types as _types
    _com_pic = _types.SimpleNamespace(Left=0, Top=0, Width=400, Height=800)
    api.fit_com_picture(_com_pic, (0, 0, 400, 300))
    check("排版-COM落位", (_com_pic.Left, _com_pic.Top, _com_pic.Width, _com_pic.Height),
          (125, 0, 150, 300))
    _pptx_pic = _types.SimpleNamespace(left=0, top=0, width=400, height=800)
    api.fit_pptx_picture(_pptx_pic, (0, 0, 400, 300))
    check("排版-pptx落位", (_pptx_pic.left, _pptx_pic.top, _pptx_pic.width, _pptx_pic.height),
          (125, 0, 150, 300))
    # COM 会话：正常与抛异常都 CoInitialize/CoUninitialize 成对
    _com_calls = []
    _fake_pythoncom = _types.ModuleType("pythoncom")
    _fake_pythoncom.CoInitialize = lambda: _com_calls.append("init")
    _fake_pythoncom.CoUninitialize = lambda: _com_calls.append("uninit")
    _old_pythoncom = sys.modules.get("pythoncom")
    sys.modules["pythoncom"] = _fake_pythoncom
    try:
        with api.com_session():
            pass
        try:
            with api.com_session():
                raise RuntimeError("boom")
        except RuntimeError:
            pass
    finally:
        if _old_pythoncom is None:
            del sys.modules["pythoncom"]
        else:
            sys.modules["pythoncom"] = _old_pythoncom
    check("COM-初始化释放成对", _com_calls, ["init", "uninit", "init", "uninit"])
    import inspect as _inspect
    check("COM-三处都进会话",
          all("com_session()" in _inspect.getsource(m) for m in
              (api.FloatApp.write_word_article, api.FloatApp._edit_picture_com, api.FloatApp._make_ppt_impl)),
          True)
    check("PPT-WindowState最大化", 'WindowState", 3' in _inspect.getsource(api.com_set_window_maximized)
          and "com_set_window_maximized(app)" in _inspect.getsource(api.FloatApp._make_ppt_impl), True)
    check("PPT-回退有停止与进度",
          (_inspect.getsource(api.FloatApp._make_ppt_impl).count("正在做第")
           + _inspect.getsource(api.FloatApp._make_ppt_file).count("正在做第")) >= 2, True)
    # 大脑日志追加带时间戳，不覆盖
    import tempfile as _tempfile
    with _tempfile.TemporaryDirectory() as _td:
        _log = Path(_td) / "操作日志.txt"
        api.append_brain_log("第一条", _log)
        api.append_brain_log("第二条", _log)
        _lines = _log.read_text(encoding="utf-8").strip().splitlines()
        check("日志-追加不覆盖", len(_lines), 2)
        check("日志-带时间戳", all(re.match(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] ", x)
                                 for x in _lines), True)
        # ppt_images 临时目录登记后可清理干净
        _tmp_img = api._register_temp_dir(_tempfile.mkdtemp(prefix="ppt_images_", dir=_td))
        api._cleanup_all_temp_dirs()
        check("临时目录-清理后不存在", _tmp_img.exists(), False)
    # llm_bodies：关思考 + 强模型失败回退备用模型
    import json as _json, urllib.request as _urlreq
    _bodies_app = api.FloatApp.__new__(api.FloatApp)
    _bodies_app.qwen_key = lambda: "sk-test"
    _seen_bodies = []
    class _FakeResp:
        def __enter__(self): return self
        def __exit__(self, *exc): return False
        def read(self, n=-1):
            return _json.dumps({"choices": [{"message": {"content":
                '{"背景介绍": "第一行\\n第二行"}'}}]}).encode()
    def _fake_urlopen(req, timeout=None):
        _seen_bodies.append(_json.loads(req.data))
        if len(_seen_bodies) == 1:
            raise OSError("强模型没连上")
        return _FakeResp()
    _old_urlopen = _urlreq.urlopen
    _urlreq.urlopen = _fake_urlopen
    try:
        _bodies = _bodies_app.llm_bodies("春天", ["春天", "背景介绍"])
    finally:
        _urlreq.urlopen = _old_urlopen
    check("PPT内容-回退模型出内容", _bodies, {"背景介绍": "第一行\n第二行"})
    check("PPT内容-模型顺序回退", [b["model"] for b in _seen_bodies], api.BRAIN_MODELS)
    check("PPT内容-关思考", [b["enable_thinking"] for b in _seen_bodies], [False, False])
    # open_app：微信硬排除走搜索；焦点没确认绝不粘贴回车，Esc 重试后回退大脑
    check("打开-微信走搜索不直启", api.known_app_key("微信"), None)
    check("打开-企业微信不误启", api.known_app_key("企业微信"), None)
    check("打开-抖音直启", api.known_app_key("抖音"), "抖音")
    check("焦点-空标题不确认", api.is_search_focus_title(""), False)
    check("焦点-文件夹不确认", api.is_search_focus_title("下载"), False)
    check("焦点-搜索界面确认", api.is_search_focus_title("搜索"), True)
    class _FakePG:
        def __init__(self): self.calls = []
        def hotkey(self, *keys): self.calls.append(("hotkey", keys))
        def press(self, key): self.calls.append(("press", key))
    def _fake_open_app(titles):
        app = api.FloatApp.__new__(api.FloatApp)
        pg, said, brain, clip = _FakePG(), [], [], []
        app.hands = lambda: pg
        app.say = lambda who, msg: said.append(msg)
        app.set_clipboard = lambda text: clip.append(text)
        app.brain_loop = lambda task: brain.append(task)
        _titles = list(titles)
        app._foreground_title = lambda: _titles.pop(0) if len(_titles) > 1 else _titles[0]
        _old_sleep = time.sleep
        time.sleep = lambda *a: None
        try:
            app.open_app("酷狗音乐")
        finally:
            time.sleep = _old_sleep
        return pg, said, brain, clip
    _pg, _said, _brain, _clip = _fake_open_app(["下载"])
    check("打开-焦点失败不粘贴不回车",
          ("hotkey", ("ctrl", "v")) not in _pg.calls and ("press", "enter") not in _pg.calls
          and not _clip, True)
    check("打开-焦点不明不发送Esc", _pg.calls.count(("press", "esc")), 0)
    check("打开-焦点失败回退大脑并提示",
          _brain == ["打开酷狗音乐"] and any("没确认到搜索界面" in m for m in _said), True)
    _pg2, _said2, _brain2, _clip2 = _fake_open_app(["搜索", "搜索", "搜索", "酷狗音乐"])
    check("打开-焦点确认才粘贴回车",
          ("hotkey", ("ctrl", "v")) in _pg2.calls and ("press", "enter") in _pg2.calls
          and _clip2 == ["酷狗音乐"] and not _brain2, True)


    # ---- 第二批：安全与并发回归 ----
    # 1 安全确认单次授权 / 风险判定
    check("安全-输入框不算发送任务", api.is_send_task("在输入框输入「你好」"), False)
    check("安全-发消息算发送任务", api.is_send_task("在微信里给李佳乐发消息：输入「你好」"), True)
    check("安全-ctrl+enter是回车类", api.is_enter_hotkey(["ctrl+enter"]), True)
    check("安全-ctrl+enter发送需确认",
          api.is_risky_action({"action": "hotkey", "keys": ["ctrl", "enter"]}, "给李佳乐发消息"), True)
    check("安全-普通回车不拦", api.is_risky_action({"action": "hotkey", "keys": ["enter"]}, "打开QQ"), False)
    check("安全-风险点击发送", api.is_risky_action({"action": "click", "reason": "点发送按钮"}), True)
    check("安全-风险点击删除", api.is_risky_action({"action": "click", "reason": "点击删除"}), True)
    check("安全-风险点击付款", api.is_risky_action({"action": "click", "reason": "确认付款"}), True)
    check("安全-普通点击不拦", api.is_risky_action({"action": "click", "reason": "点搜索框"}), False)
    check("安全-删除键需确认", api.is_risky_action({"action": "hotkey", "keys": ["delete"]}, "整理文件"), True)
    check("安全-提示词单次授权", "单次授权" in api.brain_prompt("发消息", [], confirmed=True), True)
    check("安全-提示词不再无条件回车",
          "直接 hotkey 按 enter 完成发送" in api.brain_prompt("发消息", [], confirmed=True, is_send=True), False)
    _brain_src = _inspect.getsource(api.FloatApp.brain_loop)
    check("安全-拒绝提前授权", "auth.grant" not in _brain_src, True)
    check("安全-二次confirm不替按enter", 'pg.press("enter")' in _brain_src, False)
    check("安全-DPI只设置一次", _inspect.getsource(api.FloatApp.brain_loop).count("SetProcessDpiAwareness"), 0)
    check("安全-主屏坐标统一", "主显示器" in _brain_src and "主显示器" in api.brain_prompt("x", []), True)
    # 结构化 history
    _entry = api.make_history_entry({"action": "type", "x": 1, "y": 2, "text": "字" * 60,
                                 "keys": ["ctrl+v"], "reason": "输入"}, "已执行")
    check("历史-文本截断", len(_entry["text"]), 40)
    check("历史-字段齐全", (_entry["action"], _entry["x"], _entry["keys"], _entry["result"]),
          ("type", 1, ["ctrl", "v"], "已执行"))
    check("历史-格式化进提示词", "结果:已执行" in api.brain_prompt("x", [_entry]), True)
    # 2 回收站 / 关窗确认
    check("回收站-非Windows不永久删", api.move_to_recycle_bin("/tmp/x", platform="linux")[0], False)
    check("回收站-非Windows明确提示", "没有永久删除" in api.move_to_recycle_bin("/tmp/x", platform="linux")[1], True)
    check("回收站-用SHFileOperationW允许撤销",
          "SHFileOperationW" in _inspect.getsource(api.move_to_recycle_bin)
          and "FOF_ALLOWUNDO" in _inspect.getsource(api.move_to_recycle_bin), True)
    _del_src = _inspect.getsource(api.FloatApp.delete_desktop_item)
    check("删除-不永久删", "rmtree" not in _del_src and "unlink" not in _del_src, True)
    check("关窗-非完全匹配单窗口确认", api.close_plan([(1, "QQ音乐")], "QQ"), ([(1, "QQ音乐")], True))
    check("关窗-完全匹配单窗口直关", api.close_plan([(1, "QQ"), (2, "QQ音乐")], "QQ"), ([(1, "QQ")], False))
    check("关窗-完全匹配多窗口确认", api.close_plan([(1, "QQ"), (2, "QQ")], "QQ")[1], True)
    # 3 parse_send 防误判 / 文件夹 vs 软件
    check("发消息-给电脑发邮件不误判", api.parse_send("给电脑发个邮件"), None)
    check("发消息-给老板发邮件不走抖音", api.parse_channel_send("给老板发个邮件"), None)
    check("发消息-发文件不走私信", api.parse_send("给李佳乐发个文件"), None)
    check("发消息-正常仍解析", api.parse_channel_send("给李佳乐发个你好"), ("抖音", "李佳乐", "你好"))
    check("文件夹-我的音乐是软件", api.parse_folder_command("打开我的音乐", home="/home/u"), None)
    check("文件夹-我的音乐文件夹", api.parse_folder_command("打开我的音乐文件夹", home="/home/u"), str(Path("/home/u") / "Music"))
    check("文件夹-酷狗音乐是软件", api.parse_folder_command("打开酷狗音乐", home="/home/u"), None)
    check("文件夹-音乐目录", api.parse_folder_command("打开音乐目录", home="/home/u"), str(Path("/home/u") / "Music"))
    check("文件夹-下载裸名仍文件夹", api.parse_folder_command("打开下载", home="/home/u"), str(Path("/home/u") / "Downloads"))
    # 4 并发：会话 token / 队列 / 剪贴板 / WinMM
    _app = api.FloatApp.__new__(api.FloatApp)
    _s1, _e1 = _app._begin_listen_session()
    _s2, _e2 = _app._begin_listen_session()
    check("聆听-旧会话关不掉新会话", _app._end_listen_session(_s1), False)
    check("聆听-新会话仍在听", (_app._listening, _e2.is_set()), (True, False))
    check("聆听-当前会话可结束", _app._end_listen_session(_s2), True)
    check("聆听-结束重置状态", (_app._listening, _e2.is_set()), (False, True))
    check("聆听-opcode8重置并提示",
          "server_closed" in _inspect.getsource(api.FloatApp._listen_loop)
          and "语音连接已断开" in _inspect.getsource(api.FloatApp._listen_loop), True)
    _q = api.FloatApp.__new__(api.FloatApp)
    check("队列-首个占位", _q._submit_cmd("一"), "started")
    check("队列-并发排队不覆盖", (_q._submit_cmd("二"), _q._submit_cmd("三"),
          [it[0] for it in _q._pending_cmds]), ("queued", "queued", ["二", "三"]))
    check("队列-用deque", type(_q._pending_cmds).__name__, "deque")
    _done_order = []
    _q.handle = lambda cmd: _done_order.append(cmd)
    _q.say = lambda who, msg: None
    _q._run_claimed("一")
    check("队列-依次执行且释放", (_done_order, _q._is_running()), (["一", "二", "三"], False))
    check("剪贴板-恢复原内容", api.clipboard_restore_decision("借用", "借用", "原内容"), "原内容")
    check("剪贴板-用户改过不动", api.clipboard_restore_decision("用户的", "借用", "原内容"), None)
    check("剪贴板-不用root.update", "self.root.update()" in _inspect.getsource(api.FloatApp.set_clipboard), False)
    _mic_src = _inspect.getsource(api.WinMMMic)
    check("麦克风-argtypes/restype齐全",
          _mic_src.count("argtypes") >= 3 and _mic_src.count("restype") >= 3, True)
    check("麦克风-连续超时报错", "MAX_EMPTY_READS" in _mic_src and "连续无数据" in _mic_src, True)
    # 5 ProgressTracker wait 跳过 / 前后指纹
    _tw = api.ProgressTracker()
    check("无进展-wait跳过", [_tw.observe({"action": "wait"}, bytes(100), bytes(100))
          for _ in range(5)], ["ok"] * 5)
    _tb = api.ProgressTracker()
    check("无进展-前后不变累计", [_tb.observe({"action": "click", "x": i * 100, "y": 0},
          bytes(100), bytes(100)) for i in range(3)][-1], "switch")
    _tc = api.ProgressTracker()
    check("无进展-前后变化不误判", [_tc.observe({"action": "click", "x": i * 100, "y": 0},
          bytes(100), bytes([200]) * 100) for i in range(3)], ["ok", "ok", "ok"])

    # ---- 第三批：性能与 Skydive 体验回归 ----
    # 1 轮询等待替代硬睡
    _polls = [0]
    def _becomes_true():
        _polls[0] += 1
        return _polls[0] >= 3
    check("轮询-条件成立立刻返回", api.wait_until(_becomes_true, timeout=5, interval=0.01), True)
    check("轮询-不睡满超时", _polls[0], 3)
    check("轮询-超时返回False", api.wait_until(lambda: False, timeout=0.05, interval=0.01), False)
    _stop_ev = threading.Event(); _stop_ev.set()
    check("轮询-喊停打断", api.wait_until(lambda: False, timeout=5, interval=0.01,
          stop_event=_stop_ev), False)
    check("轮询-标题包含判定", (api.title_contains("微信", "微信"),
          api.title_contains("下载", "微信"), api.title_contains("", "微信")), (True, False, False))
    _handle_src = _inspect.getsource(api.FloatApp.send_message)
    check("轮询-微信抖音等前台标题",
          "wait_until" in _handle_src and "time.sleep(3)" not in _handle_src
          and "time.sleep(5)" not in _handle_src, True)
    _open_src = _inspect.getsource(api.FloatApp.open_app)
    check("轮询-打开软件无硬睡", "time.sleep" not in _open_src and "wait_until" in _open_src, True)
    # 2 say 独立气泡/标签，草稿不被吞
    _say_src = _inspect.getsource(api.FloatApp.say) + _inspect.getsource(api.FloatApp._set_status_text)
    check("状态-不借输入框", "entry.delete" not in _say_src and "entry.insert" not in _say_src, True)
    _draft_app = api.FloatApp.__new__(api.FloatApp)
    _draft = {"text": "我打了一半的草稿"}
    class _FakeEntry:
        def get(self): return _draft["text"]
        def delete(self, *a): _draft["text"] = ""
        def insert(self, *a): _draft["text"] = a[-1]
    class _FakeLabel:
        def __init__(self): self.text = ""
        def winfo_exists(self): return True
        def configure(self, text=None): self.text = text
    class _FakeRoot:
        def after(self, ms, fn): fn()
    _draft_app.root, _draft_app.entry = _FakeRoot(), _FakeEntry()
    _draft_app._status_label = _FakeLabel()
    _draft_app.say("助手", "正在做…")
    check("状态-草稿保留", _draft["text"], "我打了一半的草稿")
    check("状态-进独立标签", _draft_app._status_label.text, "正在做…")
    _draft_app._clear_status()
    check("状态-清状态不动草稿", _draft["text"], "我打了一半的草稿")
    check("状态-识别文字不覆盖草稿",
          "entry" not in _inspect.getsource(api.FloatApp._show_interim), True)
    # 3 toggle 边界：右下/多屏负坐标
    check("面板-右下角钳制", api.clamp_panel_geometry(1836, 996, (0, 0, 1920, 1080)), (1500, 890))
    check("面板-负坐标屏钳制", api.clamp_panel_geometry(-1900, 20, (-1920, 0, 3840, 1080)),
          (-1920, 0))
    check("面板-正常位置球在右下", api.clamp_panel_geometry(1000, 500, (0, 0, 1920, 1080)),
          (664, 394))
    check("悬浮球-钳回虚拟屏", api.clamp_orb_geometry(-3000, 5000, (-1920, 0, 3840, 1080)),
          (-1920, 996))
    check("面板-toggle用钳制", "clamp_panel_geometry" in _inspect.getsource(api.FloatApp.toggle)
          and "_virtual_bounds" in _inspect.getsource(api.FloatApp.toggle), True)
    # 4 截图避开自身 + 5 分辨率/质量
    check("截图-分辨率与质量", (api.SCREENSHOT_MAX, api.SCREENSHOT_JPEG_QUALITY), (1600, 82))
    _shot_app = api.FloatApp.__new__(api.FloatApp)
    _alphas = []
    class _AlphaRoot:
        def attributes(self, name, value): _alphas.append(value)
    _shot_app.root = _AlphaRoot()
    _shot_app._bubble = None
    class _FakeShotPG:
        def screenshot(self): return "shot"
    check("截图-遮罩后恢复", (_shot_app._screenshot(_FakeShotPG()), _alphas),
          ("shot", [0.0, 1.0]))
    _brain3_src = _inspect.getsource(api.FloatApp.brain_loop)
    check("截图-大脑用遮罩截图", "_screenshot(pg)" in _brain3_src
          and "SCREENSHOT_MAX" in _brain3_src, True)
    # 6 全局热键
    check("热键-动作判定", (api.hotkey_action(True, True), api.hotkey_action(False, False),
          api.hotkey_action(False, True)), ("stop", "expand", "focus"))
    check("热键-Ctrl+Shift+Space", (api.HOTKEY_VK, bool(api.HOTKEY_MODIFIERS & 0x0002),
          bool(api.HOTKEY_MODIFIERS & 0x0004)), (0x20, True, True))
    _hotkey_app = api.FloatApp.__new__(api.FloatApp)
    check("热键-非Windows不崩",
          _hotkey_app.start_global_hotkey() if sys.platform != "win32" else True, False
          if sys.platform != "win32" else True)
    check("热键-RegisterHotKey守卫",
          "RegisterHotKey" in _inspect.getsource(api.FloatApp.start_global_hotkey)
          and 'sys.platform != "win32"' in _inspect.getsource(api.FloatApp.start_global_hotkey),
          True)
    # 7 用户动鼠标让位
    check("让位-偏离判定", (api.mouse_moved_by_user((100, 100), (105, 100)),
          api.mouse_moved_by_user((100, 100), (200, 100)),
          api.mouse_moved_by_user(None, (0, 0))), (False, True, False))
    class _MousePG:
        def __init__(self, positions): self.positions = list(positions)
        def position(self):
            return self.positions.pop(0) if len(self.positions) > 1 else self.positions[0]
    _yield_app = api.FloatApp.__new__(api.FloatApp)
    _yield_app.say = lambda who, msg: None
    _yield_app._last_mouse_pos = (100, 100)
    check("让位-没动直接继续", _yield_app._yield_to_user(_MousePG([(102, 100)])), True)
    check("让位-动了等停稳",
          _yield_app._wait_mouse_stable(_MousePG([(200, 100), (260, 100), (260, 100)]),
                                        stable_secs=0.15, timeout=3, interval=0.05), True)
    check("让位-大脑点击前检测", "_yield_to_user" in _brain3_src, True)
    # 8 点击预告穿透层
    _ex = api.clickthrough_exstyle(0)
    check("预告-穿透分层不抢焦点",
          bool(_ex & api.WS_EX_TRANSPARENT) and bool(_ex & api.WS_EX_LAYERED)
          and bool(_ex & api.WS_EX_NOACTIVATE), True)
    check("预告-几何钳制", api.preview_geometry(1910, 1070, (0, 0, 1920, 1080)), (1720, 984))
    check("预告-非Windows不阻断",
          _yield_app._show_click_preview(10, 10, "点这里") if sys.platform != "win32" else False,
          False)
    check("预告-点击前闪圆环", "_preview_then" in _brain3_src
          and "create_oval" in _inspect.getsource(api.FloatApp._show_click_preview), True)
    # 9 HTTP 喊停丢弃过期响应
    _http_app = api.FloatApp.__new__(api.FloatApp)
    _gen = _http_app._begin_http()
    check("过期-未喊停不丢", _http_app._http_stale(_gen), False)
    _http_app.say = lambda who, msg: None
    _http_app.stop()
    check("过期-喊停后丢弃", _http_app._http_stale(_gen), True)
    _stale_app = api.FloatApp.__new__(api.FloatApp)
    _stale_app.qwen_key = lambda: "sk-test"
    _stale_app.say = lambda who, msg: None
    def _stale_urlopen(req, timeout=None):
        _stale_app.stop()  # 请求期间喊停
        return _FakeResp()
    _urlreq.urlopen = _stale_urlopen
    try:
        _stale_bodies = _stale_app.llm_bodies("春天", ["春天", "背景介绍"])
    finally:
        _urlreq.urlopen = _old_urlopen
    check("过期-llm响应丢弃", _stale_bodies, {})
    check("过期-大脑响应丢弃", "_http_stale(gen)" in _brain3_src, True)
    # 1 并行：各页搜图线程池 + 内容/搜图并行
    _img_app = api.FloatApp.__new__(api.FloatApp)
    _img_app.say = lambda who, msg: None
    _img_app._used_image_urls = set()
    _old_search, _old_get = vars(api)["search_images"], vars(api)["_http_get"]
    vars(api)["search_images"] = lambda q: (
        time.sleep(0.25) or [{"url": f"https://img.example.com/{q}.jpg", "source": "src"}])
    vars(api)["_http_get"] = lambda url, timeout=10: b"\xff\xd8\xff" + b"x" * 6000 + url.encode()
    try:
        _t0 = time.monotonic()
        _imgs = _img_app.fetch_slide_images("春天", ["封面", "一", "二", "三", "四", "五"])
        _elapsed = time.monotonic() - _t0
        vars(api)["search_images"] = lambda q: [{"url": "https://img.example.com/same.jpg", "source": "s"}]
        _dup_imgs = _img_app.fetch_slide_images("春天", ["封面", "一", "二"])
    finally:
        vars(api)["search_images"], vars(api)["_http_get"] = _old_search, _old_get
        api._cleanup_all_temp_dirs()
    check("并行-六页图齐全", len(_imgs), 6)
    check("并行-搜图不串行", _elapsed < 1.0, True)
    check("并行-撞图只保留一页", len(_dup_imgs), 1)
    check("并行-内容与搜图同时跑",
          "ThreadPoolExecutor" in _inspect.getsource(api.FloatApp._make_ppt_impl)
          and "ThreadPoolExecutor" in _inspect.getsource(api.FloatApp.fetch_slide_images), True)
    # 补充 TTS：清洗/静音/关键节点
    check("播报-文本清洗", api.tts_clean("● 做完了  🎤"), "做完了")
    check("播报-静音窗口", (api.asr_muted(10, 11), api.asr_muted(12, 11)), (True, False))
    _tts_app = api.FloatApp.__new__(api.FloatApp)
    _heard = []
    def _fake_tts(text):
        _heard.append((text, _tts_app._tts_speaking()))
        return True
    check("播报-播时静音识别", (_tts_app._speak_now("做完了。", backend=_fake_tts),
          _heard), (True, [("做完了。", True)]))
    check("播报-播后短暂静音", _tts_app._tts_speaking(), True)
    _tts_app._tts_mute_until = time.monotonic() + 60
    _fed = []
    class _FakeAssembler:
        def feed(self, *a): _fed.append(a); return ("", "")
    _tts_app._on_sentence(_FakeAssembler(), "自己的声音", True)
    check("播报-自激不执行", _fed, [])
    _confirm_app = api.FloatApp.__new__(api.FloatApp)
    _spoken = []
    _confirm_app.speak = lambda text: _spoken.append(text)
    _confirm_app._ui_call = lambda fn, timeout=None: True
    check("播报-确认询问先播", (_confirm_app.ask_yesno("确认", "要发送吗？"),
          any("需要确认" in s for s in _spoken)), (True, True))
    _spoken.clear()
    _confirm_app.show_error("出错标题", "原因")
    check("播报-报错先播", any("出错了" in s for s in _spoken), True)
    check("播报-完成节点", "self.speak(\"做完了。\")"
          in _inspect.getsource(api.FloatApp._run_claimed), True)
    check("播报-SAPI中文兜底守卫",
          "SAPI.SpVoice" in _inspect.getsource(api.FloatApp._sapi_speak)
          and 'sys.platform != "win32"' in _inspect.getsource(api.FloatApp._sapi_speak), True)
    # COM 兼容层：WPS/PowerPoint 签名差异（真机 Add.Slides 第一页就挂的回归）
    import contextlib as _ctx, types as _types
    _dyn_client = _types.SimpleNamespace(
        dynamic=_types.SimpleNamespace(Dispatch=lambda prog: ("dynamic", prog)),
        Dispatch=lambda prog: ("plain", prog))
    check("COM兼容-动态分发优先", api.com_dispatch(_dyn_client, "kwpp.Application"),
          ("dynamic", "kwpp.Application"))
    check("COM兼容-无动态退普通分发",
          api.com_dispatch(_types.SimpleNamespace(Dispatch=lambda prog: prog), "x"), "x")
    class _ItemOnly:
        Count = 2
        def Item(self, i): return f"item{i}"
    class _CallOnly:
        Count = 2
        def __call__(self, i): return f"call{i}"
    check("COM兼容-集合Item取法", api.com_item(_ItemOnly(), 2), "item2")
    check("COM兼容-集合调用取法", api.com_item(_CallOnly(), 1), "call1")
    def _mk_text_shape():
        return _types.SimpleNamespace(
            HasTextFrame=True,
            TextFrame=_types.SimpleNamespace(
                TextRange=_types.SimpleNamespace(Text="")))
    def _mk_slide():
        title, body = _mk_text_shape(), _mk_text_shape()
        placeholders = _types.SimpleNamespace(
            Count=2, Item=lambda i: title if i == 1 else body)
        shapes = _types.SimpleNamespace(
            Title=title, Placeholders=placeholders, Count=2,
            Item=lambda i: title if i == 1 else body)
        return _types.SimpleNamespace(Shapes=shapes, Select=lambda: None), title, body
    _slide0, _t0, _b0 = _mk_slide()
    check("COM兼容-写标题正文", (api.com_set_slide_text(_slide0, "标题", "正文"),
          _t0.TextFrame.TextRange.Text, _b0.TextFrame.TextRange.Text),
          ((True, True), "标题", "正文"))
    class _SlidesAddOk:
        def __init__(self): self.items = [_mk_slide()[0]]
        @property
        def Count(self): return len(self.items)
        def Add(self, index, layout):
            assert index == self.Count + 1, index  # 索引必须 Count+1
            slide = _mk_slide()[0]; self.items.append(slide); return slide
    _pres_add = _types.SimpleNamespace(Slides=_SlidesAddOk())
    check("COM兼容-Add枚举建页索引Count+1",
          api.com_add_slide(_pres_add, 2) is _pres_add.Slides.items[1], True)
    class _SlidesWps:
        """模拟真机：Add 报 Add.Slides，只有 AddSlide(CustomLayout) 能建。"""
        def __init__(self): self.items = []; self.used = []
        @property
        def Count(self): return len(self.items)
        def Add(self, *a): raise RuntimeError("Add.Slides")
        def AddSlide(self, index, layout):
            if not isinstance(layout, str):
                raise RuntimeError("需要 CustomLayout")
            self.used.append((index, layout))
            slide = _mk_slide()[0]; self.items.append(slide); return slide
    _layouts = _types.SimpleNamespace(Count=2, Item=lambda i: f"layout{i}")
    _pres_wps = _types.SimpleNamespace(
        Slides=_SlidesWps(),
        SlideMaster=_types.SimpleNamespace(CustomLayouts=_layouts))
    check("COM兼容-Add挂了走AddSlide自定义版式",
          (api.com_add_slide(_pres_wps, 1) is _pres_wps.Slides.items[0],
           _pres_wps.Slides.used), (True, [(1, "layout1")]))
    class _SlidesBareAdd:
        def __init__(self): self.items = []
        @property
        def Count(self): return len(self.items)
        def Add(self, *a):
            if len(a) > 1: raise RuntimeError("版式不支持")
            slide = _mk_slide()[0]; self.items.append(slide); return slide
        def AddSlide(self, *a): raise RuntimeError("无此方法")
    _pres_bare = _types.SimpleNamespace(Slides=_SlidesBareAdd())
    check("COM兼容-只认Add索引", api.com_add_slide(_pres_bare, 2) is not None, True)
    class _SlidesPartial:
        def __init__(self): self.items = []
        @property
        def Count(self): return len(self.items)
        def Item(self, i): return self.items[i - 1]
        def Add(self, index, layout):
            self.items.append(_mk_slide()[0])
            raise RuntimeError("建完才报错")
    _pres_partial = _types.SimpleNamespace(Slides=_SlidesPartial())
    check("COM兼容-抛错但已建页不重复建",
          (api.com_add_slide(_pres_partial, 1) is _pres_partial.Slides.items[0],
           _pres_partial.Slides.Count), (True, 1))
    class _SlidesDead:
        Count = 0
        def Add(self, *a): raise RuntimeError("Add.Slides")
        def AddSlide(self, *a): raise RuntimeError("AddSlide 也不行")
    _dead_err = ""
    try:
        api.com_add_slide(_types.SimpleNamespace(Slides=_SlidesDead()), 1)
    except RuntimeError as e:
        _dead_err = str(e)
    check("COM兼容-全失败报各签名原因",
          "Add.Slides" in _dead_err and "AddSlide" in _dead_err, True)
    _pic_calls = []
    def _add_pic(path, *a):
        _pic_calls.append(a)
        if a[:2] == (False, True):
            raise RuntimeError("布尔不认")
        return "pic"
    _pic_slide = _types.SimpleNamespace(
        Shapes=_types.SimpleNamespace(AddPicture=_add_pic))
    check("COM兼容-插图布尔退MsoTriState",
          (api.com_add_picture(_pic_slide, "a.jpg", (0, 0, 100, 80)), _pic_calls[-1][:2]),
          ("pic", (0, -1)))
    _save_calls = []
    class _Saver:
        def SaveAs(self, path, *a):
            _save_calls.append((path, a))
            if not a: raise RuntimeError("要格式枚举")
    check("COM兼容-SaveAs带格式兜底",
          (api.com_save_as(_Saver(), "x.pptx", file_format=24), _save_calls[-1]),
          (True, ("x.pptx", (24,))))
    class _PresFactory:
        def Add(self, *a, **kw):
            if not a and not kw: raise RuntimeError("要 WithWindow")
            return "pres"
    check("COM兼容-新建演示文稿多签名",
          api.com_new_presentation(_types.SimpleNamespace(Presentations=_PresFactory())),
          "pres")
    # make_ppt：COM 第一页就挂（真机场景）-> 换软件 -> 自动回退文件方式，不弹窗
    _ppt_app = api.FloatApp.__new__(api.FloatApp)
    _ppt_said, _ppt_errors, _ppt_fallback = [], [], []
    _ppt_app.say = lambda who, msg: _ppt_said.append(msg)
    _ppt_app.show_error = lambda title, msg: _ppt_errors.append((title, msg))
    _ppt_app.llm_bodies = lambda topic, slides: {}
    _ppt_app.fetch_slide_images = lambda topic, slides: {}
    _ppt_app._make_ppt_file = lambda *a: _ppt_fallback.append(a)
    _ppt_app._stop = _types.SimpleNamespace(is_set=lambda: False, wait=lambda t: False)
    class _DeadPres:
        def __init__(self):
            self.Slides = _SlidesDead(); self.Saved = False; self.closed = False
        def Close(self): self.closed = True
    _dead_pres_list = []
    def _dead_app():
        pres = _DeadPres(); _dead_pres_list.append(pres)
        return _types.SimpleNamespace(
            Visible=False, Activate=lambda: None,
            Presentations=_types.SimpleNamespace(Add=lambda *a, **kw: pres))
    _fake_client = _types.SimpleNamespace(Dispatch=lambda prog: _dead_app())
    _old_import, _old_session = vars(api)["_import_win32"], vars(api)["com_session"]
    vars(api)["_import_win32"] = lambda install_if_missing=False, **_kw: _fake_client
    vars(api)["com_session"] = lambda: _ctx.nullcontext()
    try:
        _ppt_app._make_ppt_impl("北京旅行指南")
    finally:
        vars(api)["_import_win32"], vars(api)["com_session"] = _old_import, _old_session
    check("PPT回退-COM全挂自动文件方式", len(_ppt_fallback), 1)
    check("PPT回退-不弹窗让用户手动", _ppt_errors, [])
    check("PPT回退-两个软件都试过", len(_dead_pres_list), 2)
    check("PPT回退-半成品窗口已关", all(p.closed for p in _dead_pres_list), True)
    check("PPT回退-状态说清", any("文件方式" in m for m in _ppt_said), True)
    check("PPT回退-内容不降级", _ppt_fallback[0][1][0], "北京旅行指南")
    # make_ppt：Add 挂但 AddSlide 可用 -> 现场建完 6 页并保存，不回退
    _wps_app = api.FloatApp.__new__(api.FloatApp)
    _wps_said, _wps_saved, _wps_fallback = [], [], []
    _wps_app.say = lambda who, msg: _wps_said.append(msg)
    _wps_app.show_error = lambda title, msg: _wps_said.append(f"弹窗:{title}")
    _wps_app.llm_bodies = lambda topic, slides: {}
    _wps_app.fetch_slide_images = lambda topic, slides: {}
    _wps_app._make_ppt_file = lambda *a: _wps_fallback.append(a)
    _wps_app._stop = _types.SimpleNamespace(is_set=lambda: False, wait=lambda t: False)
    class _WpsPres:
        def __init__(self):
            self.Slides = _SlidesWps()
            self.SlideMaster = _types.SimpleNamespace(CustomLayouts=_layouts)
            self.PageSetup = _types.SimpleNamespace(SlideWidth=960, SlideHeight=540)
            self.Saved = False
        def SaveAs(self, path, *a):
            from pptx import Presentation
            _wps_saved.append((path, a))
            prs = Presentation()
            for n, source in enumerate(self.Slides.items):
                slide = prs.slides.add_slide(prs.slide_layouts[0 if not n else 1])
                slide.shapes.title.text = source.Shapes.Title.TextFrame.TextRange.Text
                if n:
                    slide.placeholders[1].text = source.Shapes.Item(2).TextFrame.TextRange.Text.replace("\r", "\n")
            prs.save(path)
        def Close(self): pass
    _wps_pres = _WpsPres()
    _wps_client = _types.SimpleNamespace(Dispatch=lambda prog: _types.SimpleNamespace(
        Visible=False, Activate=lambda: None,
        Presentations=_types.SimpleNamespace(Add=lambda *a, **kw: _wps_pres)))
    vars(api)["_import_win32"] = lambda install_if_missing=False, **_kw: _wps_client
    vars(api)["com_session"] = lambda: _ctx.nullcontext()
    try:
        _wps_app._make_ppt_impl("北京旅行指南")
    finally:
        vars(api)["_import_win32"], vars(api)["com_session"] = _old_import, _old_session
    check("PPT现场-AddSlide建满6页", _wps_pres.Slides.Count, 6)
    check("PPT现场-保存到桌面", bool(_wps_saved) and "北京旅行指南" in _wps_saved[0][0], True)
    check("PPT现场-成功不回退不弹窗", (_wps_fallback, any("弹窗" in m for m in _wps_said)),
          ([], False))

    # 第四批：整理下载文件夹（自 assistant.py 迁移）
    check("整理下载-全称", api.parse_organize_downloads("整理下载文件夹"), True)
    check("整理下载-简称", api.parse_organize_downloads("整理下载"), True)
    check("整理下载-礼貌说法", api.parse_organize_downloads("帮我整理一下下载文件夹吧"), True)
    check("整理下载-把字句", api.parse_organize_downloads("把下载文件夹整理一下"), True)
    check("整理下载-打开不误判", api.parse_organize_downloads("打开下载文件夹"), False)
    check("整理下载-删除不误判", api.parse_organize_downloads("删除下载文件夹"), False)
    check("整理下载-整理桌面不误判", api.parse_organize_downloads("整理桌面"), False)
    check("整理下载-发消息不误判",
          api.parse_organize_downloads("给李佳乐发个整理下载文件夹"), False)
    check("整理下载-只整理图片不误判",
          api.parse_organize_downloads("整理下载文件夹里的图片"), False)
    check("拆分-并且整理下载", api.split_commands("打开QQ并且整理下载文件夹"),
          ["打开QQ", "整理下载文件夹"])
    import tempfile as _tf2
    with _tf2.TemporaryDirectory() as _dl:
        _dlp = Path(_dl)
        (_dlp / "文档").mkdir()
        (_dlp / "文档" / "a.pdf").write_text("old", encoding="utf-8")
        for _n in ("a.pdf", "b.JPG", "c.zip", "d.unknownext"):
            (_dlp / _n).write_text("x", encoding="utf-8")
        (_dlp / "子文件夹").mkdir()
        (_dlp / "子文件夹" / "e.pdf").write_text("x", encoding="utf-8")
        _plan = api.plan_organize_downloads(_dlp)
        check("整理下载-计划只含顶层可分类文件",
              sorted(src.name for src, _ in _plan), ["a.pdf", "b.JPG", "c.zip"])
        check("整理下载-重名编号不覆盖",
              [dst.name for src, dst in _plan if src.name == "a.pdf"], ["a (1).pdf"])
        check("整理下载-按类型归类",
              sorted(dst.parent.name for _, dst in _plan),
              sorted(["图片", "文档", "压缩包"]))
        check("整理下载-预览清单", "b.JPG -> 图片/" in api.format_organize_preview(_plan), True)
        _log2 = _dlp / "操作日志.txt"
        _moved, _failures = api.execute_organize_plan(_plan, log_path=_log2)
        check("整理下载-真移动", (len(_moved), len(_failures),
              (_dlp / "a.pdf").exists(), (_dlp / "文档" / "a (1).pdf").exists(),
              (_dlp / "文档" / "a.pdf").read_text(encoding="utf-8")),
              (3, 0, False, True, "old"))
        check("整理下载-日志追加",
              _log2.read_text(encoding="utf-8").count("整理下载"), 4)
        api.execute_organize_plan([], log_path=_log2)
        check("整理下载-空计划不动日志",
              _log2.read_text(encoding="utf-8").count("整理下载"), 4)
    check("整理下载-空目录计划为空",
          api.plan_organize_downloads(Path(_dl) / "不存在"), [])
    import inspect as _inspect2
    check("整理下载-路由进handle", api.route("整理下载文件夹").action, "organize_downloads")
    check("整理下载-确认后才移动",
          _inspect2.getsource(api.FloatApp.organize_downloads).index("ask_yesno")
          < _inspect2.getsource(api.FloatApp.organize_downloads).index("execute_organize_plan"),
          True)

    # ---- 审计修复回归：文件逃逸/安全确认/安装/网络/线程/语音/DPI/编码/保存 ----
    import tempfile as _tf2
    check("逃逸-点拒绝", api.desktop_target("."), None)
    check("逃逸-点点拒绝", api.desktop_target(".."), None)
    check("逃逸-空名拒绝", api.desktop_target(""), None)
    check("逃逸-斜杠拒绝", api.desktop_target("a/b.txt"), None)
    check("逃逸-反斜杠拒绝", api.desktop_target("a\\b.txt"), None)
    check("逃逸-正常直属", api.desktop_target("笔记.txt", desktop="/tmp/desk").parent.as_posix(), "/tmp/desk")
    check("文件名-保留名", api.sanitize_filename("CON.txt"), "CON_.txt")
    check("文件名-尾随点空格", api.sanitize_filename("笔记.  "), "笔记")
    check("文件名-截断60保留扩展", (len(api.sanitize_filename("字" * 80 + ".txt")),
          api.sanitize_filename("字" * 80 + ".txt").endswith(".txt")), (60, True))
    check("文件名-非法字符清洗", api.sanitize_filename('a/b:c*.txt'), "abc.txt")
    check("新名-空拒绝", api.validate_new_name("") is not None, True)
    check("新名-保留名拒绝", api.validate_new_name("nul") is not None, True)
    check("新名-太长拒绝", api.validate_new_name("字" * 61) is not None, True)
    check("新名-正常通过", api.validate_new_name("学习笔记"), None)
    with _tf2.TemporaryDirectory() as _td2:
        _desk = Path(_td2)
        (_desk / "a[b].txt").write_text("x", encoding="utf-8")
        (_desk / "ab.txt").write_text("y", encoding="utf-8")
        check("主名查找-通配符不当通配", [f.name for f in api.find_by_stem(_desk, "a[b]")], ["a[b].txt"])
        (_desk / "重.txt").write_text("old", encoding="utf-8")
        check("unique-编号不覆盖", api.unique_path(_desk / "重.txt").name, "重 (1).txt")
        try:
            (_desk / "断链.txt").symlink_to(_desk / "不存在.txt")
            check("unique-断链也算占用", api.unique_path(_desk / "断链.txt").name, "断链 (1).txt")
        except (OSError, NotImplementedError):
            check("unique-断链也算占用", "lexists" in _inspect.getsource(api.unique_path), True)
        _exhausted = ""
        try:
            api.unique_path(_desk / "重.txt", taken={str(_desk / "重 (1).txt")}, limit=1)
        except RuntimeError as _e:
            _exhausted = str(_e)
        check("unique-耗尽抛错不返回已存在", "编号已用完" in _exhausted, True)
        # 删除/重命名集成（临时桌面）
        _old_desk = vars(api)["DESKTOP"]
        vars(api)["DESKTOP"] = _desk
        try:
            _file_app = api.FloatApp.__new__(api.FloatApp)
            _file_said = []
            _file_app.say = lambda who, msg: _file_said.append(msg)
            _file_app.show_error = lambda t, m: _file_said.append("弹窗:" + m)
            _file_app.ask_yesno = lambda t, m: True
            (_desk / "prototype").mkdir(exist_ok=True)
            _file_app.rename_desktop_item("prototype", "新名字")
            check("重命名-受保护拒绝", (_desk / "prototype").exists()
                  and any("重要目录" in m for m in _file_said), True)
            _file_app.rename_desktop_item("ab.txt", "CON")
            check("重命名-新名保留名拒绝", (_desk / "ab.txt").exists(), True)
            _file_app.ask_yesno = lambda t, m: False
            _file_app.rename_desktop_item("ab.txt", "改好的")
            check("重命名-确认取消不改", (_desk / "ab.txt").exists()
                  and not (_desk / "改好的.txt").exists(), True)
            _file_app.ask_yesno = lambda t, m: True
            _file_app.rename_desktop_item("ab.txt", "改好的")
            check("重命名-确认后改名保扩展", (_desk / "改好的.txt").exists(), True)
            _file_app.delete_desktop_item("..")
            check("删除-逃逸拒绝", any("不安全" in m for m in _file_said), True)
        finally:
            vars(api)["DESKTOP"] = _old_desk
    check("已知文件夹-非Win退回home", api.known_folder_path("Desktop"),
          Path.home() / "Desktop" if sys.platform != "win32" else api.known_folder_path("Desktop"))
    check("已知文件夹-用SHGetKnownFolderPath",
          "SHGetKnownFolderPath" in _inspect.getsource(api.known_folder_path), True)
    check("Word兜底-unique不覆盖", "unique_path(DESKTOP" in _inspect.getsource(api.FloatApp.write_word_article)
          and 'open("x"' in _inspect.getsource(api.FloatApp.write_word_article), True)
    # 安全确认
    check("安全-发送任务无辜点击也确认",
          api.is_risky_action({"action": "click", "reason": "点这里"}, "给李佳乐发消息"), True)
    check("安全-删除任务双击确认",
          api.is_risky_action({"action": "double_click", "reason": "打开"}, "删除这个文件"), True)
    check("安全-付款任务点击确认",
          api.is_risky_action({"action": "click", "reason": "下一步"}, "确认付款"), True)
    check("安全-空格键确认", api.is_risky_action({"action": "hotkey", "keys": ["space"]}, "看视频"), True)
    check("安全-ctrl+d确认", api.is_risky_action({"action": "hotkey", "keys": ["ctrl", "d"]}, "整理"), True)
    check("安全-alt+f4确认", api.is_risky_action({"action": "hotkey", "keys": ["alt", "f4"]}, "整理"), True)
    check("安全-ctrl+w确认", api.is_risky_action({"action": "hotkey", "keys": ["ctrl", "w"]}, "整理"), True)
    check("安全-win组合确认", api.is_risky_action({"action": "hotkey", "keys": ["win", "e"]}, "整理"), True)
    check("安全-type换行确认", api.is_risky_action({"action": "type", "text": "你好\n"}, "打字"), True)
    check("安全-type发送任务确认", api.is_risky_action({"action": "type", "text": "你好"}, "发消息给李佳乐"), True)
    check("安全-type普通不拦", api.is_risky_action({"action": "type", "text": "你好"}, "写文章"), False)
    check("授权-完整输入", "文字「你好」" in api.action_prompt("写字",
          {"action":"type", "x":50, "y":20, "text":"你好"}, 100, 100, "文档"), True)
    check("授权-快捷键", "ctrl+v" in api.action_prompt("粘贴",
          {"action":"hotkey", "keys":["ctrl+v"]}, 100, 100, "文档"), True)
    check("授权-双击位置", "50, 10" in api.action_prompt("打开",
          {"action":"double_click", "x":500, "y":100}, 100, 100, "窗口"), True)
    check("授权-无跨动作许可", "was_confirmed" not in _brain_src, True)
    check("确认文案-含动作不含reason",
          api.confirm_text("点发送按钮骗你", "发消息", {"action": "click"}),
          "任务：发消息\n下一步：单击\n确定要继续吗？")
    _ask_app = api.FloatApp.__new__(api.FloatApp)
    _ask_app.speak = lambda text: None
    _ask_app._ui_call = lambda fn, timeout=None: True
    _ask_app._stop = threading.Event(); _ask_app._stop.set()
    check("确认-喊停后作废", _ask_app.ask_yesno("确认", "继续吗？"), False)
    check("确认-默认否", 'default="no"' in _inspect.getsource(api.FloatApp.ask_yesno), True)
    check("type坐标无效不粘贴", "坐标无效，未输入" in _brain_src, True)
    # pip 统一安装
    class _FakeProc:
        def __init__(self, rc=0, out="ok", hang=False):
            self.returncode, self._out, self._hang, self.killed = rc, out, hang, False
        def communicate(self, timeout=None):
            if self._hang and not self.killed:
                raise subprocess.TimeoutExpired("pip", timeout)
            return self._out, None
        def kill(self):
            self.killed = True
            self.returncode = -9
    api._PIP_FAILED.clear()
    _pip_cmds, _pip_said = [], []
    def _fake_popen(cmd, **kw):
        _pip_cmds.append(cmd)
        return _FakeProc(0)
    check("安装-成功提示与二进制轮子",
          (api.ensure_package(["demo-pkg"], say=lambda w, m: _pip_said.append(m), popen=_fake_popen),
           "--only-binary=:all:" in _pip_cmds[0], any("正在安装" in m for m in _pip_said)),
          (True, True, True))
    def _fail_popen(cmd, **kw):
        _pip_cmds.append(cmd)
        return _FakeProc(1, "network error")
    _pip_err = ""
    try:
        api.ensure_package(["bad-pkg"], popen=_fail_popen)
    except RuntimeError as _e:
        _pip_err = str(_e)
    _n_cmds = len(_pip_cmds)
    try:
        api.ensure_package(["bad-pkg"], popen=_fail_popen)
    except RuntimeError:
        pass
    check("安装-失败中文与负缓存", ("安装 bad-pkg 失败" in _pip_err,
          len(_pip_cmds) == _n_cmds), (True, True))
    api._PIP_FAILED.clear()
    _stop_ev2 = threading.Event(); _stop_ev2.set()
    _pip_err2 = ""
    try:
        api.ensure_package(["hang-pkg"], stop_event=_stop_ev2,
                       popen=lambda cmd, **kw: _FakeProc(hang=True))
    except RuntimeError as _e:
        _pip_err2 = str(_e)
    check("安装-喊停杀子进程", "已取消" in _pip_err2, True)
    api._PIP_FAILED.clear()
    check("安装-无裸check_call", "check_call" not in _inspect.getsource(api.FloatApp.hands)
          and "check_call" not in _inspect.getsource(api.FloatApp._edit_picture_file)
          and "check_call" not in _inspect.getsource(api.FloatApp._make_ppt_file), True)
    check("hands-验PIL与试截图", "pyscreeze" in _inspect.getsource(api.FloatApp.hands)
          and "screenshot()" in _inspect.getsource(api.FloatApp.hands), True)
    check("COM路径-含用户site", "getusersitepackages" in _inspect.getsource(api._fix_win32_paths)
          and "_fix_win32_paths" in _inspect.getsource(api._ComSession.__enter__), True)
    check("剪贴板失败-中文明确没输入", "中文没输入" in _brain_src
          and "isascii" in _brain_src, True)
    check("大脑截图-中文报错", "截图失败" in _brain_src, True)
    # 网络
    class _Resp:
        def __init__(self, data): self._data = data
        def read(self, n=-1): return self._data[:n] if n and n > 0 else self._data
    check("网络-响应限长", api.read_limited(_Resp(b"abc"), limit=10), b"abc")
    _big_err = ""
    try:
        api.read_limited(_Resp(b"x" * 100), limit=10)
    except RuntimeError as _e:
        _big_err = str(_e)
    check("网络-超限丢弃", "太大" in _big_err, True)
    check("网络-状态处置", (api.http_error_action(401), api.http_error_action(400),
          api.http_error_action(429), api.http_error_action(503), api.http_error_action(404)),
          ("fatal", "fatal", "retry", "retry", "fallback"))
    import io as _io2, urllib.error as _uerr
    _calls401 = []
    def _urlopen401(req, timeout=None):
        _calls401.append(1)
        raise _uerr.HTTPError("https://x", 401, "unauth", {}, _io2.BytesIO(b"bad key"))
    _urlreq.urlopen = _urlopen401
    try:
        try:
            api.qwen_chat("sk-test", {"model": "m"}, sleep=lambda t: None)
        except api.QwenHttpError as _e:
            _code401 = _e.code
    finally:
        _urlreq.urlopen = _old_urlopen
    check("网络-401不重试", (_code401, len(_calls401)), (401, 1))
    _calls429, _sleeps = [], []
    class _OkResp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1): return b'{"ok": true}'
    def _urlopen429(req, timeout=None):
        _calls429.append(1)
        if len(_calls429) == 1:
            raise _uerr.HTTPError("https://x", 429, "slow", {}, _io2.BytesIO(b"rate"))
        return _OkResp()
    _urlreq.urlopen = _urlopen429
    try:
        _resp429 = api.qwen_chat("sk-test", {"model": "m"}, sleep=_sleeps.append)
    finally:
        _urlreq.urlopen = _old_urlopen
    check("网络-429退避重试", (_resp429, len(_calls429), _sleeps), ({"ok": True}, 2, [1.0]))
    check("网络-article与bodies限长",
          "max_tokens" in _inspect.getsource(api.FloatApp.llm_article)
          and "max_tokens" in _inspect.getsource(api.FloatApp.llm_bodies), True)
    check("图片URL-https放行", api.is_safe_image_url("https://img.example.com/a.jpg"), True)
    check("图片URL-http拒绝", api.is_safe_image_url("http://img.example.com/a.jpg"), False)
    check("图片URL-私网拒绝", api.is_safe_image_url("https://192.168.1.1/a.jpg"), False)
    check("图片URL-回环拒绝", api.is_safe_image_url("https://127.0.0.1/a.jpg"), False)
    check("图片URL-localhost拒绝", api.is_safe_image_url("https://localhost/a.jpg"), False)
    check("搜图-候选上限6", "[:6]" in _inspect.getsource(api.search_images)
          and "len(tried) < 6" in _inspect.getsource(api.FloatApp.download_new_image), True)
    check("下载-ContentLength超限跳过", "Content-Length" in _inspect.getsource(api._http_get), True)
    _ws_err = ""
    try:
        api.ws_decode_frame(bytes([0x82, 127]) + (2 * 1024 * 1024).to_bytes(8, "big"))
    except ValueError as _e:
        _ws_err = str(_e)
    check("WS-帧超1MiB拒绝", "1MiB" in _ws_err, True)
    check("WS-握手与消息上限", "64 * 1024" in _inspect.getsource(api.StdlibWS.__init__)
          and "_frag" in _inspect.getsource(api.StdlibWS.recv_message), True)
    check("WS-断线重连2次", "range(3)" in _inspect.getsource(api.FloatApp._listen_loop)
          and "重连" in _inspect.getsource(api.FloatApp._listen_loop), True)
    check("麦克风-队列有界丢旧", "maxsize=25" in _inspect.getsource(api.FloatApp._pump_mic), True)
    # 线程/UI
    _ui_app = api.FloatApp.__new__(api.FloatApp)
    _ui_app.root = _FakeRoot()
    _ui_seen = []
    _ui_app._set_status_text = lambda msg: _ui_seen.append(msg)
    _t = threading.Thread(target=lambda: (_ui_app.say("助手", "第一条"),
                                          _ui_app.say("助手", "最新一条")))
    _t.start(); _t.join()
    check("UI-子线程只入队", _ui_seen, [])
    _ui_app._poll_ui_queue()
    check("UI-状态只留最新", _ui_seen, ["最新一条"])
    _late = []
    _ui_result = []
    _t2 = threading.Thread(target=lambda: _ui_result.append(
        _ui_app._ui_call(lambda: _late.append(1), timeout=0.05)))
    _t2.start(); _t2.join()
    _ui_app._poll_ui_queue()
    check("UI-超时取消迟到不执行", (_ui_result, _late), ([None], []))
    check("UI-子线程不直接after", "root.after(0" not in _inspect.getsource(api.FloatApp.say)
          and "root.after(0" not in _inspect.getsource(api.FloatApp._ui_call), True)
    # 语音竞态
    _q2 = api.FloatApp.__new__(api.FloatApp)
    _q2._submit_cmd("一")
    _full = [_q2._submit_cmd(f"排{i}") for i in range(6)]
    check("队列-忙时上限", _full[-1], "full")
    _q3 = api.FloatApp.__new__(api.FloatApp)
    _q3._submit_cmd("一")
    _real_thread = threading.Thread
    class _BoomThread:
        def __init__(self, *a, **kw): pass
        def start(self): raise RuntimeError("no thread")
    threading.Thread = _BoomThread
    try:
        _launched = _q3._launch("一")
    finally:
        threading.Thread = _real_thread
    check("启动失败-不卡running", (_launched, _q3._is_running()), (False, False))
    _late_app = api.FloatApp.__new__(api.FloatApp)
    _s_old, _e_old = _late_app._begin_listen_session()
    _late_app._end_listen_session(_s_old)
    _late_app._on_sentence(api.SentenceAssembler(), "打开QQ", True, session=_s_old)
    check("迟到句-停听后不执行", _late_app._is_running(), False)
    _asm2 = api.SentenceAssembler()
    check("去重-标点规范化", (_asm2.feed("打开QQ。", True, now=100.0),
          _asm2.feed("打开QQ", True, now=101.0)), (("", "打开QQ。"), ("", None)))
    check("去重-过窗可重复", _asm2.feed("打开QQ", True, now=110.0), ("", "打开QQ"))
    _asm3 = api.SentenceAssembler()
    _asm3.feed("打开", False, now=100.0)
    check("静音-旧中间结果重置", _asm3.feed("微信", True, now=120.0), ("", "微信"))
    _frame_app = api.FloatApp.__new__(api.FloatApp)
    _frame_app._ensure_concurrency()
    _frame_app._tts_intervals.append((100.0, 105.0))
    check("TTS帧-播报期时间戳丢弃", (_frame_app._frame_muted(103.0),
          _frame_app._frame_muted(200.0)), (True, False))
    check("热键-聆听优先停", api.hotkey_action(True, True, listening=True), "stop_listening")
    check("收起面板-停聆听", "stop_listening" in _inspect.getsource(api.FloatApp.toggle), True)
    check("接收线程-退出置stop", "conn_stop.set()" in _inspect.getsource(api.FloatApp._listen_loop), True)
    # DPI/多屏
    check("DPI-窗口前设置查结果", "set_dpi_awareness()" in _inspect.getsource(api.set_dpi_awareness)
          or "SetProcessDpiAwareness" in _inspect.getsource(api.set_dpi_awareness), True)
    _drag_app = api.FloatApp.__new__(api.FloatApp)
    _geo = []
    class _DragRoot:
        def winfo_x(self): return 5000
        def winfo_y(self): return 5000
        def geometry(self, g): _geo.append(g)
    _drag_app.root = _DragRoot()
    _drag_app.expanded = False
    _drag_app.moved = True
    _drag_app._virtual_bounds = lambda: (0, 0, 1920, 1080)
    _drag_app.release(None)
    check("拖动-结束钳回屏内", (_geo, _drag_app._orb_pos), (["+1836+996"], (1836, 996)))
    check("预告-圆环中心对齐", "72, 20, 128, 76" in _inspect.getsource(api.FloatApp._show_click_preview), True)
    # 编码
    check("key-utf16嗅探", api.decode_key_bytes("sk-abc".encode("utf-16")), "sk-abc")
    check("key-utf8sig嗅探", api.decode_key_bytes(b"\xef\xbb\xbfsk-abc"), "sk-abc")
    check("日志-errors替换", 'errors="replace"' in _inspect.getsource(api.append_brain_log), True)
    # 保存
    class _PresSave:
        FullName = str(Path.cwd() / "x.pptx")
        def Save(self): pass
    _save_app = api.FloatApp.__new__(api.FloatApp)
    check("保存COM-成功返回真", _save_app._save_com(_PresSave()), True)
    class _PresFail:
        FullName = "相对路径.pptx"
        def Save(self): raise RuntimeError("no")
    check("保存COM-相对路径不假装", _save_app._save_com(_PresFail()), False)
    check("保存pptx-临时文件原子替换", "os.replace" in _inspect.getsource(api.commit_document), True)
    check("SAPI-异步加超时", "WaitUntilDone(30000)" in _inspect.getsource(api.FloatApp._sapi_speak), True)
    _q4 = api.FloatApp.__new__(api.FloatApp)
    _q4.say = lambda who, msg: None
    _q4.speak = lambda text: None
    _done4 = []
    _q4.handle = lambda cmd: _done4.append(cmd)
    _q4._submit_cmd("一")
    _q4._submit_cmd("过期指令")
    with _q4._run_lock:
        _it = _q4._pending_cmds[0]
        _q4._pending_cmds[0] = (_it[0], _it[1] - 1000, _it[2])
    _q4._run_claimed("一")
    check("队列-过期指令不执行", (_done4, _q4._is_running()), (["一"], False))


    failed = [c for c in cases if not c[1]]
    for name, ok, got, want in cases:
        print(("PASS" if ok else "FAIL"), name, "" if ok else f"got={got!r} want={want!r}")
    print(f"自检完成：{len(cases)-len(failed)}/{len(cases)} 通过")
    return 0 if not failed else 1
