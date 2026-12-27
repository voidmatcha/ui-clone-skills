// Fresh, serial, read-only route visits. No actions or page code from a plan.
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { loadMotionRuntime } from '../extract/motion-runtime.mjs';

const { chromium, playwrightVersion } = loadMotionRuntime();

const { visits, out } = JSON.parse(readFileSync(0, 'utf8'));

function observe({ landmark, text }) {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 &&
      r.top < innerHeight && r.left < innerWidth &&
      el.checkVisibility({ opacityProperty: true, visibilityProperty: true, contentVisibilityAuto: true });
  };
  const nodes = Array.from(document.querySelectorAll(landmark));
  const target = nodes.length === 1 ? nodes[0] : null;
  const shown = target && visible(target);
  const r = shown && target.getBoundingClientRect();
  let unobstructed = false;
  if (r) {
    const x = (Math.max(0, r.left) + Math.min(innerWidth, r.right)) / 2;
    const y = (Math.max(0, r.top) + Math.min(innerHeight, r.bottom)) / 2;
    const hit = document.elementFromPoint(x, y);
    unobstructed = target.contains(hit) ? true :
      (getComputedStyle(target).pointerEvents === 'none' && hit?.contains(target) ? null : false);
  }
  const words = (target?.innerText || '').replace(/\s+/g, ' ').trim();
  const links = new Set();
  let linksTruncated = false;
  for (const a of document.querySelectorAll('a[href]')) {
    if (a.origin !== location.origin || links.has(a.pathname)) continue;
    if (links.size >= 100) { linksTruncated = true; break; }
    links.add(a.pathname);
  }
  const controls = [];
  const candidates = document.querySelectorAll('a[href],button,[role="button"],[tabindex],summary,[draggable="true"]');
  for (const el of candidates) {
    if (controls.length >= 30) break;
    if (!visible(el)) continue;
    const style = getComputedStyle(el);
    controls.push({ tag: el.localName, id: el.id, label: (el.getAttribute('aria-label') || el.innerText || '').trim().slice(0, 70),
      transitionProperty: style.transitionProperty, duration: style.transitionDuration, delay: style.transitionDelay,
      easing: style.transitionTimingFunction, pointer: style.pointerEvents });
  }
  // These are declared timings, not proof that a user could trigger the effect.
  const animations = document.getAnimations().filter(a => a.effect?.target && visible(a.effect.target));
  const timing = animations.slice(0, 24).map(a => {
    const t = a.effect.getTiming();
    return { target: a.effect.target.id || a.effect.target.localName, name: a.animationName || a.transitionProperty || '',
      state: a.playState, currentTime: typeof a.currentTime === 'number' ? a.currentTime : null,
      duration: t.duration, delay: t.delay, easing: t.easing, iterations: String(t.iterations),
      keyframes: a.effect.getKeyframes().slice(0, 12).map(({ computedOffset, easing, transform, opacity }) =>
        ({ computedOffset, easing, transform, opacity })) };
  });
  const images = Array.from(document.images).filter(i => {
    if (i.complete && i.naturalWidth) return false;
    // A lazy image may have no dimensions until it decodes.
    const box = i.getBoundingClientRect();
    return i.getClientRects().length && box.bottom >= 0 && box.right >= 0 &&
      box.top < innerHeight && box.left < innerWidth &&
      i.checkVisibility({ opacityProperty: true, visibilityProperty: true, contentVisibilityAuto: true });
  });
  return { url: location.href, width: innerWidth, height: innerHeight, dpr: devicePixelRatio, userAgent: navigator.userAgent,
    y: scrollY, x: scrollX, documentHeight: document.documentElement.scrollHeight,
    atMs: performance.now(), ready: document.readyState, fonts: document.fonts.status,
    pendingImages: images.length,
    matches: nodes.length, visible: !!shown, unobstructed, textFound: words.includes(text.replace(/\s+/g, ' ').trim()),
    landmarkBox: r ? [r.x, r.y, r.width, r.height] : null, links: [...links], linksTruncated,
    controls, controlsTruncated: controls.length === 30 && candidates.length > 30, candidateCount: candidates.length, animationCount: animations.length, timing };
}

async function capture(browser, v) {
  const context = await browser.newContext({ viewport: { width: v.width, height: v.height },
    deviceScaleFactor: 1, acceptDownloads: false });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(12000);
    const response = await page.goto(v.url, { waitUntil: 'domcontentloaded', timeout: 25000 });
    const status = response?.status() ?? null;
    await page.waitForLoadState('load');
    await page.waitForFunction(() => document.fonts.status === 'loaded');
    await page.evaluate(y => window.scrollTo({ top: y, left: 0, behavior: 'instant' }), v.y);
    const scrollMs = await page.evaluate(() => performance.now());
    await page.waitForTimeout(v.settleMs);
    const before = await page.evaluate(observe, v);
    await page.screenshot({ path: join(out, v.id + '.png'), scale: 'css' });
    const after = await page.evaluate(observe, v);
    return { status, scrollMs, before, after };
  } finally {
    await context.close();
  }
}

const executablePath = process.env.UI_CLONE_CHROMIUM_PATH;
const browser = await chromium.launch(executablePath ? { executablePath } :
  { channel: process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome' });
try {
  for (const v of visits) {
    const started = new Date().toISOString();
    let result, timer;
    try {
      const deadline = new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('Visit deadline exceeded')), 65000 + v.settleMs);
      });
      result = await Promise.race([capture(browser, v), deadline]);
    } catch (error) {
      for (const context of browser.contexts()) await context.close().catch(() => {});
      result = { error: String(error).split('\n')[0].slice(0, 350) };
    } finally {
      clearTimeout(timer);
    }
    writeFileSync(join(out, v.id + '.json'), JSON.stringify({ ...v, started, playwrightVersion, ...result }), { flag: 'wx' });
    if (v.pauseMs) await new Promise(resolve => setTimeout(resolve, v.pauseMs));
  }
} finally {
  await browser.close();
}
