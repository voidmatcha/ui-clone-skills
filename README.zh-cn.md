<h1 align="center">UI Clone Skills</h1>

<p align="center">
  <strong>用 React + Tailwind 重建在线网站，并比较其动效。</strong>
</p>

<p align="center">
  <a href="#skills"><img alt="Agent Skills" src="https://img.shields.io/badge/Agent_Skills-3-1FC07C?style=flat-square&amp;labelColor=black"></a>
  <a href="https://claude.com/product/claude-code"><img alt="Claude Code" src="https://img.shields.io/badge/Claude_Code-compatible-D97757?style=flat-square&amp;labelColor=black&amp;logo=anthropic&amp;logoColor=white"></a>
  <a href="https://github.com/openai/codex"><img alt="Codex" src="https://img.shields.io/badge/Codex-compatible-412991?style=flat-square&amp;labelColor=black&amp;logo=openai&amp;logoColor=white"></a>
  <a href="#what-it-recovers"><img alt="Input" src="https://img.shields.io/badge/input-live_URL-2EAD33?style=flat-square&amp;labelColor=black"></a>
  <a href="https://github.com/voidmatcha/ui-clone-skills/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/voidmatcha/ui-clone-skills/ci.yml?branch=main&amp;label=CI&amp;style=flat-square"></a>
  <a href="./LICENSE.txt"><img alt="License" src="https://img.shields.io/github/license/voidmatcha/ui-clone-skills?style=flat-square"></a>
</p>

<p align="center">
  <a href="README.md">🇺🇸 English</a> | <a href="README.ko.md">🇰🇷 한국어</a> | <a href="README.ja.md">🇯🇵 日本語</a> | <strong>🇨🇳 简体中文</strong>
</p>

<!-- README-CANONICAL-REVISION: sha256=b97bec0068ec896a3892967e7721d9d731c390f6e67a587a0fae3c9ca8c1166a; bytes=exact-README.md-UTF-8; translation-quality=not-attested -->

**UI Clone Skills**（`ui-clone-skills`）为 Claude Code 和 Codex 提供三个 Agent Skills，用于网站复刻和视觉回归测试。从一个在线 URL 开始，捕获渲染后的页面，用 React + Tailwind 重建网站，或将现有实现与原站比较。

[安装](#install) · [试用 CLI](#try-it) · [比较滚动动画](docs/motion.md) · [验证结果](#measured-results) · [常见问题](README_detail/faq.md)

<a id="skills"></a>

| 你想完成什么任务？ | 从这里开始 | 可以得到什么 |
| --- | --- | --- |
| 复刻或分析在线网站 | [`ui-reverse-engineering`](skills/ui-reverse-engineering/SKILL.md) | React 复刻页面及验证结果，或指定的 CSS、资源和动画时序 |
| 记录首屏动画、悬停效果或滚动显现 | [`ui-capture`](skills/ui-capture/SKILL.md) | 指定状态的参考截图、视频和交互证据 |
| 查明复刻页面在外观或运动上的差异 | [`visual-debug`](skills/visual-debug/SKILL.md) | 像素、布局、计算样式和动效的差异，以及验证修复的步骤 |

<a id="why-it-is-different"></a>

## 为什么两个时长相同的动画看起来仍然不同？

在一次[本地测试](docs/motion-pilot.md)中，两个标签都在 **500 ms 内垂直移动 80 px**。运动到一半时，参考标签移动了 **25.23 px**，候选标签移动了 **40 px**。这 **14.77 px** 的差距来自不同的缓动曲线。只比较起始帧和结束帧会漏掉这个差异。

[![250 ms 时，参考标签垂直移动了 25.23 px，候选标签移动了 40 px。两者都在 500 ms 时到达 80 px。](docs/motion-example.svg)](docs/motion-demo.html)

[下载交互报告](docs/motion-demo.html)并在本地打开，查看 21 个采样点。使用内置夹具[复现实验](docs/motion-checks.md#reproduce-the-local-checks)。这个示例测量的是一个 CSS 过渡。

<a id="measured-results"></a>

## 哪些结果经过了验证？

[2026年12月14日的本地实验](docs/motion-pilot.md)记录了下列对照实验的输入、浏览器版本、失败和复现步骤。

| 测量范围 | 正常对照 | 注入变化的检出情况 |
| --- | --- | --- |
| 一个 CSS 滚动动作 | 3/3 匹配 | 4/4，缓动、时长、距离和动作停止 |
| 实际输入交互 | 3/3 通过 | 3/3，悬停退出、滚动阈值和播放冻结 |

这些合成对照用于检验测量工具。整站复刻准确率及相对旧版本的提升，需要另外开展配对比较实验。引用结果前，请查看[测量计数与输入哈希](docs/motion-pilot.json)。

<a id="install"></a>

## 安装到 Claude Code 或 Codex

运行安装程序，为 `PATH` 上可用的宿主 CLI 安装插件，然后开启新会话。无需注册 MCP 服务器或集成 WebMCP。

```bash
tmp=$(mktemp) && curl -LsSf -o "$tmp" https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh && bash "$tmp" && rm -f "$tmp"
```

如需从本地检出目录安装，在仓库根目录运行 `./install.sh`。使用 `--claude-only` 或 `--codex-only` 可以只安装到一个宿主。

[skills.sh 安装方式](README_detail/install.md#skillmd-only-copy-no-hooks)复制所选技能。指定状态的捕获可以使用现有浏览器，已有测量的诊断可以使用保存的证据。整站重建、recon 和 CLI 动效测量还需要检出目录或插件安装中的完整运行时。参阅[运行时配置与检查](README_detail/install.md#motion-runtime-in-installed-plugins)。

**示例提示词** · 将 URL 替换为你有权复刻的页面。

```text
使用 ui-reverse-engineering 将 https://example.com 重建为 React + Tailwind。
将实现写入 ./out/。在 1440 px 下比较首次绘制、首屏动画、
滚动显现和悬停状态。报告尚未测量的交互。
```

<a id="try-it"></a>

## 从仓库检出目录试用 CLI

安装 Node 20+、npm、uv 和 Chrome 后，在仓库中运行 `npm ci --ignore-scripts`。npm 发布暂停期间，请使用仓库检出目录中的版本。页面捕获和 QA 需要[完整工具链](#requirements)。

| 任务 | 命令 | 首先打开的文件 |
| --- | --- | --- |
| 检查在线网站 | `node bin/ui-clone inspect "$REFERENCE"` | `result.json` 提供页面清单链接 |
| 比较元素的运动 | `node bin/ui-clone motion "$REFERENCE" --selector '.site-header' --against "$CANDIDATE"` | `motion.html` 展示曲线，`motion.json` 保存观测记录 |
| 比较两个渲染后的页面 | `node bin/ui-clone compare "$REFERENCE" "$CANDIDATE"` | `result.json` 提供视觉检查链接 |
| 为编程智能体准备页面资料 | `node bin/ui-clone clone "$REFERENCE"` | `result.json` 描述页面交接资料 |

将 `REFERENCE` 和 `CANDIDATE` 设为两个页面的 URL，并选择两边都存在的选择器。如果希望首次运行就能复现，又暂时没有自己的网站，可以使用本地[动效基准测试](scripts/verify/motion-benchmark.py)。

```bash
uv run python scripts/verify/motion-benchmark.py --out tmp/motion-controls
```

打开 `tmp/motion-controls/benchmark.html`。每次运行都使用新的输出目录。基准测试包含故意修改缓动、时长和距离的情况，以及一个静止目标。

**CLI 会生成整个网站吗？** `clone` 命令为编程智能体准备证据。使用[智能体工作流](#install)编写实现。仅提供 URL 的 `compare` 运行会生成诊断报告。[CLI 规范](docs/agent-cli.md)说明了如何将验证绑定到实现源码。

<a id="what-it-recovers"></a>
<a id="how-the-pipeline-works"></a>

## 智能体能从在线 URL 中还原哪些内容？

- **布局与资源。** 检查渲染后的 DOM、CSS、字体排印、断点、粘性定位元素、图片、字体和媒体引用。
- **动画。** 查找 CSS 关键帧、Web Animations、GSAP 和 ScrollTrigger 时间轴、Framer Motion 弹簧、Webflow IX2 触发器和 Lenis 滚动。记录哪些参数已经测量、哪些仍然未知。
- **交互区域。** 跟踪菜单、预加载层和滚动联动区块。视频、Lottie、Rive、canvas 和 WebGL 可能需要单独进行播放或渲染检查。

智能体使用 `python -m ui_clone.fast recon` 为每个区块选择 DOM 或 GPU 路径。它可以复用测得的 CSS 和已清理的标记，并重新实现行为代码。应明确记录这一实现方式，以及是否重建了组件。静态镜像或原站 JavaScript 运行时无法证明实现的独立性。

<a id="verification-that-can-fail"></a>

## SSIM 为 1 是否意味着复刻结果完全相同？

**不能。** 结构相似性分数（SSIM）描述的是在已记录设置下进行的一次图像比较。先通过绝对误差（AE）检查发生变化的像素，再分别检查时序和输入响应。

| 问题 | 要比较的证据 |
| --- | --- |
| 首屏是否在正确的时刻出现？ | 多次访问中的首次绘制、字体就绪、加载层退出和中间帧 |
| 平滑滚动的感觉是否相同？ | 滚轮事件投递、实际滚动的元素、随时间变化的位置和反向输入后的响应 |
| 菜单的行为是否相同？ | 在两个页面上打开菜单，确认指针能到达控件，再比较悬停进入和离开 |

针对实现源码运行 `python -m ui_clone.fast qa`，然后查看 `fast-qa.json`。桌面范围默认检查 1440 px。使用 `--scope responsive` 可以增加其他宽度。运行适用的动效和交互检查，再通过 `python -m ui_clone.fast completion` 得到最终判定。即使所有静态截图都通过，缺失的证据仍可能让结果保持 `INCOMPLETE`。

[诊断动画差异](docs/compare-website-animations.md) · [防止回归](docs/motion-repair.md#guard-a-repair-against-regressions) · [最终 QA](skills/ui-reverse-engineering/references/final-qa.md)

<a id="when-to-use-it"></a>
<a id="how-it-compares-with-open-source-alternatives"></a>

## 应该选择哪种网站复刻工具？

根据手头的输入和需要的产物进行选择。

| 起点 | 可以了解的项目 |
| --- | --- |
| 在线 URL，以及需要重建或验证的实现 | [UI Clone Skills](#install) |
| 截图、界面稿或屏幕录像 | [Screenshot to Code](https://github.com/abi/screenshot-to-code) |
| Next.js 复刻模板 | [AI Website Cloner Template](https://github.com/JCodesMore/ai-website-cloner-template) |
| 可复用的设计令牌 | [designlang](https://github.com/Manavarya09/design-extract) |
| 用聊天界面生成 React 应用 | [Open Lovable](https://github.com/firecrawl/open-lovable) |
| 网站文件的离线副本 | [GoClone](https://github.com/goclone-dev/goclone) |

<a id="requirements"></a>

## 环境要求

支持的开发环境为 macOS 14+ 和 Ubuntu 22.04+（包括 WSL2）。尚不支持原生 Windows。

| 工具 | 用途 |
| --- | --- |
| Node 20+、npm 和 Chrome | CLI 和基于浏览器的元素记录 |
| `uv` 和 Python 3.11+ | Recon、QA 和指标计算 |
| `agent-browser` | 页面捕获与交互 |
| ImageMagick 和 `dssim` | 像素与结构比较 |
| `ffmpeg` | 视频捕获与帧提取 |

<a id="scope"></a>

## 文档

- [使用 Tessl 评估三个技能](docs/skill-evaluations.md) · [本地任务与评分标准](evals/)
- [安装与故障排查](README_detail/install.md) · [常见问题与框架支持](README_detail/faq.md)
- [CLI 命令与输出文件](docs/agent-cli.md) · [动效测量](docs/motion.md) · [本地结果与局限](docs/motion-pilot.md)
- [安全模型](README_detail/security.md) · [合理使用](README_detail/responsible-use.md) · [更新记录](CHANGELOG.md)

仅使用你有权复刻的页面和资源。访问限制、不可用的字体、随机场景和受保护媒体可能限制可验证的内容。部署前请检查代码、证据和相关权利。

## 许可证

[Apache-2.0](LICENSE.txt)
