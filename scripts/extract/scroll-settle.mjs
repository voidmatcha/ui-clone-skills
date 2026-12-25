/** Observe a fixed wait and a natural endpoint on the same unmodified page. */
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {mkdir, writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {loadMotionRuntime} from './motion-runtime.mjs';
import {readAt, timedViewport} from './timed-viewport.mjs';
import {inspectCaptureTiming} from '../../skills/ui-capture/scripts/capture-ready/index.js';

// A selector and ordinal can point at a recycled list item after the next scroll.
// Keep the identifier local to this document, without writing attributes into it.
function visitIdentity(selector) {
  return (() => {
    // Keep the same scrollport through the approach, outbound and return legs.
    // A stale selector must never redirect a command to the window.
    // A scheduled sweep can start at DOMContentLoaded, before hydration.
    // Bind once on the first input (including an approach), never on a retry.
    let root;
    const windowX = window.scrollX, windowY = window.scrollY;
    let rootIssue = null;
    function coordinates() {
      if (!selector) return {scrollY:window.scrollY};
      const matches = document.querySelectorAll(selector);
      if (root === undefined) root = matches[0] ?? null;
      if (!root || matches.length !== 1 || matches[0] !== root || !root.isConnected) {
        rootIssue ||= 'scroll root missing, ambiguous or replaced';
        return {scrollY:null, issue:rootIssue};
      }
      const {scrollTop,scrollHeight,clientHeight,clientWidth} = root;
      const rect = root.getBoundingClientRect();
      const style = getComputedStyle(root);
      if (root === document.scrollingElement || !['auto','scroll'].includes(style.overflowY)
          || style.visibility !== 'visible' || !(clientHeight > 0 && clientWidth > 0 && scrollHeight > clientHeight)
          || !(rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth)
          || window.scrollX !== windowX || window.scrollY !== windowY) {
        rootIssue ||= 'scroll root unavailable or window moved';
      }
      return {scrollY:scrollTop, issue:rootIssue,
        scrollRoot:{selector,scrollTop,scrollHeight,clientHeight,clientWidth,windowX,windowY}};
    }
    function move(top) {
      if (selector) {
        const state = coordinates();
        if (state.issue) throw Error(state.issue);
      }
      const start = performance.now();
      (selector ? root : window).scrollTo({top,behavior:'instant'});
      return start;
    }
    const ids = new WeakMap();
    let next = 0;
    const id = node => {
      if (!ids.has(node)) ids.set(node, ++next);
      return ids.get(node);
    };
    // Retain only the first singleton for each of the at most eight selectors.
    // A zero match count cannot tell removal from a changed class or attribute.
    const subjects = new Map();
    function track(selector, nodes) {
      if (!subjects.has(selector)) subjects.set(selector, {first:null, ambiguous:false, replaced:false});
      const item = subjects.get(selector);
      if (nodes.length > 1) item.ambiguous = true;
      if (nodes.length === 1) {
        item.first ||= nodes[0];
        if (nodes[0] !== item.first) item.replaced = true;
      }
      return item;
    }
    return {id, track, coordinates, move};
  })();
}

// The handle stays private to the visit. Sampling never pauses, finishes or seeks an animation.
function observe({selectors, inspect, position, quietMs, timeoutMs, identity, dclEntryMs, entryCheck}) {
  return (() => {
    const origin = performance.timeOrigin, url = location.href;
    const dcl = performance.getEntriesByType('navigation')[0]?.domContentLoadedEventStart;
    const nodeIds = new WeakMap(), known = new Map(), seen = new Map(), tracks = new Map();
    let nextId = 0, last = 0, maxGap = 0, frames = 0, revision = 0, lastSignature = '';
    let stopped = false, raf, failure, state;
    const earlyFrames = [], frameSamples = [];
    const targets = [...selectors, ...inspect], texts = new Map(), changed = new Set();
    const unavailable = new Map();
    let sampling = true;
    const fields = ['font-family','font-size','line-height','font-weight','font-style','letter-spacing',
      'color','opacity','text-rendering','-webkit-font-smoothing','transform','translate','filter',
      'clip-path','mix-blend-mode','font-kerning','font-feature-settings','visibility','display','pointer-events'];
    const fail = msg => { failure ||= msg; };
    const idOf = node => {
      if (!nodeIds.has(node)) nodeIds.set(node, ++nextId);
      return nodeIds.get(node);
    };

    // Avoid constructing an unbounded textContent string, including on large containers.
    function boundedText(node) {
      const parts = [];
      let length = 0, visited = 0, current = node.firstChild;
      while (current) {
        if (++visited > 8192) return {reason:'target text traversal limit exceeded'};
        if (current.nodeType === 3 || current.nodeType === 4) {
          length += current.length;
          if (length > 8192) return {reason:'target text limit exceeded'};
          parts.push(current.data);
        }
        if (current.firstChild) { current = current.firstChild; continue; }
        while (current !== node && !current.nextSibling) current = current.parentNode;
        if (current === node) break;
        current = current.nextSibling;
      }
      return {text:parts.join('')};
    }

    // HTML serialization joins adjacent Text nodes. A separator before an
    // inline child can affect its x coordinate even when textContent matches.
    function textRun(start, backwards) {
      const parts = [];
      let length = 0;
      for (let n = start; n?.nodeType === 3; n = backwards ? n.previousSibling : n.nextSibling) {
        length += n.length;
        if (length > 8192 || parts.length === 64) return null;
        parts.push(n.data);
      }
      if (backwards) parts.reverse();
      return { text: parts.join(''), lengths: parts.map(part=>part.length) };
    }

    // CSS animations can put easing on individual keyframes, not the effect.
    // Collect timing only. Do not serialize the underlying property values.
    function declaration(a) {
      try {
        const t = a.effect.getComputedTiming(), frames = a.effect.getKeyframes();
        const valid = value => typeof value === 'string' && value.length > 0 && value.length <= 128;
        if (!valid(t.easing) || frames.length > 32 || frames.some(f=>!valid(f.easing))) return null;
        return {delayMs:t.delay, durationMs:t.duration, finite:Number.isFinite(t.endTime),
          timing:{easing:t.easing, direction:t.direction, fill:t.fill, endDelayMs:t.endDelay,
            iterations:t.iterations, iterationStart:t.iterationStart, playbackRate:a.playbackRate,
            segments:frames.map(f=>[f.computedOffset, f.easing])}};
      } catch {
        return null;
      }
    }

    function animations(node, ms) {
      const pending = [];
      const all = new Set(node.getAnimations({subtree:true}));
      for (let parent = node.parentElement; parent; parent = parent.parentElement) {
        for (const anim of parent.getAnimations()) all.add(anim);
      }
      if (all.size > 128) throw Error('animation limit exceeded');
      for (const a of all) {
        if (a.playState === 'idle' || (a.playState === 'finished' && !a.pending)) continue;
        const id = idOf(a);
        if (!seen.has(id)) {
          if (seen.size >= 256) throw Error('animation history limit exceeded');
          const timing = declaration(a);
          seen.set(id,{id, name:String(a.animationName || a.transitionProperty || 'waapi').slice(0,128),
            previousSampleMs:state?.ms ?? 0, firstObservedMs:ms, ...timing, timingStable:timing!==null, lastActiveMs:ms});
        }
        const record = seen.get(id);
        if (record.timingStable && record.lastActiveMs !== ms) {
          const next = declaration(a);
          if (!next || next.delayMs !== record.delayMs || next.durationMs !== record.durationMs ||
              next.finite !== record.finite || JSON.stringify(next.timing) !== JSON.stringify(record.timing)) {
            record.timingStable = false;
          }
        }
        record.lastActiveMs = ms;
        record.state = a.pending ? 'pending' : a.playState;
        pending.push(id);
      }
      return pending;
    }

    function exposed(node, rect) {
      const x = Math.max(0,rect.left), y = Math.max(0,rect.top);
      const w = Math.min(innerWidth,rect.right)-x, h = Math.min(innerHeight,rect.bottom)-y;
      for (const dx of [0.5,0.2,0.8]) for (const dy of [0.5,0.2,0.8]) {
        if (node.contains(document.elementFromPoint(x+dx*w, y+dy*h))) return true;
      }
      return false;
    }

    function selectorState(selector, nodes, subject, element) {
      const {first, ambiguous, replaced} = subject;
      const node = nodes[0] || first;
      const row = {selector, count:nodes.length, ambiguous, replaced};
      if (nodes.length > 1) return {...row, state:'multiple'};
      if (!node) return {...row, state:'absent'};
      const {text, reason} = boundedText(node);
      if (node.ownerDocument !== document || reason) return {...row, state:'unavailable',
        reason:reason || 'target belongs to another document'};
      let state;
      if (!nodes.length) {
        state = node.isConnected ? 'selector-lost' : 'detached';
      } else if (element) {
        state = element.opacity === 0 ? 'transparent' : element.hit ? 'hit' : 'no-hit';
      } else {
        const box = node.getBoundingClientRect();
        state = !box.width || !box.height ? 'zero-size' : 'offscreen';
        if (getComputedStyle(node).visibility !== 'visible') state = 'visibility-hidden';
        for (let p=node; p; p=p.parentElement) {
          if (getComputedStyle(p).display === 'none') { state = 'display-none'; break; }
        }
      }
      // Read media only for the fixed census, including transparent videos.
      // Do not read or persist src/currentSrc, and never seek or change playback.
      const media = nodes.length === 1 && node.localName === 'video' ? {
        paused:node.paused, seeking:node.seeking, currentTime:node.currentTime,
        readyState:node.readyState, duration:Number.isFinite(node.duration) ? node.duration : null,
        muted:node.muted, loop:node.loop, playbackRate:node.playbackRate,
        videoWidth:node.videoWidth, videoHeight:node.videoHeight,
      } : undefined;
      return {...row, state, nodeId:identity.id(node), tag:node.localName, text,
        ...(media ? {media} : {})};
    }

    function tick(rafSample, census=false) {
      const ms = performance.now() - start;
      const {scrollY,scrollRoot,issue} = identity.coordinates();
      if (issue) fail(issue);
      // A suspended tab can accumulate wall time without rendering any frames.
      if (ms-last > 100) {
        for (const track of tracks.values()) track.stableSince = null;
      }
      if (rafSample) {
        frames++;
        maxGap = Math.max(maxGap, ms-last);
        last = ms;
      }
      if (location.href !== url || performance.timeOrigin !== origin) fail('page changed');
      const elements = [], missing = [], visibleKeys = new Set(), selectorStates = [];
      const boxes = rafSample && sampling && frameSamples.length < 240 && ms <= 2100 ? [] : null;
      for (const selector of targets) {
        const nodes = document.querySelectorAll(selector);
        if (nodes.length > 1024) throw Error('selector match limit exceeded');
        const subject = identity.track(selector, nodes);
        const before = elements.length;
        // Reject the entire selector if one ordinal cannot be measured. Keeping
        // only its smaller siblings would fabricate a partial ordinal census.
        const measured = [];
        if (!unavailable.has(selector)) for (let index=0; index<nodes.length; index++) {
          const node = nodes[index], r = node.getBoundingClientRect();
          if (!r.width || !r.height || r.bottom<=0 || r.right<=0 || r.left>=innerWidth || r.top>=innerHeight) continue;
          const css = getComputedStyle(node);
          if (css.visibility !== 'visible' || css.display === 'none') continue;
          const result = boundedText(node);
          if (result.reason) { unavailable.set(selector,result.reason); break; }
          measured.push({node,r,css,index,text:result.text});
        }
        if (unavailable.has(selector)) {
          missing.push(selector);
          if (boxes) boxes.push('unknown');
          if (census) selectorStates.push({selector,count:nodes.length,ambiguous:subject.ambiguous,
            replaced:subject.replaced,state:'unavailable',reason:unavailable.get(selector)});
          // Previously recorded counts/boxes cannot describe a full measurement.
          earlyFrames.length = 0;
          const slot = targets.indexOf(selector);
          for (const frame of frameSamples) frame.boxes[slot] = 'unknown';
          continue;
        }
        for (const {node,r,css,index,text} of measured) {
          if (elements.length >= 48) throw Error('visible target limit exceeded');
          let opacity = 1;
          for (let p=node; p; p=p.parentElement) opacity *= Number(getComputedStyle(p).opacity);
          const key = JSON.stringify([selector,index]), id = identity.id(node);
          if (known.has(key) && known.get(key)!==id) fail('target replaced');
          known.set(key,id);
          visibleKeys.add(key);
          const style = Object.fromEntries(fields.map(k=>[k,css.getPropertyValue(k).slice(0,256)]));
          const box = [r.left,r.top,r.width,r.height], pending = animations(node,ms);
          const textRuns = { leading: textRun(node.firstChild, false), preceding: textRun(node.previousSibling, true) };
          const hit = exposed(node,r);
          // A passive layer cannot satisfy a required, hit-tested target.
          const passive = inspect.includes(selector);
          const ready = document.fonts.status==='loaded' && (passive || hit) && opacity>0 && !pending.length;
          const attributes = {};
          for (const name of ['aria-expanded','aria-pressed','aria-selected','aria-checked','aria-current']) {
            const value = node.getAttribute(name);
            if (value!==null) attributes[name]=value.slice(0,64);
          }
          if (node.matches('details,dialog')) attributes.open=String(node.hasAttribute('open'));
          const signature = JSON.stringify([id,box,style,attributes,opacity,text,textRuns,pending,ready,hit,scrollX,scrollY]);
          if (!tracks.has(key)) tracks.set(key,{firstObservedMs:ms,changes:0,stableSince:null,ids:new Set()});
          const track = tracks.get(key);
          for (const animation of pending) track.ids.add(animation);
          if (track.signature !== signature) {
            track.signature = signature;
            track.changes++;
            track.stableSince = null;
          }
          if (!ready) track.stableSince = null;
          if (track.stableSince === null) {
            track.quietFrames=0;
            if (ready) track.stableSince=ms;
          }
          if (ready && rafSample) track.quietFrames++;
          const quietFor = track.stableSince===null ? 0 : ms-track.stableSince;
          elements.push({selector,index,nodeId:id,tag:node.localName,attributes,
            box,style,opacity,text,textRuns,pending,hit,passive,quietMs:quietFor,
            quietFrames:track.quietFrames,stable:quietFor>=quietMs && track.quietFrames>=3,
            animationIds:[...track.ids],firstObservedMs:track.firstObservedMs,changes:track.changes});
        }
        if (before===elements.length) missing.push(selector);
        const element = elements[before];
        if (boxes) {
          // Reuse the measured boxes. Do not poll layout or seek motion for the time grid.
          boxes.push(!subject.first || subject.ambiguous || subject.replaced ? 'unknown'
            : !element ? 'no-box' : element.opacity === 0 ? 'transparent' : 'positive');
          if (element) {
            if (!texts.has(selector)) texts.set(selector,element.text);
            if (texts.get(selector) !== element.text) changed.add(selector);
          }
        }
        if (census) selectorStates.push(selectorState(selector,nodes,subject,element));
      }
      if (boxes) frameSamples.push({ms,scrollY,boxes});
      // Targets can enter after the scroll. Once observed, losing one is evidence.
      for (const key of known.keys()) {
        if (!unavailable.has(JSON.parse(key)[0]) && !visibleKeys.has(key)) fail('target disappeared');
      }
      const signature = JSON.stringify([scrollX,scrollY,innerWidth,innerHeight,
        elements.map(e=>[e.selector,e.index,e.changes]),missing]);
      if (signature!==lastSignature) { revision++; lastSignature=signature; }
      // A card may already be gone by the time the first screenshot is due.
      // Count sampled boxes, including those at zero opacity. This is not a paint signal.
      if (rafSample && !unavailable.size && earlyFrames.length < 3) {
        const counts = [...selectors,...inspect].map(selector=>
          elements.filter(element=>element.selector===selector).length);
        earlyFrames.push({ms,scrollY,counts});
      }
      state = {ms,frames,earlyFrames,selectorStates,maxGapMs:maxGap,revision,scrollY,scrollRoot,viewport:[innerWidth,innerHeight],
        missing,elements,unavailable:Object.fromEntries(unavailable),issue:failure || null,stable:!failure && !missing.length &&
          Math.abs(scrollY-position)<=1 && elements.every(e=>e.stable)};
    }

    function sample() {
      if (stopped) return;
      try { tick(true); } catch { fail('target sampling failed'); return; }
      if (state.ms<timeoutMs+1000) raf=requestAnimationFrame(sample);
    }
    // Check the reviewed entry in the same task as the scheduled command.
    // A separate round trip leaves time for the overlay to return.
    if (entryCheck && entryCheck().state !== 'absent')
      throw Error('entry returned before scheduled scroll');
    // A scroll handler can remove a node before the first frame fires.
    for (const selector of targets) identity.track(selector,document.querySelectorAll(selector));
    const start = identity.move(position);
    const dclStartMs = dcl > 0 ? start - dcl : null;
    const dclActionMs = dclStartMs;
    raf=requestAnimationFrame(sample);
    return {
      now:()=>performance.now()-start,
      read:census=>{
        tick(false,census);
        if (census) {
          state.lastFrameAgeMs = state.ms-last;
          state.assets = {
            fonts: document.fonts.status,
            pendingImages: Array.from(document.images).filter(image=>!image.complete).length
          };
        }
        if (census === 'before') {
          sampling = false;
          state.frameSamples = frameSamples;
          state.frameTargets = state.selectorStates.map(({selector,nodeId,text})=>({
            selector,nodeId,changed:changed.has(selector) || (texts.has(selector) && texts.get(selector)!==text)
          }));
        }
        return {...state, dclStartMs, dclActionMs, dclEntryMs, animations:Array.from(seen.values())};
      },
      stop:()=>{stopped=true;cancelAnimationFrame(raf);}
    };
  })();
}

const sha = value => createHash('sha256').update(value).digest('hex');
const config = JSON.parse(readFileSync(0,'utf8'));
const {out,positions,viewport,timeoutMs,waitMs,readyMs,fromY,entry,probe,selector} = config;
const write = (path,value) => writeFile(path,JSON.stringify(value,null,2)+'\n',{flag:'wx'});

async function visitPoint(page, dir, position, identity, recorder, dclEntryMs, entryCheck) {
  const handle = await page.evaluateHandle(observe,{
    selectors:config.selectors,inspect:config.inspect,quietMs:config.quietMs,timeoutMs,position,identity,dclEntryMs,entryCheck
  });
  const read = (census=false) => handle.evaluate((probe,include)=>(()=>probe.read(include))(),census);
  const hashText = s => {
    for (const item of s.selectorStates) {
      if (typeof item.text !== 'string') continue;
      item.textHash = item.text.trim() ? sha(item.text) : '';
      delete item.text;
    }
    for (const e of s.elements) {
      e.textHash=e.text.trim()?sha(e.text):'';
      delete e.text;
      for (const run of Object.values(e.textRuns)) {
        if (!run) continue;
        run.hash=sha(Buffer.from(run.text,'utf16le'));
        delete run.text;
      }
    }
    return s;
  };
  async function capture(label, before) {
    // Host durations include transport. Keep them separate from the two
    // page-clock readings that determine the actual capture window.
    const fixed = label==='fixed';
    let beforeRead;
    if (fixed) ({before, beforeRead} = await readAt(handle, waitMs));
    const ready = performance.now();
    const png = fixed ? await recorder.capture()
      : await page.screenshot({type:'png',animations:'allow',timeout:5000});
    const captured = performance.now();
    const after = await read(fixed);
    const end = performance.now();
    // Do not spend the screenshot budget hashing the first census.
    if (fixed) hashText(before);
    hashText(after);
    await writeFile(join(dir,label+'.png'),png,{flag:'wx'});
    const shot = {sha256:sha(png),before,after};
    if (fixed) shot.hostMs = {beforeRead, screenshot:captured-ready, afterRead:end-captured};
    return shot;
  }
  try {
    const fixed = await capture('fixed');
    fixed.timing = inspectCaptureTiming({
      requestedMs: waitMs, beforeMs: fixed.before.ms, afterMs: fixed.after.ms,
      earlyMs: 5, lateMs: 100,
    });
    await write(join(dir,'fixed.json'),fixed);
    let state=fixed.after, endpoint=null;
    while (!state.issue && !Object.keys(state.unavailable).length && state.ms<=timeoutMs) {
      if (state.stable) {
        const candidate = await capture('endpoint',state);
        state=candidate.after;
        endpoint=candidate;
        break;
      }
      await page.waitForTimeout(25);
      state=hashText(await read());
    }
    const unavailableReason = Object.entries(state.unavailable)
      .map(([selector,reason])=>`${selector}: ${reason}`).join('; ');
    const issue = state.issue || (unavailableReason ? `unavailable target (${unavailableReason})` : null)
      || (!endpoint ? 'no stable visible endpoint before timeout'
      : !state.stable || state.revision!==endpoint.before.revision ? 'changed during endpoint screenshot'
      : state.ms>timeoutMs ? 'endpoint exceeded timeout' : null);
    return {position,issue,state,endpoint,fixed};
  } finally {
    await handle.evaluate(probe=>(()=>probe.stop())()).catch(()=>{});
    await handle.dispose();
  }
}

async function remainingMs(page, scheduledMs) {
  const age = await page.evaluate(()=>(() => {
    const dcl = performance.getEntriesByType('navigation')[0]?.domContentLoadedEventStart;
    return dcl > 0 ? performance.now() - dcl : null;
  })());
  if (!Number.isFinite(age) || age < 0) throw Error('DOMContentLoaded clock unavailable');
  return Math.max(0, scheduledMs - age);
}

// Capture the actual input time. Locator actionability waits and page handlers
// may consume different amounts of time on each visit.
async function clickEntry(page, selector) {
  const receipt = await page.evaluateHandle(css=>(() => {
    const target = document.querySelector(css);
    const dcl = performance.getEntriesByType('navigation')[0]?.domContentLoadedEventStart;
    let time = null;
    const record = event => {
      if (event.isTrusted && target?.contains(event.target) && dcl > 0) {
        time = event.timeStamp - dcl;
        window.removeEventListener('click', record, true);
      }
    };
    window.addEventListener('click', record, true);
    return () => time;
  })(), selector);
  try {
    await page.locator(selector).click({timeout:4000});
    const ms = await receipt.evaluate(read=>(()=>read())());
    if (!Number.isFinite(ms) || ms < 0) throw Error('reviewed entry click time unavailable');
    return ms;
  } finally {
    await receipt.dispose();
  }
}

async function visit(browser,side,url) {
  const base=join(out,side);
  await mkdir(base);
  const page=await browser.newPage({viewport,deviceScaleFactor:1,locale:'en-US'});
  try {
    // A reviewed entry or immediate approach still needs the loaded page.
    const scheduled = config.cadenceMs != null;
    const waitUntil = scheduled && !entry && fromY===null ? 'domcontentloaded' : 'load';
    const response=await page.goto(url,{waitUntil,timeout:45000});
    if (!response?.ok()) throw Error('navigation failed');
    if (!scheduled) await page.waitForTimeout(readyMs);
    const documentUrl=page.url();
    if (documentUrl!==new URL(url).href) throw Error('unexpected navigation destination');
    const clock=()=>page.evaluate(()=>(()=>performance.timeOrigin)());
    const origin=await clock();
    let dclEntryMs = null;
    if (entry) {
      let before=await page.evaluate(probe);
      // Hydration may insert the reviewed button after load. Wait only for
      // absence to resolve, never for a blocked or ambiguous target to clear.
      if (scheduled && entry.state==='button' && before.state==='absent') {
        const until=performance.now()+await remainingMs(page,readyMs);
        while (before.state==='absent' && before.url===documentUrl && performance.now()<until) {
          await page.waitForTimeout(Math.min(50,Math.max(0,until-performance.now())));
          before=await page.evaluate(probe);
        }
        if (await remainingMs(page,readyMs)===0) throw Error('entry missed first slot');
      }
      if (before.url!==documentUrl || before.state!==entry.state || await clock()!==origin)
        throw Error('entry does not match reviewed state');
      if (entry.state==='button') {
        dclEntryMs = await clickEntry(page, selector);
        const deadline=Date.now()+5000;
        while ((await page.evaluate(probe)).state!=='absent' && Date.now()<deadline) await page.waitForTimeout(80);
        // Scheduled readiness already includes time spent entering the page.
        // Still require the reviewed button to disappear before proceeding.
        if (!scheduled) await page.waitForTimeout(readyMs);
      }
      if (page.url()!==documentUrl || (await page.evaluate(probe)).state!=='absent') throw Error('entry failed to settle');
    }
    const identity=await page.evaluateHandle(visitIdentity,config.scrollRoot);
    if (fromY!==null) {
      await identity.evaluate((visit,y)=>(()=>visit.move(y))(),fromY);
      await page.waitForTimeout(1000);
      const achieved=await identity.evaluate(visit=>(()=>visit.coordinates())());
      if (achieved.issue) throw Error(achieved.issue);
      if (Math.abs(achieved.scrollY-fromY)>1) throw Error('approach position not reached');
    }
    // Retain the same reviewed probe, never its stale result. Bind it before
    // the deadline so checking the entry needs no extra host-side wait.
    const entryCheck = scheduled && entry ? await page.evaluateHandle(`(() => () => (${probe}))()`) : null;
    const recorder=await timedViewport(page);
    try {
      for (let i=0;i<positions.length;i++){
        const dir=join(base,String(i));
        await mkdir(dir);
        if (scheduled) {
          // Resolve every deadline from the document clock. Wait on the host
          // so a page with custom timers cannot suppress the command.
          const remaining = await remainingMs(page,readyMs + i * config.cadenceMs);
          if (remaining > 0) await page.waitForTimeout(Math.ceil(remaining));
        }
        const row=await visitPoint(page,dir,positions[i],identity,recorder,dclEntryMs,entryCheck);
        if (page.url()!==documentUrl || await clock()!==origin) throw Error('document changed during sweep');
        await write(join(dir,'observation.json'),{step:i,side,...row});
      }
    } finally {
      await recorder.close().catch(()=>{});
      await entryCheck?.dispose();
      await identity.dispose();
    }
  } finally { await page.close(); }
}

const {chromium}=loadMotionRuntime();
const executablePath=process.env.UI_CLONE_CHROMIUM_PATH || process.env.AGENT_BROWSER_EXECUTABLE_PATH;
const browser=await chromium.launch(executablePath ? {executablePath} : {});
try {
  for (const [side,url] of [['ref',config.ref],['impl',config.impl],['repeat',config.ref]]) {
    try { await visit(browser,side,url); }
    catch (err) {
      const reason=String(err.message).split('\n')[0].slice(0,180);
      await write(join(out,side+'-error.json'),{reason});
    }
  }
} finally { await browser.close(); }
