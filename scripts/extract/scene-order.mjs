#!/usr/bin/env node
/** Observe which animation callback writes scroll and which submits a selected draw. */
import fs from 'node:fs';
import path from 'node:path';
import { createHash, randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { loadMotionRuntime } from './motion-runtime.mjs';
import { installSceneTrace, sceneLimits } from './scene-trace.mjs';
import { parseWheelScene } from './scene-wheel.mjs';

export function orderOptions(args) {
  const i = args.indexOf('--clock');
  const clock = args[i + 1];
  if (i < 0 || !['controlled', 'native'].includes(clock) || args.includes('--stream') || args.includes('--dispatch'))
    throw Error('Declare --clock native or controlled without stream or dispatch flags');
  const options = parseWheelScene([...args.slice(0, i), ...args.slice(i + 2)]);
  const { stream: _stream, dispatch: _dispatch, ...plan } = options.plan;
  if (clock === 'controlled' && (plan.durationMs % 400 || plan.durationMs < 800 || plan.durationMs > 4800))
    throw Error('Controlled duration must be a multiple of 400 in 800..4800');
  return { ...options, plan: { ...plan, clock } };
}

export function installCallbackTrace() {
  return (() => {
    const raf = window.requestAnimationFrame;
    const ids = new WeakMap();
    const history = [];
    let callback = 0, request = 0, active = null, state = null, node = null, overflow = false;
    // Preserve native handles and cancellation. Track execution order separately
    // from registration order. Shared timestamp values are not unique IDs.
    window.requestAnimationFrame = function (fn) {
      if (typeof fn !== 'function') return Reflect.apply(raf, this, [fn]);
      if (!ids.has(fn)) ids.set(fn, ++callback);
      const callbackId = ids.get(fn), requestId = ++request;
      const parentId = active?.requestId ?? null;
      const queuedMs = performance.now();
      return Reflect.apply(raf, this, [function (stampMs) {
        const prev = active;
        const row = { stampMs, requestId, callbackId, parentId, queuedMs };
        if (history.length < 48000) history.push([stampMs, requestId, callbackId, parentId, queuedMs]);
        else overflow = true;
        active = row;
        if (state && state.callbacks.length < 12000) {
          row.enterY = scrollY;
          row.draws = [];
          state.callbacks.push(row);
        } else if (state) overflow = true;
        try {
          return Reflect.apply(fn, this, [stampMs]);
        } finally {
          if (row.draws) row.exitY = scrollY;
          active = prev;
        }
      }]);
    };
    addEventListener('wheel', (e) => {
      if (!state) return;
      if (state.events.length >= 8) { overflow = true; return; }
      state.events.push({ observedMs: performance.now(), atMs: e.timeStamp, trusted: e.isTrusted,
        deltaY: e.deltaY, deltaX: e.deltaX, deltaMode: e.deltaMode, y: scrollY,
        afterCallbacks: state.callbacks.length });
    }, { capture: true, passive: true });
    window.__sceneOrder = {
      begin({group, selector}, label) {
        const [command, mode, count] = group.split(':');
        if (label === 'forward') node = document.querySelector(selector);
        if (!node?.isConnected || document.hidden || node !== document.querySelector(selector))
          throw Error('Invalid target or hidden document');
        state = { label, startY: scrollY, startMs: performance.now(), callbacks: [], events: [],
          unboundDraws: 0, drawCount: 0, issues: [] };
        window.__sceneTrace.start(selector, label, (_, method, args) => {
          if (method !== command || args[0] !== +mode ||
              args[method.includes('Arrays') ? 2 : 1] !== +count) return;
          if (++state.drawCount > 100000) { overflow = true; return; }
          if (!active?.draws) { state.unboundDraws++; return; }
          const last = active.draws.at(-1), y = scrollY;
          if (last?.y === y) last.count++;
          else active.draws.push({ y, count: 1 });
        });
      },
      received() { return state.events.length; },
      end(selector) {
        const trace = window.__sceneTrace.stop();
        const leg = { ...state, endMs: performance.now(), endY: scrollY };
        state = null;
        leg.issues.push(...trace.observerIssues, ...trace.issues);
        if (overflow || document.hidden || document.querySelectorAll(selector).length !== 1 ||
            node !== document.querySelector(selector) || !node.isConnected)
          leg.issues.push('Overflow, hidden document or changed target');
        if (!leg.drawCount || leg.unboundDraws) leg.issues.push('Missing draws or draws outside callbacks');
        return leg;
      },
      history() { return history; },
    };
  })();
}

export async function captureOrder({url, out, plan}) {
  const { chromium, playwrightVersion } = loadMotionRuntime();
  fs.mkdirSync(out);
  const browser = await chromium.launch({executablePath: process.env.UI_CLONE_CHROMIUM_PATH});
  const hash = (name) => createHash('sha256').update(fs.readFileSync(new URL(name, import.meta.url))).digest('hex');
  const visit = { kind: 'wheel-callback-order', schemaVersion: 1, visitId: randomUUID(),
    acceptanceEligible: false, wholeCloneCertified: false, plan, url, playwrightVersion,
    browserVersion: browser.version(), driverSha256: hash('./scene-order.mjs'),
    observerSha256: hash('./scene-trace.mjs'), parserSha256: hash('./scene-wheel.mjs'),
    historyFields: ['stampMs','requestId','callbackId','parentId','queuedMs'],
    legs: [], issues: [] };
  try {
    const page = await browser.newPage({viewport: {width:1440,height:900},deviceScaleFactor:1});
    page.on('pageerror', e => { if (visit.issues.length < 10) visit.issues.push(e.message.slice(0,180)); });
    const controlled = plan.clock === 'controlled', epoch = 1700000000000;
    const wait = async (ms) => {
      if (!controlled) return page.waitForTimeout(ms);
      for (let i=0;i<ms;i+=16) await page.clock.runFor(16);
    };
    if (controlled) await page.clock.install({time:new Date(epoch)});
    await page.addInitScript(installCallbackTrace);
    await page.addInitScript(installSceneTrace, sceneLimits);
    const response = await page.goto(url, {waitUntil:'domcontentloaded',timeout:40000});
    if (!response?.ok()) throw Error('Navigation failed');
    visit.url = page.url();
    await page.waitForTimeout(plan.initialWaitMs);
    await page.mouse.move(720,450);
    if (controlled) await page.clock.pauseAt(new Date(epoch + 60000));
    await page.evaluate(y => (() => scrollTo({top:y,behavior:'instant'}))(),plan.startPx);
    if (controlled) await page.waitForTimeout(100);
    await wait(controlled ? 448 : 2200);
    for (const label of ['forward','return']) {
      if (label === 'return') await wait(controlled ? 192 : 100);
      await page.evaluate(({plan,label}) => (() => window.__sceneOrder.begin(plan,label))(), {plan,label});
      await wait(controlled ? 64 : 165);
      const delta = label === 'forward' ? plan.delta : -plan.delta;
      await page.mouse.wheel(0,delta);
      const limit = performance.now()+2000;
      while (!(await page.evaluate(() => (() => window.__sceneOrder.received())())) && performance.now()<limit)
        await page.waitForTimeout(10);
      await wait(plan.durationMs);
      const leg = await page.evaluate(s => (() => window.__sceneOrder.end(s))(),plan.selector);
      const [e] = leg.events;
      if (leg.events.length !== 1 || !e.trusted || e.deltaMode || e.deltaX || e.deltaY !== delta)
        leg.issues.push('Expected one trusted wheel matching the plan');
      if (label === 'forward' && Math.abs(leg.startY - plan.startPx) > 1) leg.issues.push('Unreachable start');
      if ((leg.endY - leg.startY)*delta <= 0) leg.issues.push('No net scroll in the requested direction');
      visit.legs.push(leg);
    }
    visit.history = await page.evaluate(() => (() => window.__sceneOrder.history())());
  } catch (e) {
    visit.issues.push(String(e.message).slice(0,240));
  } finally {
    await browser.close();
    fs.writeFileSync(path.join(out,'order.json'),JSON.stringify(visit)+'\n',{flag:'wx'});
  }
  return visit;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const visit = await captureOrder(orderOptions(process.argv.slice(2)));
    console.log(JSON.stringify({issues:visit.issues, legs:visit.legs.map(l => ({
      label:l.label, callbacks:l.callbacks.length, draws:l.drawCount, issues:l.issues,
    }))}));
    if (visit.issues.length || visit.legs.length!==2 || visit.legs.some(l=>l.issues.length)) process.exitCode=2;
  } catch (e) {
    console.error(e.message);
    process.exitCode=2;
  }
}
