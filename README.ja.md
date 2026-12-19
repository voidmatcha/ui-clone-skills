<h1 align="center">UI Clone Skills</h1>

<p align="center">
  <strong>公開サイトを React + Tailwind で再構築し、その動きを比較する。</strong>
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
  <a href="README.md">🇺🇸 English</a> | <a href="README.ko.md">🇰🇷 한국어</a> | <strong>🇯🇵 日本語</strong> | <a href="README.zh-cn.md">🇨🇳 简体中文</a>
</p>

<!-- README-CANONICAL-REVISION: sha256=b97bec0068ec896a3892967e7721d9d731c390f6e67a587a0fae3c9ca8c1166a; bytes=exact-README.md-UTF-8; translation-quality=not-attested -->

**UI Clone Skills** (`ui-clone-skills`) は、サイトの再構築とビジュアル回帰テストに使える三つの Agent Skills を Claude Code と Codex に提供します。公開 URL を起点に、表示されたページのキャプチャ、React + Tailwind での再構築、既存の実装と原本の比較ができます。

[インストール](#install) · [CLI を試す](#try-it) · [スクロールアニメーションを比較する](docs/motion.md) · [検証結果](#measured-results) · [FAQ](README_detail/faq.md)

<a id="skills"></a>

| やりたいこと | 最初に使うスキル | 得られるもの |
| --- | --- | --- |
| 公開サイトを再現または分析する | [`ui-reverse-engineering`](skills/ui-reverse-engineering/SKILL.md) | React による再現と検証結果、または指定した CSS、アセット、アニメーションのタイミング |
| Hero アニメーション、ホバー、スクロール時の表示を記録する | [`ui-capture`](skills/ui-capture/SKILL.md) | 指定した状態のリファレンス画像、動画、操作の証拠 |
| 再構築したページの見た目や動きが異なる理由を調べる | [`visual-debug`](skills/visual-debug/SKILL.md) | ピクセル、レイアウト、計算済みスタイル、動きの差分と、修正を検証する手順 |

<a id="why-it-is-different"></a>

## 同じ時間のアニメーションでも見た目が異なるのはなぜ？

[ローカルテスト](docs/motion-pilot.md)では、二つのラベルがそれぞれ **500 ms で縦に 80 px** 移動します。中間時点での移動距離は、リファレンスが **25.23 px**、比較対象が **40 px** です。イージング曲線の違いによって **14.77 px** の差が生じます。最初と最後のフレームだけを比較すると、この差を見落とします。

[![250 ms 時点の垂直移動距離はリファレンスが 25.23 px、比較対象が 40 px。どちらも 500 ms で 80 px に到達します。](docs/motion-example.svg)](docs/motion-demo.html)

[対話型レポートをダウンロード](docs/motion-demo.html)し、ローカルで開くと 21 個のサンプルを確認できます。同梱のフィクスチャで[実験を再現](docs/motion-checks.md#reproduce-the-local-checks)できます。この例は一つの CSS トランジションを測定しています。

<a id="measured-results"></a>

## どの結果が検証されていますか？

[2026年12月14日のローカル実験](docs/motion-pilot.md)に、次の対照実験の入力、ブラウザーのバージョン、失敗と再現手順を記録しています。

| 測定対象 | 正常な対照 | 注入した変化の検出 |
| --- | --- | --- |
| 1つの CSS スクロール動作 | 3/3 一致 | 4/4、イージング・再生時間・移動距離・動作停止 |
| 実際の入力による操作 | 3/3 合格 | 3/3、ホバー終了・スクロール閾値・再生停止 |

この合成対照は測定ツールを検証します。サイト全体の再現精度と旧リリースからの改善には、別の対応比較実験が必要です。結果を引用する前に[測定件数と入力ハッシュ](docs/motion-pilot.json)を確認してください。

<a id="install"></a>

## Claude Code または Codex にインストールする

`PATH` にあるホスト CLI 向けにインストーラーを実行し、新しいセッションを開始します。MCP サーバーや WebMCP との連携は不要です。

```bash
tmp=$(mktemp) && curl -LsSf -o "$tmp" https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh && bash "$tmp" && rm -f "$tmp"
```

ローカルのチェックアウトでは、リポジトリのルートで `./install.sh` を実行します。`--claude-only` または `--codex-only` で対象のホストを指定できます。

[skills.sh でのインストール](README_detail/install.md#skillmd-only-copy-no-hooks)は選択したスキルをコピーします。指定状態のキャプチャーは利用可能なブラウザーで、提供された測定値の診断は保存済みの証拠から実行できます。サイト全体の再構築、recon、CLI によるモーション測定には、チェックアウトまたはプラグインに含まれる完全なランタイムも必要です。[ランタイムのセットアップと確認](README_detail/install.md#motion-runtime-in-installed-plugins)を参照してください。

**プロンプトの例** · URL は、複製する権限のあるページに置き換えてください。

```text
ui-reverse-engineering を使って https://example.com を React + Tailwind で再構築してください。
実装の出力先は ./out/ にしてください。1440 px で最初の描画、Hero アニメーション、
スクロール時の表示、ホバー状態を比較し、未測定の操作も報告してください。
```

<a id="try-it"></a>

## チェックアウトしたリポジトリで CLI を試す

Node 20+、npm、uv、Chrome をインストールし、リポジトリ内で `npm ci --ignore-scripts` を実行します。npm への公開を停止している間は、チェックアウトしたコードを使ってください。ページのキャプチャと QA には[必要なツール一式](#requirements)を用意してください。

| タスク | コマンド | 最初に開くファイル |
| --- | --- | --- |
| 公開サイトを調査する | `node bin/ui-clone inspect "$REFERENCE"` | `result.json` にページの調査結果へのリンクがあります |
| 動いている要素を比較する | `node bin/ui-clone motion "$REFERENCE" --selector '.site-header' --against "$CANDIDATE"` | `motion.html` に曲線、`motion.json` に観測結果が含まれます |
| 表示された二つのページを比較する | `node bin/ui-clone compare "$REFERENCE" "$CANDIDATE"` | `result.json` にビジュアルチェックへのリンクがあります |
| コーディングエージェント用の資料を用意する | `node bin/ui-clone clone "$REFERENCE"` | `result.json` にページの引き継ぎ情報が含まれます |

`REFERENCE` と `CANDIDATE` に二つのページの URL を設定し、両方に存在するセレクターを選びます。自分のサイトを使わずに再現可能な初回実行を試すには、ローカルの[モーションベンチマーク](scripts/verify/motion-benchmark.py)を使ってください。

```bash
uv run python scripts/verify/motion-benchmark.py --out tmp/motion-controls
```

`tmp/motion-controls/benchmark.html` を開きます。実行ごとに新しい出力ディレクトリを使ってください。ベンチマークには、イージング、所要時間、移動距離を意図的に変えたケースと、静止した対象が含まれます。

**CLI はサイト全体を生成する？** `clone` コマンドは、コーディングエージェント用の証拠を用意します。実装の作成には[エージェントのワークフロー](#install)を使います。URL だけを指定した `compare` は診断レポートを出力します。実装ソースに基づく検証については、[CLI 契約](docs/agent-cli.md)を参照してください。

<a id="what-it-recovers"></a>
<a id="how-the-pipeline-works"></a>

## 公開 URL から何を取得できる？

- **レイアウトとアセット。** 表示された DOM、CSS、文字組み、ブレークポイント、追従要素、画像、フォント、メディアの参照先を調べます。
- **アニメーション。** CSS キーフレーム、Web Animations、GSAP と ScrollTrigger のタイムライン、Framer Motion のスプリング、Webflow IX2 のトリガー、Lenis のスクロールを調べます。測定済みのパラメーターと、不明なままのパラメーターを記録します。
- **操作できる領域。** メニュー、プリローダー、スクロールに連動するセクションを追跡します。動画、Lottie、Rive、canvas、WebGL には、個別の再生や描画の確認が必要な場合があります。

エージェントは `python -m ui_clone.fast recon` で、セクションごとに DOM または GPU のアプローチを選びます。測定した CSS とスクリプトなどを除去したマークアップを再利用し、動作を再構築できます。その選択はコンポーネントの再構築と区別して記録してください。静的ミラーや原本の JavaScript ランタイムからは、独立した実装であることを立証できません。

<a id="verification-that-can-fail"></a>

## SSIM が 1 なら完全に一致している？

**いいえ。** 構造的類似性のスコア（SSIM）が示すのは、記録された条件で行った一回の画像比較です。絶対誤差（AE）で変化したピクセルを確認し、タイミングと入力への応答も個別に調べてください。

| 確かめたいこと | 比較する証拠 |
| --- | --- |
| Hero は正しいタイミングで表示されたか？ | 繰り返し訪問した際の最初の描画、フォントの準備完了、ローダーの終了、中間フレーム |
| スムーズスクロールの感触は同じか？ | ホイール入力の伝達、実際にスクロールする要素、時間ごとの位置、逆方向に動かした後の応答 |
| メニューは同じように動作するか？ | 両方のページでメニューを開き、ポインターが操作対象に届くことを確認し、ホバーの開始と終了を比較 |

実装ソースを対象に `python -m ui_clone.fast qa` を実行し、`fast-qa.json` を確認します。デスクトップの対象幅は既定で 1440 px です。ほかの幅も確認するには `--scope responsive` を使います。該当するモーションと操作のチェックを実行し、`python -m ui_clone.fast completion` で最終判定を取得します。証拠が不足していると、静止状態のスクリーンショットがすべて合格しても結果は `INCOMPLETE` になり得ます。

[アニメーションの不一致を診断する](docs/compare-website-animations.md) · [回帰を防ぐ](docs/motion-repair.md#guard-a-repair-against-regressions) · [最終 QA](skills/ui-reverse-engineering/references/final-qa.md)

<a id="when-to-use-it"></a>
<a id="how-it-compares-with-open-source-alternatives"></a>

## サイトの再構築にはどのツールを使えばよい？

手元にある入力と、必要な出力に合わせて選んでください。

| 出発点 | 調べるプロジェクト |
| --- | --- |
| 再構築または検証する公開 URL と実装 | [UI Clone Skills](#install) |
| スクリーンショット、モックアップ、画面録画 | [Screenshot to Code](https://github.com/abi/screenshot-to-code) |
| Next.js のサイト再構築テンプレート | [AI Website Cloner Template](https://github.com/JCodesMore/ai-website-cloner-template) |
| 再利用できるデザイントークン | [designlang](https://github.com/Manavarya09/design-extract) |
| React アプリを生成するチャット画面 | [Open Lovable](https://github.com/firecrawl/open-lovable) |
| サイトのファイルのオフラインコピー | [GoClone](https://github.com/goclone-dev/goclone) |

<a id="requirements"></a>

## 必要な環境

サポートする開発環境は macOS 14+ と Ubuntu 22.04+（WSL2 を含む）です。ネイティブ Windows はサポートしていません。

| ツール | 用途 |
| --- | --- |
| Node 20+、npm、Chrome | CLI とブラウザーでの要素の記録 |
| `uv` と Python 3.11+ | 調査、QA、指標の計算 |
| `agent-browser` | ページのキャプチャと操作 |
| ImageMagick と `dssim` | ピクセルと構造の比較 |
| `ffmpeg` | 動画のキャプチャとフレームの抽出 |

<a id="scope"></a>

## ドキュメント

- [Tessl で 3 つのスキルを評価する](docs/skill-evaluations.md) · [ローカル課題と採点基準](evals/)
- [インストールとトラブルシューティング](README_detail/install.md) · [FAQ とフレームワークのサポート](README_detail/faq.md)
- [CLI コマンドと出力ファイル](docs/agent-cli.md) · [モーション測定](docs/motion.md) · [ローカルの結果と限界](docs/motion-pilot.md)
- [セキュリティモデル](README_detail/security.md) · [責任ある利用](README_detail/responsible-use.md) · [変更履歴](CHANGELOG.md)

複製する権限のあるページとアセットを使ってください。アクセス制限、利用できないフォント、ランダム化されたシーン、保護されたメディアによって、検証できる範囲が制限される場合があります。公開前にコード、証拠、権利を確認してください。

## ライセンス

[Apache-2.0](LICENSE.txt)
