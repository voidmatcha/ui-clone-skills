<h1 align="center">UI Clone Skills</h1>

<p align="center">
  <strong>Give your coding agent a URL. Get the page back in React + Tailwind, with its animations.</strong>
</p>

<p align="center">
  <a href="https://claude.com/product/claude-code"><img alt="Claude Code" src="https://img.shields.io/badge/Claude_Code-compatible-17191c?style=flat-square&amp;labelColor=17191c&amp;logo=anthropic&amp;logoColor=white"></a>
  <a href="https://github.com/openai/codex"><img alt="Codex" src="https://img.shields.io/badge/Codex-compatible-17191c?style=flat-square&amp;labelColor=17191c&amp;logo=openai&amp;logoColor=white"></a>
  <a href="https://www.npmjs.com/package/ui-clone-cli"><img alt="npm" src="https://img.shields.io/npm/v/ui-clone-cli?style=flat-square&amp;labelColor=17191c&amp;color=17191c"></a>
  <a href="https://github.com/voidmatcha/ui-clone-skills/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/voidmatcha/ui-clone-skills/ci.yml?branch=main&amp;label=CI&amp;style=flat-square&amp;labelColor=17191c"></a>
  <a href="./LICENSE.txt"><img alt="License" src="https://img.shields.io/github/license/voidmatcha/ui-clone-skills?style=flat-square&amp;labelColor=17191c&amp;color=17191c"></a>
</p>

<p align="center">
  <strong>🇺🇸 English</strong> | <a href="README.ko.md">🇰🇷 한국어</a> | <a href="README.ja.md">🇯🇵 日本語</a> | <a href="README.zh-cn.md">🇨🇳 简体中文</a>
</p>

![A kite shop page and its rebuild playing side by side: the original is scanned, the rebuild appears, then four panels assemble into a kite as both pages scroll](.github/assets/kitefield.webp)

**UI Clone Skills** (`ui-clone-skills`) lets Claude Code and Codex clone a website from its URL: layout, fonts, images, and the scroll, hover and intro animations. Then it measures the rebuild against the original and tells you what still differs.

<a id="install"></a>

## Quick start

**1. Install.** You need Node 22+ on macOS, Linux or WSL2.

```bash
npx skills add voidmatcha/ui-clone-skills
```

**2. Open a new Claude Code or Codex session and ask.**

```text
Use ui-reverse-engineering to clone https://example.com
```

[Installation options and troubleshooting](README_detail/install.md)

The first rebuild fetches the measuring tool with `npx` and tells you if you need anything else, such as `uv` or `ffmpeg`. To set up everything at once, use the [full installer](README_detail/install.md).

### What you get back

A project you can run and edit, plus a report of what was measured. These lines are from the report for our demo page above; `...` marks lines left out. It also lists anything it did not check.

```text
- Width 1440, settled screenshots — RGB exact 6/6; measured 6, missing 0; SSIM mean 1.0, worst 1.0 (6 measured, 0 missing).
  - Compared RGB pixels — 0 changed out of 7776000, match fraction 1.0.
...
- Width 1440, reveal-trigger — pass; samples 5 pass, 0 fail, 0 unknown, 0 stale, 0 skipped; 5/5 measured.
```

<a id="what-it-recovers"></a>

## Why not just paste a screenshot?

A screenshot has no hover, scroll or timing. This starts from the running page.

- **It rebuilds the movement too.** The agent inspects CSS, GSAP, Framer Motion, Webflow and Lenis animations on the live site.
- **You get code you can edit.** A React + Tailwind project in your folder, without the original site's scripts.
- **It does not just say "done".** You see what matched, what differs and what could not be measured.
- **It compares the same moment.** Intros, scroll and videos can be held at one time on both pages, so you can tell a wrong rebuild from a badly timed screenshot.
- **It measures instead of watching.** Pixels and motion are compared on your computer, so routine checks do not send screenshots or video frames to the model.
- **It works in the agent you already use.** There is no separate web app to open.

## It catches what screenshot tests miss

![Two bars start and finish together. Halfway, they are 15 px apart.](docs/motion-gap.svg)

Same start, same end, so a screenshot test passes. **Ask for a motion check, and UI Clone Skills finds the gap in between.** [Compare website animations](docs/compare-website-animations.md)

<a id="skills"></a>

## Three skills

| Ask for | Skill | You get |
| --- | --- | --- |
| "Rebuild this site" or "get me its CSS and timing" | [`ui-reverse-engineering`](skills/ui-reverse-engineering/SKILL.md) | A React project with a QA report, or just the values you asked for |
| "Record this hover and the scroll" | [`ui-capture`](skills/ui-capture/SKILL.md) | Screenshots and video of each state |
| "Why does my version look off?" | [`visual-debug`](skills/visual-debug/SKILL.md) | What differs in pixels, layout, styles and motion |

<a id="try-it"></a>

## Take just one animation

You do not have to clone a whole site. This reads one element and prints the easing to paste into your CSS. It works from any folder:

```console
$ npx ui-clone-cli check-motion --url https://example.com \
    --click '#open' --selector '.card' --property x --watch-ms 1200 --out tmp/card

"durationMs": 600,
"css": "cubic-bezier(0.20000002, 0.79999792, 0.19999833, 1.00000021)"
```

This output is from a test page written with `cubic-bezier(.2, .8, .2, 1)`. [More options](skills/visual-debug/scripts/motion-fit/README.md)

The curve fitting is also a small library you can use in your own tests: [Matchakit](https://github.com/voidmatcha/matchakit).

## Questions

**Does it work with GSAP, Framer Motion, Webflow or Lenis?** Yes. It reads their timing and easing from the running page and its scripts, and lists any value it could not read. [More](README_detail/faq.md#does-it-work-with-webflow--framer--gsap-built-sites)

**Can I use the result in Next.js?** Yes. Ask for Next.js, or move the React components into your project. [More](README_detail/faq.md#does-it-support-nextjs-and-tailwind-v4)

**Do I need another API key?** No. It runs in your Claude Code or Codex, and the measuring runs on your computer. [More](README_detail/faq.md#does-it-need-openai-api-or-anything-besides-claude--codex)

<a id="when-to-use-it"></a>
<a id="how-it-compares-with-open-source-alternatives"></a>

## Good to know

- **The report shows what is left.** Still screens usually come out close. Looping video, marquees, canvas and some hover or click effects can still differ. [What the final check covers](skills/ui-reverse-engineering/references/final-qa.md)
- **Only copy what you may copy.** You are responsible for rights to code, images and fonts. [Responsible use](README_detail/responsible-use.md)

[FAQ](README_detail/faq.md) · [CLI](docs/agent-cli.md) · [Motion guide](docs/motion.md) · [Security](README_detail/security.md) · [Changelog](CHANGELOG.md) · [Apache-2.0](LICENSE.txt)
