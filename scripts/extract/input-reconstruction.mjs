/** Reference-only input evidence for React scaffolds. Never dispatch an input here. */
import {connectScrollController} from '../../skills/visual-debug/scripts/scroll-controller.mjs';

// Opt-in diagnostic, also usable on the rebuilt page. A play event is
// delivered asynchronously. It cannot date the original call to play().
export async function observePlayback(page, {video, selector}) {
  const handle = await page.evaluateHandle(({video, selector}) => (() => {
    const videos = document.querySelectorAll(video), buttons = document.querySelectorAll(selector);
    const el = videos[0], button = buttons[0];
    if (videos.length !== 1 || !(el instanceof HTMLVideoElement) ||
        buttons.length !== 1 || !(button instanceof HTMLButtonElement)) throw Error('Ambiguous playback binding');
    const state = () => ({ms:performance.now(), ready:el.readyState, paused:el.paused,
      seconds:el.currentTime, preload:el.preload, autoplay:el.autoplay});
    const initial = state(), events = [], frames = [];
    let click = null, id, incomplete = document.hidden;
    const record = e => {
      if (events.length >= 100) incomplete = true;
      else events.push({...state(), name:e.type, timestamp:e.timeStamp});
    };
    const clicked = e => {
      if (!e.isTrusted || !button.contains(e.target) || click) incomplete = true;
      else click = {...state(), timestamp:e.timeStamp};
    };
    function next(now, {presentationTime, expectedDisplayTime, mediaTime, presentedFrames}) {
      frames.push({now, presentationTime, expectedDisplayTime, mediaTime, presentedFrames});
      if (frames.length < 600) id = el.requestVideoFrameCallback(next);
      else incomplete = true;
    }
    const names = ['play','waiting','loadeddata','canplay','playing','pause','seeking','ratechange','emptied','error'];
    const changed = () => { incomplete = true; };
    names.forEach(n => el.addEventListener(n, record));
    addEventListener('click', clicked, true);
    document.addEventListener('visibilitychange', changed);
    if (typeof el.requestVideoFrameCallback === 'function') id = el.requestVideoFrameCallback(next);
    return () => {
      names.forEach(n => el.removeEventListener(n, record));
      removeEventListener('click', clicked, true);
      document.removeEventListener('visibilitychange', changed);
      if (id !== undefined) el.cancelVideoFrameCallback(id);
      const matches = document.querySelectorAll(video);
      return {initial, click, events, frames, incomplete:incomplete || id === undefined ||
        !el.isConnected || matches.length !== 1 || matches[0] !== el};
    };
  })(), {video, selector});
  return async () => {
    try { return await handle.evaluate(stop => (() => stop())()); }
    finally { await handle.dispose(); }
  };
}

function confirmedStart(initial, click, events, frames) {
  const t = click.timestamp;
  return t >= 0 && initial?.paused === true && click.paused === true &&
    initial.seconds === 0 && click.seconds === 0 &&
    events.filter(e => e?.name === 'play').length === 1 &&
    events.every(e => e && Number.isFinite(e.timestamp) && e.timestamp >= 0 &&
      !['seeking','ratechange','emptied','error'].includes(e.name) &&
      !(e.name === 'play' && e.timestamp < t) && !(e.name === 'pause' && e.timestamp >= t)) &&
    !frames.some(f => f?.mediaTime > 0 && f.presentationTime < t);
}

function validPresentation(f) {
  return f && [f.presentationTime, f.expectedDisplayTime, f.mediaTime].every(Number.isFinite) &&
    f.mediaTime >= 0 && f.presentationTime >= 0 && f.expectedDisplayTime >= f.presentationTime &&
    Number.isSafeInteger(f.presentedFrames) && f.presentedFrames >= 1;
}

// Report each clock separately. Missing callbacks, pre-roll or a skipped
// frame must not turn a warm start into an apparent zero-latency cold start.
export function playbackTiming({initial, click, events, frames, incomplete}) {
  const t = click?.timestamp;
  if (!Number.isFinite(t)) return {issue:'missing-click'};
  const eventMs = name => {
    const e = Array.isArray(events) && events.find(e => e?.name === name && Number.isFinite(e.timestamp) && e.timestamp >= t);
    return e ? e.timestamp - t : null;
  };
  const result = {readyAtClick:click.ready, playMs:eventMs('play'), waitingMs:eventMs('waiting'),
    loadedDataMs:eventMs('loadeddata'), playingMs:eventMs('playing'), advancingFrameMs:null};
  if (incomplete || !Array.isArray(events) || !Array.isArray(frames) ||
      !confirmedStart(initial, click, events, frames))
    return {...result, issue:'unconfirmed-start'};
  // Prove the entire prefix up to the first advancing frame. Later callback
  // gaps belong to the corresponding checkpoints, not the startup interval.
  for (const [i,f] of frames.entries()) {
    if (!validPresentation(f) || f.presentedFrames !== i + 1 ||
        (i && (f.presentationTime <= frames[i-1].presentationTime ||
               f.expectedDisplayTime <= frames[i-1].expectedDisplayTime))) break;
    if (f.mediaTime > 0) return {...result, advancingFrameMs:f.expectedDisplayTime - t};
  }
  return {...result, issue:'missing-advancing-frame'};
}

// Diagnostic brackets at predeclared media times. A later contiguous pair
// cannot repair missing evidence of the first decoded frame or input timing.
export function playbackCheckpoints(raw, checkpoints, {maxCallbackDelayMs = 100} = {}) {
  if (!Array.isArray(checkpoints) || checkpoints.length > 100 ||
      checkpoints.some((v, i) => !Number.isFinite(v) || v <= 0 || (i && v <= checkpoints[i-1])) ||
      !Number.isFinite(maxCallbackDelayMs) || maxCallbackDelayMs < 0)
    throw TypeError('Expected increasing positive media times and a finite callback delay');
  const {initial, click, events, frames, incomplete} = raw ?? {};
  const t = click?.timestamp;
  const result = {initialFrameGap:null, skippedFrames:null, points:[]};
  const all = (status, reason) => ({...result, points:checkpoints.map(seconds => ({seconds, status, reason}))});
  if (!Number.isFinite(t) || !Array.isArray(events) || !Array.isArray(frames) || incomplete)
    return all('uncovered', 'incomplete-observation');
  if (!confirmedStart(initial, click, events, frames))
    return all('ambiguous', 'unconfirmed-start');
  const valid = frames.every((f, i) => {
    const a = frames[i-1];
    return validPresentation(f) && Number.isFinite(f.now) && f.now >= 0 &&
      (!i || (f.now > a.now && f.mediaTime > a.mediaTime && f.presentationTime > a.presentationTime &&
        f.expectedDisplayTime > a.expectedDisplayTime && f.presentedFrames > a.presentedFrames));
  });
  if (!valid) return all('ambiguous', 'invalid-frame-clock');
  result.initialFrameGap = frames.length ? frames[0].presentedFrames - 1 : null;
  result.skippedFrames = frames.slice(1).reduce((sum, f, i) => sum + f.presentedFrames - frames[i].presentedFrames - 1, 0);
  result.points = checkpoints.map(seconds => {
    const index = frames.findIndex(f => f.mediaTime >= seconds);
    if (index <= 0) return {seconds, status:index === 0 && result.initialFrameGap > 0 ? 'missed' : 'uncovered',
      reason:index === 0 && result.initialFrameGap > 0 ? 'initial-frame-gap' : 'checkpoint-uncovered'};
    const a = frames[index-1], b = frames[index];
    if (a.expectedDisplayTime < t) return {seconds, status:'uncovered', reason:'before-input'};
    if (b.presentedFrames !== a.presentedFrames + 1)
      return {seconds, status:'missed', reason:'skipped-frame'};
    const delay = [a.now - a.expectedDisplayTime, b.now - b.expectedDisplayTime];
    if (delay.some(ms => ms > maxCallbackDelayMs))
      return {seconds, status:'overdue', reason:'late-callback'};
    return {seconds, status:'observed', mediaSeconds:[a.mediaTime, b.mediaTime],
      displayMs:[a.expectedDisplayTime - t, b.expectedDisplayTime - t],
      presentedFrames:[a.presentedFrames, b.presentedFrames], callbackDelayMs:delay};
  });
  return result;
}

function watchEntry({panel, selector, label, control, media, rootTheme}) {
  return (() => {
    const unique = q => {
      const nodes = document.querySelectorAll(q);
      return nodes.length === 1 ? nodes[0] : null;
    };
    const box = unique(panel), button = unique(selector);
    const name = text => text?.trim().replace(/\s+/g, ' ').toLowerCase();
    function bound() {
      return box instanceof HTMLElement && !box.matches('html, body, main, form, [role=main]') &&
        button instanceof HTMLButtonElement && box !== button && box.contains(button) &&
        unique(panel) === box && unique(selector) === button && !button.form && !button.disabled &&
        !button.closest('a, form, [inert], [aria-disabled=true]') && !button.hasAttribute('aria-labelledby') &&
        name(button.innerText) === name(label) &&
        (!button.hasAttribute('aria-label') || name(button.getAttribute('aria-label')) === name(label));
    }
    if (!bound()) throw Error('Ambiguous entry binding');
    const video = media && unique(media.video), cover = media && unique(media.cover);
    if (media && (!(video instanceof HTMLVideoElement) || !(cover instanceof HTMLElement) ||
        !video.muted || !video.paused || video.currentTime !== 0 || box.contains(video) ||
        box.contains(cover) || cover.contains(video) || cover.childElementCount ||
        cover.getAttribute('aria-hidden') !== 'true')) throw Error('Unsupported media reveal');
    const start = location.href, top = box.getBoundingClientRect().top, y = scrollY;
    const owner = box.parentElement?.closest('[data-phase]');
    const phase = owner?.getAttribute('data-phase') ?? null;
    const regions = media?.regions?.map(unique);
    if (regions && (!phase || !regions.length || regions.length > 8 ||
        new Set(regions).size !== regions.length || regions.some(node =>
          !(node instanceof HTMLElement) || !node.matches('section, header, nav, article, aside') ||
          !node.inert || node.contains(box) || box.contains(node) || node.closest('[data-phase]') !== owner ||
          node.closest('form, dialog, [role=dialog], [hidden], [aria-hidden=true i]') ||
          node.querySelector('form, input, dialog, [role=dialog]'))))
      throw Error('Unsupported entry regions');
    const frames = [], dcl = performance.getEntriesByType('navigation')[0]?.domContentLoadedEventStart;
    let click, hash = '', invalid = false, raf;
    function onClick(e) {
      if (control || !e.isTrusted || click !== undefined || !button.contains(e.target) || !bound() || location.href !== start)
        invalid = true;
      else click = e.timeStamp;
    }
    function sample(ms) {
      const style = getComputedStyle(box), rect = box.getBoundingClientRect();
      const gone = !box.isConnected || style.display === 'none' || style.visibility === 'hidden' || box.hidden;
      if (document.hidden || scrollY !== y || (owner && !owner.isConnected) ||
          (click === undefined && (!bound() || gone || !rect.width || !rect.height ||
            location.href !== start || (owner?.getAttribute('data-phase') ?? null) !== phase)) ||
          (gone && document.querySelector(panel) && unique(panel) !== box) ||
          location.href.split('#')[0] !== start.split('#')[0] || (hash && hash !== location.hash)) invalid = true;
      if (location.href !== start) hash = location.hash;
      const frame = {ms, gone, opacity:gone ? 0 : Number(style.opacity), dy:gone ? 0 : rect.top - top};
      if (rootTheme) frame.theme = document.documentElement.getAttribute('data-theme');
      if (regions) frame.inert = regions.map((node, i) => {
        if (unique(media.regions[i]) !== node || node.closest('[data-phase]') !== owner ||
            node.closest('[hidden], [aria-hidden=true i]')) invalid = true;
        return node.inert;
      });
      if (media) {
        if (unique(media.video) !== video || unique(media.cover) !== cover || !video.muted ||
            video.error || video.seeking || video.playbackRate !== 1) invalid = true;
        Object.assign(frame, {seconds:video.currentTime, paused:video.paused,
          coverOpacity:Number(getComputedStyle(cover).opacity), phase:owner?.getAttribute('data-phase') ?? null});
      }
      frames.push(frame);
      raf = requestAnimationFrame(sample);
    }
    addEventListener('click', onClick, true);
    raf = requestAnimationFrame(sample);
    return () => {
      cancelAnimationFrame(raf);
      removeEventListener('click', onClick, true);
      if (invalid || !(dcl > 0) || (!control && click === undefined))
        throw Error('Unconfirmed entry action or changed document');
      return {panel, selector, label, click:click ?? null, hash, frames, dcl, phase, media,
        resultPhase:owner?.getAttribute('data-phase') ?? null};
    };
  })();
}

// Arm after reviewing the exact button. The caller owns the real click and
// the dwell before and after it. Use a fresh, isolated page per observation.
export async function observeInputs(page, {entry, control = false, wheel = false, inspectModule = false} = {}) {
  const context = await page.evaluate(() => (() => ({
    url:location.href, width:innerWidth, height:innerHeight, origin:performance.timeOrigin,
  }))());
  if (entry && !/^(decline( all)?|deny( all)?|reject( all)?|enter without cookies)$/i.test(entry.label))
    throw Error('Unsupported entry choice');
  const exit = entry && await page.evaluateHandle(watchEntry, {...entry, control});
  return async () => {
    const visit = {...context};
    if (exit) {
      try { visit.exit = await exit.evaluate(stop => (() => stop())()); }
      finally { await exit.dispose(); }
    }
    if (wheel) {
      const controller = await connectScrollController(page, {inspectModule});
      try {
        await controller.waitForReady();
        visit.rule = controller.rule;
        visit.source = controller.source;
      } finally { await controller.close(); }
    }
    if (await page.evaluate(() => (() => performance.timeOrigin)()) !== context.origin)
      throw Error('Document changed');
    return visit;
  };
}

function exitTrace({click, frames, dcl}) {
  const pre = frames.filter(f => f.ms < click);
  const end = frames.findIndex(f => f.gone);
  if (!Number.isFinite(click) || pre.length < 2 || click - pre[0].ms < 80 ||
      pre.some(f => f.opacity !== 1 || Math.abs(f.dy) > 1) ||
      end < pre.length || frames.at(-1).ms - frames[end].ms < 500 ||
      frames.slice(end).some(f => !f.gone) ||
      frames.some((f, i) => ![f.ms, f.opacity, f.dy].every(Number.isFinite) ||
        (i && (f.ms <= frames[i-1].ms || f.ms - frames[i-1].ms > 100))))
    throw Error('Incomplete exit or unstable panel');
  const duration = frames[end].ms - click;
  if (duration < 0 || duration > 3000) throw Error('Exit outside observed window');
  // Only interpolate between recorded neighbors. Keep the last visible
  // sample until removal instead of inventing a fade to zero.
  const visible = frames.slice(pre.length - 1, end);
  const points = Array.from({length:21}, (_, i) => {
    const t = click + i * duration / 20;
    const j = visible.findIndex(f => f.ms >= t);
    const b = j < 0 ? visible.at(-1) : visible[j], a = j > 0 ? visible[j-1] : b;
    const f = b === a ? 0 : (t - a.ms) / (b.ms - a.ms);
    return ['opacity','dy'].map(k => a[k] + (b[k] - a[k]) * f);
  });
  return {duration, points, start:pre[0].ms - dcl, until:frames[end].ms - dcl};
}

// Measure the decorative cover against advancing video time. Loading time
// varies across visits and must never be baked into an opacity curve.
function mediaTrace({frames, click}) {
  const start = frames.findIndex(f => f.paused === false);
  const playing = frames.slice(start);
  if (!Number.isFinite(click) || start < 2 || frames[start].ms < click || frames[start].ms > click + 500 ||
      !(frames[0].ms <= click - 80) || frames.at(-1).gone !== true ||
      frames.some((f, i) => ![f.ms, f.seconds, f.coverOpacity].every(Number.isFinite) ||
        typeof f.paused !== 'boolean' || f.seconds < 0 || (f.seconds === 0 && f.coverOpacity !== 1) ||
        (i && (f.ms <= frames[i-1].ms || (f.seconds > 0 && f.ms - frames[i-1].ms > 100)))) ||
      frames.slice(0, start).some(f => f.seconds !== 0) || playing[0].seconds > .1 ||
      !(playing.at(-1).seconds >= 2.5) ||
      playing.some((f, i) => f.paused || !Number.isFinite(f.seconds) ||
        !(f.coverOpacity >= 0 && f.coverOpacity <= 1) ||
        (f.seconds >= 2 && f.coverOpacity !== 0) ||
        (i && (f.seconds < playing[i-1].seconds || f.seconds - playing[i-1].seconds > .1))))
    throw Error('Unstable media playback or incomplete reveal');
  const points = Array.from({length:41}, (_, i) => {
    const t = i / 20;
    const j = playing.findIndex(f => f.seconds >= t);
    const b = playing[j], a = playing[j-1] ?? frames[start-1];
    if (b.seconds === a.seconds) return b.coverOpacity;
    return a.coverOpacity + (b.coverOpacity - a.coverOpacity) * (t - a.seconds) / (b.seconds - a.seconds);
  });
  return points;
}

// Only restore explicitly reviewed regions whose inert state tracks the
// observed phase boundary on both visits. No broad removal of inert.
function phaseRegions({phase, resultPhase}, a, b, idle) {
  const regions = a.media.regions;
  if (![a,b,idle].every(e => JSON.stringify(e.media.regions) === JSON.stringify(regions)))
    throw Error('Entry regions disagree');
  if (regions === undefined) return {};
  const matches = (f, value) => Array.isArray(f.inert) && f.inert.length === regions.length &&
    f.inert.every(v => v === value);
  if (!phase || !resultPhase || phase === resultPhase || !Array.isArray(regions) ||
      !regions.length || regions.length > 8 || new Set(regions).size !== regions.length ||
      idle.resultPhase !== phase || idle.frames.some(f => f.phase !== phase || !matches(f, true)))
    throw Error('Unconfirmed entry regions');
  const transitions = [a,b].map(({frames, click, resultPhase:final}) => {
    const start = frames.findIndex(f => !f.paused);
    if (frames[start].phase !== resultPhase ||
        frames.some((f,i) => !matches(f, i < start) || (f.ms < click && f.phase !== phase) ||
          (i < start && f.phase === resultPhase)))
      throw Error('Region release does not follow the observed phase');
    const next = frames.findIndex((f,i) => i > start && f.phase !== resultPhase);
    if (next < 0 && final === resultPhase) return null;
    if (next < 0 || !final || final === phase || frames.slice(next).some(f => f.phase !== final) ||
        frames.at(-1).ms - frames[next].ms < 500 || frames[next].ms - frames[next-1].ms > 100)
      throw Error('Unstable final phase');
    // The media clock can sit at zero throughout a loading stall. Check
    // the full wall-time interval, including the release boundary.
    let gap = 0;
    for (let i = start; i <= next; i++)
      gap = Math.max(gap, frames[i].ms - frames[i-1].ms);
    return {phase:final, ms:frames[next].ms - frames[start].ms, gap};
  });
  const [left, right] = transitions;
  if (!left && !right) return {regions};
  if (!left || !right || left.phase !== right.phase) throw Error('Final phases disagree');
  // Long frame stalls leave the phase duration unproven even when the
  // before/after region states and advancing media clock agree.
  if (Math.max(left.gap, right.gap, Math.abs(left.ms - right.ms)) > 100) return {regions};
  return {regions, settle:{phase:left.phase, delayMs:Math.round((left.ms + right.ms)/2)}};
}

// Use independent evidence for the panel clock and the media clock. A page
// stall may invalidate an exit even though subsequent playback is observable.
function mediaRule(base, first, repeat, control) {
  const media = first.exit?.media;
  if (!media || ![first, repeat, control].every(v =>
      ['url','width','height'].every(k => base[k] === v[k]) && Number.isFinite(v.origin) &&
      v.exit?.media?.video === media.video && v.exit.media.cover === media.cover &&
      ['panel','selector','label','phase'].every(k => v.exit[k] === base.exit[k])) ||
      new Set([first.origin, repeat.origin, control.origin]).size !== 3 ||
      control.exit.click !== null || control.exit.hash ||
      control.exit.frames.some((f, i) => !Number.isFinite(f.ms) || f.paused !== true ||
        f.seconds !== 0 || f.coverOpacity !== 1 || f.gone !== false ||
        (i && (f.ms <= control.exit.frames[i-1].ms || f.ms - control.exit.frames[i-1].ms > 100))) ||
      [first.exit, repeat.exit].some(e => e.hash !== base.exit.hash ||
        !(control.exit.frames[0]?.ms - control.exit.dcl <= e.frames[0]?.ms - e.dcl) ||
        !(control.exit.frames.at(-1)?.ms - control.exit.dcl >= e.frames.at(-1)?.ms - e.dcl)))
    throw Error('Unconfirmed media binding or autonomous reveal');
  const left = mediaTrace(first.exit), right = mediaTrace(repeat.exit);
  if (left.some((v, i) => Math.abs(v - right[i]) > .15))
    throw Error('Playback clocks disagree');
  return {video:media.video, cover:media.cover,
    ...phaseRegions(base.exit, first.exit, repeat.exit, control.exit),
    points:left.map((v, i) => +((v + right[i])/2).toFixed(4))};
}

/** Merge the returned fields into this reference's generation-plan.json only. */
export function reconstructInputs(first, repeat, untouched, mediaVisits) {
  if (!first.url || !['url','width','height'].every(k => first[k] === repeat[k]) ||
      ![first.origin, repeat.origin].every(Number.isFinite) || first.origin === repeat.origin)
    throw Error('Expected two distinct visits to one reference and viewport');
  const plan = {};
  if (first.rule || repeat.rule) {
    if (!first.source || first.source !== repeat.source || !first.rule ||
        JSON.stringify(first.rule) !== JSON.stringify(repeat.rule))
      throw Error('Document wheel controller disagrees');
    plan.smoothScroll = {required:true, library:'lenis', controllerRule:first.rule};
  }
  if (first.exit || repeat.exit) {
    const keys = ['panel','selector','label','hash','phase','resultPhase'];
    if (!first.exit || !repeat.exit || !keys.every(k => first.exit[k] === repeat.exit[k]))
      throw Error('Entry action or resulting hash disagrees');
    const a = exitTrace(first.exit), b = exitTrace(repeat.exit);
    const idle = untouched?.exit;
    if (!idle || !['url','width','height'].every(k => first[k] === untouched[k]) ||
        !Number.isFinite(untouched.origin) || [first.origin, repeat.origin].includes(untouched.origin) ||
        !['panel','selector','label','phase'].every(k => first.exit[k] === idle[k]) ||
        idle.click !== null || idle.hash !== '' || idle.phase !== idle.resultPhase ||
        !(idle.frames[0]?.ms - idle.dcl <= Math.min(a.start, b.start)) ||
        !(idle.frames.at(-1)?.ms - idle.dcl >= Math.max(a.until, b.until) + 500) ||
        idle.frames.some((f, i) => f.gone || f.opacity !== 1 || Math.abs(f.dy) > 1 ||
          (i && (f.ms <= idle.frames[i-1].ms || f.ms - idle.frames[i-1].ms > 100))))
      throw Error('Missing or unstable no-click control');
    if (Math.abs(a.duration - b.duration) > 100 ||
        a.points.some(([opacity, dy], i) => Math.abs(opacity - b.points[i][0]) > .2 ||
          Math.abs(dy - b.points[i][1]) > 8)) throw Error('Exit motion disagrees');
    plan.entryDismissal = {
      ...Object.fromEntries(keys.map(k => [k, first.exit[k]])),
      durationMs:Math.round((a.duration + b.duration)/2),
      points:a.points.map((p, i) => p.map((v, j) => +((v + b.points[i][j])/2).toFixed(4))),
    };
    const visitsWithPanel = [first.exit, repeat.exit, idle];
    if (visitsWithPanel.some(e => e.frames.some(f => 'theme' in f))) {
      const theme = first.exit.frames[0].theme;
      if (!['light','dark'].includes(theme) || visitsWithPanel.some(e => e.frames.some(f => f.theme !== theme)))
        throw Error('Unstable or unsupported root theme');
      plan.entryDismissal.rootTheme = theme;
    }
    if (mediaVisits || first.exit.media || repeat.exit.media || idle.media) {
      const visits = mediaVisits ?? [first, repeat, untouched];
      if (visits.length !== 3) throw Error('Expected two media visits and a no-click control');
      // A single long series may already have reached the final phase.
      // A separate short panel series may instead end at the release phase.
      const exit = {...first.exit};
      if (visits[0].exit?.media?.regions) {
        const release = visits[0].exit.frames.find(f => f.paused === false)?.phase;
        if (exit.resultPhase !== release && exit.resultPhase !== visits[0].exit.resultPhase)
          throw Error('Panel and media phases disagree');
        exit.resultPhase = release;
      }
      plan.entryDismissal.media = mediaRule({...first, exit}, ...visits);
      plan.entryDismissal.resultPhase = exit.resultPhase;
    }
  }
  return plan;
}
