/**
 * Optional main-thread WebGL submission probe. Wrappers add CPU overhead and
 * preserve native calls, arguments, return values and exceptions. They do not
 * verify GL acceptance or measure GPU completion, pixels or presentation.
 * Only uniform1f argument submissions are retained. Other setter families,
 * relinking after observation and context loss make clock evidence unresolved. Workers, WebGPU and calls
 * through references cached before installation remain outside this scope.
 */
export function installHeroGpu({ token, selectors = [] }) {
  return (() => {
    if (window !== top) return;
    const log = window[token + 'gpu'] = {
      schemaVersion: 2, diagnosticOnly: true, acceptanceEligible: false,
      scope: 'main-thread-webgl-submissions', valueSemantics: 'unverified-uniform1f-submissions', status: 'recording', issues: [],
      truncated: false, done: false, raf: { count: 0, firstAt: null, lastAt: null, maxGapMs: 0 }, contexts: [],
    };
    const contexts = new WeakMap(), locations = new WeakMap(), programs = new WeakMap();
    const active = new WeakMap(), values = new WeakMap(), owners = new WeakMap();
    // Identity queries occur only at first draw and finish, never each frame.
    // Removal observation catches detach/reinsert; attribute changes are also
    // conservatively invalidating. No layout or GL-state queries are made.
    const identityTargets = new Map();
    const supplied = Array.isArray(selectors) ? selectors.filter(s => typeof s === 'string' && s.length > 0) : [];
    const selectorCounts = new Map();
    for (const selector of supplied) selectorCounts.set(selector, (selectorCounts.get(selector) || 0) + 1);
    const selectorList = [...selectorCounts.keys()].slice(0, 32);
    const identityAttributes = [...new Set(['id', 'class', ...selectorList.flatMap(s => [...s.matchAll(/\[\s*([\w-]+)/g)].map(m => m[1]))])];
    if (supplied.length > 32 || selectorList.some(s => s.length > 512)) log.truncated = true;
    log.identityObservation = { snapshots: 0, mutationRecords: 0, mutationNodes: 0, cpuMs: 0 };
    function mutations(records) {
      if (log.done || !records.length) return;
      const start = performance.now();
      log.identityObservation.mutationRecords += records.length;
      log.identityObservation.mutationNodes += records.reduce((n, r) => n + r.addedNodes.length + r.removedNodes.length, 0);
      const exhausted = log.identityObservation.mutationRecords > 2048 || log.identityObservation.mutationNodes > 2048;
      for (const [canvas, item] of identityTargets) {
        const identity = item.canvasIdentity;
        if (exhausted) { identity.issue ||= 'canvas-identity-observation-limit'; continue; }
        if (records.some(r => r.type === 'childList' && [...r.removedNodes].some(node => node === canvas || node.contains?.(canvas))))
          identity.issue ||= 'canvas-detached-during-observation';
        // A selector can depend on any ancestor or sibling attribute. Retain
        // uncertainty for relevant mutations, even if the final match returns.
        if (records.some(r => r.type === 'attributes'))
          identity.issue ||= 'canvas-selector-attributes-changed';
        if (records.some(r => r.type === 'childList')) {
          for (const entry of identity.selectors) {
            if (entry.issue) continue;
            const matches = document.querySelectorAll(entry.selector);
            // A duplicate may have been inserted and removed in one task.
            // Inspect recorded added nodes as well as the current document.
            const extra = records.some(r => [...r.addedNodes].some(node =>
              node !== canvas && node.matches?.(entry.selector) ||
              [...(node.querySelectorAll?.(entry.selector) || [])].some(match => match !== canvas)));
            if (extra || matches.length !== 1 || matches[0] !== canvas) entry.issue = 'canvas-selector-became-unstable';
          }
          if (identity.domId.value && document.querySelectorAll('#' + CSS.escape(identity.domId.value)).length !== 1)
            identity.issue ||= 'duplicate-canvas-id';
        }
      }
      if (exhausted) observer.disconnect();
      log.identityObservation.cpuMs += performance.now() - start;
    }
    const observer = new MutationObserver(mutations);
    function snapshot(canvas, item, final = false) {
      const start = performance.now();
      log.identityObservation.snapshots++;
      const identity = item.canvasIdentity;
      if (!canvas?.isConnected || canvas.ownerDocument !== document) identity.issue ||= 'canvas-detached';
      const actualId = typeof canvas?.id === 'string' ? canvas.id : null;
      if (!final) identity.domId.value = actualId || null;
      if (actualId !== (identity.domId.value || '')) identity.domId.issue ||= 'canvas-id-changed';
      if (actualId) {
        const matches = document.querySelectorAll('#' + CSS.escape(actualId));
        if (matches.length !== 1 || matches[0] !== canvas) identity.issue ||= 'duplicate-canvas-id';
      } else identity.domId.issue ||= 'canvas-id-absent';
      identity.selectors = identity.selectors.filter(entry => {
        // Only an actual canvas match at the first draw is an identity
        // candidate. Other supplied DOM subjects cannot identify this canvas.
        if (final) return true;
        try { return [...document.querySelectorAll(entry.selector)].includes(canvas); }
        catch { return false; }
      });
      for (const entry of identity.selectors) {
        if (entry.issue) continue;
        try {
          const matches = document.querySelectorAll(entry.selector);
          if (matches.length !== 1) entry.issue = matches.length ? 'ambiguous-canvas-selector' : 'missing-canvas-selector';
          else if (matches[0] !== canvas || canvas.tagName?.toLowerCase() !== 'canvas') entry.issue = 'selector-does-not-target-canvas';
        } catch { entry.issue = 'invalid-canvas-selector'; }
      }
      if (final) identity.complete = true;
      log.identityObservation.cpuMs += performance.now() - start;
    }
    function firstIdentity(canvas, item) {
      item.canvasIdentity = { schemaVersion: 1, complete: false, issue: null,
        domId: { value: null, issue: null }, selectors: selectorList.filter(s => s.length <= 512).map(selector => ({
          selector, issue: selectorCounts.get(selector) > 1 ? 'duplicate-selector-input' : null,
        })) };
      snapshot(canvas, item);
      identityTargets.set(canvas, item);
      if (identityTargets.size === 1) observer.observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: identityAttributes });
    }
    let programSerial = 0;
    const installedAt = performance.now();
    const clockName = /(^|[._])(?:u_?)?(?:time|phase|clock|progress|t|tick|elapsed)(?:[._\[\d]|$)/i;
    function finish(reason) {
      if (log.done) return;
      // Consume queued mutations before taking final identity snapshots.
      mutations(observer.takeRecords());
      observer.disconnect();
      for (const [canvas, item] of identityTargets) snapshot(canvas, item, true);
      identityTargets.clear();
      log.done = true;
      log.stopReason = reason;
      log.status = log.contexts.some(c => c.drawCalls) ? 'observed' : 'unsupported';
      if (log.status === 'unsupported') log.issues.push('No main-thread WebGL draws observed; other render paths remain unobserved');
      else if (log.truncated || log.issues.length) log.status = 'unresolved';
    }
    function issue(reason) {
      if (!log.issues.includes(reason)) log.issues.push(reason);
    }
    function invalidate(program, reason) {
      const map = values.get(program);
      if (!map) return;
      map.forEach((_, name) => map.set(name, null));
      const c = owners.get(program);
      for (const uniform of c?.uniforms || []) if (uniform.program === programs.get(program)) uniform.issue = reason;
      issue(reason);
    }
    function context(gl) {
      if (contexts.has(gl)) return contexts.get(gl);
      if (log.contexts.length >= 8) {
        log.truncated = true;
        return null;
      }
      const canvas = gl.canvas;
      const item = {
        id: log.contexts.length + 1,
        kind: typeof WebGL2RenderingContext !== 'undefined' && gl instanceof WebGL2RenderingContext ? 'webgl2' : 'webgl',
        canvasId: typeof canvas?.id === 'string' ? canvas.id.slice(0, 128) : null,
        drawCalls: 0, firstDrawAt: null, lastDrawAt: null, maxDrawGapMs: 0, frames: [], uniforms: [],
      };
      for (const type of ['webglcontextlost', 'webglcontextrestored']) canvas?.addEventListener?.(type, () => {
        if (!log.done) {
          for (const uniform of item.uniforms) uniform.issue = type;
          issue(type);
        }
      }, { passive: true });
      contexts.set(gl, item);
      log.contexts.push(item);
      return item;
    }
    function programId(program) {
      if (!programs.has(program)) programs.set(program, ++programSerial);
      return programs.get(program);
    }
    function noteDraw(gl) {
      if (log.done) return;
      const c = context(gl);
      if (!c) return;
      const at = performance.now();
      if (c.lastDrawAt !== null) c.maxDrawGapMs = Math.max(c.maxDrawGapMs, at - c.lastDrawAt);
      if (c.firstDrawAt === null) firstIdentity(gl.canvas, c);
      c.firstDrawAt ??= at;
      c.lastDrawAt = at;
      c.drawCalls++;
      let frame = c.frames.at(-1);
      if (frame?.frame !== log.raf.count) {
        if (c.frames.length >= 600) {
          log.truncated = true;
          return;
        }
        frame = { at, frame: log.raf.count, drawCalls: 0, uniforms: [] };
        c.frames.push(frame);
      }
      frame.drawCalls++;
      const program = active.get(gl);
      const current = values.get(program);
      if (!current) return;
      // Retain the last submitted scalar for every program drawn in this frame.
      for (const [name, value] of current) {
        if (!Number.isFinite(value) || c.uniforms.some(u => u.program === programs.get(program) && u.name === name && u.issue)) continue;
        const id = programId(program);
        const found = frame.uniforms.find(u => u.program === id && u.name === name);
        if (found) found.value = value;
        else if (frame.uniforms.length < 24) frame.uniforms.push({ program: id, name, value });
        else log.truncated = true;
      }
    }
    function wrap(proto, name, after) {
      const desc = Object.getOwnPropertyDescriptor(proto, name);
      if (!desc || typeof desc.value !== 'function') return;
      const native = desc.value;
      try {
        Object.defineProperty(proto, name, { ...desc, value: function (...args) {
          const result = Reflect.apply(native, this, args);
          if (!log.done) {
            try { after(this, args, result); }
            catch { if (!log.issues.includes('Probe observation failed')) log.issues.push('Probe observation failed'); }
          }
          return result;
        } });
      } catch { log.issues.push('Cannot observe ' + name); }
    }
    const prototypes = [window.WebGLRenderingContext?.prototype, window.WebGL2RenderingContext?.prototype].filter(Boolean);
    for (const proto of prototypes) {
      for (const method of ['linkProgram', 'deleteProgram', 'attachShader', 'detachShader'])
        wrap(proto, method, (gl, [program]) => invalidate(program, 'program-invalidated:' + method));
      wrap(proto, 'useProgram', (gl, [program]) => active.set(gl, program));
      wrap(proto, 'getUniformLocation', (gl, [program, name], location) => {
        if (!location || typeof name !== 'string' || !clockName.test(name)) return;
        const c = context(gl);
        if (!c) return;
        if (!values.has(program)) values.set(program, new Map());
        owners.set(program, c);
        const map = values.get(program), id = programId(program);
        const label = name.slice(0, 128);
        if (!map.has(label) && map.size >= 12) { log.truncated = true; return; }
        if (!map.has(label)) map.set(label, null);
        locations.set(location, { program, name: label });
        if (!c.uniforms.some(u => u.program === id && u.name === label)) c.uniforms.push({ program: id, name: label, issue: null, semantics: 'unverified-uniform1f-submission' });
      });
      wrap(proto, 'uniform1f', (gl, [location, value]) => {
        const subject = location && locations.get(location);
        if (!subject) return;
        const c = owners.get(subject.program);
        const signal = c?.uniforms.find(u => u.program === programs.get(subject.program) && u.name === subject.name);
        if (signal?.issue) return;
        if (active.get(gl) !== subject.program || typeof value !== 'number' || !Number.isFinite(value)) {
          if (signal) signal.issue = 'unverifiable-uniform1f-submission';
          invalidate(subject.program, 'unverifiable-uniform1f-submission');
          return;
        }
        values.get(subject.program).set(subject.name, value);
      });
      // Do not infer scalar type compatibility or WebGL2 source offsets from
      // other setters. Native validation may reject them without throwing.
      for (const method of ['uniform1i', 'uniform1ui', 'uniform1fv', 'uniform1iv', 'uniform1uiv',
        'uniform2f', 'uniform3f', 'uniform4f', 'uniform2i', 'uniform3i', 'uniform4i',
        'uniform2ui', 'uniform3ui', 'uniform4ui', 'uniform2fv', 'uniform3fv', 'uniform4fv',
        'uniform2iv', 'uniform3iv', 'uniform4iv', 'uniform2uiv', 'uniform3uiv', 'uniform4uiv',
        'uniformMatrix2fv', 'uniformMatrix3fv', 'uniformMatrix4fv', 'uniformMatrix2x3fv',
        'uniformMatrix3x2fv', 'uniformMatrix2x4fv', 'uniformMatrix4x2fv', 'uniformMatrix3x4fv', 'uniformMatrix4x3fv'])
        wrap(proto, method, (gl, [location]) => {
          const subject = location && locations.get(location);
          if (subject) invalidate(subject.program, 'unsupported-setter:' + method);
        });
      for (const method of ['drawArrays', 'drawElements', 'drawRangeElements', 'drawArraysInstanced', 'drawElementsInstanced'])
        wrap(proto, method, gl => noteDraw(gl));
    }
    if (!prototypes.length) log.issues.push('WebGL interfaces unavailable');
    function frame(at) {
      if (log.done) return;
      const nav = performance.getEntriesByType('navigation')[0];
      if (window[token]?.done) return finish('entry-finished');
      if (nav?.domContentLoadedEventStart > 0 && at - nav.domContentLoadedEventStart >= 15000)
        return finish('duration-limit');
      if (at - installedAt >= 30000) return finish('navigation-limit');
      const r = log.raf;
      if (r.count >= 1800) { log.truncated = true; return finish('sample-limit'); }
      if (document.hidden && !log.issues.includes('Document hidden')) log.issues.push('Document hidden');
      if (r.lastAt !== null) r.maxGapMs = Math.max(r.maxGapMs, at - r.lastAt);
      r.firstAt ??= at;
      r.lastAt = at;
      r.count++;
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  })();
}
