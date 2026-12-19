<h1 align="center">UI Clone Skills</h1>

<p align="center">
  <strong>Rebuild a live website in React + Tailwind and compare how it moves.</strong>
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
  <strong>🇺🇸 English</strong> | <a href="README.ko.md">🇰🇷 한국어</a> | <a href="README.ja.md">🇯🇵 日本語</a> | <a href="README.zh-cn.md">🇨🇳 简体中文</a>
</p>

**UI Clone Skills** (`ui-clone-skills`) gives Claude Code and Codex three Agent Skills for website cloning and visual regression testing. Start with a live URL. Capture the rendered page, rebuild it in React + Tailwind, or compare an existing implementation with the original.

[Install](#install) · [Try the CLI](#try-it) · [Compare scroll animations](docs/motion.md) · [Measured results](#measured-results) · [FAQ](README_detail/faq.md)

<a id="skills"></a>

| What do you want to do? | Start with | What you get |
| --- | --- | --- |
| Clone or analyze a live website | [`ui-reverse-engineering`](skills/ui-reverse-engineering/SKILL.md) | A React clone with QA results or the requested CSS, assets and animation timing |
| Record a hero animation, hover or scroll reveal | [`ui-capture`](skills/ui-capture/SKILL.md) | Reference screenshots, video and interaction evidence for the requested states |
| Find out why a clone looks or moves differently | [`visual-debug`](skills/visual-debug/SKILL.md) | Differences in pixels, layout, computed styles and motion, with steps to verify a fix |

<a id="why-it-is-different"></a>

## Why can two animations look different with the same duration?

In a [local test](docs/motion-pilot.md), two labels each move vertically by **80 px in 500 ms**. Halfway through, the reference has moved **25.23 px** and the candidate **40 px**. The **14.77 px** gap comes from different easing curves. Comparing only the first and last frames misses it.

[![Vertical displacement at 250 ms is 25.23 px for the reference and 40 px for the candidate. Both reach 80 px at 500 ms.](docs/motion-example.svg)](docs/motion-demo.html)

[Download the interactive report](docs/motion-demo.html) and open it locally to inspect the 21 samples. [Reproduce the experiment](docs/motion-checks.md#reproduce-the-local-checks) with the bundled fixtures. This example measures one CSS transition.

<a id="measured-results"></a>

## What has been verified?

The [14 December 2026 local pilot](docs/motion-pilot.md) records the inputs, browser versions, failures and reproduction steps for these controls.

| Measurement | Healthy controls | Seeded changes detected |
| --- | --- | --- |
| One CSS scroll action | 3/3 matched | 4/4, easing, duration, distance and stopped motion |
| Native interactions | 3/3 passed | 3/3, hover exit, scroll threshold and frozen playback |

These synthetic controls test the measurement helpers. Whole-site clone accuracy and gains over earlier releases require separate, paired studies. Inspect the [recorded counts and input hashes](docs/motion-pilot.json) before reusing a result.

<a id="install"></a>

## Install for Claude Code or Codex

Run the installer for the host CLIs on your `PATH`, then start a fresh session. No MCP server or WebMCP integration is required.

```bash
tmp=$(mktemp) && curl -LsSf -o "$tmp" https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh && bash "$tmp" && rm -f "$tmp"
```

For a local checkout, run `./install.sh` from the repository root. Use `--claude-only` or `--codex-only` to target one host.

The [skills.sh installation](README_detail/install.md#skillmd-only-copy-no-hooks) copies the selected skills. Named-state capture and diagnosis of supplied measurements can use an available browser or the saved evidence. Full-site rebuilding, recon and CLI motion measurements also need the complete runtime from a checkout or plugin installation. See [runtime setup and checks](README_detail/install.md#motion-runtime-in-installed-plugins).

**Example prompt** · Replace the URL with a page you have permission to reproduce.

```text
Use ui-reverse-engineering to rebuild https://example.com in React + Tailwind.
Write the implementation to ./out/. Compare the first paint, hero animation,
scroll reveals and hover states at 1440 px. Report unmeasured interactions.
```

<a id="try-it"></a>

## Try the CLI from a checkout

With Node 20+, npm, uv and Chrome installed, run `npm ci --ignore-scripts` in the repository. Use the checkout while npm publishing is paused. The [full toolchain](#requirements) is needed for page capture and QA.

| Task | Command | First file to open |
| --- | --- | --- |
| Inspect a live website | `node bin/ui-clone inspect "$REFERENCE"` | `result.json` links to the page inventory |
| Compare an element in motion | `node bin/ui-clone motion "$REFERENCE" --selector '.site-header' --against "$CANDIDATE"` | `motion.html` shows the curves, `motion.json` holds the observations |
| Compare two rendered pages | `node bin/ui-clone compare "$REFERENCE" "$CANDIDATE"` | `result.json` links to the visual checks |
| Prepare a page for the coding agent | `node bin/ui-clone clone "$REFERENCE"` | `result.json` describes the page handoff |

Set `REFERENCE` and `CANDIDATE` to the two page URLs and choose a selector present on both. For a reproducible first run without your own website, use the local [motion benchmark](scripts/verify/motion-benchmark.py).

```bash
uv run python scripts/verify/motion-benchmark.py --out tmp/motion-controls
```

Open `tmp/motion-controls/benchmark.html`. Use a new output directory for each run. The benchmark includes intentional easing, duration and distance changes, plus a stationary target.

**Does the CLI generate the entire website?** The `clone` command prepares evidence for the coding agent. Use the [agent workflow](#install) to write the implementation. A URL-only `compare` run provides a diagnostic report. [Read the CLI contract](docs/agent-cli.md) for source-bound verification.

<a id="what-it-recovers"></a>
<a id="how-the-pipeline-works"></a>

## What can the agent recover from a live URL?

- **Layout and assets.** Inspect the rendered DOM, CSS, typography, breakpoints, sticky elements, images, fonts and media references.
- **Animation.** Look for CSS keyframes, Web Animations, GSAP and ScrollTrigger timelines, Framer Motion springs, Webflow IX2 triggers and Lenis scrolling. Record which parameters are measured and which remain unknown.
- **Interactive surfaces.** Trace menus, preloaders and scroll-linked sections. Video, Lottie, Rive, canvas and WebGL can require separate playback or rendering checks.

The agent uses `python -m ui_clone.fast recon` to choose a DOM or GPU approach for each section. It can reuse measured CSS and sanitized markup with rebuilt behavior. Document that choice separately from a component rebuild. A static mirror or the original JavaScript runtime cannot establish an independent implementation.

<a id="verification-that-can-fail"></a>

## Does SSIM 1 mean the clone is identical?

**No.** A structural similarity score (SSIM) describes one image comparison under its recorded settings. Check absolute error (AE) for changed pixels, then inspect timing and response to input separately.

| Question | Evidence to compare |
| --- | --- |
| Did the hero appear at the right time? | First paint, font readiness, loader exit and intermediate frames on repeated visits |
| Does smooth scrolling feel the same? | Wheel delivery, the element that actually scrolls, position over time and response after reversing |
| Does a menu behave the same way? | Open the menu on both pages, confirm the pointer reaches the control, then compare hover entry and exit |

Run `python -m ui_clone.fast qa` against the implementation source and inspect `fast-qa.json`. Desktop scope checks 1440 px by default. Use `--scope responsive` for additional widths. Run the applicable motion and interaction checks and use `python -m ui_clone.fast completion` for the final verdict. Missing evidence can leave the result `INCOMPLETE` even when every settled screenshot passes.

[Diagnose an animation mismatch](docs/compare-website-animations.md) · [Guard against regressions](docs/motion-repair.md#guard-a-repair-against-regressions) · [Final QA](skills/ui-reverse-engineering/references/final-qa.md)

<a id="when-to-use-it"></a>
<a id="how-it-compares-with-open-source-alternatives"></a>

## Which website cloning tool should I use?

Choose by the input you have and the output you need.

| Starting point | Project to explore |
| --- | --- |
| Live URL and an implementation to rebuild or verify | [UI Clone Skills](#install) |
| Screenshot, mockup or screen recording | [Screenshot to Code](https://github.com/abi/screenshot-to-code) |
| A Next.js cloning template | [AI Website Cloner Template](https://github.com/JCodesMore/ai-website-cloner-template) |
| Reusable design tokens | [designlang](https://github.com/Manavarya09/design-extract) |
| A chat interface for generating a React app | [Open Lovable](https://github.com/firecrawl/open-lovable) |
| An offline copy of website files | [GoClone](https://github.com/goclone-dev/goclone) |

<a id="requirements"></a>

## Requirements

The supported development environments are macOS 14+ and Ubuntu 22.04+ (including WSL2). Native Windows is unsupported.

| Tool | Purpose |
| --- | --- |
| Node 20+, npm and Chrome | CLI and browser-based element recording |
| `uv` and Python 3.11+ | Recon, QA and metrics |
| `agent-browser` | Page capture and interactions |
| ImageMagick and `dssim` | Pixel and structural comparisons |
| `ffmpeg` | Video capture and frame extraction |

<a id="scope"></a>

## Documentation

- [Evaluate the three skills with Tessl](docs/skill-evaluations.md) · [Local tasks and scoring criteria](evals/)
- [Installation and troubleshooting](README_detail/install.md) · [FAQ and framework support](README_detail/faq.md)
- [CLI commands and output files](docs/agent-cli.md) · [Motion measurements](docs/motion.md) · [Local results and limits](docs/motion-pilot.md)
- [Security model](README_detail/security.md) · [Responsible use](README_detail/responsible-use.md) · [Changelog](CHANGELOG.md)

Only use pages and assets you are authorized to reproduce. Access restrictions, unavailable fonts, randomized scenes and protected media can limit what you can verify. Review the code, evidence and rights before deployment.

## License

[Apache-2.0](LICENSE.txt)
