/** Bounded first-entry PNG recording. CDP delivery and presentation can differ. */
import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { loadMotionRuntime } from './motion-runtime.mjs';
import { recordPng } from '../verify/lib/record_cdp_png.mjs';
import { selectHeroFrames } from './hero-film-selection.mjs';
import { connectionFor } from './repeat-stream.mjs';

const clock = page => page.evaluate(() => (() => {
  const n = performance.getEntriesByType('navigation')[0], now = performance.now();
  return { origin: performance.timeOrigin, now, wall: Date.now(), dcl: n?.domContentLoadedEventStart ?? 0,
    fcp: performance.getEntriesByName('first-contentful-paint')[0]?.startTime ?? null,
    visible: document.visibilityState, url: location.href,
    environment: { timezoneId: Intl.DateTimeFormat().resolvedOptions().timeZone,
      locale: navigator.language, dark: matchMedia('(prefers-color-scheme: dark)').matches } };
})());

function captureEnvironment(request) {
  const options = {};
  for (const [key, value] of Object.entries(request)) {
    if (!['timezoneId', 'locale'].includes(key) || typeof value !== 'string' || !value.trim() || value.startsWith('--'))
      throw Error('Expected a locale or an IANA timezone identifier');
    options[key] = key === 'locale' ? Intl.getCanonicalLocales(value)[0] :
      new Intl.DateTimeFormat('en', { timeZone: value }).resolvedOptions().timeZone;
  }
  return options;
}

// One isolated visit for both sparse film checks and native frame diagnostics.
export async function recordEntryVisit(browser, url, folder, viewport, durationMs, maxBytes,
  { fromNavigation = false, prepare, observe, environment = {} } = {}) {
  const page = await browser.newPage({ viewport, deviceScaleFactor: 1, ...captureEnvironment(environment) });
  const run = { url, issues: [], frames: [] };
  const stopFile = path.join(folder, 'stop');
  let task;
  try {
    // Chrome may present its original window width on the initial blank
    // surface. Commit a blank document at the emulated size before installing
    // observers. Keep all frames once recording begins, including navigation.
    await page.goto('about:blank', { timeout: 5000 });
    await page.waitForFunction(() => (() => new Promise(resolve =>
      requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)))))(),
    undefined, { timeout: 5000 });
    if (prepare) await prepare(page);
    const session = await page.context().newCDPSession(page);
    const targetId = (await session.send('Target.getTargetInfo')).targetInfo.targetId;
    let onReady;
    const ready = new Promise(resolve => { onReady = resolve; });
    task = recordPng({ targetId, endpoint: 'http://127.0.0.1', out: folder,
      allowNavigation: true, stopFile, durationMs: Math.min(60000, durationMs + 42000),
      maxFrames: 1000, maxBytes },
    { connection: connectionFor(session, targetId), onReady: () => onReady(true) });
    if (!await Promise.race([ready, task.then(() => false)])) throw Error('Recorder did not become ready');
    const response = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 35000 });
    run.status = response?.status(); run.finalUrl = page.url();
    if (!response?.ok()) run.issues.push('Navigation status failed');
    run.start = await clock(page);
    await page.waitForTimeout(Math.max(100, (fromNavigation ? 0 : run.start.dcl) + durationMs + 150 - run.start.now));
    // A slow subresource can leave CDP navigation open after the DCL window.
    // Preserve the original targets and recording limits while waiting for load.
    await page.waitForLoadState('load', { timeout: 4000 });
    const tail = await clock(page);
    const remaining = (tail.fcp ?? 0) + durationMs + 150 - tail.now;
    if (!fromNavigation && remaining > 0) await page.waitForTimeout(Math.min(remaining, 1500));
    run.end = await clock(page);
    if (observe) run.observation = await observe(page);
    // FCP can first appear after the DCL clock was read.
    if (!fromNavigation) run.start.fcp = run.end.fcp;
    if (run.start.origin !== run.end.origin || run.start.dcl <= 0 || run.start.dcl !== run.end.dcl ||
        run.finalUrl !== run.end.url || [run.start, run.end].some(c => c.visible !== 'visible' || Math.abs(c.wall - c.origin - c.now) > 10))
      run.issues.push('Navigation clock, URL or visibility changed');
  } catch (error) {
    run.issues.push(String(error).slice(0, 250));
  } finally {
    if (task) {
      await fs.writeFile(stopFile, 'stop', { flag: 'wx' }).catch(() => {});
      run.receipt = await task;
      const receipt = run.receipt;
      if (receipt.status !== 'captured' || receipt.stopReason !== 'stop-file' ||
          receipt.receivedFrames !== receipt.retainedFrames || receipt.retainedFrames !== receipt.acknowledgedFrames)
        run.issues.push(receipt.error || 'Incomplete recorder stop or delivery');
      try {
        const text = await fs.readFile(path.join(folder, 'frames.jsonl'), 'utf8');
        run.frames = text.trim().split('\n').filter(Boolean).map(line => JSON.parse(line));
        if (run.frames.length !== receipt.retainedFrames || run.frames.some(f => f.width !== viewport.width || f.height !== viewport.height))
          run.issues.push('Frame count or dimensions disagree');
      } catch (error) { run.issues.push(String(error).slice(0, 150)); }
    }
    await page.close();
  }
  return run;
}

export async function recordHeroFilm(reference, candidate, output, durationMs, request = {}) {
  const environment = captureEnvironment(request);
  for (const raw of [reference, candidate]) {
    const url = new URL(raw);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password)
      throw Error('Expected HTTP(S) URL without credentials');
  }
  if (!output || !Number.isSafeInteger(durationMs) || durationMs < 500 || durationMs > 15000)
    throw Error('Use hero-film.mjs REF CLONE NEW_OUTDIR DURATION_MS (500–15000)');
  const out = path.resolve(output);
  await fs.mkdir(out); // Repeated runs require a new directory.
  const targets = [...new Set([0, 180, 360, 550, 800, 1100, 1450, 1850, 2300, 2900, 3700, 4800, 6300, 9000, 12000, durationMs])]
    .filter(t => t <= durationMs).sort((a, b) => a - b);
  const viewport = { width: 1440, height: 900 };
  const { chromium, playwrightVersion } = loadMotionRuntime();
  const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
  const browser = await chromium.launch(executablePath ? { executablePath } :
    { channel: process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome' });
  const report = { schemaVersion: 1, diagnosticOnly: true, acceptanceEligible: false,
    status: 'incomplete', viewport, durationMs, environment, playwrightVersion, browserVersion: browser.version(),
    options: { targets, withinMs: 40, spreadMs: 34, maxGapMs: 100, maxBytesPerVisit: 96 * 1024 * 1024 },
    timingContract: 'CDP timestamps are delivered compositor frames, not exposure intervals; nearest timestamp selection only', runs: {} };
  const save = async () => {
    await fs.writeFile(path.join(out, 'audit.tmp'), JSON.stringify(report, null, 1) + '\n');
    await fs.rename(path.join(out, 'audit.tmp'), path.join(out, 'audit.json'));
  };
  try {
    for (const [arm, url] of [['r1', reference], ['c1', candidate], ['r2', reference]]) {
      const run = await recordEntryVisit(browser, url, path.join(out, arm), viewport, durationMs,
        report.options.maxBytesPerVisit, { environment });
      const expected = report.runs.r1?.start?.environment ?? run.start?.environment;
      if (!expected || [run.start, run.end].some(state =>
        Object.entries({ ...expected, ...environment }).some(([key, value]) => state?.environment?.[key] !== value)))
        run.issues.push('Capture environment changed or differed from the declared profile');
      for (const frame of run.frames) frame.file = arm + '/' + frame.file;
      report.runs[arm] = run;
      await save();
    }
  } finally { await browser.close(); }
  report.selection = Object.fromEntries(['dcl', 'fcp'].map(anchor =>
    [anchor, selectHeroFrames(report.runs, targets, anchor, report.options)]));
  report.status = Object.values(report.selection).every(s => s.measured === s.expected) ? 'observed' : 'incomplete';
  await save();
  return report;
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  try {
    const [reference, candidate, out, span, ...extra] = process.argv.slice(2);
    const request = {};
    for (let index = 0; index < extra.length; index += 2) {
      const key = extra[index] === '--timezone' ? 'timezoneId' : extra[index] === '--locale' ? 'locale' : null;
      if (!key || key in request || !extra[index + 1]) throw Error('Expected unique --timezone ID or --locale TAG');
      request[key] = extra[index + 1];
    }
    const report = await recordHeroFilm(reference, candidate, out, Number(span), request);
    console.log(JSON.stringify({ status: report.status, out, measured: Object.fromEntries(
      Object.entries(report.selection).map(([key, value]) => [key, value.measured])), expected: report.options.targets.length }));
  } catch (error) { console.error(String(error)); process.exitCode = 2; }
}
