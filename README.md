# video-research

B站、抖音视频资料采集与内容研究 Skill。支持统计、字幕／本地逐字稿、离线网页，以及围绕数据、选题、标题和开头的单视频拆解。报告不需要服务器；详细分析由使用 Skill 的 Agent 完成，脚本负责证据、计算与展示。

## 使用

把整个 `video-research` 文件夹放到 Agent 支持的 Skill 目录，或在聊天中明确提供 `SKILL.md` 的路径。不同 Agent 的自动发现规则不同，文件可读不等于已自动启用。

例如：“使用 video-research 分析这些B站视频，资料和报告存到当前项目。”或“使用 video-research 详细拆解这条抖音视频，复用我指定的本地资料。”完整工作流见 [SKILL.md](SKILL.md)。

### 环境

Python 3.11+。只根据已有资料生成网页、拆解报告，无需第三方 Python 包。联网采集可使用 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 与 [curl_cffi](https://github.com/lexiforest/curl_cffi)，媒体处理使用 [FFmpeg](https://ffmpeg.org/)。本地转写按需使用 [FunASR / SenseVoice](https://github.com/modelscope/FunASR) 或已有 Faster-Whisper 环境；不随包附带模型。

优先复用现有工具。如果确需安装，在用户授权后创建工作项目的 `.venv`，用其中的 Python 执行 `-m pip install -r <Skill>/requirements.txt`。SenseVoice 可使用单独 ASR 环境与 `requirements-asr-sensevoice.txt`；这两份文件固定直接依赖版本，并不是所有平台均已验证的完整依赖锁。模型、FFmpeg 和设备相关的 PyTorch 构建另行准备，不自动下载或安装。

已有环境可以在 Skill 外创建 `video-research.local.json`。复制 [配置样例](examples/video-research.local.example.json) 后修改，路径相对于配置文件所在目录；Linux/macOS 的虚拟环境 Python 通常为 `.venv/bin/python`。工具及资料库使用方式见 [环境说明](references/environment.md)。

```text
python <Skill>/scripts/environment.py
python <Skill>/scripts/environment.py --config <本机配置.json>
```

本机配置仅登记路径，不携带凭证。不自动读取历史项目资料，已有资料库须按任务选择后显式传入。

### 抖音作品数据

已有资料库用 `python <Skill>/scripts/douyin_metadata.py --root <原资料库>` 离线检查缺口。账号联网采集固定采用主页分享链接和专用登录态无头浏览器，详见[抖音采集与补缺](references/douyin-guest.md)。输出含增量表与完整报告，保留原资料库，不获取口播稿。

### B站账号纯数据采集（Windows）

使用 PowerShell 7、Chrome、Node.js、playwright-core 和 Python 3.11+。在 Skill 根目录运行，首次在独立窗口扫码。专用会话目录须在仓库外，包含登录状态，请勿共享。已有环境可通过 -PlaywrightCore 和 -Python 指定模块目录和解释器。

```powershell
./bili-collect.ps1 -Uid <UID> -Limit 50 -SessionDir <仓库外的全新专用目录>
```

同一目录再次执行会补缺，加 -Refresh 更新统计。输出在当前工作目录的 bili-<UID>-web-<Limit> 下，包含离线报告、CSV 与 JSON。不采集评论正文、字幕或音视频，遇访问限制停止。

### B站采集与离线报告

```text
<采集Python> <Skill>/scripts/research.py plan --root <资料库> --input <视频链接>
<采集Python> <Skill>/scripts/research.py collect --root <资料库> --interactions
<采集Python> <Skill>/scripts/bilibili_report.py --root <B站资料库>
<采集Python> <Skill>/scripts/douyin_report.py --root <抖音资料库> --metadata-only
```

B站可先交付统计网页，再按需补文稿。单视频详细拆解使用 `video_breakdown.py prepare` → Agent通读、写分析 → `render`，见 [拆解说明](references/video-breakdown.md)。不把自动整理证据当成已经完成内容分析。

抖音使用通用多视频网页生成器，默认输出 `report/index.html`；沿用B站版的侧栏、同步双图、定位详情和默认前5条目录。图表使用点赞、收藏、评论、分享数量，不生成播放分母比率，不展示高赞评论。网页缩写标为约数；已有文稿按文件状态识别，用户暂不获取时不启动转写。具体输入、布局和精度契约见 [抖音报告说明](references/douyin-report.md)。

## 数据与限制

- 禁用 Computer Use。抖音元数据入口只在明确授权后使用专用持久化会话。仅允许用户在专用窗口手动扫码，不读取日常浏览器目录，不导出登录信息，不使用 TikHub 或抖音开放平台 API。平台可能限制游客访问或翻页。
- 采集脚本访问平台及媒体 CDN；本地转写不主动上传音频。百炼是可选备用，上传和费用须符合当前用户的授权，不继承开发者的历史授权。
- 原稿保持原样，机器稿不等于人工校对。缺失指标保留为空；数据参照不证明标题或文案造成了流量变化。
- 使用者应确认对资料的使用权限。平台数据、评论、逐字稿及视频不属于本项目代码许可的授权范围。

## 发布与维护

上传此 Skill 文件夹中的指令、脚本、资产、说明、测试及许可证即可。不上传包外本机配置、Python 环境、模型、凭证、视频资料库或生成报告；提交前核对暂存文件，忽略规则不会移除已被 Git 跟踪的文件。

本项目原创部分使用 [MIT](LICENSE) 许可；附带的 BiliLens 提取器保留其 [原始 MIT 许可证](scripts/vendor/BILILENS-LICENSE.txt)。其他依赖和模型分别遵循各自许可，不随本项目重新授权。参考来源及审查范围见 [sources-lock.json](references/sources-lock.json) 和 [selection.md](references/selection.md)。

离线行为检查：

```text
python -B -m unittest discover -s <Skill>/scripts/tests -p "test_*.py"
```

这验证确定性行为，不代表当前平台接口在线可用，也不代表所有操作系统均完成了新环境安装和浏览器视觉验证。
