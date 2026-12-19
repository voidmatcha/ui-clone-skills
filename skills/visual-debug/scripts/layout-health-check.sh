#!/usr/bin/env bash
# layout-health-check.sh — Structural layout comparison before pixel comparison
# Catches: empty sections, collapsed text, zero-dimension elements, height ratios,
# desktop horizontal overflow. Responsive display differences are advisory.
#
# Usage: bash layout-health-check.sh <session> <orig-url> <impl-url> [outdir]
# Exit: 0 = no critical issues, 1 = issues found, 2 = unavailable capture

set -uo pipefail

if ! command -v node &>/dev/null; then
  echo "ERROR: node not installed"
  exit 2
fi

SESSION="${1:?Usage: layout-health-check.sh <session> <orig-url> <impl-url> [outdir]}"
ORIG_URL="${2:?}"
IMPL_URL="${3:?}"
OUTDIR="${4:-tmp/ref/layout-check}"
VIEW_W="${VIEW_W:-1440}"
VIEW_H="${VIEW_H:-900}"

cleanup_browsers() {
  agent-browser --session "${SESSION}-ref" close 2>/dev/null
  agent-browser --session "${SESSION}-impl" close 2>/dev/null
}
trap cleanup_browsers EXIT

mkdir -p "$OUTDIR"

EXTRACT_JS='(() => {
  const body = document.body;
  const totalHeight = document.documentElement.scrollHeight;
  const viewportHeight = window.innerHeight;
  const viewportWidth = window.innerWidth;
  const scrollWidth = Math.max(document.documentElement.scrollWidth, body ? body.scrollWidth : 0);
  const overflowPx = Math.max(0, scrollWidth - viewportWidth);

  // Count declarations on the element itself. A zero box alone can be
  // caused by a hidden ancestor, a transform or a loading state.
  const groups = new Map();
  let displayGroupsClipped = false;
  const shown = /^(?:block|inline|inline-block|flex|inline-flex|grid|inline-grid|table|contents)$/;
  for (const el of document.querySelectorAll("[class*=hidden]")) {
    const classes = [...new Set(el.classList)].sort();
    const tokens = classes.map(c => c.split(":").pop().replace(/^!|!$/g, ""));
    if (!tokens.includes("hidden") || !tokens.some(t => shown.test(t)) ||
        !classes.some((c, i) => c.includes(":") && (tokens[i] === "hidden" || shown.test(tokens[i])))) continue;
    const tag = el.tagName;
    const key = JSON.stringify([tag, classes]);
    if (!groups.has(key)) {
      if (groups.size >= 256 || key.length > 2048) {
        displayGroupsClipped = true;
        continue;
      }
      groups.set(key, { tag, classes, count: 0, none: 0 });
    }
    const group = groups.get(key);
    group.count++;
    if (getComputedStyle(el).display === "none") group.none++;
  }

  const labelFor = (el) => {
    const tag = el.tagName ? el.tagName.toLowerCase() : "element";
    const id = el.id ? "#" + el.id : "";
    const rawClass = typeof el.className === "string" ? el.className : "";
    const classes = rawClass.trim().split(/\s+/).filter(Boolean).slice(0, 3).map(c => "." + c).join("");
    return (tag + id + classes).slice(0, 100);
  };
  // Removing an element with no box can make the next flex item match
  // :first-child. Record the position, never the removed source or text.
  const starts = new Map();
  let flexStartsClipped = false;
  const identity = el => [el.tagName, el.id || "", [...new Set(el.classList)].sort()];
  const recordStart = parent => {
    let child = parent.firstElementChild;
    let hiddenBefore = 0;
    while (child && ["SCRIPT", "LINK", "STYLE", "TEMPLATE"].includes(child.tagName) &&
           !child.getClientRects().length) {
      if (getComputedStyle(child).display !== "none" || hiddenBefore === null || hiddenBefore >= 32) hiddenBefore = null;
      else hiddenBefore++;
      child = child.nextElementSibling;
    }
    if (!child) return;
    const key = JSON.stringify([identity(parent), identity(child)]);
    if (starts.has(key)) {
      starts.get(key).count++;
      return;
    }
    if (starts.size >= 512 || key.length > 1024) {
      flexStartsClipped = true;
      return;
    }
    starts.set(key, {
      key, count: 1, first: child === parent.firstElementChild, hiddenBefore,
      flex: getComputedStyle(child).flex, height: Math.round(child.getBoundingClientRect().height),
    });
  };
  const overflowOffenders = [...document.body.querySelectorAll("*")]
    .map(el => {
      const rect = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      if (cs.display === "flex" || cs.display === "inline-flex") recordStart(el);
      return {
        selector: labelFor(el),
        right: Math.round(rect.right),
        left: Math.round(rect.left),
        width: Math.round(rect.width),
        height: Math.round(rect.height),
        position: cs.position,
        overflow: cs.overflow,
      };
    })
    .filter(item => item.width > 0 && item.height > 0 && item.right > viewportWidth + 4)
    .sort((a, b) => b.right - a.right)
    .slice(0, 8);

  // Get all direct children of main/body that are visible sections
  // Recurse through single-child wrapper divs (e.g., eBay has main > div.home > sections)
  let main = document.querySelector("main") || body;
  while (main.children.length === 1 && main.children[0].tagName === "DIV" && main.children[0].offsetHeight > main.offsetHeight * 0.8) {
    main = main.children[0];
  }
  const sections = [...main.children].filter(c => {
    return c.offsetHeight > 0 && !["SCRIPT","STYLE","LINK","META"].includes(c.tagName);
  });

  const sectionData = sections.map((s, i) => {
    const cn = typeof s.className === "string" ? s.className : "";
    const cs = getComputedStyle(s);

    // Check for zero-dimension children
    const children = [...s.querySelectorAll("h1,h2,h3,h4,h5,h6,p,a,button,img,svg,div,span")];
    const collapsed = children.filter(c => {
      const r = c.getBoundingClientRect();
      return c.textContent && c.textContent.trim().length > 0 && (r.width < 1 || r.height < 1);
    }).length;

    // Check for empty text
    const textEls = children.filter(c => ["H1","H2","H3","H4","H5","H6","P","SPAN","A","BUTTON"].includes(c.tagName));
    const emptyText = textEls.filter(c => {
      const r = c.getBoundingClientRect();
      return r.height > 0 && r.width > 0 && (!c.textContent || c.textContent.trim().length === 0);
    }).length;

    return {
      index: i,
      tag: s.tagName,
      class: cn.slice(0, 60),
      height: Math.round(s.offsetHeight),
      top: Math.round(s.getBoundingClientRect().top + window.scrollY),
      position: cs.position,
      display: cs.display,
      collapsedChildren: collapsed,
      emptyTextElements: emptyText,
      childCount: s.children.length,
    };
  });

  return JSON.stringify({
    totalHeight,
    viewportHeight,
    viewportWidth,
    scrollWidth,
    overflowPx,
    overflowOffenders,
    displayGroups: [...groups.values()],
    displayGroupsClipped,
    flexStarts: [...starts.values()],
    flexStartsClipped,
    sectionCount: sections.length,
    sections: sectionData
  });
})()'

echo "═══ Layout Health Check ═══"
echo "Original: $ORIG_URL"
echo "Implementation: $IMPL_URL"
echo ""

# agent-browser may return a JSON object or a JSON-encoded string.
# Decode the wrapper without rewriting escaped CSS tokens.
capture_layout() {
  local session="$1" url="$2" dest="$3" data
  agent-browser --session "$session" close 2>/dev/null || true
  agent-browser --session "$session" open "$url" || return 2
  agent-browser --session "$session" set viewport "$VIEW_W" "$VIEW_H" || return 2
  agent-browser --session "$session" wait 5000 || return 2
  data=$(agent-browser --session "$session" eval "$EXTRACT_JS" | node -e '
    try {
      let value = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
      if (typeof value === "string") value = JSON.parse(value);
      if (!Array.isArray(value.sections) || !Array.isArray(value.displayGroups) || !Array.isArray(value.flexStarts) ||
          !Number.isFinite(value.totalHeight)) throw Error();
      console.log(JSON.stringify(value));
    } catch {
      console.error("Invalid layout capture");
      process.exit(2);
    }
  ') || return 2
  printf '%s\n' "$data" > "$dest" || return 2
}

echo "▸ Analyzing original..."
capture_layout "${SESSION}-ref" "$ORIG_URL" "$OUTDIR/orig-layout.json" || exit 2
echo "▸ Analyzing implementation..."
capture_layout "${SESSION}-impl" "$IMPL_URL" "$OUTDIR/impl-layout.json" || exit 2

node - "$OUTDIR" <<'COMPARE'
const fs = require('node:fs');
const path = require('node:path');
const read = file => JSON.parse(fs.readFileSync(path.join(process.argv[2], file), 'utf8'));
const orig = read('orig-layout.json');
const impl = read('impl-layout.json');

let issues = 0;

// The same responsive classes may recur on multiple siblings. Compare
// counts rather than assuming their DOM order identifies the same element.
if (orig.viewportWidth !== impl.viewportWidth || orig.viewportHeight !== impl.viewportHeight) {
  console.log('Display comparison unavailable at different viewport sizes.');
} else {
  const identity = g => JSON.stringify([g.tag, g.classes]);
  const before = new Map(orig.displayGroups.map(g => [identity(g), g]));
  let differences = 0;
  for (const g of impl.displayGroups) {
    const ref = before.get(identity(g));
    if (!ref || ref.count !== g.count || ref.none === g.none) continue;
    if (++differences <= 8) {
      const label = JSON.stringify(g.classes.join(' ')).slice(0, 160);
      console.log('RESPONSIVE DISPLAY ' + g.tag + ' ' + label + ' display:none ' +
        ref.none + '/' + ref.count + ' → ' + g.none + '/' + g.count);
    }
  }
  if (differences) console.log(differences + ' differing display groups. Check the active breakpoint, state and utility stylesheet order.');
  if (orig.displayGroupsClipped || impl.displayGroupsClipped) console.log('Display group sample truncated.');
  const starts = new Map(orig.flexStarts.map(s => [s.key, s]));
  let shifts = 0;
  for (const item of impl.flexStarts) {
    const ref = starts.get(item.key);
    if (!ref || ref.count !== 1 || item.count !== 1 || ref.first || !item.first) continue;
    if (ref.height === item.height && ref.flex === item.flex) continue;
    if (++shifts <= 8) {
      console.log('FIRST-CHILD SHIFT ' + item.key.slice(0, 160) + ' ' + ref.height + 'px → ' + item.height +
        'px, flex ' + ref.flex + ' → ' + item.flex + '. Inspect :first-child after removing nonvisual siblings.');
    }
  }
  if (orig.flexStartsClipped || impl.flexStartsClipped) console.log('Flex start sample truncated.');
}

// 1. Total page height ratio
const ratio = impl.totalHeight / orig.totalHeight;
console.log('');
console.log('── Page Height ──');
console.log('  Original: ' + orig.totalHeight + 'px');
console.log('  Implementation: ' + impl.totalHeight + 'px');
console.log('  Ratio: ' + ratio.toFixed(2) + 'x');
if (ratio > 1.3 || ratio < 0.7) {
  console.log('  ⛔ HEIGHT MISMATCH: implementation is ' + (ratio > 1 ? 'taller' : 'shorter') + ' by ' + Math.round(Math.abs(ratio - 1) * 100) + '%');
  issues++;
} else if (ratio > 1.1 || ratio < 0.9) {
  console.log('  ⚠️  Height differs by ' + Math.round(Math.abs(ratio - 1) * 100) + '%');
} else {
  console.log('  ✅ Within 10% tolerance');
}

// 2. Horizontal overflow
const origOverflow = Math.max(0, (orig.scrollWidth || orig.viewportWidth || 0) - (orig.viewportWidth || 0));
const implOverflow = Math.max(0, (impl.scrollWidth || impl.viewportWidth || 0) - (impl.viewportWidth || 0));
const overflowTolerance = Math.max(4, origOverflow + 4);
console.log('');
console.log('── Horizontal Overflow ──');
console.log('  Original: viewport ' + orig.viewportWidth + 'px, scrollWidth ' + orig.scrollWidth + 'px, overflow ' + origOverflow + 'px');
console.log('  Implementation: viewport ' + impl.viewportWidth + 'px, scrollWidth ' + impl.scrollWidth + 'px, overflow ' + implOverflow + 'px');
if (implOverflow > overflowTolerance) {
  console.log('  ⛔ HORIZONTAL OVERFLOW: implementation exceeds the reference tolerance by ' + (implOverflow - overflowTolerance) + 'px');
  console.log('  Typical cause: fixed-width absolute layers, offscreen rails, marquees, or mosaics not clipped in a section-local wrapper.');
  const offenders = impl.overflowOffenders || [];
  if (offenders.length > 0) {
    console.log('  Top right-edge offenders:');
    offenders.forEach(item => {
      console.log('    - ' + item.selector + ' right=' + item.right + 'px left=' + item.left + 'px width=' + item.width + 'px position=' + item.position + ' overflow=' + item.overflow);
    });
  }
  issues++;
} else {
  console.log('  ✅ Within reference overflow tolerance');
}

// 3. Section count
console.log('');
console.log('── Section Count ──');
console.log('  Original: ' + orig.sectionCount);
console.log('  Implementation: ' + impl.sectionCount);
if (orig.sectionCount !== impl.sectionCount) {
  console.log('  ⚠️  Section count differs');
}

// 4. Per-section comparison
console.log('');
console.log('── Section Heights ──');
console.log('| # | Orig Height | Impl Height | Ratio | Status |');
console.log('|---|------------|-------------|-------|--------|');

const maxSections = Math.max(orig.sections.length, impl.sections.length);
for (let i = 0; i < maxSections; i++) {
  const o = orig.sections[i];
  const m = impl.sections[i];
  if (!o && m) {
    console.log('| ' + i + ' | — | ' + m.height + 'px | — | ⚠️ EXTRA in impl |');
    continue;
  }
  if (o && !m) {
    console.log('| ' + i + ' | ' + o.height + 'px | — | — | ⛔ MISSING in impl |');
    issues++;
    continue;
  }
  const sRatio = m.height / o.height;
  const absDiff = Math.abs(m.height - o.height);
  let status = '✅';
  if (sRatio > 2 || sRatio < 0.3) { status = '⛔ ' + sRatio.toFixed(2) + 'x'; issues++; }
  else if (sRatio > 1.3 || sRatio < 0.7) { status = '⛔ ' + sRatio.toFixed(2) + 'x (' + absDiff + 'px)'; issues++; }
  else if (sRatio > 1.15 || sRatio < 0.85 || absDiff > 80) { status = '⚠️ ' + sRatio.toFixed(2) + 'x (' + absDiff + 'px)'; }
  console.log('| ' + i + ' | ' + o.height + 'px | ' + m.height + 'px | ' + sRatio.toFixed(2) + ' | ' + status + ' |');
}

// 5. Collapsed elements
console.log('');
console.log('── Collapsed Elements ──');
let totalCollapsed = 0;
impl.sections.forEach((s, i) => {
  if (s.collapsedChildren > 0) {
    console.log('  ⛔ Section ' + i + ' (' + s.class.slice(0,30) + '): ' + s.collapsedChildren + ' collapsed children');
    totalCollapsed += s.collapsedChildren;
    issues++;
  }
});
if (totalCollapsed === 0) console.log('  ✅ No collapsed elements');

// 6. Empty text elements
console.log('');
console.log('── Empty Text Elements ──');
let totalEmpty = 0;
impl.sections.forEach((s, i) => {
  if (s.emptyTextElements > 0) {
    console.log('  ⚠️  Section ' + i + ': ' + s.emptyTextElements + ' empty text elements');
    totalEmpty += s.emptyTextElements;
  }
});
if (totalEmpty === 0) console.log('  ✅ No empty text elements');

// 7. Sections taller than 3x viewport (potential blank space)
console.log('');
console.log('── Oversized Sections ──');
impl.sections.forEach((s, i) => {
  if (s.height > impl.viewportHeight * 3 && s.position !== 'fixed') {
    console.log('  ⚠️  Section ' + i + ' (' + s.class.slice(0,30) + '): ' + s.height + 'px (' + (s.height / impl.viewportHeight).toFixed(1) + ' viewports)');
  }
});

console.log('');
if (issues > 0) {
  console.log('⛔ LAYOUT CHECK FAILED: ' + issues + ' critical issue(s)');
  process.exit(1);
} else {
  console.log('✅ Layout check passed');
}
COMPARE
