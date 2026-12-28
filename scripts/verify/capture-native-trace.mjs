/** Native, unmasked screen samples and element geometry on the input clock.
 * This recorder never determines QA acceptance. Its only inputs are mouse moves and wheels.
 */
import fs from 'node:fs';
import path from 'node:path';
import { loadMotionRuntime } from '../extract/motion-runtime.mjs';
import { readWebglRenderer } from '../../skills/visual-debug/scripts/lib/webgl-renderer.mjs';

const plan = JSON.parse(fs.readFileSync(0, 'utf8'));
const { chromium, playwrightVersion } = loadMotionRuntime();
const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH ||
  undefined, ...(process.env.UI_CLONE_CHROMIUM_PATH ? {} : { channel: process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome' }) });

function install({selector, hover, hoverPoint, wheelTarget, observe = [], key, pointer}) {
  const one = css => {
    const nodes = document.querySelectorAll(css);
    if (nodes.length !== 1) throw Error('Expected exactly one match for ' + css);
    return nodes[0];
  };
  const watched = one(selector);
  const subject = hover ? one(hover) : null;
  const receiver = wheelTarget ? one(wheelTarget) : subject;
  // A carousel may replace a caption node at each step. Re-resolve its selector
  // and reject ambiguous or oversized values instead of comparing prefixes.
  const signal = selector => {
    const matches = document.querySelectorAll(selector);
    if (matches.length !== 1) return null;
    const el = matches[0];
    const values = {text: (el.innerText ?? el.textContent ?? '').trim()};
    for (const name of ['href','aria-label','aria-current','aria-selected','aria-pressed','aria-expanded','data-state']) {
      if (el.hasAttribute(name)) values[name] = el.getAttribute(name);
    }
    return Object.values(values).some(value => value.length > 512) ? null : values;
  };
  observe.forEach(one);
  // Observe both the sampled box and the actual input owner's composed ancestor chain.
  // Reading computed state does not replace native wheel delivery or assign scroll offsets.
  const drivers = [], seen = new Set();
  let driversTruncated = false;
  let inputOwner = document.elementFromPoint(...pointer);
  while (inputOwner?.shadowRoot?.elementFromPoint) {
    const deeper = inputOwner.shadowRoot.elementFromPoint(...pointer);
    if (!deeper || deeper === inputOwner) break;
    inputOwner = deeper;
  }
  for (const start of [watched, inputOwner]) {
    for (let el = start; el; el = el.parentElement || el.getRootNode?.().host) {
      if (seen.has(el)) break;
      seen.add(el);
      if (drivers.length >= 32) { driversTruncated = true; break; }
      drivers.push(el);
    }
  }
  const driverRead = (el, index) => {
    const css = getComputedStyle(el);
    let translateX = null, translateY = null;
    try { const matrix = new DOMMatrixReadOnly(css.transform); translateX = matrix.m41; translateY = matrix.m42; } catch { /* Retain raw transform when decomposing is unavailable. */ }
    return { key: index + ':' + el.tagName + (el.id ? '#' + el.id : ''), connected: el.isConnected,
      isDocument: el === document.scrollingElement,
      scrollTop: el.scrollTop, scrollLeft: el.scrollLeft, translateX, translateY, transform: css.transform,
      scrollMaximumX: Math.max(0, el.scrollWidth-el.clientWidth), scrollMaximumY: Math.max(0, el.scrollHeight-el.clientHeight),
      overflowX: css.overflowX, overflowY: css.overflowY, scrollSnapType: css.scrollSnapType,
      cssTiming: {transitionDuration:css.transitionDuration, transitionTimingFunction:css.transitionTimingFunction,
        animationDuration:css.animationDuration, animationTimingFunction:css.animationTimingFunction} };
  };
  const state = { frames: [], events: [], problems: [], active: false };
  window[key] = state;
  const read = () => {
    const r = watched.getBoundingClientRect();
    const css = getComputedStyle(watched);
    let effectiveOpacity = 1;
    let displayed = css.visibility === 'visible';
    for (let el=watched; el; el=el.parentElement || el.getRootNode().host) {
      const style = getComputedStyle(el);
      effectiveOpacity *= Number(style.opacity);
      displayed &&= style.display !== 'none' && style.contentVisibility !== 'hidden';
    }
    return { t: performance.now(), top: r.top, left: r.left, width: r.width, height: r.height,
      scroll: scrollY, effectiveOpacity, displayed, opacity: Number(css.opacity), transform: css.transform, color: css.color,
      drivers: drivers.map(driverRead), driversTruncated,
      ...(observe.length ? {signals: observe.map(signal)} : {}),
      visibleBox: watched.isConnected && r.width > 0 && r.height > 0 &&
        r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth };
  };
  // A bounded check for ordinary empty wrappers. Preserve potential paint
  // from replaced elements, shadow trees, generated boxes and visual effects.
  const hasColor = value => !/^rgba\(.*?, 0\)$| \/ 0\)$/.test(value);
  const decoration = style => hasColor(style.backgroundColor) || style.backgroundImage !== 'none' ||
    style.boxShadow !== 'none' || style.outlineStyle !== 'none' || style.backdropFilter !== 'none' ||
    ['Top','Bottom','Left','Right'].some(side => parseFloat(style['border'+side+'Width']) > 0 &&
      hasColor(style['border'+side+'Color']));
  const ink = style => hasColor(style.webkitTextFillColor || style.color) ||
    style.textShadow !== 'none' || parseFloat(style.webkitTextStrokeWidth) > 0 ||
    style.textDecorationLine !== 'none';
  const generated = style => !['none','normal'].includes(style.content) &&
    style.display !== 'none' && style.visibility === 'visible' && Number(style.opacity) > 0 &&
    (decoration(style) || (style.content !== '""' && ink(style)));
  const possiblePaint = (root, css, left, top, right, bottom) => {
    let budget = 128;
    const visit = (el, style) => {
      if (style.display === 'none' || (style.display !== 'contents' && Number(style.opacity) === 0)) return false;
      const r = el.getBoundingClientRect();
      const inside = style.display === 'contents' || (r.width > 0 && r.height > 0 &&
        r.bottom > top && r.top < bottom && r.right > left && r.left < right);
      const visible = inside && style.visibility === 'visible';
      if (visible && style.display !== 'contents' &&
          (!el.matches('div,span,article,section,main,header,footer,aside,p,a,li') || decoration(style))) return true;
      if (style.contentVisibility === 'hidden') return false;
      if (el.shadowRoot || generated(getComputedStyle(el,'::before')) ||
          generated(getComputedStyle(el,'::after'))) return true;
      // Visibility can be restored below a hidden parent. Do not prune its subtree.
      for (const child of el.childNodes) {
        if (--budget < 0) return null;
        if (child.nodeType === Node.TEXT_NODE && visible && child.textContent.trim() && ink(style)) return true;
        if (child.nodeType === Node.ELEMENT_NODE) {
          const result = visit(child, getComputedStyle(child));
          if (result !== false) return result;
        }
      }
      return false;
    };
    return visit(root, css);
  };
  // A gallery may paint cards on a separate surface. Overlap alone cannot
  // link the surface to a particular card or establish a response.
  const overlapsCanvas = (left, top, right, bottom) => {
    const canvases = document.getElementsByTagName('canvas');
    for (let i = 0; i < Math.min(32, canvases.length); i++) {
      const el = canvases[i];
      if (watched.contains(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0 || r.left >= right || r.right <= left ||
          r.top >= bottom || r.bottom <= top) continue;
      const style = getComputedStyle(el);
      if (style.visibility === 'visible' && Number(style.opacity) > 0) return true;
    }
    return canvases.length > 32 ? null : false;
  };
  // A hit is evidence of routing, not proof of paint. Keep these reads out
  // of the animation loop and never modify the page to isolate the subject.
  state.probe = () => {
    const frame = read();
    const css = getComputedStyle(watched);
    const left = Math.max(0, frame.left), top = Math.max(0, frame.top);
    const width = Math.min(innerWidth, frame.left + frame.width) - left;
    const height = Math.min(innerHeight, frame.top + frame.height) - top;
    let hits = 0, hitMask = 0;
    if (frame.visibleBox) {
      const points = [[.5,.5],[.25,.25],[.75,.25],[.25,.75],[.75,.75]];
      for (const [index,[x,y]] of points.entries()) {
        if (watched.contains(document.elementFromPoint(left + width*x, top + height*y))) {
          hits++;
          hitMask |= 1 << index;
        }
      }
    }
    const paint = possiblePaint(watched, css, left, top, left + width, top + height);
    const overlappingCanvas = paint === false && frame.visibleBox &&
      overlapsCanvas(left, top, left + width, top + height);
    return {...frame, hits, hitMask, paint, overlappingCanvas, pointerEvents:css.pointerEvents};
  };
  const issue = message => { if (!state.problems.includes(message)) state.problems.push(message); };
  const tick = () => {
    if (!state.active) return;
    if (!watched.isConnected || (subject && !subject.isConnected)) issue('target disconnected');
    if (drivers.some(el => !el.isConnected)) issue('observed scroll driver disconnected');
    if (driversTruncated) issue('scroll driver chain limit');
    if (document.hidden) issue('hidden document');
    if (state.frames.length >= 4096) {issue('frame limit'); return;}
    state.frames.push(read());
    state.raf = requestAnimationFrame(tick);
  };
  addEventListener('visibilitychange', () => { if (document.hidden) issue('hidden document'); });
  addEventListener(hover ? 'pointermove' : 'wheel', event => {
    if (!state.active) return;
    if (state.events.length >= 8) { issue('extra input events'); return; }
    state.events.push({t: performance.now(), framesBefore: state.frames.length, eventTime: event.timeStamp, trusted: event.isTrusted,
      type: event.type, x: event.clientX, y: event.clientY,
      delta: event.deltaY, mode: event.deltaMode, hit: receiver ? event.composedPath().includes(receiver) : null});
  }, {capture:true, passive:true});
  const identity = el => ({tag: el.tagName, id: el.id, role: el.getAttribute('role')});
  state.start = entering => {
    if (subject && subject.matches(':hover') === entering) issue('unexpected hover state before input');
    state.active = true;
    tick();
    return state.frames.at(-1);
  };
  state.finish = entering => {
    if (subject && subject.matches(':hover') !== entering) issue('unexpected hover state after input');
    state.active = false;
    cancelAnimationFrame(state.raf);
    if (watched !== one(selector) || (subject && subject !== one(hover))) issue('target changed');
    if (wheelTarget && receiver !== one(wheelTarget)) issue('wheel receiver changed');
    if (document.fonts.status !== 'loaded') issue('fonts pending');
    return { frames: state.frames, events: state.events, problems: state.problems };
  };
  state.reset = () => { state.events = []; state.frames = []; state.problems = []; };
  let point;
  if (subject) {
    const r = subject.getBoundingClientRect();
    const [x,y] = hoverPoint ?? [Math.floor(r.left + r.width/2), Math.floor(r.top + r.height/2)];
    if (r.width < 2 || r.height < 2 || !subject.contains(document.elementFromPoint(x,y)))
      throw Error(`Hover point (${x},${y}) outside target or covered. Review the input owner and --hover-at.`);
    if (subject.matches(':hover')) throw Error('Hover target active before entry');
    point = [x,y];
  }
  const offsets = [[scrollX,scrollY]];
  for (let parent=subject?.parentElement;parent && parent!==document.scrollingElement;parent=parent.parentElement) {
    if (parent.scrollLeft || parent.scrollTop) offsets.push([parent.scrollLeft,parent.scrollTop]);
  }
  return { point, offsets, identity: identity(watched),
    ...(wheelTarget ? {wheelIdentity: identity(receiver)} : {}),
    hoverIdentity: subject && {...identity(subject), name:(subject.getAttribute('aria-label') ||
      subject.textContent || '').replace(/\s+/g,' ').trim().slice(0,256), opacity:getComputedStyle(subject).opacity},
    start:read(), fonts:document.fonts.status, visibility:document.visibilityState };
}

async function closeAfterCapture(name, resource) {
  let timer;
  try {
    await Promise.race([
      resource.close(),
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(Error('close timed out after 10 s')), 10000);
      }),
    ]);
  } catch (error) {
    const issue = name + ': ' + error.message;
    console.error(issue);
    return issue;
  } finally {
    clearTimeout(timer);
  }
}

// Resolve an automatic hover point once. Re-centering on a shifted build
// would test a different pointer gesture.
let hoverPoint = plan.hoverPoint;

async function visit(side,url) {
  const context = await browser.newContext({viewport:{width:plan.width,height:plan.height}, deviceScaleFactor:1});
  const row = {url, steps:[], problems:[], pageErrors:[]};
  try {
    const page = await context.newPage();
    const key = '__nativeTrace_' + Math.random().toString(36).slice(2);
    page.on('pageerror', error => {if (row.pageErrors.length < 5) row.pageErrors.push(error.message.slice(0,180));});
    const response = await page.goto(url,{waitUntil:'domcontentloaded',timeout:45000});
    if (!response?.ok()) throw Error('Navigation failed');
    await page.waitForTimeout(plan.readyMs);
    await page.mouse.move(...plan.pointer);
    if (plan.alignHover) {
      await page.evaluate(css=>{
        const targets = document.querySelectorAll(css);
        if (targets.length !== 1) throw Error('Expected one hover target for alignment');
        targets[0].scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
      },plan.hover);
    }
    await page.waitForTimeout(300);
    row.destination = page.url();
    if (plan.hover && side !== 'a' && !hoverPoint) throw Error('Missing source hover point');
    row.initial = await page.evaluate(install,{selector:plan.selector, hover:plan.hover, hoverPoint,
      wheelTarget:plan.wheelTarget, observe:plan.observe, key, pointer:plan.pointer});
    if (plan.hover && side === 'a') hoverPoint = row.initial.point;
    const now = () => page.evaluate(() => performance.now());
    const cdp = plan.fastPng ? await context.newCDPSession(page) : null;
    const picture = async name => {
      const probe = plan.targetProbe
        ? await page.evaluate(k => (() => window[k].probe())(), key)
        : null;
      if (probe) (row.probes ??= {})[name] = probe;
      const start = probe?.t ?? await now();
      const file = path.join(plan.out,side+'-'+name+'.png');
      if (cdp) {
        // Keep the entire encode, transfer and write inside the measured window.
        let timer;
        try {
          const timeout = new Promise((_, reject) => {
            timer = setTimeout(() => reject(Error('PNG capture timed out')), 15000);
          });
          const {data} = await Promise.race([
            cdp.send('Page.captureScreenshot', {format:'png', optimizeForSpeed:true}),
            timeout,
          ]);
          fs.writeFileSync(file, Buffer.from(data, 'base64'), {flag:'wx'});
        } finally {
          clearTimeout(timer);
        }
      } else {
        await page.screenshot({path:file, timeout:15000});
      }
      return [start,await now()];
    };
    row.idle = await picture('idle');
    const inputs = plan.hover ? [row.initial.point, plan.pointer] : plan.wheel;
    let nextInputAt = null;
    for(const [i,input] of inputs.entries()){
      if (nextInputAt !== null) {
        const remaining = nextInputAt - await now();
        if (remaining > 0) await page.waitForTimeout(Math.ceil(remaining));
      }
      await page.evaluate(k=>window[k].reset(),key);
      const before = await page.evaluate(([k,enter])=>window[k].start(enter),[key,i===0]);
      if (plan.hover) await page.mouse.move(...input);
      else await page.mouse.wheel(0,input);
      await page.waitForFunction(k=>window[k].events.length>0,key,{timeout:3000});
      const onset = await page.evaluate(k=>window[k].events[0].t,key);
      // Anchor dispatch to delivery, so a slow PNG consumes only the requested slack.
      if (plan.inputGapMs) nextInputAt = onset + plan.durationMs + plan.inputGapMs;
      const shots = {};
      for (const [label,ms] of [['active',plan.activeMs],['end',plan.durationMs]]) {
        await page.waitForTimeout(Math.max(0, ms - (await now()-onset)));
        shots[label] = await picture(i+'-'+label);
      }
      const data = await page.evaluate(([k,enter])=>window[k].finish(enter),[key,i===0]);
      row.steps.push({before,shots,...data});
    }
    if (page.url() !== row.destination) row.problems.push('URL changed during input');
  } catch (error) {
    row.problems.push(error.message.slice(0,300));
  } finally {
    const issue = await closeAfterCapture(side, context);
    if (issue) row.problems.push(issue);
    fs.writeFileSync(path.join(plan.out,side+'.json'),JSON.stringify(row),{flag:'wx'});
  }
}
try {
  fs.writeFileSync(path.join(plan.out,'browser.json'),JSON.stringify({version:browser.version(),playwrightVersion,webgl:await readWebglRenderer(browser)}),{flag:'wx'});
  for(const [side,url] of [['a',plan.reference],['b',plan.reference],['c',plan.candidate]]) await visit(side,url);
} catch (error) {
  console.error(error);
  process.exitCode = 1;
} finally {await closeAfterCapture('browser', browser);}
// A stalled browser may still own handles after the last synchronous write.
process.exit();
