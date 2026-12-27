#!/usr/bin/env node
/**
 * Find every element that moves after one action and, with --copy, compare each
 * with the same element of a copy at the same times. The page is visited twice,
 * so that motion which differs between two visits is named and left out.
 * Diagnostic only. A match covers the elements and times read and never accepts a clone.
 */
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { readWebglRenderer } from './lib/webgl-renderer.mjs';
import { installPageClock, readHeld } from './page-clock.mjs';

const usage = `find-motion.mjs --url URL --watch-ms N --out DIR [--copy URL] [--click CSS | --scroll-to PX] [--strip]
  [--step-ms 16] [--lead-ms 1000] [--max-error-px 0.5] [--width 1440] [--height 900] [--reduced-motion] [--browser chromium|firefox|webkit]
Needs playwright-core in the current project and Chromium (UI_CLONE_CHROMIUM_PATH names one). URLs are http, https or file.
Without --click or --scroll-to the time starts at load. With one, the page first runs for --lead-ms and the action comes at time 0, after one reading at minus one step.
Reads x, y, width, height (page px), opacity, text and background colour and the numbers of clip-path of every element in view, every --step-ms. A child that a moving parent carries is left out.
--copy elements are paired by their text, else by tag and resting place. Each pair is compared after its resting places are aligned,
so a layout offset is reported apart from the motion. --strip adds strip.png, the motion as one picture.
Exit 0 match (or, without --copy, something moves), 3 mismatch, 2 not measured, 1 wrong input. Opacity and alpha count 100 to a px, a colour channel 100/255.
lagMs says the copy does about the same thing that much later. An exact shift within one step is not told apart from a match and is counted on its own.
DIR/result.json has every element. Read one of them closely with check-motion.mjs and its "selector".
What a canvas draws, shadow roots, filters and masks are not read. notRead counts the canvases in view. Firefox and WebKit use Playwright's own builds.
A match covers the elements and times read. It accepts no clone.`;
const exits = { match: 0, moving: 0, 'not-measured': 2, mismatch: 3 };
const names = [
  'x',
  'y',
  'width',
  'height',
  'opacity',
  ...['color', 'background'].flatMap((n) => ['R', 'G', 'B', 'A'].map((c) => n + c)),
  'clip1',
  'clip2',
  'clip3',
  'clip4',
];
// What one unit of a channel weighs against a px, and the change below which it stands still.
const weigh = (c) => (c < 4 || c > 12 ? 1 : c === 4 || c === 8 || c === 12 ? 100 : 100 / 255),
  still = (c) => (c < 4 || c > 12 ? 0.02 : c === 4 || c === 8 || c === 12 ? 0.002 : 0.5);
const round = (value) => Math.round(value * 1e3) / 1e3;

/** Runs in the page: sample() reads every element in view, collect() returns those that changed. */
const probe = `(() => {
  const skip = /^(SCRIPT|STYLE|LINK|META|TITLE|HEAD|NOSCRIPT|TEMPLATE|BR|SOURCE|TRACK|OPTION)$/, rows = new Map(), marks = new Map(), self = new Set();
  const near = 200, round = (v) => Math.round(v * 1e3) / 1e3, still = (c) => (c < 4 || c > 12 ? 0.02 : c === 4 || c === 8 || c === 12 ? 0.002 : 0.5);
  // The first four numbers of a colour or a clip-path, as the browser gives them. An rgb() without alpha is opaque.
  const four = (value, alpha) => { const n = (value.match(/-?\\d*\\.?\\d+(?:e-?\\d+)?/g) ?? []).slice(0, 4).map(Number); while (n.length < 4) n.push(n.length === 3 ? alpha : 0); return n; };
  let count = 0, full = false;
  const path = (el) => {
    const parts = [];
    for (let n = el; n && n !== document.body && n.parentElement; n = n.parentElement) {
      const same = [...n.parentElement.children].filter((c) => c.tagName === n.tagName);
      parts.unshift(n.tagName.toLowerCase() + (same.length > 1 ? ':nth-of-type(' + (same.indexOf(n) + 1) + ')' : ''));
    }
    return ['body', ...parts].join(' > ');
  };
  const scroll = [];
  const one = (selector) => { try { return document.querySelectorAll(selector).length === 1; } catch { return false; } };
  // A <style> or <script> kept inside an element is not text on the page, and a copy seldom keeps it there.
  const unseen = 'style,script,noscript,template';
  const words = (el) => {
    if (!el.querySelector(unseen)) return el.textContent;
    const seen = el.cloneNode(true);
    for (const n of seen.querySelectorAll(unseen)) n.remove();
    return seen.textContent;
  };
  const text = (el) => (words(el).trim() || el.getAttribute('alt') || el.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ').slice(0, 60);
  return {
    // top: where a scroll is about to end. What is in view there is read from the start, so that it does not seem to appear.
    scroll,
    sample(top = scrollY) {
      // An element moves itself when it is animated or when its own class, style or transform changes.
      const animated = new Set(document.getAnimations().map((a) => a.effect?.target));
      for (const el of document.body.getElementsByTagName('*')) {
        if (skip.test(el.tagName)) continue;
        let row = rows.get(el);
        const r = el.getBoundingClientRect(), shown = r.width + r.height > 0;
        if (!row) {
          if (!shown || r.right < -near || r.left > innerWidth + near || [0, top - scrollY].every((dy) => r.bottom < dy - near || r.top > dy + innerHeight + near)) continue;
          if (rows.size >= 6000) { full = true; continue; }
          rows.set(el, row = []);
        }
        const css = shown && getComputedStyle(el);
        row[count] = shown ? [round(r.x + scrollX), round(r.y + scrollY), round(r.width), round(r.height), css.visibility === 'hidden' ? 0 : round(+css.opacity),
          ...four(css.color, 1), ...four(css.backgroundColor, 1), ...(css.clipPath === 'none' ? [0, 0, 0, 0] : four(css.clipPath, 0))] : null;
        if (self.has(el)) continue;
        const mark = [el.getAttribute('class'), el.getAttribute('style'), el.getAttribute('transform'), css && css.transform + css.translate + css.rotate + css.scale + css.clipPath].join('|');
        if (animated.has(el) || (marks.has(el) && marks.get(el) !== mark)) self.add(el);
        marks.set(el, mark);
      }
      scroll.push(Math.round(scrollY));
      return ++count;
    },
    collect() {
      // A wrapper of styles or scripts has a place but no area, so following the scroll it seems to move. Nobody can see it.
      // Anything that could still paint keeps it: text, an area inside, a shadow, an outline, a pseudo-element or a drawing.
      const area = (el) => { const r = el.getBoundingClientRect(); return r.width * r.height > 0 || Boolean(rows.get(el)?.some((v) => v && v[2] * v[3] > 0)); };
      const draws = (el) => {
        const css = getComputedStyle(el);
        return !(el instanceof HTMLElement) || css.boxShadow !== 'none' || css.outlineStyle !== 'none' || Boolean(el.shadowRoot) ||
          ['::before', '::after'].some((p) => {
            // A clearfix is a pseudo-element that holds one space.
            const own = getComputedStyle(el, p), bare = own.backgroundImage === 'none' && /^(transparent|rgba\\(.*, 0\\))$/.test(own.backgroundColor) &&
              own.boxShadow === 'none' && own.outlineStyle === 'none' && ['Top', 'Right', 'Bottom', 'Left'].every((side) => own['border' + side + 'Width'] === '0px');
            return !['none', 'normal'].includes(own.content) && !(bare && /^"\\s*"$/.test(own.content));
          });
      };
      const blank = (el) => !area(el) && !text(el) && ![el, ...el.querySelectorAll('*')].some((n) => !n.matches(unseen) && (area(n) || draws(n)));
      const changed = new Map();
      for (const [el, row] of rows) {
        const filled = Array.from({ length: count }, (_, i) => row[i] ?? null), first = filled.find(Boolean);
        if (!first || !filled.some((v, i) => !v !== !filled[0] || (v && v.some((n, c) => Math.abs(n - first[c]) > still(c))))) continue;
        if (blank(el)) continue;
        changed.set(el, filled);
      }
      const order = [...changed.keys()];
      return {
        full,
        tracks: order.map((el) => {
          let up = el.parentElement;
          while (up && !changed.has(up)) up = up.parentElement;
          const own = path(el), id = el.id && '#' + CSS.escape(el.id);
          const cls = [...el.classList].filter((c) => /^[a-zA-Z][\\w-]*$/.test(c)).slice(0, 2).map((c) => '.' + c).join('');
          return { selector: id && one(id) ? id : own, parent: own.slice(0, own.lastIndexOf(' > ')), up: up ? order.indexOf(up) : -1,
            own: self.has(el), tag: el.tagName.toLowerCase(), label: (id || el.tagName.toLowerCase() + cls) + (text(el) ? ' "' + text(el).slice(0, 24) + '"' : ''), text: text(el), rows: changed.get(el) };
        }),
      };
    },
  };
})()`;

/** Leave out a child that a moving ancestor carries: one that does nothing itself, or keeps its place inside it. */
export function ownMotion(tracks) {
  const steady = (values, eps) => Math.max(...values) - Math.min(...values) <= eps;
  return tracks.filter((t) => {
    const p = tracks[t.up];
    if (!p || t.rows.some((r, i) => !r !== !p.rows[i])) return true;
    if (t.own === false) return false;
    const both = t.rows.map((r, i) => [r, p.rows[i]]).filter(([r]) => r);
    if (
      names.some(
        (_, c) =>
          c >= 4 &&
          both[0][0][c] !== undefined &&
          !steady(
            both.map(([r]) => r[c]),
            still(c),
          ),
      )
    )
      return true;
    const rigid =
      [0, 1].every((c) =>
        steady(
          both.map(([r, q]) => r[c] - q[c]),
          0.05,
        ),
      ) &&
      [2, 3].every((c) =>
        steady(
          both.map(([r]) => r[c]),
          0.05,
        ),
      );
    const scaled =
      both.every(([, q]) => q[2] > 0 && q[3] > 0) &&
      [0, 1].every(
        (c) =>
          steady(
            both.map(([r, q]) => (r[c] - q[c]) / q[c + 2]),
            2e-3,
          ) &&
          steady(
            both.map(([r, q]) => r[c + 2] / q[c + 2]),
            2e-3,
          ),
      );
    return !rigid && !scaled;
  });
}

/** What changes: per property, the values at both ends and the times around the first and the last change. */
export function describe(track, times) {
  const channels = {};
  names.forEach((name, c) => {
    const seen = track.rows.map((r, i) => [times[i], r?.[c]]).filter(([, v]) => v !== undefined),
      eps = still(c);
    if (!seen.length) return;
    const from = seen.findIndex(([, v]) => Math.abs(v - seen[0][1]) > eps),
      to = seen.findLastIndex(([, v]) => Math.abs(v - seen.at(-1)[1]) > eps);
    if (from < 0) return;
    channels[name] = {
      from: seen[0][1],
      to: seen.at(-1)[1],
      startMs: seen[from - 1][0],
      endMs: seen[Math.min(seen.length - 1, to + 1)][0],
    };
  });
  const present = track.rows.map(Boolean);
  if (present.includes(false))
    channels.present = {
      from: present[0],
      to: present.at(-1),
      startMs: times[Math.max(0, present.findIndex((v) => v !== present[0]) - 1)],
      endMs: times[present.findLastIndex((v) => v !== present.at(-1)) + 1] ?? times.at(-1),
    };
  return channels;
}

const rest = (track) => track.rows.findLast(Boolean);
// The two pages are opened at different moments, so a clock reads another time in each.
const timeless = (text) => text?.replace(/(?<!\d)\d{1,2}:\d{2}(:\d{2})?(?!\d)/g, '0:00');
/** Pair the tracks of two pages: the same text first, else the same tag at nearly the same resting place. */
export function matchTracks(a, b) {
  const pairs = [];
  a.forEach((ta, i) =>
    b.forEach((tb, j) => {
      const byText = Boolean(ta.text) && timeless(ta.text) === timeless(tb.text);
      if (!byText && (ta.text || tb.text || ta.tag !== tb.tag)) return;
      const [p, q] = [rest(ta), rest(tb)],
        apart =
          Math.abs(p[0] + p[2] / 2 - q[0] - q[2] / 2) +
          Math.abs(p[1] + p[3] / 2 - q[1] - q[3] / 2) +
          Math.abs(p[2] - q[2]) +
          Math.abs(p[3] - q[3]);
      if (apart <= (byText ? 600 : 60))
        pairs.push({ i, j, by: byText ? 'text' : 'position', cost: apart + (byText ? 0 : 1e4) + (ta.tag === tb.tag ? 0 : 1) });
    }),
  );
  const usedA = new Set(),
    usedB = new Set();
  return pairs
    .sort((x, y) => x.cost - y.cost || x.i - y.i || x.j - y.j)
    .filter(({ i, j }) => !usedA.has(i) && !usedB.has(j) && usedA.add(i) && usedB.add(j));
}

/** The largest difference between two tracks once their resting places are aligned. Opacity counts 100 to a px. */
export function compareTracks(a, b, times) {
  const last = a.rows.findLastIndex((r, i) => r && b.rows[i]);
  if (last < 0) return { largestDifference: null, channel: 'present', atMs: times[0], restOffset: null };
  const offset = [0, 1, 2, 3].map((c) => b.rows[last][c] - a.rows[last][c]);
  let worst = { largestDifference: 0, channel: null, atMs: null };
  a.rows.forEach((r, i) => {
    const q = b.rows[i];
    if (!r !== !q) {
      if (worst.channel !== 'present') worst = { largestDifference: null, channel: 'present', atMs: times[i] };
      return;
    }
    if (!r || worst.channel === 'present') return;
    names.forEach((name, c) => {
      const px = Math.abs(q[c] - (offset[c] ?? 0) - r[c]) * weigh(c);
      if (px > (worst.scaled ?? 0)) worst = { largestDifference: round(px / weigh(c)), scaled: px, channel: name, atMs: times[i] };
    });
  });
  const { scaled = worst.channel === 'present' ? Infinity : 0, ...shown } = worst;
  return { ...shown, scaled, restOffset: Object.fromEntries(offset.map((v, c) => [names[c], round(v)]).filter(([, v]) => v)) };
}

/**
 * How much later the copy does the same thing, when a shift in time alone brings the two together: { ms, exact }.
 * exact says the shift leaves them within budget. Otherwise it leaves under a tenth of apart, their difference.
 * Tried up to half a second either way, to an eighth of a step. null when no shift does.
 */
export function lagOf(a, b, times, budget, apart = 0) {
  const step = times[1] - times[0],
    at = (i, k) => {
      const x = i + k,
        low = Math.floor(x),
        f = x - low,
        [p, q] = [b.rows[low], b.rows[f ? low + 1 : low]];
      if (low < 0 || low + (f ? 1 : 0) >= b.rows.length) return undefined;
      return !p || !q ? (f < 0.5 ? p : q) && null : p.map((v, c) => v + (q[c] - v) * f);
    };
  const left = (k) => {
    const rows = a.rows.map((_, i) => at(i, k)),
      kept = rows.map((r, i) => (r === undefined ? -1 : i)).filter((i) => i >= 0);
    return kept.length < a.rows.length / 2
      ? Infinity
      : compareTracks(
          { rows: kept.map((i) => a.rows[i]) },
          { rows: kept.map((i) => rows[i]) },
          kept.map((i) => times[i]),
        ).scaled;
  };
  const best = (shifts) => shifts.map((k) => [left(k), Math.abs(k), k]).sort((x, y) => x[0] - y[0] || x[1] - y[1])[0];
  // The nearest whole step first, then eighths of a step around it.
  const whole = best(Array.from({ length: 63 }, (_, n) => n - 31))[2],
    [rest, , k] = best(Array.from({ length: 17 }, (_, n) => whole + (n - 8) / 8));
  // Between two reads a start is a straight line here, so a steep one leaves a rest. A tenth of the difference still names the shift.
  if (rest <= Math.max(budget, apart / 10) && k) return { ms: round(k * step), exact: rest <= budget };
  return null;
}

/** Siblings that move the same way one after another: the usual time between two starts. */
export function staggers(tracks, times) {
  const groups = new Map();
  for (const track of tracks) {
    const channels = describe(track, times),
      moved = Object.keys(channels);
    if (!moved.length) continue;
    const key = [track.parent, track.tag, moved.join('+')].join(' | ');
    groups.set(key, [...(groups.get(key) ?? []), { track, startMs: Math.min(...moved.map((name) => channels[name].startMs)) }]);
  }
  return [...groups]
    .filter(([, members]) => members.length >= 3)
    .map(([key, members]) => ({ key, members: members.map((m) => m.track), intervalMs: interval(members.map((m) => m.startMs)) }));
}
const interval = (starts) => {
  const sorted = [...starts].sort((a, b) => a - b),
    gaps = sorted
      .slice(1)
      .map((s, i) => s - sorted[i])
      .sort((a, b) => a - b);
  return gaps.length % 2 ? gaps[(gaps.length - 1) / 2] : (gaps[gaps.length / 2 - 1] + gaps[gaps.length / 2]) / 2;
};

/** Sort the visits into one answer. original and copy hold the tracks of two visits each. */
// Where each page is scrolled to at every reading. Places of elements can only be compared while the two pages are at the same place.
export function scrollGap(original, copy, times, budget) {
  const gap = (a, b) =>
    a.reduce(
      (worst, y, i) => (Math.abs(y - b[i]) > worst.px ? { px: Math.abs(y - b[i]), atMs: times[i] ?? times.at(-1), a: y, b: b[i] } : worst),
      { px: 0, atMs: null },
    );
  const twins = [gap(original[0], original[1]), ...(copy ? [gap(copy[0], copy[1])] : [])],
    between = copy ? gap(original[0], copy[0]) : { px: 0 };
  const end = (rows) => ({ from: rows[0], to: rows.at(-1) });
  return {
    original: end(original[0]),
    ...(copy ? { copy: end(copy[0]) } : {}),
    // A page that scrolls differently on its second visit says nothing about the other page.
    varies: twins.some((t) => t.px > budget),
    ...(between.px > budget ? { largestGapPx: between.px, atMs: between.atMs, originalAt: between.a, copyAt: between.b } : {}),
  };
}

export function judge({ original, copy, times, budget, afterLoad = false }) {
  const start = (track) => {
    const c = describe(track, times);
    return Math.min(...Object.values(c).map((v) => v.startMs));
  };
  const split = ([first, second]) => {
    // The same page twice: a track without its twin, or away from it, is not a fact about the page.
    // An action lands in one frame or the next, so twins one step apart are the same.
    const twin = new Map(second.map((t) => [t.selector, t])),
      steady = [],
      varies = [],
      step = times[1] - times[0];
    const same = (t, u) => {
      const apart = compareTracks(t, u, times).scaled,
        lag = apart > budget && lagOf(t, u, times, budget);
      return apart <= budget || (lag?.exact && Math.abs(lag.ms) <= step);
    };
    for (const t of first) (twin.has(t.selector) && same(t, twin.get(t.selector)) ? steady : varies).push(t);
    return { steady, varies };
  };
  const a = split(original.map(ownMotion)),
    short = (t) => ({ label: t.label, selector: t.selector });
  const result = { moving: a.steady.length, variesBetweenVisits: a.varies.map(short) };
  const rows = new Map(a.steady.map((t) => [t, { ...short(t), channels: describe(t, times) }]));
  const groups = staggers(a.steady, times).filter((g) => g.intervalMs > 0);
  if (!copy) {
    return {
      verdict: a.steady.length ? 'moving' : 'not-measured',
      reason: a.steady.length
        ? `${a.steady.length} elements move.`
        : a.varies.length
          ? 'What moves differs between two visits of the same page.'
          : 'Nothing in view moved. Check the action and --watch-ms.',
      ...result,
      staggers: groups.map((g) => ({ parent: g.key.split(' | ')[0], members: g.members.length, intervalMs: g.intervalMs })),
      elements: [...rows.values()],
    };
  }
  const b = split(copy.map(ownMotion)),
    all = [
      [...a.steady, ...a.varies],
      [...b.steady, ...b.varies],
    ],
    partner = new Map(),
    unsure = new Set();
  // Pair everything that moves. A pair with a side that differs between visits is left out, not called missing.
  const pairs = matchTracks(...all)
    .map(({ i, j, by }) => ({ ta: all[0][i], tb: all[1][j], by }))
    .filter(({ ta, tb }) => {
      if (rows.has(ta) && b.steady.includes(tb)) return true;
      unsure.add(ta).add(tb);
      rows.delete(ta);
      return false;
    });
  for (const { ta, tb, by } of pairs) {
    const { scaled, ...difference } = compareTracks(ta, tb, times);
    partner.set(ta, tb);
    // Read every step, a change is timed to one step. A copy within one step of the original is not told apart.
    const lag = scaled <= budget ? null : lagOf(ta, tb, times, budget, scaled),
      near = Boolean(lag?.exact) && Math.abs(lag.ms) <= times[1] - times[0];
    rows.get(ta).copy = {
      label: tb.label,
      selector: tb.selector,
      pairedBy: by,
      ...difference,
      ...(lag ? { lagMs: lag.ms, ...(lag.exact ? { lagExact: true } : {}) } : {}),
      verdict: scaled <= budget ? 'match' : near ? 'within-one-step' : 'mismatch',
    };
  }
  const lone = (tracks, used) => tracks.filter((t) => !used.has(t) && !unsure.has(t));
  const missing = lone(a.steady, partner),
    extra = lone(b.steady, new Set(partner.values()));
  const staggered = groups.map((g) => {
    const twins = g.members.map((t) => partner.get(t)).filter(Boolean);
    return {
      parent: g.key.split(' | ')[0],
      members: g.members.length,
      intervalMs: g.intervalMs,
      copyMembers: twins.length,
      copyIntervalMs: twins.length >= 3 ? interval(twins.map(start)) : null,
    };
  });
  const elements = [...rows.values()].sort(
    (x, y) =>
      (y.copy?.verdict === 'mismatch') - (x.copy?.verdict === 'mismatch') ||
      (y.copy?.largestDifference ?? 0) - (x.copy?.largestDifference ?? 0),
  );
  const count = (verdict) => elements.filter((e) => e.copy?.verdict === verdict).length,
    wrong = count('mismatch'),
    close = count('within-one-step'),
    step = times[1] - times[0];
  const late = staggered.filter((s) => s.copyIntervalMs !== null && Math.abs(s.copyIntervalMs - s.intervalMs) > step).length;
  // A lone element with text is a fact. Without text, the pairing may have failed instead.
  const named = [...missing, ...extra].filter((t) => t.text).length,
    unpaired = missing.length + extra.length - named;
  // One exact shift shared by the elements that differ: the same sequence, started at another time.
  const shifts = elements.filter((e) => e.copy?.verdict === 'mismatch' && e.copy.lagExact).map((e) => e.copy.lagMs),
    common = shifts.length >= 2 && shifts.every((ms) => Math.abs(ms - shifts[0]) <= step) ? shifts[0] : null;
  // After a load the start follows loading time, which a held clock does not fix. A click or a scroll starts the motion itself, so there a shift is a difference.
  const startOnly = afterLoad && common !== null && shifts.length === wrong && !late && !named;
  const verdict = startOnly
    ? 'not-measured'
    : wrong || late || named
      ? 'mismatch'
      : unpaired || !a.steady.length
        ? 'not-measured'
        : 'match';
  const left = new Set([...a.varies, ...b.varies, ...unsure]).size;
  const aside =
    (close ? ` ${close} of them only after a shift in time of at most one ${step} ms step.` : '') +
    (left ? ` ${left} more, counted in both pages, differ between two visits of one page and were not compared.` : '');
  const when = (ms) => `${Math.abs(ms)} ms ${ms < 0 ? 'earlier' : 'later'} in the copy`;
  const reason = startOnly
    ? `All ${wrong} differing elements move as in the original, ${when(common)}. After a load the start follows loading time, so the start is not measured here. Time it from a click or a scroll.`
    : verdict === 'match'
      ? `All ${pairs.length} steadily moving elements stay within ${budget} px of the copy at the ${times.length} times read.${aside}`
      : verdict === 'mismatch'
        ? [
            wrong &&
              `${wrong} of ${pairs.length} paired elements move differently` +
                (elements.filter((e) => e.copy?.verdict === 'mismatch' && e.copy.lagMs).length === wrong
                  ? ', each the same motion at another time (lagMs)'
                  : '') +
                (common !== null ? `, ${shifts.length} of them ${when(common)}` : ''),
            late && `${late} staggers have another interval`,
            named && `${named} elements with text move in one page only`,
          ]
            .filter(Boolean)
            .join('; ') + '.'
        : !a.steady.length
          ? 'Nothing steady moved in the original. Check the action and --watch-ms.'
          : `${unpaired} moving elements without text have no pair, so the copy is not measured in full.${aside}`;
  return {
    verdict,
    reason,
    ...result,
    ...(common !== null ? { commonLagMs: common, sharedBy: shifts.length } : {}),
    moving: rows.size,
    paired: pairs.length,
    mismatched: wrong,
    withinOneStep: close,
    staggers: staggered,
    missingInCopy: missing.map(short),
    extraInCopy: extra.map(short),
    copyVariesBetweenVisits: b.varies.map(short),
    elements,
  };
}

async function main(argv) {
  const text = { type: 'string' },
    flag = { type: 'boolean' };
  const { values: v } = parseArgs({
    args: argv,
    options: {
      url: text,
      copy: text,
      click: text,
      out: text,
      'scroll-to': text,
      'watch-ms': text,
      'step-ms': text,
      'lead-ms': text,
      'max-error-px': text,
      width: text,
      height: text,
      strip: flag,
      'reduced-motion': flag,
      browser: text,
      help: flag,
    },
  });
  if (v.help) return console.log(usage);
  const whole = (value, low, high) => Number.isInteger(value) && value >= low && value <= high;
  const watchMs = Number(v['watch-ms']),
    stepMs = Number(v['step-ms'] ?? 16),
    leadMs = Number(v['lead-ms'] ?? 1000),
    budget = Number(v['max-error-px'] ?? 0.5);
  const scrollTo = v['scroll-to'] === undefined ? null : Number(v['scroll-to']),
    width = Number(v.width ?? 1440),
    height = Number(v.height ?? 900);
  const engine = v.browser ?? 'chromium';
  if (
    !v.url ||
    !v.out ||
    !['chromium', 'firefox', 'webkit'].includes(engine) ||
    !whole(watchMs, 100, 20000) ||
    !whole(stepMs, 4, 100) ||
    !whole(leadMs, 0, 20000) ||
    !(budget > 0) ||
    !whole(width, 320, 3840) ||
    !whole(height, 320, 2160) ||
    (scrollTo !== null && (!whole(scrollTo, 0, 1e6) || v.click))
  )
    throw Error(usage);
  for (const url of [v.url, v.copy])
    if (url !== undefined && !/^(https?|file|data):/.test(url)) throw Error(`Give a full http, https or file URL instead of ${url}`);
  const out = resolve(v.out);
  if (existsSync(out)) throw Error(`${v.out} exists and may hold earlier evidence. Choose a new --out.`);
  // The checkout, this project, or the copy that the plugin installer keeps in the shared cache.
  const shared = await import('../../../scripts/extract/motion-runtime.mjs').then(m => m.runtimePlan().cache).catch(() => null);
  let playwright;
  for (const base of [import.meta.url, pathToFileURL(join(process.cwd(), 'package.json')), ...(shared ? [pathToFileURL(join(shared, 'package.json'))] : [])]) {
    try {
      playwright ??= createRequire(base)('playwright-core');
    } catch {
      /* try the next place */
    }
  }
  if (!playwright) throw Error('Install playwright-core in this project, or run from the ui-clone-skills checkout.');
  const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
  const browser = await playwright[engine].launch(
    engine !== 'chromium' ? {} : executablePath ? { executablePath } : { channel: process.env.UI_CLONE_BROWSER_CHANNEL ?? 'chrome' },
  );
  const times = Array.from({ length: Math.floor(watchMs / stepMs) + 1 }, (_, i) => i * stepMs),
    acts = v.click !== undefined || scrollTo !== null;
  const readAt = acts ? [-stepMs, ...times] : times;
  const webgl = await readWebglRenderer(browser);
  const visit = async (url, shots) => {
    const context = await browser.newContext({
      viewport: { width, height },
      reducedMotion: v['reduced-motion'] ? 'reduce' : 'no-preference',
    });
    try {
      const page = await context.newPage();
      await page.addInitScript(installPageClock);
      const response = await page.goto(url, { waitUntil: 'load', timeout: 45000 });
      if (response && response.status() >= 400) throw Error(`${url} answered with HTTP ${response.status()}.`);
      const options = {
        times: shots?.times ?? times,
        frameMs: stepMs,
        read: `() => (window.__motionProbe ??= ${probe}).sample(${scrollTo ?? ''})`,
      };
      if (acts) {
        await page.evaluate(
          async ([until, selector]) => {
            const clock = window.__pageClock;
            while (clock.now() < until) await clock.to(Math.min(until, clock.now() + 16));
            if (selector === null) return;
            const node = document.querySelector(selector);
            if (!node) throw Error('Nothing matches --click ' + selector);
            node.scrollIntoView({ block: 'center', behavior: 'instant' });
          },
          [leadMs, v.click ?? null],
        );
        options.leadMs = 304;
        // One reading before the action: what the action changes at once is then seen, whichever frame it lands in.
        options.start = `() => { ${options.read.slice(6)}; ${v.click !== undefined ? `document.querySelector(${JSON.stringify(v.click)}).click()` : `scrollTo({ top: ${scrollTo}, behavior: 'instant' })`}; }`;
      }
      if (shots)
        options.after = async (ms) => shots.frames.push([ms, (await page.screenshot({ type: 'jpeg', quality: 80 })).toString('base64')]);
      await readHeld(page, options);
      return shots
        ? null
        : await page.evaluate(() => ({
            ...window.__motionProbe.collect(),
            scroll: window.__motionProbe.scroll,
            canvases: [...document.querySelectorAll('canvas')].filter((c) => {
              const r = c.getBoundingClientRect();
              return r.width * r.height > 0 && r.bottom > 0 && r.top < innerHeight;
            }).length,
          }));
    } finally {
      await context.close();
    }
  };
  try {
    // Two rounds, one after the other: visits that share a moment also share what the network and the hour did to them.
    const urls = [v.url, ...(v.copy ? [v.copy] : [])],
      rounds = [await Promise.all(urls.map((url) => visit(url))), await Promise.all(urls.map((url) => visit(url)))];
    const seen = [rounds[0][0], rounds[1][0], rounds[0][1], rounds[1][1]].filter(Boolean);
    const result = {
      ...judge({
        original: seen.slice(0, 2).map((s) => s.tracks),
        copy: v.copy ? seen.slice(2).map((s) => s.tracks) : null,
        times: readAt,
        budget,
        afterLoad: !acts,
      }),
      watchMs,
      stepMs,
      budgetPx: budget,
      browser: engine,
      webgl,
      notRead: { canvasesInView: Math.max(...seen.map((s) => s.canvases)) },
      action: v.click !== undefined ? { click: v.click } : scrollTo !== null ? { scrollTo } : 'load',
      diagnosticOnly: true,
      acceptanceEligible: false,
    };
    result.pageScroll = scrollGap(
      seen.slice(0, 2).map((s) => s.scroll),
      v.copy ? seen.slice(2).map((s) => s.scroll) : null,
      readAt,
      budget,
    );
    // A page that scrolls inside an element ignores a scroll of the window. What was read is then the page at rest.
    if (scrollTo && result.pageScroll.original.to === result.pageScroll.original.from)
      Object.assign(result, {
        verdict: 'not-measured',
        reason: `The window of the original did not scroll to ${scrollTo} px. The page may still lock scrolling behind a loader: raise --lead-ms. It may also scroll inside an element, which --scroll-to does not move.`,
      });
    else if (result.pageScroll.varies)
      Object.assign(result, {
        verdict: 'not-measured',
        reason: 'A page is scrolled to different places on two visits, so the places of its elements cannot be compared.',
      });
    else if (result.pageScroll.largestGapPx)
      Object.assign(result, {
        verdict: 'mismatch',
        elementsCompared: false,
        reason: `The pages scroll differently: at ${result.pageScroll.atMs} ms the original is at ${result.pageScroll.originalAt} px and the copy at ${result.pageScroll.copyAt} px. Elements are not compared, because their places depend on where the page is.`,
      });
    if (seen.some((s) => s.full)) result.note = 'More than 6000 elements were in view. The rest were not read.';
    mkdirSync(out, { recursive: true });
    writeFileSync(
      join(out, 'tracks.json'),
      JSON.stringify({ times: readAt, original: seen[0].tracks, copy: seen[2]?.tracks ?? null }) + '\n',
    );
    const moved = result.elements.flatMap((e) => Object.values(e.channels));
    if (v.strip && moved.length)
      try {
        // Eight times across the movement, chosen before the pictures are taken.
        const from = Math.min(...moved.map((c) => c.startMs)),
          to = Math.max(...moved.map((c) => c.endMs)),
          every = Math.max(1, Math.ceil((to - from) / stepMs / 7));
        const at = times.filter((ms, i) => ms >= from && ms <= to && (i - times.indexOf(from)) % every === 0),
          rows = [];
        await Promise.all(
          [v.url, v.copy].filter(Boolean).map(async (url, i) => {
            const frames = [];
            await visit(url, { times: at, frames });
            rows[i] = frames;
          }),
        );
        const page = await browser.newPage({ viewport: { width: 40 + at.length * 328, height: 100 } }),
          tile = Math.round((320 * height) / width);
        await page.setContent(
          `<body style="margin:0;padding:20px;background:#fff;font:15px Helvetica,Arial,sans-serif;color:#17191c">${rows
            .map(
              (frames, i) =>
                `<div style="margin:0 0 6px">${i ? 'Copy' : 'Original'}</div><div style="display:flex;gap:8px;margin-bottom:16px">${frames
                  .map(
                    ([ms, data]) =>
                      `<figure style="margin:0"><img src="data:image/jpeg;base64,${data}" style="display:block;width:320px;height:${tile}px;outline:1px solid #c9cdd0"><figcaption style="margin-top:4px;color:#5d646a">${ms} ms</figcaption></figure>`,
                  )
                  .join('')}</div>`,
            )
            .join('')}</body>`,
        );
        await page.screenshot({ path: join(out, 'strip.png'), fullPage: true });
        result.strip = { file: 'strip.png', timesMs: at };
      } catch (error) {
        // The measurement stands without its picture.
        result.strip = { failed: error.message.split('\n')[0] };
      }
    writeFileSync(join(out, 'result.json'), JSON.stringify(result, null, 2) + '\n');
    // The whole list is in result.json. Print the twelve that matter most.
    console.log(
      JSON.stringify(
        {
          ...result,
          elements: result.elements.slice(0, 12),
          elementsListed: Math.min(12, result.elements.length),
          resultFile: join(out, 'result.json'),
        },
        null,
        2,
      ),
    );
    process.exitCode = exits[result.verdict];
  } finally {
    await browser.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  main(process.argv.slice(2)).catch((error) => {
    console.error(error.message.split('\n    at ')[0]);
    process.exitCode = 1;
  });
}
