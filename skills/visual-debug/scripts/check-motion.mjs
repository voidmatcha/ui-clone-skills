#!/usr/bin/env node
/**
 * Measure one moving element of a page in one command: sort the motion, read it
 * with a held clock, find a curve, and test it on reads that were planned before
 * any of them was taken. With --copy, compare a copy at the same times.
 * Diagnostic only. A match covers the times read and never accepts a clone.
 */
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import { fitMotion, playback, samplePlayback } from './motion-fit/index.js';
import { classifyMotion, installPageClock, readHeld } from './page-clock.mjs';

const usage = `check-motion.mjs --url URL --selector CSS --property x|y|width|height|opacity --watch-ms N --out DIR
  [--click CSS] [--copy URL] [--max-gap-ms 20]
Needs playwright-core in the current project and Chromium (UI_CLONE_CHROMIUM_PATH names one). URLs are http, https or file.
--watch-ms is longer than the movement. --click is pressed at time 0; without it the time starts at load.
--copy is read with the same selectors over the whole time watched. With --click, movement before the click is not read:
run once more without it for movement on load. A bump shorter than twice --max-gap-ms can be missed.
Exit 0 match, 3 mismatch, 2 not measured, 1 wrong input. The budget is 0.5 px, or 0.005 for opacity.
DIR/result.json has the answer. Move from "from" to "to" (viewport px) over durationMs, after startMs, with the easing curve.css.
An element that returns to its start has no easing: play path.json, whose ms count from time 0.
A match covers the times read. It accepts no clone.`;
const cli = fileURLToPath(new URL('./motion-fit/cli.mjs', import.meta.url));
const exits = { match: 0, 'not-measured': 2, mismatch: 3 };
const round = (value) => Math.round(value * 1e4) / 1e4;

/** Runs in the page: one number for the element, or null when it is not there. */
const readValue = `([selector, property]) => {
  const node = document.querySelector(selector);
  // An absent element shows nothing. It has no place, though.
  if (!node) return property === 'x' || property === 'y' ? null : 0;
  return property === 'opacity' ? +getComputedStyle(node).opacity : node.getBoundingClientRect()[property];
}`;

export function pickRows(rows, stepMs, edges) {
  // Rows on the grid of stepMs between the two edges, never within 8 ms of one.
  const [first, last] = edges;
  return [first, ...rows.filter((r) => (r.ms - rows[0].ms) % stepMs === 0 && r.ms >= first.ms + 8 && r.ms <= last.ms - 8), last];
}

export function moving(rows) {
  // The rows around the first and the last change of position.
  const from = rows.findIndex((r) => r.px !== rows[0].px);
  const to = rows.findLastIndex((r) => r.px !== rows.at(-1).px);
  return from < 0 ? null : { start: [rows[from - 1].ms, rows[from].ms], end: to < 0 ? null : [rows[to].ms, rows[to + 1].ms] };
}

/** Chromium cuts layout lengths to 1/64 px. Whole pixels alone do not show that unit. */
export const layoutUnit = (rows) => rows.every((r) => Number.isInteger(r.px * 64)) && rows.some((r) => !Number.isInteger(r.px));

/** Leave out rows of a path that a straight line between the kept ones meets within the tolerance. */
export function thinPath(rows, tolerance) {
  const kept = [rows[0]];
  for (let from = 0; from < rows.length - 1;) {
    let to = from + 1;
    const fits = (end) => {
      const a = rows[from], b = rows[end];
      for (let i = from + 1; i < end; i++)
        if (Math.abs(a.px + ((b.px - a.px) * (rows[i].ms - a.ms)) / (b.ms - a.ms) - rows[i].px) > tolerance) return false;
      return true;
    };
    while (to + 1 < rows.length && fits(to + 1)) to++;
    kept.push(rows[to]);
    from = to;
  }
  return kept;
}

const largest = (pairs) => pairs.reduce((a, b) => (b[0] > a[0] ? b : a), [0, null]);

export async function checkMotion(open, { property, watchMs, widthMs = 20, copy = false, out }) {
  const budget = property === 'opacity' ? 0.005 : 0.5, same = budget / 10, grid = widthMs / 2;
  const save = (name, value) => writeFileSync(join(out, name), JSON.stringify(value));
  const done = (verdict, reason, more = {}) => ({ verdict, reason, property, budget, diagnosticOnly: true, acceptanceEligible: false, ...more });
  const every = (step) => [...Array.from({ length: Math.ceil(watchMs / step) }, (_, i) => i * step), watchMs];
  const between = ([a, b]) => Array.from({ length: b - a + 1 }, (_, i) => a + i);
  // Every value read from the original. The answer has to agree with all of them.
  const seen = new Map();
  let frame = 16;
  const visit = async (times, frameMs = frame) => {
    const rows = await open({ times, frameMs });
    for (const r of rows) seen.set(r.ms, r.px);
    return rows;
  };

  let rows = await visit(every(grid));
  let span = moving(rows);
  // Sort at times far apart: visits that read the same time share a frame there. Look closely where it moves.
  const step = Math.max(50, Math.ceil(watchMs / 16)), stop = span?.end?.[1] ?? watchMs;
  const inner = span ? between([span.start[0], stop]).filter((ms) => (ms - span.start[0]) % Math.max(50, Math.ceil((stop - span.start[0]) / 16)) === 25) : [];
  const times = [...every(step), ...inner].sort((a, b) => a - b).filter((ms, i, all) => !i || ms - all[i - 1] >= 20);
  const sort = await classifyMotion(({ frameMs, start }) => open({ times, frameMs, start }), { budgetPx: same });
  save('kind.json', sort);
  const about = { kind: sort.kind, movesWithoutClick: sort.runsWithoutStart };
  if (sort.kind === 'varies-between-visits')
    return done('not-measured', `Two visits with the same frames differ by ${round(sort.sameFramesApartPx)}. There is no single path to copy: find the random value, the data or the start time behind it.`, about);
  if (!span) return done('not-measured', sort.kind === 'no-movement' ? 'The element did not move at the times read. Check the selector, the property, the click and --watch-ms.'
    : 'The movement fell between the reads. Choose a smaller --max-gap-ms.', about);
  if (sort.kind === 'depends-on-frames') {
    // A start on the page's next frame comes closer as frames get shorter. A share per frame does not.
    const [two, one] = await Promise.all([2, 1].map((frameMs) => open({ times, frameMs })));
    const apart = largest(two.map((r, i) => [Math.abs(r.px - one[i].px), r.ms]))[0];
    if (apart > budget)
      return done('not-measured', `The path changes with the frame length: by ${round(sort.otherFramesApartPx)} between frames of 16 and 7 ms, and still by ${round(apart)} between 2 and 1 ms. It has no single curve. Copy the rule that moves it on each frame, and compare with --copy.`, about);
    about.startsOnFrame = true;
    frame = 1;
    seen.clear();
    rows = await visit(every(grid));
    span = moving(rows);
  }
  if (!span?.end || span.end[1] >= watchMs) return done('not-measured', `The element still moves at ${watchMs} ms. Choose a longer --watch-ms.`, about);
  const near = await visit([...new Set([...between(span.start), ...between(span.end)])]), exact = moving(near);
  if (!exact?.end) return done('not-measured', 'A second visit did not repeat the movement.', about);
  const edges = [near.find((r) => r.ms === exact.start[0]), near.find((r) => r.ms === exact.end[1])], [first, last] = edges;
  const range = Math.max(...seen.values()) - Math.min(...seen.values());
  Object.assign(about, { startMs: first.ms, durationMs: last.ms - first.ms, from: first.px, to: last.px });
  if (range <= budget) return done('not-measured', `The element moves by ${round(range)}, which is within the budget of ${budget}.`, about);
  const unit = property !== 'opacity' && layoutUnit([...rows, ...near]);
  if (unit) about.layoutUnit = '1/64 px';
  const flags = ['--motion', '--max-error-px', String(budget), ...(unit ? ['--pixel-step', '0.015625'] : [])];
  const run = (...args) => {
    const job = spawnSync(process.execPath, [cli, ...flags, ...args], { encoding: 'utf8', maxBuffer: 1 << 28 });
    if (!job.stdout) throw Error(job.stderr.trim());
    return JSON.parse(job.stdout);
  };
  const worst = (model) => largest([...seen].map(([ms, px]) => [Math.abs((ms <= first.ms ? first.px : ms >= last.ms ? last.px : model(ms)) - px), ms]));

  // Look for one curve. Rows come closer until they predict each other and the curve meets every row read so far.
  let curve, plan, model;
  const returns = Math.abs(last.px - first.px) <= budget;
  if (about.durationMs >= 4 * widthMs && !returns) for (const factor of [8, 4, 2, 1]) {
    const fit = pickRows(rows, grid * factor, edges);
    if (fit.length < 8 && factor > 1) continue;
    save('fit.json', fit);
    const report = run('--max-gap-ms', String(widthMs), join(out, 'fit.json')), css = report[report.selected]?.css;
    if (!css || report.validation?.prediction?.status !== 'within-budget' || !report.checkPlan?.schedule) continue;
    const fitted = playback(fitMotion(unit ? { samples: fit, pixelStep: 1 / 64 } : fit, { maxErrorPx: budget }));
    const sample = (ms) => samplePlayback(fitted, ms - first.ms);
    if (worst(sample)[0] > budget) continue;
    [curve, plan, model] = [{ model: report.selected, css }, report.checkPlan.schedule, sample];
    break;
  }
  if (curve) {
    save('plan.json', plan);
    save('checks.json', await visit(plan.holdout, frame === 1 ? 1 : 7));
    const report = run('--holdout', join(out, 'checks.json'), '--schedule', join(out, 'plan.json'), join(out, 'fit.json'));
    save('report.json', report);
    curve.checks = report.holdout.status;
  } else {
    // Without one curve, take the path itself, at every millisecond, and test it on another visit.
    const dense = await visit(between([first.ms, last.ms])), path = thinPath(dense, same), at = new Map(dense.map((r) => [r.ms, r.px]));
    const checks = await visit(rows.map((r) => r.ms + Math.floor(grid / 2)).filter((ms) => ms > first.ms && ms < last.ms), frame === 1 ? 1 : 7);
    save('path.json', path.map(({ ms, px }) => ({ ms, px })));
    save('checks.json', checks);
    model = (ms) => at.get(ms);
    curve = { model: 'path', file: 'path.json', points: path.length, checks: checks.length ? 'within-budget' : 'none' };
    if (!returns) curve.css = `linear(${path.map((r) => `${+((r.px - first.px) / (last.px - first.px)).toFixed(6)} ${+(((r.ms - first.ms) / about.durationMs) * 100).toFixed(4)}%`).join(', ')})`;
  }
  const [error, errorMs] = worst(model), read = [...seen.keys()].sort((a, b) => a - b);
  Object.assign(curve, { largestError: round(error), atMs: errorMs });
  const more = { ...about, curve, reads: read.length, widestUnreadMs: Math.max(...read.slice(1).map((ms, i) => ms - read[i])) };
  if (copy) {
    // The whole time watched, twice, and the sorting times, so that a copy of another kind shows.
    const sorted = frame === 1 ? [1, 1] : [16, 7], original = frame === 1 ? await open({ times, frameMs: 1 }) : await open({ times, frameMs: 16 });
    const visits = await Promise.all([open({ times: read, frameMs: frame, copy }), open({ times: read, frameMs: frame, copy }), ...sorted.map((frameMs) => open({ times, frameMs, copy }))]);
    const target = (ms, i) => (i < 2 ? seen.get(ms) : original.find((r) => r.ms === ms).px);
    const [apart, ms] = largest(visits.flatMap((v, i) => v.map((r) => [Math.abs(r.px - target(r.ms, i)), r.ms])));
    more.copy = { largestDifference: round(apart), atMs: ms, visits: visits.length };
    return apart <= budget ? done('match', `The copy stays within ${budget} at all ${read.length} times read from 0 to ${watchMs} ms.`, more)
      : done('mismatch', `The copy is ${round(apart)} away at ${ms} ms.`, more);
  }
  if (error > budget || curve.checks === 'over-budget') return done('mismatch', `The ${curve.model} is ${curve.largestError} away at ${curve.atMs} ms. Do not copy it.`, more);
  if (curve.checks !== 'within-budget') return done('not-measured', `The checks are ${curve.checks}: some gap has no read.`, more);
  return done('match', curve.model === 'path' ? 'No single curve was found. path.json holds the measured path, and a second visit repeated it.'
    : `The ${curve.model} curve stays within ${budget} at all ${read.length} times read.`, more);
}

async function main(argv) {
  const text = { type: 'string' };
  const { values: v } = parseArgs({ args: argv, options: { url: text, selector: text, property: text, click: text, copy: text, out: text, 'watch-ms': text, 'max-gap-ms': text, help: { type: 'boolean' } } });
  if (v.help) return console.log(usage);
  const watchMs = Number(v['watch-ms']), widthMs = Number(v['max-gap-ms'] ?? 20);
  if (!v.url || !v.selector || !v.out || !['x', 'y', 'width', 'height', 'opacity'].includes(v.property) ||
    !Number.isInteger(watchMs) || watchMs < 100 || watchMs > 10000 || !Number.isInteger(widthMs) || widthMs < 10 || widthMs % 2) throw Error(usage);
  for (const url of [v.url, v.copy]) if (url !== undefined && !/^(https?|file|data):/.test(url)) throw Error(`Give a full http, https or file URL instead of ${url}`);
  const out = resolve(v.out);
  if (existsSync(out)) throw Error(`${v.out} exists and may hold earlier evidence. Choose a new --out.`);
  // The checkout, this project, or the copy that the plugin installer keeps in the shared cache.
  const shared = await import('../../../scripts/extract/motion-runtime.mjs').then(m => m.runtimePlan().cache).catch(() => null);
  let playwright;
  for (const base of [import.meta.url, pathToFileURL(join(process.cwd(), 'package.json')), ...(shared ? [pathToFileURL(join(shared, 'package.json'))] : [])]) {
    try { playwright ??= createRequire(base)('playwright-core'); } catch { /* try the next place */ }
  }
  if (!playwright) throw Error('Install playwright-core in this project, or run from the ui-clone-skills checkout.');
  const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
  const browser = await playwright.chromium.launch(executablePath ? { executablePath } : { channel: process.env.UI_CLONE_BROWSER_CHANNEL ?? 'chrome' });
  mkdirSync(out, { recursive: true });
  const open = async ({ times, frameMs, start = true, copy }) => {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    try {
      const page = await context.newPage();
      await page.addInitScript(installPageClock);
      const url = copy ? v.copy : v.url, response = await page.goto(url, { waitUntil: 'load', timeout: 45000 });
      if (response && response.status() >= 400) throw Error(`${url} answered with HTTP ${response.status()}.`);
      const options = { times, frameMs, read: `() => (${readValue})(${JSON.stringify([v.selector, v.property])})` };
      if (v.click) {
        await page.evaluate(async (selector) => {
          const clock = window.__pageClock;
          while (clock.now() < 1000) await clock.to(clock.now() + 16);
          const node = document.querySelector(selector);
          if (!node) throw Error('Nothing matches --click ' + selector);
          node.scrollIntoView({ block: 'center', behavior: 'instant' });
        }, v.click);
        options.leadMs = 304;
        if (start) options.start = `() => document.querySelector(${JSON.stringify(v.click)}).click()`;
      }
      const rows = await readHeld(page, options);
      if (!copy) matches = Math.max(matches, await page.evaluate((selector) => document.querySelectorAll(selector).length, v.selector));
      const absent = rows.filter((r) => r.px === null);
      // Before the click, an element that the click creates is no movement.
      if (!start && absent.length === rows.length) return rows.map((r) => ({ ...r, px: 0 }));
      if (absent.length === rows.length) throw Error(`Nothing matches --selector ${v.selector}`);
      if (absent.length) throw Object.assign(Error(`The element is absent at ${absent[0].ms} ms, so it has no ${v.property} there. Measure its opacity, or an element that stays.`), { absent: true });
      return rows;
    } finally {
      await context.close();
    }
  };
  let matches = 0;
  try {
    const result = await checkMotion(open, { property: v.property, watchMs, widthMs, copy: Boolean(v.copy), out }).catch((error) => {
      if (!error.absent) throw error;
      return { verdict: 'not-measured', reason: error.message, property: v.property, diagnosticOnly: true, acceptanceEligible: false };
    });
    if (matches > 1) result.note = `--selector matches ${matches} elements. Only the first was read.`;
    writeFileSync(join(out, 'result.json'), JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify(result, null, 2));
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
