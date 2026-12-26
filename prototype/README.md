# Windows 版开发说明

从项目根目录执行命令。默认入口是悬浮球，两个旧入口继续保留。

| 用途 | 命令 |
| --- | --- |
| 启动悬浮球 | `python -m prototype.assistant_float` |
| 手动语音自测（使用千问） | `python -m prototype.voice_check` |
| 悬浮球离线自检 | `python -m prototype.assistant_float --self-test` |
| 终端版自检 | `python -m prototype.assistant --self-test` |
| 旧版独立窗口 | `python -m prototype.assistant_gui` |
| 工作流回归测试 | `python -m unittest discover -s tests -v` |
| 汇总检查 | `python check.py` |

## 代码导航

- `assistant_float.py` 负责 Tk 窗口、任务分发、桌面操作和文档流程。
- `commands.py` 负责拆分指令、解析意图和参数。消息正文保留为一个参数。
- `tasks.py` 负责单工作线程、排队、停止和执行结果。只有 `Status.SUCCESS` 会继续复合指令并触发完成播报。单独排队的命令独立处理。
- `action_policy.py` 负责视觉操作的参数检查、自动导航与敏感操作的区分，以及阻止通过屏幕启动程序。
- `quiet_prompt.py` 负责面板内的确认、取消和超时处理。`desktop_apps.py` 在 Windows 开始菜单应用目录中按完整名称匹配应用，也可从注册表和常见安装位置查找抖音。执行前核对窗口、进程路径和目标坐标，使用系统无障碍接口定位消息入口。
- `douyin_chat.py` 使用 Windows 无障碍接口核对当前会话标题、编辑框状态和输入焦点。正文输入与回车分开，只有收件人和完整正文一致时才会尝试提交一次。
- `instance.py` 通过 Windows 命名事件协调源码版和便携版。重复启动时唤起原窗口，语音自测和离线诊断仍可独立运行。
- `file_ops.py` 负责桌面路径、回收站、下载整理、日志、文件版本校验与备份。
- `office.py` 提供 Office 和 WPS 的 COM 兼容方法与空白文档模板。
- `deck_design.py` 管理演示提纲、主题颜色和版式，通过 Office COM 和 python-pptx 两种方式生成可编辑文字。
- `model_client.py` 管理千问模型列表、响应上限、超时和重试。
- `image_search.py` 解析 Bing、Wikimedia 搜图结果并限制下载大小。
- `speech.py` 负责语音分句、WebSocket 帧和 WinMM 录音。
- `voice_check.py` 复用正式录音与转写流程，不提交命令。可用环境变量 `VOICE_ASSISTANT_MIC` 为悬浮球指定完整设备名，未匹配时使用系统默认麦克风。
- `self_checks.py` 包含离线自检，部分检查基于源代码结构。`tests/` 通过实际调用验证任务的行为。

## 回归策略

Windows 批处理文件请保留 CRLF 换行。仓库按原始字节保存这些文件，让下载 ZIP 和克隆后得到的脚本都能直接执行。检查脚本时也要核对自检和回归测试的实际输出。

自检在单独进程和临时目录中运行。外部接口使用模拟对象，Windows 上会创建隐藏的 Tk 窗口检查展开和收起，不注册全局快捷键。测试会实际创建、保存和重新读取临时 PPT 文件。

接入新功能时，先给 `route` 增加明确的动作和参数。执行函数在等待返回、确认之后和产生实际影响前复查停止状态，明确返回结果。对修改已有文件的操作，使用临时副本验证失败时的行为。

## 手工联调范围

在测试账号和样例文稿中验证真实麦克风、千问账户模型可用性、不同缩放比例下的点击位置、Office 和 WPS 的 COM 接口、系统回收站和快捷键冲突。可以用测试消息检查确认弹窗，在发送前选择取消。

## 构建 Windows 单文件程序

在项目根目录用带 Tk 的 64 位 Python 3.12 创建独立构建环境。依赖安装步骤需要联网。

```powershell
python -m venv .build-env
.\.build-env\Scripts\python.exe -m pip install -r requirements-build.txt
.\.build-env\Scripts\python.exe check.py
.\.build-env\Scripts\python.exe build_windows.py
```

脚本使用 PyInstaller 构建 `dist/VoiceDesktopAssistant.exe` 并运行 `--diagnose`。诊断会在临时目录验证 Tk 图片、COM 模块、PPT 模板和文件回读，无需密钥，不开启麦克风。构建环境请勿包含个人配置。重新构建前请先退出正在使用的同路径 EXE。
