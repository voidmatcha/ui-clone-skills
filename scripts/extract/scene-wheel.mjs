#!/usr/bin/env node
/** Follow a declared WebGL draw group across a real wheel pulse and its reversal. */
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { installSceneTrace, sceneLimits } from './scene-trace.mjs';
import { loadMotionRuntime } from './motion-runtime.mjs';
import { recordStream } from './repeat-stream.mjs';

export function parseWheelScene(args) {
  const opts = {};
  for (let i = 0; i < args.length; i += 2) {
    const k = args[i],
      v = args[i + 1];
    if (
      ![
        '--url',
        '--out',
        '--selector',
        '--group',
        '--start-px',
        '--delta',
        '--duration-ms',
        '--initial-wait-ms',
        '--dispatch',
        '--stream',
      ].includes(k) ||
      !v?.trim() ||
      v.startsWith('--') ||
      k in opts
    )
      throw Error('Expected unique --option value');
    opts[k] = v;
  }
  const url = new URL(opts['--url']);
  if (
    !['http:', 'https:'].includes(url.protocol) ||
    url.username ||
    url.password ||
    !opts['--selector'] ||
    !opts['--out']
  )
    throw Error('Provide an HTTP URL without credentials, --out and --selector');
  const group = opts['--group'] || '';
  if (!/^draw(?:Arrays|Elements)(?:Instanced)?:[0-6]:[1-9]\d{0,8}$/.test(group))
    throw Error('Use --group METHOD:MODE:COUNT from a fixed scene trace');
  const integer = (key, def, min, max) => {
    const n = Number(opts[key] ?? def);
    if (!Number.isSafeInteger(n) || n < min || n > max) throw Error('Invalid ' + key);
    return n;
  };
  const stream = opts['--stream'] ?? 'off';
  if (!['off', 'png'].includes(stream)) throw Error('Expected --stream off or png');
  const dispatch = opts['--dispatch'] ?? 'timer';
  if (!['timer', 'raf'].includes(dispatch)) throw Error('Expected --dispatch timer or raf');
  return {
    url: url.href,
    out: opts['--out'],
    plan: {
      selector: opts['--selector'],
      group,
      stream,
      dispatch,
      startPx: integer('--start-px', 0, 0, 100000),
      delta: integer('--delta', 1000, 1, 50000),
      durationMs: integer('--duration-ms', 2400, 500, 8000),
      initialWaitMs: integer('--initial-wait-ms', 6000, 0, 20000),
      viewport: { width: 1440, height: 900, deviceScaleFactor: 1 },
    },
  };
}

export function installWheelProbe() {
  return (() => {
    let state = null;
    addEventListener(
      'wheel',
      (e) => {
        if (!state) return;
        if (state.events.length >= 8) {
          state.invalid = true;
          return;
        }
        state.events.push({
          observedMs: performance.now(),
          atMs: e.timeStamp,
          trusted: e.isTrusted,
          deltaX: e.deltaX,
          deltaY: e.deltaY,
          deltaMode: e.deltaMode,
          y: scrollY,
        });
      },
      { capture: true, passive: true },
    );
    const getMatrix = (pool, key) => {
      const m = pool?.get(key);
      return m?.dimension === 4 && m.transpose === false && m.values.length === 16 ? m.values : null;
    };
    window.__wheelScene = {
      snapshot() {
        return {
          events: state.events.length,
          groups: state.frames.length,
          draws: state.frames.at(-1)?.draws ?? 0,
        };
      },
      begin({ selector, group }, label) {
        const [command, mode, count] = group.split(':');
        const node = document.querySelector(selector);
        const rect = node.getBoundingClientRect().toJSON();
        state = {
          events: [],
          frames: [],
          startMs: performance.now(),
          startY: scrollY,
          documentHeight: document.documentElement.scrollHeight,
          rect,
          hidden: document.hidden,
          origin: performance.timeOrigin,
        };
        window.__sceneTrace.start(selector, label, (frame, method, args, pool, viewport) => {
          if (
            method !== command ||
            args[0] !== Number(mode) ||
            args[method.includes('Arrays') ? 2 : 1] !== Number(count)
          )
            return;
          const mv = getMatrix(pool, 'modelViewMatrix'),
            projection = getMatrix(pool, 'projectionMatrix');
          let row = state.frames.at(-1);
          if (!row || row.frame !== frame) {
            if (state.frames.length >= 2400) {
              state.invalid = true;
              return;
            }
            row = {
              frame,
              atMs: performance.now(),
              y: scrollY,
              modelView: mv,
              projection,
              viewport,
              draws: 0,
              mixed: false,
            };
            state.frames.push(row);
          }
          row.draws++;
          // An ambiguous group is retained but cannot establish a common orientation.
          if (!row.mixed)
            row.mixed =
              !mv ||
              !projection ||
              !row.modelView ||
              !row.projection ||
              viewport.some((v, i) => row.viewport[i] !== v) ||
              projection.some((v, i) => row.projection[i] !== v) ||
              mv.some((v, i) => i < 12 && row.modelView[i] !== v);
          row.lastMs = performance.now();
        });
      },
      end(selector) {
        const trace = window.__sceneTrace.stop();
        const leg = {
          ...state,
          issues: [...trace.observerIssues, ...trace.issues],
          label: trace.label,
          canvas: trace.canvas,
          context: trace.context,
          drawCount: trace.drawCount,
          endY: scrollY,
          endMs: trace.endMs,
        };
        if (
          state.invalid ||
          state.hidden ||
          document.hidden ||
          document.querySelectorAll(selector).length !== 1 ||
          !window.__wheelScene.node?.isConnected ||
          window.__wheelScene.node !== document.querySelector(selector)
        )
          leg.issues.push('Target changed, hidden document or storage limit');
        state = null;
        return leg;
      },
    };
  })();
}

export async function captureWheelScene({ url, out, plan }) {
  const { chromium, playwrightVersion } = loadMotionRuntime();
  fs.mkdirSync(out);
  const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
  const digest = (uri) => createHash('sha256').update(fs.readFileSync(uri)).digest('hex');
  const visit = {
    schemaVersion: 1,
    kind: 'wheel-scene',
    acceptanceEligible: false,
    wholeCloneCertified: false,
    plan,
    playwrightVersion,
    browserVersion: browser.version(),
    driverSha256: digest(new URL(import.meta.url)),
    observerSha256: digest(new URL('./scene-trace.mjs', import.meta.url)),
    issues: [],
    legs: [],
  };
  try {
    const page = await browser.newPage({
      viewport: { width: plan.viewport.width, height: plan.viewport.height },
      deviceScaleFactor: plan.viewport.deviceScaleFactor,
    });
    page.on('pageerror', (e) => {
      if (visit.issues.length < 10) visit.issues.push(e.message.slice(0, 200));
    });
    await page.addInitScript(installSceneTrace, sceneLimits);
    await page.addInitScript(installWheelProbe);
    const response = await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 40000 });
    if (!response?.ok()) throw Error('Navigation failed');
    visit.url = page.url();
    await page.waitForTimeout(plan.initialWaitMs);
    await page.mouse.move(720, 450);
    await page.evaluate((y) => (() => scrollTo({ top: y, behavior: 'instant' }))(), plan.startPx);
    await page.waitForTimeout(2200);
    const replay = async () => {
      for (const label of ['forward', 'return']) {
        await page.evaluate(
          ({ plan, label }) =>
            (() => {
              if (label === 'forward') window.__wheelScene.node = document.querySelector(plan.selector);
              window.__wheelScene.begin(plan, label);
            })(),
          { plan, label },
        );
        await page.waitForTimeout(165);
        // Wait for a real rendering opportunity. Keep the browser's trusted
        // event timestamp, since the driver round trip can cross a frame.
        const dispatchFrame = plan.dispatch === 'raf' ? await page.evaluate(() => (() =>
          new Promise((resolve, reject) => {
            const timeout = setTimeout(() => reject(Error('No dispatch frame')), 2000);
            requestAnimationFrame((stampMs) => {
              clearTimeout(timeout);
              resolve({ stampMs, callbackMs: performance.now() });
            });
          }))()) : null;
        await page.mouse.wheel(0, label === 'forward' ? plan.delta : -plan.delta);
        await page.waitForTimeout(plan.durationMs + 100);
        const leg = await page.evaluate((s) => (() => window.__wheelScene.end(s))(), plan.selector);
        if (dispatchFrame) leg.dispatchFrame = dispatchFrame;
        visit.legs.push(leg);
        if (
          leg.events.length !== 1 ||
          leg.events[0].trusted !== true ||
          leg.events[0].deltaY !== (label === 'forward' ? plan.delta : -plan.delta) ||
          leg.events[0].deltaMode !== 0 ||
          leg.events[0].deltaX !== 0
        )
          leg.issues.push('Wheel event differs from plan');
        if (!leg.frames.length) leg.issues.push('No matching draws');
        if (label === 'forward' && Math.abs(leg.startY - plan.startPx) > 1)
          leg.issues.push('Requested start unreachable');
      }
    };
    if (plan.stream === 'png') await recordStream(page, path.join(out, 'stream'), visit, replay);
    else await replay();
  } catch (e) {
    visit.issues.push(String(e.message).slice(0, 300));
  } finally {
    fs.writeFileSync(path.join(out, 'visit.json'), JSON.stringify(visit, null, 2) + '\n', { flag: 'wx' });
    await browser.close();
  }
  return visit;
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const visit = await captureWheelScene(parseWheelScene(process.argv.slice(2)));
    console.log(
      JSON.stringify({
        issues: visit.issues,
        legs: visit.legs.map((l) => ({
          label: l.label,
          start: l.startY,
          end: l.endY,
          frames: l.frames.length,
          mixed: l.frames.filter((f) => f.mixed).length,
          issues: l.issues,
        })),
      }),
    );
    if (visit.issues.length || visit.legs.length !== 2 || visit.legs.some((l) => l.issues.length))
      process.exitCode = 2;
  } catch (e) {
    console.error(e.message);
    process.exitCode = 2;
  }
}
