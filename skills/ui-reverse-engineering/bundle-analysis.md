# Bundle Analysis — Step 1

Used from [recon-routing.md](recon-routing.md) step 3 when the sweep finds
motion that no library param explains: library-driven effects with missing
numbers, or Webflow IX2 / Framer / GSAP timelines built at runtime.
`getComputedStyle` and CSS inspection cannot see a value a script computes and
assigns at runtime; the bundle is the only place that number lives.

## Download the bundles

Never `WebFetch` a bundle — the summarizer drops the numeric literals you
need. Pull the actual script text with `curl`:

```bash
agent-browser --session <s> eval "(() => {
  const scripts = performance.getEntriesByType('resource')
    .filter(e => e.initiatorType === 'script' && e.name.endsWith('.js'))
    .map(e => e.name)
    .filter(n => !n.includes('cloudflare') && !n.includes('analytics') && !n.includes('gtag'));
  return JSON.stringify(scripts);
})()"

mkdir -p tmp/ref/<component>/bundles
curl -s --max-time 30 --max-filesize 10485760 --fail --location \
  -o "tmp/ref/<component>/bundles/<name>.js" -- "<https-url>"
```

Only fetch `https://` URLs. Modern frameworks code-split aggressively — page
logic often lives in a lazy-loaded chunk, not the main bundle, so download
everything the eval above returns, not just the obvious one.
`scripts/extract/download-chunks.sh <component-dir> <url-list-file>` does the
same fetch loop with dedup and a first-pass library/selector scan, if you want
one call instead of a curl per URL; it needs only the URL list, nothing from
the removed gated driver.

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

# Hover-specific: GSAP/whileHover tied to mouseenter/pointerenter
grep -B3 -A10 'mouseenter\|pointerenter' tmp/ref/<c>/bundles/*.js | \
  grep -E 'gsap\.(to|from|fromTo)|duration|ease|stagger|whileHover'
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

## Fixing a mismatch later

When a later comparison shows drift and you need to re-ground a fix in what
the site actually does:

```bash
bash scripts/extract/bundle-grep.sh tmp/ref/<c> '<pattern>'
```

Searches `tmp/ref/<c>/{bundles,html,css}/` and prints `file:line:snippet`.
Empty output means the pattern was never captured — re-check the selector or
whether a chunk was missed at download time.
