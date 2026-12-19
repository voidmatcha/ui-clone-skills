<h1 align="center">UI Clone Skills</h1>

<p align="center">
  <strong>실제 웹사이트를 React + Tailwind로 재구현하고 움직임을 비교하세요.</strong>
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
  <a href="README.md">🇺🇸 English</a> | <strong>🇰🇷 한국어</strong> | <a href="README.ja.md">🇯🇵 日本語</a> | <a href="README.zh-cn.md">🇨🇳 简体中文</a>
</p>

<!-- README-CANONICAL-REVISION: sha256=b97bec0068ec896a3892967e7721d9d731c390f6e67a587a0fae3c9ca8c1166a; bytes=exact-README.md-UTF-8; translation-quality=not-attested -->

**UI Clone Skills**(`ui-clone-skills`)는 Claude Code와 Codex에서 웹사이트 복제와 시각적 회귀 테스트에 쓰는 세 가지 에이전트 스킬 모음입니다. 실제 URL을 열어 화면과 상호작용을 기록하고 React + Tailwind로 재구현하거나, 이미 만든 페이지를 원본과 비교할 수 있습니다.

[설치](#install) · [CLI 시작하기](#try-it) · [스크롤 애니메이션 비교](docs/motion.md) · [검증 결과](#measured-results) · [자주 묻는 질문](README_detail/faq.md)

<a id="skills"></a>

| 하고 싶은 일 | 사용할 스킬 | 결과물 |
| --- | --- | --- |
| 웹사이트 복제 또는 분석하기 | [`ui-reverse-engineering`](skills/ui-reverse-engineering/SKILL.md) | React 복제본과 검증 결과 또는 요청한 CSS, 에셋, 애니메이션 타이밍 |
| 첫 화면 애니메이션, 호버, 스크롤할 때 나타나는 요소 기록하기 | [`ui-capture`](skills/ui-capture/SKILL.md) | 요청한 상태별 원본 스크린샷, 영상, 상호작용 기록 |
| 복제한 화면이나 움직임이 다른 이유 찾기 | [`visual-debug`](skills/visual-debug/SKILL.md) | 픽셀, 레이아웃, 계산된 스타일과 움직임의 차이, 수정 결과를 검증하는 방법 |

<a id="why-it-is-different"></a>

## 재생 시간이 같은 애니메이션이 왜 다르게 보일까요?

[로컬 테스트](docs/motion-pilot.md)에서 두 라벨은 모두 **500ms 동안 세로로 80px** 이동합니다. 절반인 250ms 시점에 원본은 **25.23px**, 비교 대상은 **40px** 이동했습니다. 이징 곡선이 달라서 생긴 **14.77px** 차이는 시작과 끝 화면만 비교하면 놓치게 됩니다.

[![250ms 시점에 원본은 세로로 25.23px, 비교 대상은 40px 이동합니다. 500ms에는 모두 80px에 도달합니다.](docs/motion-example.svg)](docs/motion-demo.html)

[대화형 보고서](docs/motion-demo.html)를 내려받아 브라우저에서 열면 21개 시점의 값을 살펴볼 수 있습니다. 저장소에 포함된 테스트 페이지로 [직접 재현](docs/motion-checks.md#reproduce-the-local-checks)할 수도 있습니다. 이 예제에서 측정한 범위는 CSS 전환 한 가지입니다.

<a id="measured-results"></a>

## 어떤 결과가 검증되었나요?

[2026년 12월 14일 로컬 실험](docs/motion-pilot.md)에 다음 대조 실험의 입력, 브라우저 버전, 실패와 재현 방법을 기록했습니다.

| 측정 범위 | 정상 대조군 | 주입한 변화 탐지 |
| --- | --- | --- |
| CSS 스크롤 동작 한 가지 | 3/3 일치 | 4/4, 이징·재생 시간·이동 거리·동작 정지 |
| 실제 입력 상호작용 | 3/3 통과 | 3/3, 호버 이탈·스크롤 임계값·재생 정지 |

이 합성 대조군은 측정 도구를 검증합니다. 전체 사이트 복제 정확도와 이전 릴리즈 대비 개선은 별도의 대응 비교 실험이 필요합니다. 결과를 인용하기 전에 [측정 건수와 입력 해시](docs/motion-pilot.json)를 확인하세요.

<a id="install"></a>

## Claude Code와 Codex에 설치하기

설치 스크립트가 `PATH`에서 찾은 호스트 CLI에 플러그인을 등록합니다. 설치 후 새 세션을 시작하세요. MCP 서버나 WebMCP 연동은 필요 없습니다.

```bash
tmp=$(mktemp) && curl -LsSf -o "$tmp" https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh && bash "$tmp" && rm -f "$tmp"
```

로컬에 저장소가 있다면 루트에서 `./install.sh`를 실행하세요. 한쪽에만 설치하려면 `--claude-only` 또는 `--codex-only`를 사용하세요.

[skills.sh 설치](README_detail/install.md#skillmd-only-copy-no-hooks)는 선택한 스킬을 복사합니다. 지정한 상태의 캡처는 사용 가능한 브라우저로, 제공된 측정값의 진단은 저장된 근거로 진행할 수 있습니다. 전체 사이트 재구현, recon, CLI 모션 측정에는 체크아웃 또는 플러그인 설치본의 전체 실행 환경도 필요합니다. [실행 환경 설정과 확인 방법](README_detail/install.md#motion-runtime-in-installed-plugins)을 참고하세요.

**프롬프트 예시** · 복제 권한이 있는 페이지의 URL로 바꿔 사용하세요.

```text
ui-reverse-engineering으로 https://example.com 페이지를 React + Tailwind로 재구현해 줘.
결과는 ./out/에 저장하고, 너비 1440px에서 첫 페인트, 첫 화면 애니메이션,
스크롤할 때 나타나는 요소와 호버 상태를 원본과 비교해 줘. 측정하지 못한 상호작용도 알려 줘.
```

<a id="try-it"></a>

## 로컬 저장소에서 CLI 시작하기

Node 20+, npm, uv, Chrome을 설치하고 저장소에서 `npm ci --ignore-scripts`를 실행하세요. npm 배포를 일시 중단한 동안은 로컬 저장소의 CLI를 사용하세요. 전체 페이지 캡처와 QA에는 [추가 도구](#requirements)가 필요합니다.

| 작업 | 명령 | 먼저 열 파일 |
| --- | --- | --- |
| 웹사이트 분석 | `node bin/ui-clone inspect "$REFERENCE"` | `result.json`에서 페이지 분석 자료 확인 |
| 특정 요소의 움직임 비교 | `node bin/ui-clone motion "$REFERENCE" --selector '.site-header' --against "$CANDIDATE"` | `motion.html`에서 곡선을 살펴보고 `motion.json`에서 측정값 확인 |
| 렌더링된 두 페이지 비교 | `node bin/ui-clone compare "$REFERENCE" "$CANDIDATE"` | `result.json`에서 화면 비교 결과 확인 |
| 에이전트의 페이지 구현 준비 | `node bin/ui-clone clone "$REFERENCE"` | `result.json`에서 구현에 필요한 자료 확인 |

`REFERENCE`와 `CANDIDATE`에 두 페이지의 URL을 지정하고 양쪽에 존재하는 선택자를 사용하세요. 별도 웹사이트 없이 시작하려면 [로컬 모션 벤치마크](scripts/verify/motion-benchmark.py)를 실행하세요.

```bash
uv run python scripts/verify/motion-benchmark.py --out tmp/motion-controls
```

`tmp/motion-controls/benchmark.html`을 여세요. 실행할 때마다 새 출력 디렉터리를 지정하세요. 벤치마크에는 이징, 재생 시간, 이동 거리를 의도적으로 바꾼 사례와 요소가 움직이지 않는 사례가 포함됩니다.

**CLI가 웹사이트 전체를 만들어 주나요?** `clone` 명령은 코딩 에이전트가 구현에 쓸 자료를 준비합니다. 코드를 작성하려면 [에이전트에 요청](#install)하세요. URL만 지정한 `compare`는 진단 보고서를 제공합니다. 구현 소스까지 연결해 검증하는 방법은 [CLI 문서](docs/agent-cli.md)에 있습니다.

<a id="what-it-recovers"></a>
<a id="how-the-pipeline-works"></a>

## URL로 어떤 정보를 확인할 수 있나요?

- **레이아웃과 에셋** — 렌더링된 DOM, CSS, 글꼴, 반응형 분기점, 고정 요소, 이미지와 미디어 참조를 조사합니다.
- **애니메이션** — CSS 키프레임, Web Animations, GSAP과 ScrollTrigger 타임라인, Framer Motion 스프링, Webflow IX2 트리거와 Lenis 스크롤을 살펴봅니다. 측정한 값과 아직 확인하지 못한 값을 구분해 기록합니다.
- **상호작용** — 메뉴, 로딩 화면, 스크롤에 연동된 섹션을 추적합니다. 영상, Lottie, Rive, 캔버스, WebGL은 재생이나 렌더링을 따로 확인해야 할 수 있습니다.

에이전트는 `python -m ui_clone.fast recon`으로 각 섹션에 맞는 DOM 또는 GPU 구현 방식을 선택합니다. 원본 스크립트를 제거한 마크업과 측정한 CSS를 재사용하고 동작을 새로 구현할 수 있습니다. 이 경우 컴포넌트를 새로 작성한 섹션과 구분해 기록합니다. 정적 미러나 원본 JavaScript 런타임을 실행한 결과만으로는 독립적인 구현을 검증할 수 없습니다.

<a id="verification-that-can-fail"></a>

## SSIM이 1이면 복제본이 원본과 완전히 같은가요?

**아니요.** 구조적 유사도(SSIM)는 기록된 조건에서 두 이미지를 비교한 값입니다. 절대 오차(AE)로 달라진 픽셀을 확인하고, 애니메이션의 시점과 입력에 대한 반응을 따로 비교하세요.

| 확인할 질문 | 비교할 근거 |
| --- | --- |
| 첫 화면이 같은 시점에 나타났나요? | 여러 번 방문해 기록한 첫 페인트, 폰트 로딩, 로딩 화면 종료, 중간 프레임 |
| 부드러운 스크롤의 느낌이 같은가요? | 휠 입력 전달, 실제로 스크롤되는 요소, 시간별 위치, 방향을 바꾼 뒤의 반응 |
| 메뉴가 같은 방식으로 동작하나요? | 양쪽에서 메뉴를 열고 포인터가 대상에 닿는지 확인한 뒤 호버 진입·이탈 비교 |

구현 소스를 지정해 `python -m ui_clone.fast qa`를 실행하고 `fast-qa.json`을 확인하세요. 기본 데스크톱 검증 너비는 1440px입니다. 여러 너비에서 확인하려면 `--scope responsive`를 사용하세요. 해당 페이지에 필요한 모션과 상호작용을 검사한 뒤 `python -m ui_clone.fast completion`으로 최종 판정을 확인하세요. 정지 화면 검사를 모두 통과해도 필수 근거가 빠지면 `INCOMPLETE`로 남을 수 있습니다.

[애니메이션 차이 진단](docs/compare-website-animations.md) · [회귀 방지](docs/motion-repair.md#guard-a-repair-against-regressions) · [최종 QA](skills/ui-reverse-engineering/references/final-qa.md)

<a id="when-to-use-it"></a>
<a id="how-it-compares-with-open-source-alternatives"></a>

## 웹사이트 복제 도구는 어떻게 고르나요?

가지고 있는 자료와 원하는 결과에 따라 선택하세요.

| 출발점 | 살펴볼 프로젝트 |
| --- | --- |
| 실제 URL과 재구현하거나 검증할 페이지 | [UI Clone Skills](#install) |
| 스크린샷, 목업, 화면 녹화 | [Screenshot to Code](https://github.com/abi/screenshot-to-code) |
| Next.js 복제 템플릿 | [AI Website Cloner Template](https://github.com/JCodesMore/ai-website-cloner-template) |
| 재사용할 디자인 토큰 | [designlang](https://github.com/Manavarya09/design-extract) |
| 채팅으로 React 앱 생성 | [Open Lovable](https://github.com/firecrawl/open-lovable) |
| 웹사이트 파일의 오프라인 사본 | [GoClone](https://github.com/goclone-dev/goclone) |

<a id="requirements"></a>

## 실행 환경

지원 환경은 macOS 14+와 Ubuntu 22.04+입니다. WSL2에서도 사용할 수 있습니다. Windows 네이티브 환경은 지원하지 않습니다.

| 도구 | 용도 |
| --- | --- |
| Node 20+, npm, Chrome | CLI 실행과 브라우저 기반 요소 기록 |
| `uv`, Python 3.11+ | 사전 조사, QA, 지표 계산 |
| `agent-browser` | 페이지 캡처와 상호작용 |
| ImageMagick, `dssim` | 픽셀과 구조 비교 |
| `ffmpeg` | 영상 캡처와 프레임 추출 |

<a id="scope"></a>

## 문서

- [Tessl로 세 스킬 평가하기](docs/skill-evaluations.md) · [로컬 과제와 채점 기준](evals/)
- [설치와 문제 해결](README_detail/install.md) · [자주 묻는 질문과 프레임워크 지원](README_detail/faq.md)
- [CLI 명령과 출력 파일](docs/agent-cli.md) · [모션 측정](docs/motion.md) · [로컬 실험 결과와 한계](docs/motion-pilot.md)
- [보안 모델](README_detail/security.md) · [책임 있는 사용](README_detail/responsible-use.md) · [변경 이력](CHANGELOG.md)

재현할 권한이 있는 페이지와 에셋만 사용하세요. 접근 제한, 사용할 수 없는 글꼴, 무작위로 변하는 장면, 보호된 미디어는 검증 범위를 제한할 수 있습니다. 배포 전에 코드와 검증 자료, 이용 권한을 검토하세요.

## 라이선스

[Apache-2.0](LICENSE.txt)
