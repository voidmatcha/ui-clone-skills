<h1 align="center">UI Clone Skills</h1>

<p align="center">
  <strong>코딩 에이전트에 URL을 주면, 애니메이션까지 살린 React + Tailwind 페이지로 돌려받습니다.</strong>
</p>

<p align="center">
  <a href="https://claude.com/product/claude-code"><img alt="Claude Code" src="https://img.shields.io/badge/Claude_Code-compatible-17191c?style=flat-square&amp;labelColor=17191c&amp;logo=anthropic&amp;logoColor=white"></a>
  <a href="https://github.com/openai/codex"><img alt="Codex" src="https://img.shields.io/badge/Codex-compatible-17191c?style=flat-square&amp;labelColor=17191c&amp;logo=openai&amp;logoColor=white"></a>
  <a href="https://www.npmjs.com/package/ui-clone-cli"><img alt="npm" src="https://img.shields.io/npm/v/ui-clone-cli?style=flat-square&amp;labelColor=17191c&amp;color=17191c"></a>
  <a href="https://github.com/voidmatcha/ui-clone-skills/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/voidmatcha/ui-clone-skills/ci.yml?branch=main&amp;label=CI&amp;style=flat-square&amp;labelColor=17191c"></a>
  <a href="./LICENSE.txt"><img alt="License" src="https://img.shields.io/github/license/voidmatcha/ui-clone-skills?style=flat-square&amp;labelColor=17191c&amp;color=17191c"></a>
</p>

<p align="center">
  <a href="README.md">🇺🇸 English</a> | <strong>🇰🇷 한국어</strong> | <a href="README.ja.md">🇯🇵 日本語</a> | <a href="README.zh-cn.md">🇨🇳 简体中文</a>
</p>

<!-- README-CANONICAL-REVISION: sha256=9fba62dfd04dede4be45b3753a7dbeb4acf86e30422f6c84ef02156f55496693; bytes=exact-README.md-UTF-8; translation-quality=not-attested -->

![연 가게 페이지와 다시 만든 페이지가 나란히 재생된다. 원본을 스캔하면 오른쪽에 복제본이 나타나고, 두 페이지가 스크롤되면서 천 네 장이 연 하나로 합쳐진다](.github/assets/kitefield.webp)

**UI Clone Skills**(`ui-clone-skills`)는 Claude Code와 Codex가 URL만으로 웹사이트를 복제하게 해 줍니다. 레이아웃, 글꼴, 이미지는 물론 스크롤, 호버, 인트로 애니메이션까지 만듭니다. 그런 다음 원본과 비교해 측정하고, 아직 다른 부분을 알려 줍니다.

<a id="install"></a>

## 빠른 시작

**1. 설치합니다.** macOS, Linux 또는 WSL2와 Node 22 이상이 필요합니다.

```bash
npx skills add voidmatcha/ui-clone-skills
```

**2. Claude Code나 Codex 세션을 새로 열고 요청합니다.**

```text
ui-reverse-engineering으로 https://example.com 복제해 줘
```

[설치 옵션과 문제 해결](README_detail/install.md)

처음 복제할 때 측정 도구를 `npx`로 받아 오고, `uv`나 `ffmpeg`처럼 더 필요한 것이 있으면 알려 줍니다. 한 번에 모두 준비하려면 [전체 설치 프로그램](README_detail/install.md)을 쓰세요.

### 이런 결과를 받습니다

바로 실행하고 고칠 수 있는 프로젝트와, 무엇을 쟀는지 적은 보고서를 받습니다. 아래는 위 영상에 나온 데모 페이지 보고서의 일부이고, `...`는 줄인 부분입니다. 확인하지 않은 항목도 보고서에 따로 나옵니다.

```text
- Width 1440, settled screenshots — RGB exact 6/6; measured 6, missing 0; SSIM mean 1.0, worst 1.0 (6 measured, 0 missing).
  - Compared RGB pixels — 0 changed out of 7776000, match fraction 1.0.
...
- Width 1440, reveal-trigger — pass; samples 5 pass, 0 fail, 0 unknown, 0 stale, 0 skipped; 5/5 measured.
```

<a id="what-it-recovers"></a>

## 스크린샷만 붙여 넣으면 안 되나요?

스크린샷에는 호버도, 스크롤도, 타이밍도 없습니다. 이 도구는 실제로 움직이는 페이지에서 시작합니다.

- **움직임도 다시 만듭니다.** 에이전트가 실제 사이트에서 CSS, GSAP, Framer Motion, Webflow, Lenis 애니메이션을 살펴봅니다.
- **고칠 수 있는 코드를 받습니다.** 원본 사이트의 스크립트가 들어 있지 않은 React + Tailwind 프로젝트가 내 폴더에 생깁니다.
- **"다 됐습니다"로 끝나지 않습니다.** 무엇이 맞고, 무엇이 다르고, 무엇을 재지 못했는지 보여 줍니다.
- **같은 순간끼리 비교합니다.** 인트로, 스크롤, 영상을 두 페이지에서 같은 시각에 멈출 수 있어, 잘못 만든 것인지 찍은 순간이 달랐던 것인지 가려냅니다.
- **눈대중 대신 측정합니다.** 픽셀과 움직임을 내 컴퓨터에서 비교하므로, 평소 검사에서는 스크린샷이나 영상 프레임을 모델에 보내지 않습니다.
- **이미 쓰는 에이전트에서 동작합니다.** 따로 열어야 할 웹 앱이 없습니다.

## 스크린샷 테스트가 놓치는 차이까지 잡아냅니다

![막대 두 개가 함께 출발하고 함께 멈춘다. 중간에는 15px 벌어진다.](docs/motion-gap.svg)

시작과 끝이 같으면 스크린샷 테스트는 통과합니다. **움직임 비교를 요청하면 UI Clone Skills가 그 사이의 차이까지 찾아냅니다.** [웹사이트 애니메이션 비교하기](docs/compare-website-animations.md)

<a id="skills"></a>

## 스킬 세 개

| 이렇게 요청하면 | 스킬 | 받는 것 |
| --- | --- | --- |
| "이 사이트 다시 만들어 줘", "CSS랑 타이밍 값 뽑아 줘" | [`ui-reverse-engineering`](skills/ui-reverse-engineering/SKILL.md) | QA 보고서가 포함된 React 프로젝트, 또는 요청한 값 |
| "이 호버랑 스크롤 녹화해 줘" | [`ui-capture`](skills/ui-capture/SKILL.md) | 상태별 스크린샷과 영상 |
| "내가 만든 건 왜 어색하지?" | [`visual-debug`](skills/visual-debug/SKILL.md) | 픽셀, 레이아웃, 스타일, 움직임의 차이 |

<a id="try-it"></a>

## 애니메이션 하나만 가져오기

사이트 전체를 복제하지 않아도 됩니다. 아래 명령은 요소 하나를 읽어, CSS에 붙여 넣을 이징 값을 출력합니다. 어느 폴더에서나 실행할 수 있습니다.

```console
$ npx ui-clone-cli check-motion --url https://example.com \
    --click '#open' --selector '.card' --property x --watch-ms 1200 --out tmp/card

"durationMs": 600,
"css": "cubic-bezier(0.20000002, 0.79999792, 0.19999833, 1.00000021)"
```

이 결과는 `cubic-bezier(.2, .8, .2, 1)`로 만든 시험 페이지에서 나왔습니다. [다른 옵션](skills/visual-debug/scripts/motion-fit/README.md)

곡선을 찾는 기능은 테스트에서 바로 쓸 수 있는 작은 라이브러리로도 제공합니다: [Matchakit](https://github.com/voidmatcha/matchakit)

## 자주 묻는 질문

**GSAP, Framer Motion, Webflow, Lenis로 만든 사이트도 되나요?** 됩니다. 실행 중인 페이지와 스크립트에서 시간과 이징을 읽고, 읽지 못한 값은 따로 알려 줍니다. [자세히](README_detail/faq.md#does-it-work-with-webflow--framer--gsap-built-sites)

**Next.js에서 쓸 수 있나요?** 쓸 수 있습니다. Next.js로 만들어 달라고 하거나, React 컴포넌트를 내 프로젝트로 옮기세요. [자세히](README_detail/faq.md#does-it-support-nextjs-and-tailwind-v4)

**다른 API 키가 필요한가요?** 필요 없습니다. 쓰고 있는 Claude Code나 Codex에서 실행되고, 측정은 내 컴퓨터에서 합니다. [자세히](README_detail/faq.md#does-it-need-openai-api-or-anything-besides-claude--codex)

<a id="when-to-use-it"></a>
<a id="how-it-compares-with-open-source-alternatives"></a>

## 알아 둘 점

- **남은 차이는 보고서에 나옵니다.** 멈춘 화면은 대개 원본과 가깝습니다. 반복 재생되는 영상, 흐르는 띠, 캔버스, 일부 호버와 클릭 효과는 다를 수 있습니다. [최종 검사 범위](skills/ui-reverse-engineering/references/final-qa.md)
- **복제해도 되는 것만 복제하세요.** 코드, 이미지, 글꼴의 권리를 확인할 책임은 사용자에게 있습니다. [책임 있는 사용](README_detail/responsible-use.md)

[FAQ](README_detail/faq.md) · [CLI](docs/agent-cli.md) · [모션 안내](docs/motion.md) · [보안](README_detail/security.md) · [변경 기록](CHANGELOG.md) · [Apache-2.0](LICENSE.txt)
