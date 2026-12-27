#!/usr/bin/env node
/** Controlled WebGL replay. Native frame delivery is measured by scene-wheel.mjs. */
import fs from 'node:fs';
import path from 'node:path';
import { createHash, randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { loadMotionRuntime } from './motion-runtime.mjs';
import { installSceneTrace, sceneLimits } from './scene-trace.mjs';
import { installWheelProbe, parseWheelScene } from './scene-wheel.mjs';

const epochMs = 1700000000000, anchorMs = 60000, stepMs = 16, realGapMs = 100;
const sha = (bytes) => createHash('sha256').update(bytes).digest('hex');
const fileHash = (name) => sha(fs.readFileSync(new URL(name, import.meta.url)));

export function clockOptions(args) {
  if (args.includes('--stream') || args.includes('--dispatch'))
    throw Error('Native recording and dispatch options do not apply to the virtual clock');
  const options = parseWheelScene(args);
  const { stream: _stream, dispatch: _dispatch, ...plan } = options.plan;
  if (plan.durationMs % 400 || plan.durationMs < 800 || plan.durationMs > 4800)
    throw Error('Use a multiple of 400 ms in 800..4800');
  const targetsMs = [];
  for (let ms = 0; ms <= plan.durationMs; ms += stepMs)
    if (ms <= 600 || ms % 400 === 0) targetsMs.push(ms);
  return { ...options, plan: { ...plan, epochMs, anchorMs, stepMs, realGapMs, targetsMs } };
}

async function ticks(page, ms) {
  for (let t = 0; t < ms; t += stepMs) await page.clock.runFor(stepMs);
}

async function snapshot(page, selector) {
  return page.evaluate((selector) => (() => {
    const probe = window.__wheelScene;
    const c = document.querySelector(selector);
    if (!c || c !== probe.node || document.querySelectorAll(selector).length !== 1)
      throw Error('Target canvas changed');
    const rect = c.getBoundingClientRect();
    let visible = !document.hidden && rect.width > 0 && rect.height > 0 &&
      rect.right > 0 && rect.left < innerWidth && rect.top < innerHeight && rect.bottom > 0;
    for (let n = c; n; n = n.parentElement) {
      const s = getComputedStyle(n);
      if (s.display === 'none' || (n === c && s.visibility !== 'visible') || Number(s.opacity) === 0) visible = false;
    }
    return {
      wall: Date.now(), now: performance.now(), y: scrollY, visible,
      cssAnimations: c.getAnimations().length, fonts: document.fonts.status,
      rect: [rect.x, rect.y, rect.width, rect.height], size: [c.width, c.height],
      ...probe.snapshot(),
    };
  })(), selector);
}

async function capturePoint(page, folder, selector, label, targetMs) {
  const png = async (index) => {
    const raw = await page.screenshot({ type: 'png', timeout: 8000 });
    const file = label + '-' + targetMs + '-' + index + '.png';
    fs.writeFileSync(path.join(folder, file), raw, { flag: 'wx' });
    return { file, sha256: sha(raw) };
  };
  // Let pending composites reach Chromium. Neither the wait nor a second
  // screenshot advances the virtual JS clock or selects a higher-scoring frame.
  await page.waitForTimeout(32);
  const before = await snapshot(page, selector);
  const first = await png(1);
  const middle = await snapshot(page, selector);
  const start = performance.now();
  await page.waitForTimeout(realGapMs + 4);
  const elapsedRealMs = performance.now() - start;
  const second = await png(2);
  const after = await snapshot(page, selector);
  return { targetMs, before, middle, after, elapsedRealMs, first, second };
}

export async function captureClockScene({ url, out, plan }) {
  const { chromium, playwrightVersion } = loadMotionRuntime();
  fs.mkdirSync(out);
  const visit = {
    kind: 'controlled-wheel-scene', schemaVersion: 1, visitId: randomUUID(),
    acceptanceEligible: false, wholeCloneCertified: false, realTime: false,
    plan, playwrightVersion, driverSha256: fileHash('./scene-clock.mjs'),
    wheelSha256: fileHash('./scene-wheel.mjs'), observerSha256: fileHash('./scene-trace.mjs'),
    issues: [], legs: [],
  };
  const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
  try {
    visit.browserVersion = browser.version();
    const page = await browser.newPage({
      viewport: {width: plan.viewport.width, height: plan.viewport.height}, deviceScaleFactor: 1,
    });
    page.on('pageerror', (e) => {
      if (visit.issues.length < 10) visit.issues.push(e.message.slice(0, 200));
    });
    await page.clock.install({ time: new Date(epochMs) });
    await page.addInitScript(installSceneTrace, sceneLimits);
    await page.addInitScript(installWheelProbe);
    const response = await page.goto(url, {waitUntil: 'domcontentloaded', timeout: 40000});
    if (!response?.ok()) throw Error('Navigation failed');
    visit.url = page.url();
    await page.waitForTimeout(plan.initialWaitMs);
    await page.mouse.move(720, 450);
    visit.beforePauseMs = await page.evaluate(() => (() => Date.now() - 1700000000000)());
    if (visit.beforePauseMs >= anchorMs) throw Error('Virtual anchor already passed');
    await page.clock.pauseAt(new Date(epochMs + anchorMs));
    await page.evaluate((y) => (() => scrollTo({ top: y, behavior: 'instant' }))(), plan.startPx);
    await page.waitForTimeout(100);
    await ticks(page, 448);
    for (const label of ['forward', 'return']) {
      if (label === 'return') await ticks(page, 192);
      const samples = [];
      await page.evaluate(({plan, label}) => (() => {
        if (label === 'forward') window.__wheelScene.node = document.querySelector(plan.selector);
        window.__wheelScene.begin(plan, label);
      })(), {plan, label});
      await ticks(page, 64);
      const preInput = await snapshot(page, plan.selector);
      await page.mouse.wheel(0, label === 'forward' ? plan.delta : -plan.delta);
      const deadline = performance.now() + 2000;
      while (!(await snapshot(page, plan.selector)).events && performance.now() < deadline)
        await page.waitForTimeout(10);
      const input = await snapshot(page, plan.selector);
      if (input.events !== 1 || input.now !== preInput.now) throw Error('Wheel not received while paused');
      let elapsed = 0;
      for (const target of plan.targetsMs) {
        await ticks(page, target - elapsed);
        samples.push(await capturePoint(page, out, plan.selector, label, target));
        elapsed = target;
      }
      const leg = await page.evaluate((s) => (() => window.__wheelScene.end(s))(), plan.selector);
      visit.legs.push({ ...leg, preInput, input, samples });
      if (leg.issues.length) throw Error('Invalid scene observation');
    }
  } catch (e) {
    visit.issues.push(String(e.message).slice(0, 300));
  } finally {
    fs.writeFileSync(path.join(out, 'clock.json'), JSON.stringify(visit, null, 2) + '\n', {flag:'wx'});
    await browser.close();
  }
  return visit;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const visit = await captureClockScene(clockOptions(process.argv.slice(2)));
    console.log(JSON.stringify({
      issues: visit.issues, legs: visit.legs.map((l) => ({
        label: l.label, start: l.startY, end: l.endY, frames: l.frames.length, samples: l.samples.length,
        unequalPngPairs: l.samples.filter(s => s.first.sha256 !== s.second.sha256).length, issues: l.issues,
      })),
    }));
    if (visit.issues.length || visit.legs.length !== 2) process.exitCode = 2;
  } catch (e) {
    console.error(e.message);
    process.exitCode = 2;
  }
}
