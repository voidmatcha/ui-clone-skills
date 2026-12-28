/** Record distinct scripted-time and native-input experiments. */
import fs from 'node:fs/promises';
import path from 'node:path';
import {loadMotionRuntime} from './motion-runtime.mjs';
import { recordClock } from './input-clock.mjs';
import { recordWheel } from './input-wheel.mjs';
import { inspectCapture } from '../../skills/ui-capture/scripts/capture-ready/index.js';

const {chromium,playwrightVersion} = loadMotionRuntime();
const [out, specPath] = process.argv.slice(2);
const {reference, candidate, options, inputs} = JSON.parse(await fs.readFile(specPath, 'utf8'));
const {width, height, readyWaitMs} = options;
const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
const browser = await chromium.launch(executablePath ? {executablePath} :
  {channel:process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome'});
const capture = {reference, candidate, options, browserVersion:browser.version(),
  playwrightVersion:playwrightVersion, clock:{}, wheel:{}};
process.on('SIGINT', () => { void browser.close(); });

async function visit(group, side, url, trace) {
  const context = await browser.newContext({viewport:{width,height},deviceScaleFactor:1});
  let page, row;
  try {
    page = await context.newPage();
    const errors = [];
    let blocked = false;
    page.on('pageerror', err => errors.push(err.message));
    page.on('response', r => {
      if (r.request().isNavigationRequest() && r.frame() === page.mainFrame()
          && r.status() >= 400) blocked = true;
    });
    const opts = {...options, url};
    if (group === 'clock') {
      row = await recordClock(page, opts, side, out);
    } else {
      const response = await page.goto(url,{waitUntil:'domcontentloaded',timeout:45000});
      if (!response?.ok()) return {status:'unmeasurable', issues:['Wheel navigation failed'], blocked:true};
      await page.waitForTimeout(readyWaitMs);
      await page.evaluate(() => (async () => {await document.fonts.ready;})());
      row = await recordWheel(page, opts, side, out, trace);
    }
    if (errors.length || blocked) {
      row.status = 'unmeasurable';
      row.issues.push(...errors.slice(0,4));
      if (blocked) row.issues.push('Navigation failed');
    }
    row.blocked = blocked;
  } catch (error) {
    row = {status:'unmeasurable',issues:[String(error.message).slice(0,600)]};
  } finally {
    // Record only post-failure context. Never retry or replace the original outcome.
    if (page && row?.status === 'unmeasurable' && !row.blocked) {
      const diagnostic = await inspectCapture(page, {selector:options.selector}).catch(() => null);
      if (diagnostic) row.afterFailure = diagnostic;
    }
    await context.close();
  }
  return row;
}

try {
  let stop = false;
  for (const group of ['clock','wheel']) {
    if (stop) break;
    for (const [side, url] of Object.entries({a:reference, b:reference, c:candidate})) {
      if (group === 'wheel' && side !== 'a' && !capture.wheel.a?.receiptMatch?.paired) break;
      const trace = side === 'a' ? inputs : capture.wheel.a?.inputs;
      const row = await visit(group,side,url,trace);
      capture[group][side] = row;
      await fs.writeFile(path.join(out,'capture.json'), JSON.stringify(capture));
      if (row.blocked) {stop=true; break;}
    }
  }
} finally {await browser.close();}
