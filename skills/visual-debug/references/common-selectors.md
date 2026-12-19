# Common Computed-Diff Selector Sets — Reference

Ready-to-use selector lists for `computed-diff.sh`.
These are **framework-agnostic** — they work on any site using class-based or semantic HTML.

## Usage

```bash
SCRIPTS="${VISUAL_DEBUG_SCRIPTS_DIR:-}"
if [ -z "$SCRIPTS" ]; then
  for root in "${PLUGIN_ROOT:-}" "${CODEX_PLUGIN_ROOT:-}" "${CLAUDE_PLUGIN_ROOT:-}" "${UI_CLONE_ROOT:-}" "$PWD" "$PWD/.." "$PWD/../.." "${INSTALL_DIR:-$HOME/.local/share/ui-clone-skills}"; do
    [ -n "$root" ] && [ -f "$root/skills/visual-debug/scripts/ae-compare.sh" ] && SCRIPTS=$(cd "$root/skills/visual-debug/scripts" && pwd) && break
  done
fi
[ -n "$SCRIPTS" ] || { echo "Set VISUAL_DEBUG_SCRIPTS_DIR or PLUGIN_ROOT" >&2; exit 1; }
bash "$SCRIPTS/computed-diff.sh" <session> <orig-url> <impl-url> \
  "h1" "h2" "h3" "h4" "body" "header" "main" "footer"
```

Or paste selector groups directly:

```bash
bash computed-diff.sh my-session https://original.com http://localhost:3000 \
  "h1" "h2" "h3" "h4" \
  "body" "main" \
  "header" "footer" \
  "nav" "ul" "li" \
  "a" "button" "input" "select"
```

---

## Selector Groups

### Typography (headings + body)
Catches: fontWeight resets (Tailwind preflight), fontSize scaling, lineHeight

```
h1  h2  h3  h4  h5  h6
p  span  a  strong  em  label
```

### CSS Framework Reset Canaries
These specific combinations frequently break under Tailwind v3/v4 preflight:

```
h1  h2  h3
img
button  input  select  textarea
```

**Known Tailwind preflight resets that cause mismatches:**
| Element | Property reset | Symptom | Fix |
|---------|---------------|---------|-----|
| `h1–h6` | `font-weight: inherit` | Headings inherit body weight (500) instead of bold (700) | Add `h1,h2,h3,h4,h5,h6 { font-weight: bold }` to global CSS |
| `img` | `display: block; height: auto` | Inline images become block, HTML `height` attr ignored | Use `style={{ height: "Npx" }}` or `.class { display: inline !important; height: Npx !important }` |
| `button` | `background: transparent` | Buttons lose background color | Override explicitly |
| `a` | `color: inherit; text-decoration: inherit` | Links lose color + underline | Override per design |

### Layout Sections
Catches: margin/padding differences, width mismatches, box-sizing issues

```
header  main  footer  nav  aside  section  article
```

### News / Portal sites
Common diff-prone selectors on news / portal layouts (notice boxes, partner lists, weather/stock widgets, tabbed content):

```
[class*=notice_area]
[class*=partner_box]
[class*=list_corp]
[class*=news_logo]
[class*=tab_text]
[class*=shortcut_item]
[class*=search_input]
[class*=content_header]
[class*=content_paging]
[class*=subscription_box]
[class*=media_area]
[class*=link_login]
[class*=weather_box]
[class*=stock_box]
[class*=calendar_box]
```

### Corporate / brand homepage
Common selectors on corporate hero + masonry grid layouts:

```
.header__logo
.header__inner
.nav__link
.main-title
.main-news
.masonry-grid-item
.btn-basic
.main-middle-banner
.footer__lottie
.footer__menu
```

**Compound-selector traps** — when site CSS uses `.app.main .target { ... }`, BOTH `app` AND `main` classes must be on the SAME wrapper element. Verify via:
```bash
grep -oE '\.[a-z][a-z-]*\.[a-z][a-z-]*' site.css | sort -u
```
A wrapper missing the second class silently breaks every compound-scoped rule (logo sizing, scroll-state typography, etc.).

### General E-commerce / Portal
```
[class*=header]
[class*=footer]
[class*=nav]
[class*=logo]
[class*=search]
[class*=banner]
[class*=card]
[class*=price]
[class*=btn]
[class*=badge]
```

---

## OS Font Scaling Artifact

If fontSize/lineHeight/width/height all differ by the same ratio (e.g. orig=14.7px impl=14px, ratio=1.05),
this is caused by macOS system text size setting (105%), not a real bug.

Confirm with:
```bash
IGNORE_FONT_SIZE=1 bash computed-diff.sh <session> <orig> <impl> <selectors>
```

If mismatches drop to 0 → it's OS scaling. No fix needed.
If mismatches remain → real CSS differences exist.

---

## CSS Framework / Legacy Bundle Class Collision Canaries

Use when authored utilities share class names with captured styles. Check the
generated CSS and your own interaction selectors before renaming a class.
Inspect any original bundle as data only. Keep it out of the implementation.

**High-risk collisions (framework utility + common bundle querySelector target):**
| Class | Framework effect | Why bundles use it | Risk when renamed |
|-------|-----------------|-------------------|-------------------|
| `.container` | Tailwind: `max-width` via `@media`; Bootstrap: same | Page-scope init root | Bundle `querySelector` returns null → entire page init fails silently |
| `.sticky` | Tailwind: `position: sticky` | Sticky nav/header toggle | Position forced, nav broken |
| `.wrapper` / `.inner` / `.wrap` | No framework utility | Very common bundle container selector | Hierarchy queries break |

**Display utilities.** A later `.hidden` rule can override a captured
`lg:flex` at desktop width. A build can emit that utility even when the only
matching token in the new source is a property such as `panel.hidden`.
Check for zero-sized controls inside a header that still has a box.

**Diagnostic:**
```bash
VIEW_W=1440 bash "$SCRIPTS_DIR/layout-health-check.sh" <session> <orig> <impl> <desktop-dir>
VIEW_W=390 bash "$SCRIPTS_DIR/layout-health-check.sh" <session> <orig> <impl> <mobile-dir>
```

`RESPONSIVE DISPLAY` reports changed counts of computed `display: none` in
equal-size groups with the same tag and classes. A group can include several
siblings. Inspect the matching rules, cascade layers and active state before
assigning a cause. Isolate authored utilities and verify the same widths again.

`FIRST-CHILD SHIFT` flags a change in flex sizing or height when a unique
child gains `:first-child` after leading nonvisual elements disappear.
Check which selector started matching. A changed flex basis can shorten
the sticky scroll range by multiple viewports. Both signals are advisory.
Unmatched groups, truncated samples and swaps within a group can miss changes.

For sanitized captured markup, collect the original a second time at the
same viewport. For a standalone diagnosis use the [sibling checks](field-guide.md#layout-and-repairs).
With a full checkout pass a detached implementation copy and the three reports to
`repairCapturedFlex(copy, original, implementation, revisit)` in
`scripts/extract/captured-layout.mjs`. It only
inserts empty templates when a unique flex item changed sizing and both
reference visits confirm the same hidden predecessor count. Keep the
original file. Rebuild the candidate, then remeasure the affected widths
and scroll range before adopting it.

---

## Pseudo-element Selectors (computed-diff blind spot)

`computed-diff.sh` only checks `getComputedStyle(el)` — it never checks `::before` / `::after`. Active indicators, decorative underlines, and hover effects are often implemented as pseudo-elements and will not appear in any diff output.

**Run this separately after computed-diff when indicators look wrong:**

```bash
agent-browser --session <s> eval "(() => {
  const sel = '[class*=tab_item], [class*=nav_item], [role=tab], [aria-selected]';
  const els = Array.from(document.querySelectorAll(sel)).slice(0, 3);
  return JSON.stringify(els.map((el) => ['::before', '::after'].map((pseudo) => {
    const s = window.getComputedStyle(el, pseudo);
    return { el: String(el.className).slice(0, 30), pseudo, content: s.content, h: s.height, bg: s.backgroundColor, position: s.position, bottom: s.bottom };
  })));
})()"
```

**Skip if:** `content: none` or `display: none` — pseudo-element is not rendered.

**Act if:** `content: ""` + `position: absolute` + non-transparent background → this is an active indicator. Measure `bottom`, `left`, `right`, `height`, `border-radius` and replicate as a child `<span>` in React.
