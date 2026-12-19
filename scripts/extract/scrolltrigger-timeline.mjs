/** Diagnostic ScrollTrigger sampling. Never installs or injects a site runtime. */
import { createHash } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { collectMotionSignals } from './motion-signals.mjs';
import { loadMotionRuntime } from './motion-runtime.mjs';

/** Serializable reader: invokes public getters only; never seeks or refreshes. */
export function collectScrollTriggerTimelines(base) {
  const issues = [];
  const finite = value => typeof value === 'number' && Number.isFinite(value) ? value : null;
  const read = (fn, label) => {
    try { return fn() ?? null; } catch { issues.push(label); return null; }
  };
  const scalar = value => ['string', 'boolean'].includes(typeof value) ? value : finite(value);
  const call = (obj, key) => read(() => typeof obj?.[key] === 'function' ? obj[key]() : null, key);
  const gsap = window.gsap;
  const api = window.ScrollTrigger || gsap?.plugins?.ScrollTrigger;
  const all = read(() => api?.getAll?.(), 'ScrollTrigger.getAll');
  const limits = { triggers: 128, nodes: 256, depth: 12, targets: 16 };
  let nodes = 0, truncated = false;
  const seen = new Set();
  const element = node => {
    if (!node || typeof node.tagName !== 'string') return null;
    const id = typeof node.id === 'string' && node.id ? node.id : null;
    const tag = node.tagName.toLowerCase();
    const safeToken = value => typeof value === 'string' && /^[a-zA-Z_][a-zA-Z0-9_-]*$/.test(value);
    const unique = selector => read(() => {
      const matches = document.querySelectorAll(selector);
      return matches.length === 1 && matches[0] === node;
    }, 'element.selector') === true;
    const uniqueId = id ? unique('#' + CSS.escape(id)) : false;
    let selector = uniqueId ? '#' + CSS.escape(id) : null, selectorKind = uniqueId ? 'id' : null;
    if (!selector && /^[a-z][a-z0-9-]*$/.test(tag)) {
      // Semantic test/component attributes are explicit identities, not positional guesses.
      for (const attribute of ['data-testid', 'data-test-id', 'data-test', 'data-qa', 'data-cy', 'data-component']) {
        const value = typeof node.getAttribute === 'function' ? node.getAttribute(attribute) : null;
        if (!safeToken(value)) continue;
        const candidate = tag + '[' + attribute + '="' + value + '"]';
        if (unique(candidate)) { selector = candidate; selectorKind = 'data-attribute'; break; }
      }
      if (!selector && node.classList) for (const token of Array.from(node.classList).slice(0, 64)) {
        // Exclude known generated/state classes; uniqueness does not establish cross-session stability.
        if (!safeToken(token) || /^(?:is-|has-|gsap-|pin-spacer|css-)|^(?:active|loaded|loading|animating)$/.test(token)) continue;
        const candidate = tag + '.' + token;
        if (unique(candidate)) { selector = candidate; selectorKind = 'class'; break; }
      }
    }
    return { tag, id, uniqueId, connected: node.isConnected, selector, selectorKind,
      selectorStatus: selector ? 'unique-selector-verified' : 'missing-or-ambiguous' };
  };
  // Preserve only authored, serializable values. Never evaluate property functions.
  const declaration = (item, excluded = []) => {
    const unsupported = [];
    const entries = (value, key, skipped = [], depth = 0) => {
      const descriptors = Object.entries(Object.getOwnPropertyDescriptors(value));
      if (descriptors.length > 128) { unsupported.push((key || 'vars') + ':property-limit'); return []; }
      return descriptors.filter(([name]) => !skipped.includes(name)).map(([name, descriptor]) => {
        const field = key ? key + '.' + name : name;
        if (['__proto__', 'constructor', 'prototype'].includes(name) || !Object.hasOwn(descriptor, 'value')) {
          unsupported.push(field); return [name, null];
        }
        return [name, copy(descriptor.value, field, depth + 1)];
      });
    };
    const copy = (value, key, depth = 0) => {
      if (depth > 8) { unsupported.push(key); return null; }
      if (value === null || ['string', 'boolean'].includes(typeof value) || finite(value) !== null) return value;
      if (Array.isArray(value)) {
        if (value.length > 256) { unsupported.push(key + ':array-limit'); return null; }
        return Array.from({ length: value.length }, (_, index) => {
          const descriptor = Object.getOwnPropertyDescriptor(value, index);
          if (!descriptor || !Object.hasOwn(descriptor, 'value')) { unsupported.push(key + '.' + index); return null; }
          return copy(descriptor.value, key + '.' + index, depth + 1);
        });
      }
      if (value && Object.getPrototypeOf(value) === Object.prototype) {
        if (Object.keys(value).length > 128) { unsupported.push(key + ':property-limit'); return null; }
        return Object.fromEntries(entries(value, key, [], depth));
      }
      unsupported.push(key); return null;
    };
    const vars = Object.fromEntries(entries(item.vars || {}, '', ['parent', 'scrollTrigger', 'id', ...excluded]));
    return { vars, unsupported };
  };
  const animation = (item, depth = 0) => {
    if (!item) return null;
    if (depth > limits.depth || nodes >= limits.nodes || seen.has(item)) {
      truncated = true; return { status: 'depth-node-limit-or-cycle' };
    }
    seen.add(item); nodes++;
    const direct = typeof item.getChildren === 'function'
      ? read(() => item.getChildren(false, true, true), 'getChildren.direct') : null;
    const targets = call(item, 'targets');
    const authored = declaration(item);
    const vars = authored.vars;
    let stagger = scalar(vars.stagger);
    if (vars.stagger && typeof vars.stagger === 'object') {
      stagger = Object.fromEntries(['each', 'amount', 'from', 'axis', 'ease', 'repeat', 'yoyo']
        .filter(key => scalar(vars.stagger[key]) !== null).map(key => [key, scalar(vars.stagger[key])]));
    }
    if (authored.unsupported.includes('stagger')) issues.push('function-stagger-not-evaluated');
    const timing = Object.fromEntries(['startTime', 'duration', 'totalDuration', 'delay', 'time', 'totalTime',
      'progress', 'totalProgress', 'timeScale', 'repeat', 'repeatDelay'].map(key => [key, finite(call(item, key))]));
    if (Array.isArray(targets) && targets.length > limits.targets) truncated = true;
    const children = Array.isArray(direct) ? direct : [];
    if (children.length > limits.nodes - nodes) truncated = true;
    return { kind: typeof item.getChildren === 'function' ? 'timeline' : 'tween',
      id: scalar(Object.getOwnPropertyDescriptor(item.vars || {}, 'id')?.value), timing, declaration: authored,
      paused: call(item, 'paused'), reversed: call(item, 'reversed'),
      ease: typeof vars.ease === 'string' ? vars.ease : null,
      easeStatus: authored.unsupported.includes('ease') ? 'function-not-inspected' : vars.ease == null ? 'not-exposed' : 'literal',
      stagger, targets: Array.isArray(targets) ? targets.slice(0, limits.targets).map(element) : [],
      children: children.slice(0, limits.nodes - nodes).map(child => animation(child, depth + 1)) };
  };
  const triggers = Array.isArray(all) ? all.slice(0, limits.triggers).map((trigger, index) => {
    const signal = base?.gsap?.scrollTriggers?.[index];
    const triggerElement = element(trigger.trigger);
    const selector = triggerElement?.selector || signal?.trigger?.selector;
    const identityVerified = read(() => {
      const matches = selector ? document.querySelectorAll(selector) : [];
      return matches.length === 1 && matches[0] === trigger.trigger;
    }, 'identity') === true;
    const rect = trigger.pin ? read(() => trigger.pin.getBoundingClientRect(), 'pin.rect') : null;
    const pinStyle = trigger.pin ? read(() => getComputedStyle(trigger.pin), 'pin.style') : null;
    const vars = Object.fromEntries(Object.entries(Object.getOwnPropertyDescriptors(trigger.vars || {}))
      .map(([key, descriptor]) => {
        if (!Object.hasOwn(descriptor, 'value')) { issues.push('trigger.vars.accessor:' + key); return [key, null]; }
        return [key, descriptor.value];
      }));
    const rootScroller = !vars.scroller || vars.scroller === window || vars.scroller === document.body || vars.scroller === document.documentElement;
    const tree = animation(trigger.animation);
    return { identity: identityVerified ? JSON.stringify([selector, typeof vars.id === 'string' ? vars.id : null]) : null,
      identityStatus: identityVerified ? 'unique-selector-verified' : 'missing-or-ambiguous',
      trigger: triggerElement, pin: element(trigger.pin),
      pinState: rect ? { position: pinStyle?.position ?? null, transform: pinStyle?.transform ?? null,
        bounds: Object.fromEntries(['x', 'y', 'width', 'height'].map(key => [key, finite(rect[key])])) } : null,
      scroller: { root: rootScroller, horizontal: vars.horizontal === true,
        actual: finite(call(trigger, 'scroll')) },
      start: finite(trigger.start), end: finite(trigger.end), progress: finite(trigger.progress),
      direction: finite(trigger.direction), isActive: typeof trigger.isActive === 'boolean' ? trigger.isActive : null,
      scrub: typeof vars.scrub === 'boolean' ? vars.scrub : finite(vars.scrub),
      authoredStart: scalar(vars.start), authoredEnd: scalar(vars.end),
      configuration: declaration({ vars }, ['trigger', 'pin', 'scroller', 'animation']),
      dynamicRange: typeof vars.start === 'function' || typeof vars.end === 'function',
      animation: tree,
      scrubTween: (() => { const tween = call(trigger, 'getTween'); return tween ? {
        duration: finite(call(tween, 'duration')), progress: finite(call(tween, 'progress')) } : null; })() };
  }) : [];
  if (Array.isArray(all) && all.length > limits.triggers) truncated = true;
  const identities = triggers.map(trigger => trigger.identity).filter(Boolean);
  const duplicates = identities.filter((key, index) => identities.indexOf(key) !== index);
  if (duplicates.length) issues.push('duplicate-trigger-identities');
  return { status: Array.isArray(all) ? 'observed' : 'not-exposed',
    sampledAtMs: performance.now(), gsapVersion: typeof gsap?.version === 'string' ? gsap.version : null,
    scrollTriggerVersion: typeof api?.version === 'string' ? api.version : null,
    actualY: window.scrollY, limits, truncated, issues, triggers };
}

/** Validate a declared plan independently from any recorded samples. */
export function timelineSteps(plan) {
  if (!plan || typeof plan !== 'object' || Array.isArray(plan)) throw Error('Invalid bounded capture plan');
  const { positions, returnTrip, settleMs } = plan;
  if (!Array.isArray(positions) || positions.length < 2 || positions.length > 128 ||
      positions.some((value, index) => typeof value !== 'number' || !Number.isFinite(value) || value < 0 ||
        (index > 0 && value <= positions[index - 1])) ||
      typeof returnTrip !== 'boolean' || typeof settleMs !== 'number' ||
      !Number.isFinite(settleMs) || settleMs < 0 || settleMs > 10000) throw Error('Invalid bounded capture plan');
  const steps = positions.map(y => ({ leg: 'forward', y }));
  if (returnTrip) steps.push(...positions.slice(0, -1).reverse().map(y => ({ leg: 'return', y })));
  return steps;
}

export function parsePositions(value) {
  if (typeof value !== 'string' || value.split(',').some(part => !part.trim())) throw Error('Expected nonempty numeric positions');
  const positions = value.split(',').map(Number);
  timelineSteps({ positions, returnTrip: false, settleMs: 0 });
  return positions;
}

export async function captureTimeline(page, options) {
  const { positions, returnTrip = true, settleMs = 250 } = options;
  const plan = timelineSteps({ positions, returnTrip, settleMs });
  const samples = [];
  for (const step of plan) {
    const input = await page.evaluate(y => (() => {
      const atMs = performance.now(), beforeY = scrollY;
      window.scrollTo({ top: y, behavior: 'instant' });
      return { atMs, beforeY, method: 'window.scrollTo-instant' };
    })(), step.y);
    await page.waitForTimeout(settleMs);
    const signals = await page.evaluate(collectMotionSignals);
    const runtime = await page.evaluate(collectScrollTriggerTimelines, signals);
    samples.push({ leg: step.leg, requestedY: step.y, input,
      elapsedMs: runtime.sampledAtMs - input.atMs,
      baseSignalsAtMs: signals.sampledAtMs,
      viewport: signals.viewport, baseIssues: signals.issues, ...runtime });
  }
  return { schemaVersion: 1, diagnosticOnly: true, kind: 'scrolltrigger-timeline',
    semantics: 'Observed exposed public runtime getters after programmatic root scrolling. No seeking, refresh, runtime injection, pixel scoring or acceptance decision.',
    plan: { positions, returnTrip, settleMs }, samples };
}

export function compareTimelines(reference, candidate) {
  const issues = [], differences = [], unknown = [];
  if (reference?.schemaVersion !== 1 || candidate?.schemaVersion !== 1 ||
      reference?.kind !== 'scrolltrigger-timeline' || candidate?.kind !== 'scrolltrigger-timeline') issues.push('unsupported-evidence-schema');
  if (!reference?.plan || !candidate?.plan || JSON.stringify(reference.plan) !== JSON.stringify(candidate.plan)) issues.push('missing-or-different-plans');
  const a = Array.isArray(reference?.samples) ? reference.samples : [];
  const b = Array.isArray(candidate?.samples) ? candidate.samples : [];
  if (!a.length || a.length !== b.length) issues.push('missing-or-different-sample-count');
  for (const [name, evidence] of [['reference', reference], ['candidate', candidate]]) {
    let expected;
    try { expected = timelineSteps(evidence?.plan); }
    catch { issues.push(name + ':invalid-plan'); continue; }
    const samples = Array.isArray(evidence?.samples) ? evidence.samples : [];
    if (samples.length !== expected.length) issues.push(name + ':incomplete-plan-sample-count');
    for (let index = 0; index < expected.length; index++) {
      const sample = samples[index], step = expected[index];
      if (!sample || sample.leg !== step.leg || sample.requestedY !== step.y)
        issues.push(name + ':missing-or-mismatched-plan-step:' + index);
    }
  }
  const numeric = (left, right, tolerance, key) => {
    if (!Number.isFinite(left) || !Number.isFinite(right)) unknown.push(key);
    else if (Math.abs(left - right) > tolerance) differences.push({ key, reference: left, candidate: right, tolerance });
  };
  const tree = (left, right, key) => {
    if (!left || !right || left.status || right.status) { unknown.push(key); return; }
    if ([...(left.targets || []), ...(right.targets || [])].some(target =>
      !target?.connected || (!target.uniqueId && target.selectorStatus !== 'unique-selector-verified'))) {
      issues.push(key + ':ambiguous-animation-target'); return;
    }
    if (left.kind !== right.kind || JSON.stringify(left.targets) !== JSON.stringify(right.targets)) {
      issues.push(key + ':different-child-kind-or-target'); return;
    }
    for (const field of ['startTime', 'duration', 'totalDuration', 'delay', 'time', 'totalTime', 'progress', 'totalProgress', 'timeScale', 'repeat', 'repeatDelay'])
      numeric(left.timing?.[field], right.timing?.[field], 0.01, key + '.' + field);
    for (const field of ['stagger', 'ease', 'easeStatus', 'paused', 'reversed']) {
      if (left[field] == null || right[field] == null) unknown.push(key + '.' + field);
      else if (JSON.stringify(left[field]) !== JSON.stringify(right[field])) differences.push({ key: key + '.' + field, reference: left[field], candidate: right[field] });
    }
    if (left.declaration || right.declaration) {
      if (!left.declaration || !right.declaration || left.declaration.unsupported?.length || right.declaration.unsupported?.length) unknown.push(key + '.declaration');
      else if (JSON.stringify(left.declaration.vars) !== JSON.stringify(right.declaration.vars)) differences.push({ key: key + '.declaration', reference: left.declaration.vars, candidate: right.declaration.vars });
    }
    if (left.children?.length !== right.children?.length) { issues.push(key + ':different-child-count'); return; }
    for (let i = 0; i < (left.children?.length || 0); i++) tree(left.children[i], right.children[i], key + '.children.' + i);
  };
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    const left = a[i], right = b[i], key = 'samples.' + i;
    if (!left || !right || typeof left !== 'object' || typeof right !== 'object') { issues.push(key + ':invalid-sample'); continue; }
    if (left.leg !== right.leg || left.requestedY !== right.requestedY) { issues.push(key + ':different-input'); continue; }
    if (left.status !== 'observed' || right.status !== 'observed' || left.truncated || right.truncated ||
        left.issues?.length || right.issues?.length || left.baseIssues?.length || right.baseIssues?.length) issues.push(key + ':missing-truncated-or-uncertain-runtime');
    if (left.viewport?.innerWidth !== right.viewport?.innerWidth || left.viewport?.innerHeight !== right.viewport?.innerHeight) {
      issues.push(key + ':different-viewport'); continue;
    }
    if (Math.abs(left.actualY - left.requestedY) > 1 || Math.abs(right.actualY - right.requestedY) > 1 ||
        !Number.isFinite(left.actualY) || !Number.isFinite(right.actualY) || Math.abs(left.actualY - right.actualY) > 1) {
      issues.push(key + ':unmatched-actual-scroll'); continue;
    }
    const unique = rows => {
      const map = new Map();
      if (!Array.isArray(rows)) { issues.push(key + ':invalid-trigger-list'); return map; }
      for (const row of rows) {
        if (!row || typeof row !== 'object') { issues.push(key + ':invalid-trigger'); continue; }
        if (!row.identity || map.has(row.identity)) { issues.push(key + ':missing-or-ambiguous-trigger'); if (row.identity) map.set(row.identity, null); }
        else map.set(row.identity, row);
      }
      return map;
    };
    const lm = unique(left.triggers), rm = unique(right.triggers);
    if (!lm.size || !rm.size) issues.push(key + ':no-comparable-triggers');
    for (const identity of new Set([...lm.keys(), ...rm.keys()])) {
      const l = lm.get(identity), r = rm.get(identity), name = key + '.' + identity;
      if (!l || !r) { issues.push(name + ':missing-or-ambiguous-trigger'); continue; }
      if (!l.scroller?.root || !r.scroller?.root || l.scroller.horizontal || r.scroller.horizontal) { issues.push(name + ':unsupported-scroller'); continue; }
      for (const field of ['start', 'end', 'progress']) numeric(l[field], r[field], field === 'progress' ? 0.01 : 1, name + '.' + field);
      for (const field of ['pin', 'scrub', 'direction', 'isActive']) {
        if (JSON.stringify(l[field]) !== JSON.stringify(r[field])) differences.push({ key: name + '.' + field, reference: l[field], candidate: r[field] });
      }
      if (l.configuration || r.configuration) {
        if (!l.configuration || !r.configuration || l.configuration.unsupported?.length || r.configuration.unsupported?.length) unknown.push(name + '.configuration');
        else if (JSON.stringify(l.configuration.vars) !== JSON.stringify(r.configuration.vars)) differences.push({ key: name + '.configuration', reference: l.configuration.vars, candidate: r.configuration.vars });
      }
      if (l.pinState || r.pinState) {
        if (!l.pinState || !r.pinState) issues.push(name + ':missing-pin-state');
        else {
          for (const field of ['x', 'y', 'width', 'height']) numeric(l.pinState.bounds?.[field], r.pinState.bounds?.[field], 1, name + '.pin.' + field);
          for (const field of ['position', 'transform']) if (l.pinState[field] !== r.pinState[field]) differences.push({ key: name + '.pin.' + field, reference: l.pinState[field], candidate: r.pinState[field] });
        }
      }
      tree(l.animation, r.animation, name + '.animation');
    }
  }
  return { schemaVersion: 1, diagnosticOnly: true, kind: 'scrolltrigger-timeline-comparison',
    status: issues.length || unknown.length ? 'incomplete' : differences.length ? 'observed-differences' : 'no-observed-difference',
    semantics: 'Bounded getter comparisons only. No visual fidelity, temporal equivalence or acceptance claim.',
    issues: [...new Set(issues)], unknown: [...new Set(unknown)], differences };
}

/** Compile a bounded authored-value subset; the caller supplies rebuilt DOM/CSS and GSAP. */
export function reconstructTimelines(sample) {
  const issues = [];
  const requiredTargets = [];
  const lines = ['(gsap, ScrollTrigger, root = document) => {',
    '  const target = (selector, tag) => { const nodes = root.querySelectorAll(selector); if (nodes.length !== 1 || nodes[0].isConnected !== true || (tag && nodes[0].tagName.toLowerCase() !== tag)) throw Error("Ambiguous or stale reconstruction target: " + selector); return nodes[0]; };',
    '  const animations = [];'];
  let sequence = 0;
  const literal = JSON.stringify;
  const safeValue = (value, depth = 0) => {
    if (depth > 10) return false;
    if (value === null || ['string', 'boolean'].includes(typeof value)) return true;
    if (typeof value === 'number') return Number.isFinite(value);
    if (!value || typeof value !== 'object' || (!Array.isArray(value) && Object.getPrototypeOf(value) !== Object.prototype)) return false;
    return Object.entries(Object.getOwnPropertyDescriptors(value)).every(([key, descriptor]) =>
      !['__proto__', 'constructor', 'prototype'].includes(key) && Object.hasOwn(descriptor, 'value') && safeValue(descriptor.value, depth + 1));
  };
  const selector = (value, key) => {
    let result = null;
    if (typeof value?.id === 'string' && value.id && value.uniqueId === true) result = '[id=' + literal(value.id) + ']';
    else if (value?.selectorStatus === 'unique-selector-verified' && typeof value.tag === 'string' && /^[a-z][a-z0-9-]*$/.test(value.tag) &&
      typeof value.selector === 'string' && value.selector.match(/^[a-z][a-z0-9-]*/)?.[0] === value.tag &&
      /^(?:[a-z][a-z0-9-]*)(?:\.[a-zA-Z_][a-zA-Z0-9_-]*|\[data-(?:testid|test-id|test|qa|cy|component)="[a-zA-Z_][a-zA-Z0-9_-]*"\])$/.test(value.selector)) result = value.selector;
    if (!result || value.connected !== true) {
      issues.push(key + ': requires a connected verified unique selector'); return null;
    }
    requiredTargets.push({ selector: result, tag: typeof value.tag === 'string' ? value.tag : null });
    return result;
  };
  const build = (node, key) => {
    if (!node || !['tween', 'timeline'].includes(node.kind) || !node.declaration || node.status) {
      issues.push(key + ': missing authored declaration'); return null;
    }
    if (node.declaration.unsupported?.length) issues.push(key + ': unsupported values: ' + node.declaration.unsupported.join(', '));
    if (!safeValue(node.declaration.vars)) { issues.push(key + ': unsafe authored values'); return null; }
    if (node.reversed !== false) issues.push(key + ': reversed state requires separate reconstruction');
    const vars = { ...node.declaration.vars };
    for (const field of ['timeScale', 'delay', 'startTime']) {
      if (!Number.isFinite(node.timing?.[field])) issues.push(key + ': missing ' + field);
    }
    if (!(node.timing?.timeScale > 0)) issues.push(key + ': nonpositive timeScale');
    // Runtime position and control state are not authored motion properties.
    delete vars.paused;
    const name = 'a' + sequence++;
    if (node.kind === 'timeline') {
      lines.push('  const ' + name + ' = gsap.timeline(' + literal(vars) + ');');
      for (const [index, child] of (node.children || []).entries()) {
        const childName = build(child, key + '.children.' + index);
        if (childName) {
          // GSAP startTime includes delay; add(position) applies that delay again.
          const position = child.timing?.startTime - child.timing?.delay;
          lines.push('  ' + name + '.add(' + childName + ', ' + literal(position) + ');');
          if (child.paused === true) lines.push('  ' + childName + '.paused(true);');
        }
      }
    } else {
      if (!Number.isFinite(vars.duration) || typeof vars.ease !== 'string') issues.push(key + ': explicit duration and literal ease required');
      if (!Array.isArray(node.targets) || !node.targets.length) issues.push(key + ': missing targets');
      const targets = (node.targets || []).map((entry, index) => selector(entry, key + '.targets.' + index));
      // GSAP normalizes from()'s public vars.runBackwards to numeric 1.
      const method = vars.runBackwards === true || vars.runBackwards === 1 ? 'from' : vars.startAt ? 'fromTo' : 'to';
      const start = vars.startAt;
      delete vars.runBackwards; delete vars.startAt;
      const args = '[' + targets.map(value => 'target(' + literal(value) + ')').join(', ') + '], ';
      lines.push('  const ' + name + ' = gsap.' + method + '(' + args +
        (method === 'fromTo' ? literal(start) + ', ' : '') + literal(vars) + ');');
    }
    lines.push('  ' + name + '.timeScale(' + literal(node.timing?.timeScale) + ');');
    return name;
  };
  if (sample?.status !== 'observed' || sample.truncated || sample.issues?.length || !sample.triggers?.length) issues.push('Complete observed sample required');
  for (const [index, trigger] of (sample?.triggers || []).entries()) {
    const key = 'triggers.' + index;
    if (!trigger.scroller?.root || trigger.scroller.horizontal || trigger.dynamicRange) issues.push(key + ': custom scroller, horizontal or dynamic range unsupported');
    const triggerSelector = selector(trigger.trigger, key + '.trigger');
    const pinSelector = trigger.pin ? selector(trigger.pin, key + '.pin') : null;
    if (trigger.scrub !== true && trigger.scrub !== false && !Number.isFinite(trigger.scrub)) issues.push(key + ': missing scrub');
    if ([trigger.authoredStart, trigger.authoredEnd].some(value => typeof value !== 'string' && !Number.isFinite(value))) issues.push(key + ': authored literal start/end required');
    if (!trigger.configuration || trigger.configuration.unsupported?.length) issues.push(key + ': missing or unsupported trigger configuration');
    const safeConfiguration = safeValue(trigger.configuration?.vars);
    if (!safeConfiguration) issues.push(key + ': unsafe trigger configuration');
    const name = build(trigger.animation, key + '.animation');
    if (name) {
      lines.push('  ScrollTrigger.create({... ' + literal(safeConfiguration ? trigger.configuration.vars : {}) + ', trigger: target(' + literal(triggerSelector) + '), animation: ' + name +
        ', start: ' + literal(trigger.authoredStart) + ', end: ' + literal(trigger.authoredEnd) +
        ', scrub: ' + literal(trigger.scrub) + (pinSelector ? ', pin: target(' + literal(pinSelector) + ')' : '') + '});');
      lines.push('  animations.push(' + name + ');');
    }
  }
  // Resolve every target before constructing any animation, avoiding partial mutations on failure.
  lines.splice(3, 0, ...requiredTargets.map(value => '  target(' + literal(value.selector) + ', ' + literal(value.tag) + ');'));
  lines.push('  return animations;', '}');
  return { schemaVersion: 1, kind: 'scrolltrigger-reconstruction', status: issues.length ? 'blocked' : 'ready',
    semantics: 'Authored literal subset. Requires rebuilt initial DOM/CSS, caller-provided GSAP/ScrollTrigger, and rendered motion verification. Not fidelity evidence.',
    issues: [...new Set(issues)], code: issues.length ? null : lines.join('\n') };
}

async function main(args) {
  const command = args.shift(), options = {};
  while (args.length) {
    const key = args.shift();
    if (key === '--return') options.returnTrip = true;
    else if (['--url', '--out', '--positions', '--settle-ms', '--reference', '--candidate', '--input', '--sample-index'].includes(key)) {
      if (!args.length || args[0].startsWith('--')) throw Error('Missing value for ' + key);
      options[key.slice(2)] = args.shift();
    } else throw Error('Unknown option ' + key);
  }
  if (!options.out) throw Error('Required --out must name a new evidence file');
  let report;
  if (command === 'reconstruct') {
    const input = await readFile(options.input, 'utf8');
    const data = JSON.parse(input);
    const index = options['sample-index'] === undefined ? 0 : Number(options['sample-index']);
    if (!Number.isInteger(index) || index < 0) throw Error('Expected nonnegative integer sample index');
    report = reconstructTimelines(Array.isArray(data.samples) ? data.samples[index] : data);
    report.input = { path: options.input, sampleIndex: index, sha256: createHash('sha256').update(input).digest('hex') };
  } else if (command === 'compare') {
    const reference = await readFile(options.reference, 'utf8'), candidate = await readFile(options.candidate, 'utf8');
    report = compareTimelines(JSON.parse(reference), JSON.parse(candidate));
    report.inputs = { reference: { path: options.reference, sha256: createHash('sha256').update(reference).digest('hex') },
      candidate: { path: options.candidate, sha256: createHash('sha256').update(candidate).digest('hex') } };
  } else if (command === 'capture') {
    const url = new URL(options.url);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) throw Error('Expected credential-free HTTP(S) URL');
    const capturePlan = { positions: parsePositions(options.positions), returnTrip: options.returnTrip === true,
      settleMs: options['settle-ms'] === undefined ? 250 : Number(options['settle-ms']) };
    timelineSteps(capturePlan);
    const { chromium, playwrightVersion } = loadMotionRuntime();
    const browser = await chromium.launch(process.env.UI_CLONE_CHROMIUM_PATH ? { executablePath: process.env.UI_CLONE_CHROMIUM_PATH } : { channel: process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome' });
    try {
      const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
      await page.goto(url.href, { waitUntil: 'load', timeout: 30000 });
      await page.waitForTimeout(500);
      report = await captureTimeline(page, capturePlan);
      report.provenance = { url: page.url(), playwrightVersion, browserVersion: browser.version(),
        capturedAt: new Date().toISOString(), scriptSHA256: createHash('sha256').update(await readFile(fileURLToPath(import.meta.url))).digest('hex') };
    } finally { await browser.close(); }
  } else throw Error('Usage: scrolltrigger-timeline.mjs capture --url URL --positions 0,400,800 --return --out NEW.json | compare --reference REF.json --candidate CAND.json --out NEW.json | reconstruct --input CAPTURE.json --sample-index 0 --out NEW.json');
  await writeFile(options.out, JSON.stringify(report, null, 2) + '\n', { flag: 'wx' });
  console.log(JSON.stringify({ path: options.out, kind: report.kind, samples: report.samples?.length, status: report.status }));
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(error => { console.error(error.message); process.exitCode = 1; });
}
