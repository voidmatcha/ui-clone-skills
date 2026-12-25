<h1 align="center">UI Clone Skills</h1>

<p align="center">
  <strong>コーディングエージェントに URL を渡すと、アニメーションごと React + Tailwind のページになって返ってきます。</strong>
</p>

<p align="center">
  <a href="https://claude.com/product/claude-code"><img alt="Claude Code" src="https://img.shields.io/badge/Claude_Code-compatible-17191c?style=flat-square&amp;labelColor=17191c&amp;logo=anthropic&amp;logoColor=white"></a>
  <a href="https://github.com/openai/codex"><img alt="Codex" src="https://img.shields.io/badge/Codex-compatible-17191c?style=flat-square&amp;labelColor=17191c&amp;logo=openai&amp;logoColor=white"></a>
  <a href="https://www.npmjs.com/package/ui-clone-cli"><img alt="npm" src="https://img.shields.io/npm/v/ui-clone-cli?style=flat-square&amp;labelColor=17191c&amp;color=17191c"></a>
  <a href="https://github.com/voidmatcha/ui-clone-skills/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/voidmatcha/ui-clone-skills/ci.yml?branch=main&amp;label=CI&amp;style=flat-square&amp;labelColor=17191c"></a>
  <a href="./LICENSE.txt"><img alt="License" src="https://img.shields.io/github/license/voidmatcha/ui-clone-skills?style=flat-square&amp;labelColor=17191c&amp;color=17191c"></a>
</p>

<p align="center">
  <a href="README.md">🇺🇸 English</a> | <a href="README.ko.md">🇰🇷 한국어</a> | <strong>🇯🇵 日本語</strong> | <a href="README.zh-cn.md">🇨🇳 简体中文</a>
</p>

<!-- README-CANONICAL-REVISION: sha256=9fba62dfd04dede4be45b3753a7dbeb4acf86e30422f6c84ef02156f55496693; bytes=exact-README.md-UTF-8; translation-quality=not-attested -->

![凧の店のページと再構築したページが並んで再生される。元のページがスキャンされ、再構築したページが現れ、両ページのスクロールに合わせて 4 枚の布が 1 つの凧に組み上がる](.github/assets/kitefield.webp)

**UI Clone Skills**（`ui-clone-skills`）は、Claude Code と Codex が URL から Web サイトをクローンできるようにします。レイアウト、フォント、画像に加え、スクロール、ホバー、イントロのアニメーションも対象です。その後、再構築したページを元のページと比べて測定し、まだ違う部分を知らせます。

<a id="install"></a>

## クイックスタート

**1. インストールします。** macOS、Linux または WSL2 と、Node 22 以上が必要です。

```bash
npx skills add voidmatcha/ui-clone-skills
```

**2. Claude Code か Codex の新しいセッションを開いて頼みます。**

```text
ui-reverse-engineering で https://example.com をクローンして
```

[インストールオプションとトラブルシューティング](README_detail/install.md)

最初の再構築で測定ツールを `npx` で取得し、`uv` や `ffmpeg` などほかに必要なものがあれば知らせます。まとめて準備するには[フルインストーラー](README_detail/install.md)を使ってください。

### 受け取るもの

すぐに実行して編集できるプロジェクトと、測定結果のレポートです。次の行は上のデモページのレポートからの抜粋で、`...` は省略した部分です。確認していない項目もレポートに載ります。

```text
- Width 1440, settled screenshots — RGB exact 6/6; measured 6, missing 0; SSIM mean 1.0, worst 1.0 (6 measured, 0 missing).
  - Compared RGB pixels — 0 changed out of 7776000, match fraction 1.0.
...
- Width 1440, reveal-trigger — pass; samples 5 pass, 0 fail, 0 unknown, 0 stale, 0 skipped; 5/5 measured.
```

<a id="what-it-recovers"></a>

## スクリーンショットを貼るだけではだめですか？

スクリーンショットには、ホバーもスクロールもタイミングもありません。このツールは実際に動いているページから始めます。

- **動きも再構築します。** エージェントが公開中のサイトで CSS、GSAP、Framer Motion、Webflow、Lenis のアニメーションを調べます。
- **編集できるコードが手に入ります。** 元のサイトのスクリプトを含まない React + Tailwind プロジェクトが手元のフォルダーにできます。
- **「完了しました」だけで終わりません。** 一致した部分、違う部分、測定できなかった部分を示します。
- **同じ瞬間どうしを比べます。** イントロ、スクロール、動画を両方のページで同じ時点で止められるので、再構築の誤りなのか撮影タイミングのずれなのかを見分けられます。
- **見た目の印象ではなく測定で比べます。** ピクセルと動きは手元のコンピューターで比較するため、通常の検査ではスクリーンショットや動画のフレームをモデルに送りません。
- **いつものエージェントで動きます。** 別の Web アプリを開く必要はありません。

## スクリーンショットテストが見逃す違いも見つけます

![2 本のバーが同時に動き出し、同時に止まる。途中では 15 px ずれる。](docs/motion-gap.svg)

始まりと終わりが同じなら、スクリーンショットテストは通ります。**動きの比較を頼めば、UI Clone Skills がその途中のずれまで見つけます。** [Web サイトのアニメーションを比べる](docs/compare-website-animations.md)

<a id="skills"></a>

## 3 つのスキル

| 頼み方 | スキル | 得られるもの |
| --- | --- | --- |
| 「このサイトを再構築して」「CSS とタイミングを調べて」 | [`ui-reverse-engineering`](skills/ui-reverse-engineering/SKILL.md) | QA レポート付きの React プロジェクト、または頼んだ値だけ |
| 「このホバーとスクロールを録画して」 | [`ui-capture`](skills/ui-capture/SKILL.md) | 状態ごとのスクリーンショットと動画 |
| 「自分の実装はなぜ違って見えるの？」 | [`visual-debug`](skills/visual-debug/SKILL.md) | ピクセル、レイアウト、スタイル、動きの違い |

<a id="try-it"></a>

## アニメーションを 1 つだけ取り出す

サイト全体をクローンする必要はありません。次のコマンドは要素を 1 つ読み取り、CSS に貼り付けられるイージングを出力します。どのフォルダーでも実行できます。

```console
$ npx ui-clone-cli check-motion --url https://example.com \
    --click '#open' --selector '.card' --property x --watch-ms 1200 --out tmp/card

"durationMs": 600,
"css": "cubic-bezier(0.20000002, 0.79999792, 0.19999833, 1.00000021)"
```

この結果は `cubic-bezier(.2, .8, .2, 1)` で書いたテストページのものです。[ほかのオプション](skills/visual-debug/scripts/motion-fit/README.md)

カーブを求める機能は、テストから直接使える小さなライブラリとしても公開しています: [Matchakit](https://github.com/voidmatcha/matchakit)

## よくある質問

**GSAP、Framer Motion、Webflow、Lenis のサイトでも使えますか？** 使えます。動いているページとそのスクリプトからタイミングとイージングを読み取り、読み取れなかった値も知らせます。[詳しく](README_detail/faq.md#does-it-work-with-webflow--framer--gsap-built-sites)

**生成されたコードは Next.js で使えますか？** 使えます。Next.js で作るよう頼むか、React コンポーネントを自分のプロジェクトに移してください。[詳しく](README_detail/faq.md#does-it-support-nextjs-and-tailwind-v4)

**ほかの API キーは必要ですか？** 必要ありません。いつもの Claude Code か Codex で動き、測定は手元のコンピューターで行います。[詳しく](README_detail/faq.md#does-it-need-openai-api-or-anything-besides-claude--codex)

<a id="when-to-use-it"></a>
<a id="how-it-compares-with-open-source-alternatives"></a>

## 知っておきたいこと

- **残った違いはレポートで分かります。** 静止画面はたいてい元のページに近い仕上がりになります。ループ動画、マーキー、キャンバス、一部のホバーやクリックの効果はまだ違うことがあります。[最終検査の範囲](skills/ui-reverse-engineering/references/final-qa.md)
- **複製してよいものだけを複製してください。** コード、画像、フォントの権利を確認する責任は利用者にあります。[責任ある利用](README_detail/responsible-use.md)

[FAQ](README_detail/faq.md) · [CLI](docs/agent-cli.md) · [モーションガイド](docs/motion.md) · [セキュリティ](README_detail/security.md) · [変更履歴](CHANGELOG.md) · [Apache-2.0](LICENSE.txt)
