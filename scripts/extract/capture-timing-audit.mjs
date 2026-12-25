/** Independent native and controlled captures. Never seek a target animation or write its styles. */
import fs from "node:fs/promises";
import path from "node:path";
import {loadMotionRuntime} from './motion-runtime.mjs';
import { recordNative } from "./native-reveal.mjs";

const {chromium,playwrightVersion} = loadMotionRuntime();
const [out, spec] = process.argv.slice(2);
const { reference, candidate, options } = JSON.parse(spec);
const { width, height, startPx, endPx, viaPx, durationMs, readyWaitMs, selector } = options;
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const check = (condition, reason) => { if (!condition) throw new Error(reason); };
const poseTimes = durationMs >= 960
  ? [1/12, 1/6, 1/4, 3/8, 1/2, 5/8, 3/4, 7/8].map(f => Math.round(f * durationMs))
  : Array.from({length: 8}, (_, i) => 80 + Math.round(i * (durationMs - 80) / 8));

async function installClock(page) {
  const epoch = 1700000000000;
  await page.clock.install({ time: new Date(epoch) });
  await page.clock.pauseAt(new Date(epoch + 10000));
  await page.addInitScript(() => (() => {
    const queue = new Map();
    let id = 0;
    window.requestAnimationFrame = cb => { queue.set(++id, cb); return id; };
    window.cancelAnimationFrame = key => queue.delete(key);
    window.__uiCloneFrame = () => {
      // oxlint-disable-next-line unicorn/no-useless-spread -- snapshot: callbacks queue new frames during the loop
      for (const key of [...queue.keys()]) {
        const cb = queue.get(key);
        if (cb) { queue.delete(key); cb(performance.now()); }
      }
    };
  })());
}

// Split the interval evenly. A final one- or two-ms tick can be skipped by a ticker.
async function advance(page, ms) {
  while (ms > 0) {
    const step = Math.ceil(ms / Math.ceil(ms / 16));
    await page.clock.runFor(step);
    await page.evaluate(() => (() => window.__uiCloneFrame())());
    ms -= step;
  }
}

async function identify(page) {
  return page.evaluate(css => (() => {
    const nodes = document.querySelectorAll(css);
    if (nodes.length !== 1) throw new Error("Selector must identify exactly one target");
    const el = nodes[0];
    if (window.__uiCloneTarget && window.__uiCloneTarget !== el) throw new Error("Target was replaced");
    window.__uiCloneTarget = el;
    return { tag: el.localName, role: el.getAttribute("role"), text: el.textContent.trim().replace(/\s+/g, " "),
      label: el.getAttribute("aria-label"), alt: el.getAttribute("alt") };
  })(), selector);
}

async function read(page) {
  return page.evaluate(css => (() => {
    const el = window.__uiCloneTarget;
    if (!el.isConnected || el !== document.querySelector(css)) throw new Error("Target disappeared");
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    const assetsReady = [el, ...el.querySelectorAll("img")].every(im =>
      !(im instanceof HTMLImageElement) || !im.getClientRects().length || (im.complete && im.naturalWidth > 0));
    let visible = true;
    for (let p = el; p; p = p.parentElement) {
      const st = getComputedStyle(p);
      visible &&= st.display !== "none" && st.visibility === "visible" && (p === el || +st.opacity > 0);
    }
    return { ms: performance.now(), y: scrollY, top: r.top, left: r.left, width: r.width, height: r.height,
      opacity: +s.opacity, transform: s.transform, translation: el.style.transform, assetsReady,
      visible, fonts: document.fonts.status, animations: el.getAnimations().length };
  })(), selector);
}

// Select a timing model once, from early observations only. The eight held-out
// poses are never searched, scored or otherwise used to choose an offset.
function onset(calibration) {
  const fits = ["linear", "quad-out"].map(curve => {
    const starts = calibration.map(({ms, opacity}) =>
      ms - durationMs * (curve === "linear" ? opacity : 1 - Math.sqrt(1 - opacity)));
    const spread = Math.max(...starts) - Math.min(...starts);
    return {curve, spread, offset: Math.round(starts.reduce((a,b) => a+b) / starts.length)};
  }).filter(f => f.spread <= 1 && f.offset >= 0);
  check(fits.length === 1, "No unique linear or quadratic opacity onset");
  return fits[0];
}

async function recordPose(page, side, data) {
  const jump = async y => {
    await page.evaluate(to => (() => scrollTo({top: to, behavior: "instant"}))(), y);
    await wait(150);
    await advance(page, options.settleMs);
    await wait(300);
    const state = await read(page);
    check(state.y === y, "Unreachable setup position");
    return state;
  };
  data.setup = [await jump(startPx)];
  if (viaPx !== undefined) data.setup.push(await jump(viaPx));
  const before = data.setup.at(-1);
  check(before.opacity === 0, "No fresh zero-to-one reveal at this position");
  await page.evaluate(to => (() => scrollTo({top: to, behavior: "instant"}))(), endPx);
  await wait(150);
  const at = async () => {
    const sample = await read(page);
    check(sample.y === endPx && !sample.animations, "Unreached position or independently advancing animation");
    return {...sample, ms: sample.ms - before.ms};
  };
  const active = [];
  data.calibration = [];
  for (let ms = 0; ms <= durationMs + 300; ms += 16) {
    if (ms) await advance(page, 16);
    const sample = await at();
    data.calibration.push(sample);
    if (sample.opacity > 0 && sample.opacity < 1) active.push(sample);
    if (active.length >= 3 || sample.opacity === 1) break;
  }
  check(active.length === 3, "Insufficient active samples for phase estimation");
  const fit = data.fit = onset(active);
  let now = active.at(-1).ms;
  data.frames = [];
  for (const [i, t] of poseTimes.entries()) {
    const deadline = t + fit.offset;
    check(deadline > now, "Calibration overlaps measurement window");
    await advance(page, deadline - now);
    now = deadline;
    await wait(45);
    const sample = await at();
    const file = "pose-" + side + "-" + i + ".png";
    await page.screenshot({path: path.join(out, file), animations: "allow"});
    const after = await at();
    check(JSON.stringify(sample) === JSON.stringify(after) && sample.ms === deadline,
      "Controlled sample moved across screenshot");
    check(sample.assetsReady && sample.fonts === "loaded" && sample.visible, "Missing visible assets or fonts");
    data.frames.push({...sample, requestedMs:t, endMs:after.ms, file});
  }
  await advance(page, durationMs + 300 + fit.offset - now);
  data.final = await at();
  check(data.final.opacity === 1, "Reveal did not reach full opacity");
}

async function capture(browser, role, side, url) {
  const context = await browser.newContext({viewport:{width,height}, deviceScaleFactor:1});
  const page = await context.newPage();
  const data = {status:"unmeasurable", issues:[]};
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  try {
    if (role === "pose") await installClock(page);
    const response = await page.goto(url, {waitUntil:"domcontentloaded", timeout:45000});
    check(response?.ok(), "Navigation failed: " + response?.status());
    data.url = page.url();
    if (role === "pose") {
      await wait(1300);
      await advance(page, 800);
      await wait(1300);
      await advance(page, Math.max(3200, readyWaitMs - 800));
      await wait(300);
    } else await wait(readyWaitMs);
    await page.evaluate(() => (async () => { await document.fonts.ready; })());
    data.identity = await identify(page);
    if (role === "native") Object.assign(data, await recordNative(page, options, side, out));
    else await recordPose(page, side, data);
    check(page.url() === data.url, "URL changed during replay");
    check(JSON.stringify(data.identity) === JSON.stringify(await identify(page)), "Identity changed during replay");
    data.issues.push(...errors);
    data.status = data.issues.length ? "unmeasurable" : "observed";
  } catch (e) {
    data.status = "unmeasurable";
    data.issues.push(e.message);
  } finally { await context.close(); }
  return data;
}

let browser;
async function main() {
  const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
  browser = await chromium.launch(executablePath ? {executablePath} : {channel: process.env.UI_CLONE_BROWSER_CHANNEL || "chrome"});
  const record = { options, poseTimes, browserVersion:browser.version(), playwrightVersion:playwrightVersion,
    native:{}, pose:{} };
  for (const role of ["native","pose"]) {
    for (const [side,url] of Object.entries({a:reference, b:reference, c:candidate})) {
      const data = await capture(browser,role,side,url);
      record[role][side] = data;
      await fs.writeFile(path.join(out,"capture.json"),JSON.stringify(record));
      if (data.issues.some(x => x.startsWith("Navigation failed:"))) return;
    }
  }
}
process.on("SIGINT", () => { void browser?.close(); });
try { await main(); } finally { await browser?.close(); }
