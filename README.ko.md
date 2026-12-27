<h1 align="center">UI Clone Skills</h1>

<p align="center">
  <strong>코딩 에이전트에 URL을 주면 페이지의 애니메이션까지 React + Tailwind로 재현합니다.</strong>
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

![연 상점 페이지와 재구현한 페이지가 나란히 재생되는 화면: 원본을 스캔한 뒤 재구현본이 나타나고, 두 페이지를 스크롤하면 패널 네 개가 연 모양으로 조립됩니다](.github/assets/kitefield.webp)

**UI Clone Skills**(`ui-clone-skills`)를 사용하면 Claude Code와 Codex가 URL만으로 웹사이트를 복제할 수 있습니다. 레이아웃, 폰트, 이미지뿐만 아니라 스크롤, 호버, 인트로 애니메이션까지 함께 복제합니다. 그다음 재구현한 결과물을 원본과 비교 측정해 아직 다른 부분을 알려줍니다.

<a id="install"></a>

## 빠른 시작

**1. 설치합니다.** macOS, Linux 또는 WSL2 환경에 Node 22 이상이 필요합니다.

```bash
npx skills add voidmatcha/ui-clone-skills
```

**2. 새 Claude Code 또는 Codex 세션을 열고 요청합니다.**

```text
Use ui-reverse-engineering to clone https://example.com
```

[설치 옵션 및 문제 해결](README_detail/install.md)

처음 사이트를 재구현할 때는 `npx`로 측정 tool을 받아오며, `uv`나 `ffmpeg`처럼 추가로 필요한 항목이 있으면 알려줍니다. 필요한 항목을 한 번에 모두 설치하려면 [전체 설치 프로그램](README_detail/install.md)을 사용합니다.

### 생성되는 결과물

직접 실행하고 수정할 수 있는 프로젝트와 측정 결과 리포트를 받게 됩니다. 아래 내용은 위 데모 페이지의 리포트에서 발췌한 것이며, `...`은 생략된 줄을 나타냅니다. 확인하지 않은 항목도 함께 표시합니다.

```text
- Width 1440, settled screenshots — RGB exact 6/6; measured 6, missing 0; SSIM mean 1.0, worst 1.0 (6 measured, 0 missing).
  - Compared RGB pixels — 0 changed out of 7776000, match fraction 1.0.
...
- Width 1440, reveal-trigger — pass; samples 5 pass, 0 fail, 0 unknown, 0 stale, 0 skipped; 5/5 measured.
```

<a id="what-it-recovers"></a>

## 스크린샷만으로는 놓치는 것들

스크린샷 한 장으로는 마우스를 올리거나 스크롤할 때 화면이 언제, 어떻게 움직이는지 알 수 없습니다. UI Clone Skills는 실행 중인 페이지를 직접 분석합니다.

- **움직임까지 재구현합니다.** 에이전트가 실제 사이트에서 CSS, GSAP, Framer Motion, Webflow, Lenis 애니메이션을 분석합니다.
- **수정 가능한 코드를 받습니다.** 원본 사이트의 script 없이 작업 폴더에 React + Tailwind 프로젝트를 생성합니다.
- **비교 결과를 보고서로 남깁니다.** 원본과 일치한 부분, 달랐던 부분, 측정하지 못한 부분을 구분해 보여 줍니다.
- **같은 시점을 비교합니다.** 인트로, 스크롤, 동영상을 두 페이지에서 동일한 시점에 멈춰 두고 비교할 수 있어, 재구현이 잘못된 것인지 스크린샷을 찍은 시점이 어긋난 것인지 구분할 수 있습니다.
- **눈으로 보는 대신 수치로 측정합니다.** 픽셀과 모션을 로컬 컴퓨터에서 직접 비교하므로, 일반 검사에서는 스크린샷이나 동영상 프레임을 모델에 전송하지 않습니다.
- **이미 사용 중인 에이전트에서 동작합니다.** 별도의 웹 앱을 열 필요가 없습니다.

## 스크린샷 테스트가 놓치는 차이를 찾아냅니다

![두 막대가 같은 시점에 시작해 같은 시점에 끝납니다. 하지만 중간 지점에서는 15 px 차이가 납니다.](docs/motion-gap.svg)

시작과 끝이 같기 때문에 스크린샷 테스트는 통과합니다. **모션 검사를 요청하면 UI Clone Skills가 그 사이의 차이를 찾아냅니다.** [웹사이트 애니메이션 비교하기](docs/compare-website-animations.md)

<a id="skills"></a>

## 세 가지 skill

| 요청 예시 | Skill | 결과물 |
| --- | --- | --- |
| "이 사이트를 재구현해줘" 또는 "CSS와 타이밍 값을 뽑아줘" | [`ui-reverse-engineering`](skills/ui-reverse-engineering/SKILL.md) | QA 리포트가 포함된 React 프로젝트 또는 요청한 값만 추출한 결과 |
| "이 호버와 스크롤을 기록해줘" | [`ui-capture`](skills/ui-capture/SKILL.md) | 각 상태의 스크린샷과 동영상 |
| "내가 만든 버전이 왜 어색해 보일까?" | [`visual-debug`](skills/visual-debug/SKILL.md) | 픽셀, 레이아웃, 스타일, 모션에서 달라진 부분 |

<a id="try-it"></a>

## 애니메이션 하나만 추출하기

사이트 전체를 복제할 필요는 없습니다. 아래 명령은 요소 하나의 움직임을 읽어 CSS에 바로 붙여 넣을 수 있는 easing 값을 출력합니다. 어느 폴더에서나 실행할 수 있습니다.

```console
$ npx ui-clone-cli check-motion --url https://example.com \
    --click '#open' --selector '.card' --property x --watch-ms 1200 --out tmp/card

"durationMs": 600,
"css": "cubic-bezier(0.20000002, 0.79999792, 0.19999833, 1.00000021)"
```

이 출력은 `cubic-bezier(.2, .8, .2, 1)`로 작성된 테스트 페이지에서 얻은 결과입니다. [추가 옵션 보기](skills/visual-debug/scripts/motion-fit/README.md)

직접 작성한 테스트에서 곡선 피팅을 쓰려면 소형 라이브러리 [Matchakit](https://github.com/voidmatcha/matchakit)을 사용할 수 있습니다.

## 자주 묻는 질문

**GSAP, Framer Motion, Webflow, Lenis에서도 동작합니까?** 네, 동작합니다. 실행 중인 페이지와 script에서 타이밍과 easing 값을 읽어오며, 읽지 못한 값은 별도로 표시합니다. [자세히 보기](README_detail/faq.md#does-it-work-with-webflow--framer--gsap-built-sites)

**결과물을 Next.js에서 사용할 수 있습니까?** 네, 가능합니다. Next.js로 생성해 달라고 요청하거나, 생성된 React 컴포넌트를 기존 프로젝트로 옮겨 사용할 수 있습니다. [자세히 보기](README_detail/faq.md#does-it-support-nextjs-and-tailwind-v4)

**별도의 API 키가 필요합니까?** 아니요, 필요하지 않습니다. 사용 중인 Claude Code나 Codex 안에서 동작하며, 측정은 로컬 컴퓨터에서 실행됩니다. [자세히 보기](README_detail/faq.md#does-it-need-openai-api-or-anything-besides-claude--codex)

<a id="when-to-use-it"></a>
<a id="how-it-compares-with-open-source-alternatives"></a>

## 알아둘 점

- **남은 차이는 리포트에 표시됩니다.** 정적인 화면은 대체로 비슷하게 재구현됩니다. 다만 반복 재생 동영상, 마키(marquee), 캔버스(canvas), 일부 호버나 클릭 효과에는 차이가 남을 수 있습니다. [최종 검사 범위 보기](skills/ui-reverse-engineering/references/final-qa.md)
- **복제할 권한이 있는 사이트만 복제합니다.** 코드, 이미지, 폰트에 관한 권리 문제는 사용자가 책임집니다. [책임 있는 사용 안내](README_detail/responsible-use.md)

[FAQ](README_detail/faq.md) | [CLI](docs/agent-cli.md) | [모션 가이드](docs/motion.md) | [보안](README_detail/security.md) | [변경 이력](CHANGELOG.md) | [Apache-2.0](LICENSE.txt)
