# 环境与本机配置

Skill 可以复制到任意目录。只发布 Skill 文件夹；Python 环境、模型、凭证、资料库与生成报告不随包分发。

[抖音作品采集](douyin-guest.md)只在联网时额外使用 Node.js、Chrome 与现有的 `playwright-core`。必要时通过命令行参数 `--playwright-core` 指定包目录，不写入全局配置。离线盘点与回放无需浏览器。

## 查找配置

使用已有 Python 3.11+ 运行：

```text
python <Skill>/scripts/environment.py
python <Skill>/scripts/environment.py --config <包外的本机配置.json>
```

优先级：`--config` → 当前进程的 `VIDEO_RESEARCH_CONFIG` → 当前工作目录的 `video-research.local.json`。没有指定配置才使用环境发现。显式指定但不存在或格式错误时报错，不偷偷改用另一套设置。不读取用户主目录配置，也不向父目录或其他项目搜索。所有相对路径以配置文件所在目录为准。

输出 JSON 中的 `tools` 给出绝对路径与存在状态；`models` 给出已有模型目录；`libraries` 仅列出用户登记的资料来源，不打开其中的数据文件。工具不执行配置中的命令，不安装、不下载、不联网、不修改环境或配置。

没有工具配置时，仅查找当前项目 `.venv`、`.video-tools/.venv`、当前 Python 及 PATH 中的 FFmpeg/FFprobe。不会因为新目录中没有资料而去别的项目寻找视频或逐字稿。

配置格式见 [../examples/video-research.local.example.json](../examples/video-research.local.example.json)。将样例复制到 Skill 外的工作目录，命名为 `video-research.local.json`，只填写已有路径。允许的字段：

- `tools`：`collect_python`、`asr_python`、`ffmpeg`、`ffprobe`。
- `models`：`sensevoice`、`vad`、`faster_whisper`。只配置实际使用的引擎。
- `libraries`：数组，每项有唯一 `name`，并且只有 `root`（标准资料库目录）或 `report`（账号报告 JSON）之一。可省略整个列表。

不能存 Cookie、API Key、代理密码或可执行的命令字符串。本机配置只登记路径，不代表允许上传数据、安装依赖或修改该目录。

## 如何使用结果

1. Agent 以 `tools.collect_python` 调用采集与报告脚本；需要 ASR 才使用 `tools.asr_python` 和对应模型路径。
2. 按任务选择一个资料来源，显式传入 `--root` 或 `--report`。不自动汇总所有登记资料库，不把工具目录当资料库，也不因登记了来源而修改它。
3. 新采集明确指定当前工作区内的资料库；分析已有资料时源文件保持只读，输出另存。未配置且未给定数据时按用户提供的链接采集，不自动回到历史测试项目。
4. 不存在的配置路径如实报缺失；可复用其他环境或按权限规则准备依赖，不能静默下载模型。

切换到另一个项目时，可以再次显式传 `--config`，或在该聊天中提供本机配置的完整路径。无需复制环境或模型，也不需要设置全局环境变量。

## 按需依赖

- 离线网页和单视频拆解：Python 3.11+ 标准库。
- B站采集：`requirements.txt` 中的 yt-dlp；抖音传输可用同文件中的 curl_cffi，缺少时标准库尝试，不能保证通过平台访问限制。
- 音轨处理：FFmpeg/FFprobe。下载器与本地转写可使用不同 Python。
- SenseVoice：`requirements-asr-sensevoice.txt` 记录一组已有环境版本；模型和 VAD 模型另行准备。不声称已验证所有操作系统的新环境安装。
- Faster-Whisper：可复用已有 numpy、faster-whisper 环境与本地模型；当前没有维护一组经过新环境验证的锁定依赖。
- 百炼：可选外部服务；未安装或未授权时跳过，采集与离线报告不依赖它。版本选择与授权属于当前用户，不继承开发者的历史会话。

版本清单并非完整的传递依赖锁文件。首次安装前仍需按用户规则核实来源、权限与版本。此处只提供说明，不自动安装。
