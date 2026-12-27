# Bundle Analysis — Step 1

Used from [recon-routing.md](recon-routing.md) step 3 when the sweep finds
motion that no library param explains: library-driven effects with missing
numbers, or Webflow IX2 / Framer / GSAP timelines built at runtime.
`getComputedStyle` and CSS inspection cannot see a value a script computes and
assigns at runtime; the bundle is the only place that number lives.

## List the animation calls first

After the download below, print every animation call with its numbers:

```bash
bash "$UI_CLONE_ROOT/scripts/extract/bundle-extraction.sh" tmp/ref/<c> --list
```

Each line is one distinct call and its file. Then read only the code around the calls
you need with `bundle-grep.sh`. Do not page through whole minified chunks. The list can miss calls
that a wrapper builds at runtime and can include calls inside the library itself.
In page source, skip scripts inside `<!-- -->`: they never run.

## Read the extracted relationships

For a GSAP timeline, follow `chainRoot` to the originating call. The
extractor retains contiguous tweens and can resolve a literal `const`
configuration immediately before a direct GSAP call in the same file.
`gsapDefaults` lists page-wide `gsap.defaults` values. Apply them before
copying a tween that names no duration or ease.
Check positions, inherited defaults and runtime overrides on the page.

For Webflow, inspect `webflowIX2.associations`. Match the event target
and action list ID, then the parameter group and keyframe for continuous
actions. The parser reads a bounded literal subset without executing the
bundle. Check `unresolvedConfigs` and `associationLimitReached` before
inferring coverage. A linked config alone cannot prove the event fired.

## Download the bundles

Never `WebFetch` a bundle — the summarizer drops the numeric literals you
need. Pull the actual script text with `curl`:

```bash
agent-browser --session <s> eval "(() => {
  const scripts = performance.getEntriesByType('resource')
    .filter(e => e.initiatorType === 'script' && e.name.endsWith('.js'))
    .map(e => e.name)
    .filter(n => !n.includes('cloudflare') && !n.includes('analytics') && !n.includes('gtag'));
  return scripts;
})()"

mkdir -p tmp/ref/<component>/bundles
curl -s --max-time 30 --max-filesize 10485760 --fail --location \
  -o "tmp/ref/<component>/bundles/<name>.js" -- "<https-url>"
```

Many sites keep their own motion code in inline scripts, which the list
above leaves out. Save those from the served HTML to `bundles/` as well, so
that the extractor reads them:

```bash
curl -s --max-time 30 --fail --location -- "<page-url>" | python3 -I -c '
import re, sys
found = re.findall(r"<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>", sys.stdin.read(), re.S | re.I)
print("\n;\n".join(found))' > "tmp/ref/<component>/bundles/inline.js"
```

Only fetch `https://` URLs. Modern frameworks code-split aggressively — page
logic often lives in a lazy-loaded chunk, not the main bundle, so download
everything the eval above returns, not just the obvious one.
`scripts/extract/download-chunks.sh <component-dir> <url-list-file>` does the
same fetch loop with dedup and a first-pass library/selector scan, if you want
one call instead of a curl per URL; it needs only the URL list, nothing from
the removed gated driver.
Its JSON result is `pass` only when every retained URL downloads. On any
failure, inspect `data.failedUrls` and the retained `data.attemptDir`; do not
use the previous canonical `bundles/` as evidence for that attempt. A fully
successful rerun archives the prior canonical bundle set under
`bundle-attempts/previous-*` before publishing the new set. Optional analyzer
outputs listed in `data.unavailableArtifacts` were not validated and must not
be inferred from archived files.

Bundle analysis is read-only. Never execute a downloaded file with `node` or
`eval` — grep only. Scan each file first for
`eval\(atob|document\.cookie|\.cookie\s*=|fetch\(.*/exfil` and flag a hit
before reading further.

## Grep for the library and its call sites

```bash
# GSAP / ScrollTrigger
grep -lE 'gsap\.(to|from|fromTo|timeline)|ScrollTrigger' tmp/ref/<c>/bundles/*.js

# Framer Motion / Motion One
grep -lE 'stiffness|damping|mass|bounce|useTransform|useScroll|scrollYProgress' tmp/ref/<c>/bundles/*.js

# Smooth-scroll engines
grep -liE 'new Lenis|smoothWheel|locomotive-scroll|ScrollSmoother|data-scroll' tmp/ref/<c>/bundles/*.js

# anime.js
grep -lE 'anime\.timeline|anime\(\{' tmp/ref/<c>/bundles/*.js

# Webflow IX2
grep -lE 'ix2Config|window\.Webflow.*ix2|data-ix=' tmp/ref/<c>/bundles/*.js

# Lottie
grep -lE 'lottie\.loadAnimation|bodymovin' tmp/ref/<c>/bundles/*.js
```

For a canvas or WebGL surface (three.js, Spline, Rive) driving the motion
instead, identify the engine and extract its scene/shader per
[canvas-webgl-extraction.md](canvas-webgl-extraction.md) rather than here.

## Map values to elements and write motion.json rows

A value with no target element is useless. Find the selector string near the
animation call, then extract its parameters:

```bash
grep -oE '"[.#][a-zA-Z][^"]{2,40}"[^;]{0,200}(duration|ease|stagger|yPercent|opacity)' \
  tmp/ref/<c>/bundles/*.js | head -30

# Hover call sites, bounded even in a minified single-line bundle
bash "$UI_CLONE_ROOT/scripts/extract/bundle-grep.sh" tmp/ref/<c> 'mouseenter'
bash "$UI_CLONE_ROOT/scripts/extract/bundle-grep.sh" tmp/ref/<c> 'pointerenter'
```

Write each finding as a `motion.json` row with the real numbers — `scrub:
1.2, start: "top top"`, not "scrubs on scroll" — so [dom-track.md](dom-track.md)
can copy it straight into a section spec. An element with a visible delta but
no CSS transition and no bundle handler is a real gap: say so rather than
guessing a duration.

## Version pitfalls (silent fallbacks)

A library that renames a parameter across major versions often ignores the
old key silently — no error, just the default value, so the impl "matches"
the spec text yet renders the wrong curve. Concrete case: anime.js renamed
`easing` to `ease`; a spec written against the old name plays a linear
default under a newer anime.js. Before trusting a transcribed key, check it
against the exact version line found in the bundle, not a generic snippet.

Install the exact version that recon reports, such as `gsap@3.15.0` and not
`^3.15`. A patch release moved pointer-driven motion by one frame.

## Fixing a mismatch later

When a later comparison shows drift and you need to re-ground a fix in what
the site actually does:

```bash
bash "$UI_CLONE_ROOT/scripts/extract/bundle-grep.sh" tmp/ref/<c> '<pattern>'
```

Searches captured bundles, HTML, and CSS with a literal pattern. By default it
prints 20 bounded excerpts with file, line, and column; stderr reports total
matches and omissions. Use `--limit` and `--context` to expand a selected search,
not `cat` or line-based grep on an entire minified file. Sources stay untouched.
Empty stdout means no match, not missing behavior: check the selector or chunk.
