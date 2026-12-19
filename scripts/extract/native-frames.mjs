/** Compare browser-delivered PNGs on independent clocks without synthesizing video frames. */
import fs from 'node:fs/promises';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { recordEntryVisit } from './hero-film.mjs';
import { frameReport } from './native-frame-report.mjs';
import { loadMotionRuntime } from './motion-runtime.mjs';

function options(args) {
  const flags = new Map();
  const known = [
    '--url',
    '--against',
    '--out',
    '--duration-ms',
    '--ready-selector',
    '--animation-selector',
    '--animation-name',
    '--transition-property',
    '--pseudo-element',
    '--width',
    '--height',
    '--max-bytes',
  ];
  for (let i = 0; i < args.length; i += 2) {
    const key = args[i],
      value = args[i + 1];
    if (!known.includes(key) || flags.has(key) || !value || value.startsWith('--'))
      throw Error('Unknown, duplicate or incomplete argument ' + key);
    flags.set(key, value);
  }
  if (!flags.has('--url') || !flags.has('--out'))
    throw Error('Use --url URL [--against URL] --out NEW_DIR [--duration-ms 6000] [--ready-selector CSS]');
  const url = flags.get('--url'),
    against = flags.get('--against');
  for (const target of [url, against].filter(Boolean)) {
    const u = new URL(target);
    if (!['http:', 'https:'].includes(u.protocol) || u.username || u.password)
      throw Error('Expected HTTP(S) without embedded credentials');
  }
  function integer(key, fallback, min, max) {
    const value = Number(flags.get(key) ?? fallback);
    if (!Number.isSafeInteger(value) || value < min || value > max) throw Error('Invalid ' + key);
    return value;
  }
  const eventSelector = flags.get('--animation-selector');
  const kinds = ['--animation-name', '--transition-property'].filter((key) => flags.has(key));
  if (
    (eventSelector && kinds.length !== 1) ||
    (!eventSelector && kinds.length) ||
    [eventSelector, flags.get(kinds[0])].some((value) => value !== undefined && !value.trim())
  )
    throw Error('Use --animation-selector CSS with exactly one --animation-name or --transition-property');
  const pseudo = flags.get('--pseudo-element');
  if (pseudo && (!eventSelector || !['::before', '::after'].includes(pseudo)))
    throw Error('Use --pseudo-element ::before or ::after only with an event target');
  const eventTarget = eventSelector
    ? {
        ...(pseudo ? { pseudoElement: pseudo } : {}),
        selector: eventSelector,
        kind: kinds[0] === '--animation-name' ? 'animationstart' : 'transitionstart',
        name: flags.get(kinds[0]),
      }
    : null;
  const viewport = {
    width: integer('--width', 1440, 64, 4096),
    height: integer('--height', 900, 64, 4096),
  };
  return {
    url,
    against,
    out: path.resolve(flags.get('--out')),
    viewport,
    selector: flags.get('--ready-selector') ?? null,
    eventTarget,
    durationMs: integer('--duration-ms', 6000, 500, 15000),
    maxBytes: integer('--max-bytes', 536870912, 1, 2147483648),
  };
}

// The readiness interval encloses the first observed match. A missing selector
// stays missing. An rAF callback alone cannot prove that Chrome delivered paint.
function prepare(page, selector, eventTarget) {
  return page.addInitScript(
    ({ css, target }) => {
      if (window !== window.top) return;
      const trace = { ready: null, callbacks: [], events: [], error: null };
      if (target) {
        try {
          document.querySelector(target.selector);
          addEventListener(
            target.kind,
            (event) => {
              const observedMs = performance.now();
              const name = event.type === 'animationstart' ? event.animationName : event.propertyName;
              if (target.pseudoElement && event.pseudoElement !== target.pseudoElement) return;
              if (
                name !== target.name ||
                !(event.target instanceof Element) ||
                !event.target.matches(target.selector)
              )
                return;
              // Ambiguity is permanent after the second matching start. Keep a
              // bounded trace even when an animation repeatedly restarts.
              if (trace.events.length >= 32) return;
              const matches = document.querySelectorAll(target.selector);
              trace.events.push({
                kind: event.type,
                name,
                selector: target.selector,
                isTrusted: event.isTrusted,
                atMs: event.timeStamp,
                observedMs,
                elapsedMs: event.elapsedTime * 1000,
                pseudoElement: event.pseudoElement,
                matchCount: matches.length === 1 && matches[0] !== event.target ? 0 : matches.length,
              });
            },
            true,
          );
        } catch {
          trace.eventError = 'Invalid event selector';
        }
      }
      Object.defineProperty(window, '__uiCloneFrameTrace', { value: trace });
      let previous = 0;
      function tick(time) {
        trace.callbacks.push(time);
        if (css && !trace.ready) {
          try {
            const before = performance.now();
            if (document.querySelector(css)) trace.ready = [previous, performance.now()];
            else previous = before;
          } catch {
            trace.error = 'Invalid readiness selector';
            return;
          }
        }
        if (trace.callbacks.length < 5000) requestAnimationFrame(tick);
      }
      requestAnimationFrame(tick);
    },
    { css: selector, target: eventTarget },
  );
}

const observe = (page) =>
  page.evaluate(() =>
    (() => ({
      ...window.__uiCloneFrameTrace,
      firstPaint: performance.getEntriesByName('first-paint')[0]?.startTime ?? null,
      origin: performance.timeOrigin,
    }))(),
  );

export function eventAnchor(events, target, durationMs) {
  if (!target || !Array.isArray(events) || events.length !== 1) return null;
  const e = events[0];
  if (
    e.kind !== target.kind ||
    e.name !== target.name ||
    e.selector !== target.selector ||
    e.isTrusted !== true ||
    e.matchCount !== 1 ||
    e.pseudoElement !== (target.pseudoElement ?? '') ||
    e.elapsedMs !== 0 ||
    !Number.isFinite(e.atMs) ||
    !Number.isFinite(e.observedMs) ||
    e.atMs < 0 ||
    e.atMs > e.observedMs ||
    e.observedMs > durationMs
  )
    return null;
  return [e.atMs, e.atMs];
}

export function indexVisit(run, config) {
  const { viewport, durationMs, selector, playwrightVersion, browserVersion } = config;
  const { receipt, observation, start, end } = run;
  const issues = [...run.issues];
  const timeOriginMs = start?.origin ?? null;
  const firstPaint = observation?.firstPaint;
  const navigations = receipt?.navigationEvents ?? [];
  if (navigations.length !== 1) issues.push('Expected a single committed document');
  if (
    !Number.isFinite(firstPaint) ||
    firstPaint <= 0 ||
    observation?.origin !== timeOriginMs ||
    !(end?.now >= durationMs) ||
    !Number.isFinite(timeOriginMs)
  )
    issues.push('Missing paint or document clock');
  if (observation?.error) issues.push(observation.error);
  const anchor = (time) => (Number.isFinite(time) && time > 0 && time <= durationMs ? [time, time] : null);
  const ready = selector ? observation?.ready : anchor(end?.fcp);
  const frames = [];
  for (const f of run.frames) {
    const timestamp = f.metadata.timestamp,
      ptsMs = timestamp * 1000 - timeOriginMs;
    // Retain pre-navigation and tail PNGs in frames.jsonl, outside this index.
    if (!(
      f.received.monotonicMs >= navigations[0]?.monotonicMs &&
      ptsMs >= firstPaint &&
      ptsMs <= durationMs
    ))
      continue;
    frames.push({
      index: frames.length,
      rawIndex: f.index,
      file: f.file,
      sha256: f.sha256,
      ptsMs,
      timestamp,
      bytes: f.bytes,
      receiptLagMs: Date.parse(f.received.wallTime) - timestamp * 1000,
    });
  }
  if (!frames.length) issues.push('No delivered post-paint frames in the requested interval');
  return {
    schemaVersion: 3,
    kind: 'browser-frame-stream',
    source: 'Page.screencastFrame',
    format: 'png',
    acceptanceEligible: false,
    wholeCloneCertified: false,
    requestedFps: 60,
    syntheticFrames: 0,
    timingContract:
      '60 Hz is a diagnostic target. Actual delivery may be sparse. No padding or deduplication.',
    viewport,
    playwrightVersion,
    browserVersion,
    url: run.url,
    documentUrl: end?.url ?? null,
    durationMs,
    timeOriginMs,
    complete: !issues.length,
    issues,
    eventTarget: config.eventTarget ?? null,
    anchors: {
      event: eventAnchor(observation?.events, config.eventTarget, durationMs),
      navigation: [0, 0],
      ready: ready?.[1] <= durationMs ? ready : null,
      firstPaint: anchor(firstPaint),
      domContentLoaded: anchor(start?.dcl),
    },
    readinessBasis: selector ? 'selector:' + selector : 'first-contentful-paint',
    rafMs: (observation?.callbacks ?? []).filter((t) => t >= 0 && t <= durationMs),
    clocks: { start, end },
    rawFrames: receipt?.retainedFrames ?? 0,
    frames,
  };
}

export async function capture(config) {
  const { url, against, out, viewport, durationMs, maxBytes, selector } = config;
  if (against) await fs.mkdir(out);
  else await fs.mkdir(path.dirname(out), { recursive: true });
  const { chromium, playwrightVersion } = loadMotionRuntime();
  const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
  const browser = await chromium.launch(
    executablePath ? { executablePath } : { channel: process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome' },
  );
  let complete = true;
  try {
    const visits = against
      ? [
          ['ref', url],
          ['impl', against],
          ['repeat', url],
        ]
      : [['', url]];
    for (const [name, target] of visits) {
      const folder = path.join(out, name);
      const run = await recordEntryVisit(browser, target, folder, viewport, durationMs, maxBytes, {
        fromNavigation: true,
        prepare: (page) => prepare(page, selector, config.eventTarget),
        observe,
      });
      const original = {
        start: run.start,
        end: run.end,
        observation: run.observation,
        durationMs,
        selector,
        eventTarget: config.eventTarget ?? null,
      };
      await fs.writeFile(path.join(folder, 'observation.json'), JSON.stringify(original) + '\n', {
        flag: 'wx',
      });
      const manifest = indexVisit(run, { ...config, playwrightVersion, browserVersion: browser.version() });
      await fs.writeFile(path.join(folder, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n', {
        flag: 'wx',
      });
      console.log(
        JSON.stringify({
          visit: name || 'single',
          frames: manifest.frames.length,
          raw: manifest.rawFrames,
          complete: manifest.complete,
          issues: manifest.issues,
          ready: manifest.anchors.ready,
          event: manifest.anchors.event,
        }),
      );
      if (!manifest.complete) complete = false;
    }
  } finally {
    await browser.close();
  }
  if (against) {
    const result = spawnSync(
      process.env.PYTHON || 'python3',
      [
        '-m',
        'ui_clone.fast.native_frames',
        path.join(out, 'ref'),
        path.join(out, 'impl'),
        '--repeat',
        path.join(out, 'repeat'),
        '--out',
        path.join(out, 'comparison.json'),
      ],
      { cwd: fileURLToPath(new URL('../../', import.meta.url)), stdio: 'inherit' },
    );
    if (result.error) throw result.error;
    if (result.status !== 0) complete = false;
    const report = await fs.readFile(path.join(out, 'comparison.json'), 'utf8');
    await fs.writeFile(path.join(out, 'comparison.html'), frameReport(JSON.parse(report)), { flag: 'wx' });
  }
  return complete;
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  try {
    if (!(await capture(options(process.argv.slice(2))))) process.exitCode = 2;
  } catch (error) {
    console.error(String(error));
    process.exitCode = 2;
  }
}
