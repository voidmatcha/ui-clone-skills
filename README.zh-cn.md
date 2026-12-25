<h1 align="center">UI Clone Skills</h1>

<p align="center">
  <strong>把网址交给编程智能体，得到一个保留动画的 React + Tailwind 页面。</strong>
</p>

<p align="center">
  <a href="https://claude.com/product/claude-code"><img alt="Claude Code" src="https://img.shields.io/badge/Claude_Code-compatible-17191c?style=flat-square&amp;labelColor=17191c&amp;logo=anthropic&amp;logoColor=white"></a>
  <a href="https://github.com/openai/codex"><img alt="Codex" src="https://img.shields.io/badge/Codex-compatible-17191c?style=flat-square&amp;labelColor=17191c&amp;logo=openai&amp;logoColor=white"></a>
  <a href="https://www.npmjs.com/package/ui-clone-cli"><img alt="npm" src="https://img.shields.io/npm/v/ui-clone-cli?style=flat-square&amp;labelColor=17191c&amp;color=17191c"></a>
  <a href="https://github.com/voidmatcha/ui-clone-skills/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/voidmatcha/ui-clone-skills/ci.yml?branch=main&amp;label=CI&amp;style=flat-square&amp;labelColor=17191c"></a>
  <a href="./LICENSE.txt"><img alt="License" src="https://img.shields.io/github/license/voidmatcha/ui-clone-skills?style=flat-square&amp;labelColor=17191c&amp;color=17191c"></a>
</p>

<p align="center">
  <a href="README.md">🇺🇸 English</a> | <a href="README.ko.md">🇰🇷 한국어</a> | <a href="README.ja.md">🇯🇵 日本語</a> | <strong>🇨🇳 简体中文</strong>
</p>

<!-- README-CANONICAL-REVISION: sha256=9fba62dfd04dede4be45b3753a7dbeb4acf86e30422f6c84ef02156f55496693; bytes=exact-README.md-UTF-8; translation-quality=not-attested -->

![风筝店页面与重建页面并排播放：先扫描原页面，重建页面随之出现，随后两个页面一起滚动，四块布片拼成一只风筝](.github/assets/kitefield.webp)

**UI Clone Skills**（`ui-clone-skills`）让 Claude Code 和 Codex 能够根据 URL 克隆网站：布局、字体、图片，以及滚动、悬停和开场动画。随后它会对照原页面测量重建结果，并告诉你还有哪些差异。

<a id="install"></a>

## 快速开始

**1. 安装。** 需要 macOS、Linux 或 WSL2，以及 Node 22 或更高版本。

```bash
npx skills add voidmatcha/ui-clone-skills
```

**2. 打开新的 Claude Code 或 Codex 会话并提出请求。**

```text
用 ui-reverse-engineering 克隆 https://example.com
```

[安装选项与故障排除](README_detail/install.md)

第一次重建时会用 `npx` 获取测量工具，如果还需要 `uv` 或 `ffmpeg` 等程序，也会告诉你。想一次装好全部内容，请使用[完整安装程序](README_detail/install.md)。

### 你会得到什么

一个可以直接运行和编辑的项目，以及一份测量报告。以下几行摘自上面演示页面的报告，`...` 表示省略的内容。未检查的内容也会列在报告中。

```text
- Width 1440, settled screenshots — RGB exact 6/6; measured 6, missing 0; SSIM mean 1.0, worst 1.0 (6 measured, 0 missing).
  - Compared RGB pixels — 0 changed out of 7776000, match fraction 1.0.
...
- Width 1440, reveal-trigger — pass; samples 5 pass, 0 fail, 0 unknown, 0 stale, 0 skipped; 5/5 measured.
```

<a id="what-it-recovers"></a>

## 直接粘贴截图不行吗？

截图里没有悬停、滚动和时间信息。本工具从正在运行的页面入手。

- **动画也会重建。** 智能体会在实际运行的网站上检查 CSS、GSAP、Framer Motion、Webflow 和 Lenis 动画。
- **得到可以编辑的代码。** 你的文件夹里会有一个 React + Tailwind 项目，不含原网站的脚本。
- **不会只说一句“完成了”。** 你能看到哪些一致、哪些不同、哪些无法测量。
- **比较的是同一时刻。** 开场动画、滚动和视频可以在两个页面上停在同一时间点，因此能分辨是重建有误，还是截图的时机不对。
- **用测量代替目测。** 像素和动画在你的电脑上比较，因此常规检查不会把截图或视频帧发送给模型。
- **在你已经使用的智能体中运行。** 不需要另外打开网页应用。

## 截图测试漏掉的差异，它也能发现

![两个方块同时出发、同时停下，中途相差 15 px。](docs/motion-gap.svg)

起点和终点相同，截图测试就会通过。**只要让智能体比较动画，UI Clone Skills 就能找出中间的差距。** [比较网站动画](docs/compare-website-animations.md)

<a id="skills"></a>

## 三个技能

| 你可以这样说 | 技能 | 你会得到 |
| --- | --- | --- |
| “重建这个网站”或“提取它的 CSS 和时间参数” | [`ui-reverse-engineering`](skills/ui-reverse-engineering/SKILL.md) | 附带 QA 报告的 React 项目，或你要的具体数值 |
| “录下这个悬停和滚动效果” | [`ui-capture`](skills/ui-capture/SKILL.md) | 各个状态的截图和视频 |
| “我做的版本为什么看着不对？” | [`visual-debug`](skills/visual-debug/SKILL.md) | 像素、布局、样式和动画上的差异 |

<a id="try-it"></a>

## 只取一个动画

不必克隆整个网站。下面的命令读取一个元素，并输出可以粘贴到 CSS 中的缓动值。可以在任意文件夹中运行：

```console
$ npx ui-clone-cli check-motion --url https://example.com \
    --click '#open' --selector '.card' --property x --watch-ms 1200 --out tmp/card

"durationMs": 600,
"css": "cubic-bezier(0.20000002, 0.79999792, 0.19999833, 1.00000021)"
```

此结果来自用 `cubic-bezier(.2, .8, .2, 1)` 编写的测试页面。[更多选项](skills/visual-debug/scripts/motion-fit/README.md)

曲线拟合功能也作为小型库单独提供，可直接用于你自己的测试：[Matchakit](https://github.com/voidmatcha/matchakit)

## 常见问题

**支持用 GSAP、Framer Motion、Webflow 或 Lenis 制作的网站吗？** 支持。它会从正在运行的页面及其脚本中读取时间参数和缓动值，并列出无法读取的值。[详情](README_detail/faq.md#does-it-work-with-webflow--framer--gsap-built-sites)

**生成的代码可以在 Next.js 中使用吗？** 可以。你可以要求用 Next.js 生成，也可以把 React 组件移到自己的项目中。[详情](README_detail/faq.md#does-it-support-nextjs-and-tailwind-v4)

**还需要额外的 API 密钥吗？** 不需要。它在你的 Claude Code 或 Codex 中运行，测量在你的电脑上进行。[详情](README_detail/faq.md#does-it-need-openai-api-or-anything-besides-claude--codex)

<a id="when-to-use-it"></a>
<a id="how-it-compares-with-open-source-alternatives"></a>

## 使用前须知

- **剩余的差异会写在报告里。** 静止画面通常与原页面很接近。循环视频、跑马灯、画布以及部分悬停和点击效果仍可能不同。[最终检查的范围](skills/ui-reverse-engineering/references/final-qa.md)
- **只复制你有权复制的内容。** 代码、图片和字体的相关权利由你自行负责。[负责任地使用](README_detail/responsible-use.md)

[常见问题](README_detail/faq.md) · [CLI](docs/agent-cli.md) · [动画指南](docs/motion.md) · [安全](README_detail/security.md) · [更新日志](CHANGELOG.md) · [Apache-2.0](LICENSE.txt)
