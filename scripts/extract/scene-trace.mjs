#!/usr/bin/env node
/** Observe bounded native matrix uploads and draws without application globals. */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { loadMotionRuntime } from './motion-runtime.mjs';

export function installSceneTrace(limits) {
  return (() => {
    const contexts = [],
      byCanvas = new WeakMap();
    let active = null,
      frame = 0;
    const tick = () => {
      frame++;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    const original = HTMLCanvasElement.prototype.getContext;
    const api = {
      start(selector, label, consumeDraw = null) {
        if (active) throw Error('A phase is already collecting');
        const nodes = document.querySelectorAll(selector);
        if (nodes.length !== 1) throw Error('Select exactly one canvas');
        const state = byCanvas.get(nodes[0]);
        if (!state) throw Error('No observed WebGL context for selected canvas');
        active = {
          state,
          consumeDraw,
          label,
          startMs: performance.now(),
          startFrame: frame,
          scrollStart: scrollY,
          drawCount: 0,
          samples: [],
          matrices: [],
          matrixKeys: new Map(),
          sampleFrames: new Set(),
          issues: [],
        };
      },
      stop() {
        if (!active) throw Error('No active phase');
        const a = active;
        active = null;
        const rect = a.state.canvas.getBoundingClientRect().toJSON();
        return {
          label: a.label,
          startMs: a.startMs,
          endMs: performance.now(),
          scrollStart: a.scrollStart,
          scrollEnd: scrollY,
          drawCount: a.drawCount,
          sampledFrames: [...a.sampleFrames],
          drawSamples: a.samples,
          matrices: a.matrices,
          issues: a.issues,
          canvas: { width: a.state.canvas.width, height: a.state.canvas.height, rect },
          context: { kind: a.state.kind, attributes: a.state.attributes, viewport: a.state.viewport },
          programs: [...a.state.programInfo.values()],
          buffers: [...a.state.bufferInfo.values()],
          observerIssues: [...a.state.issues],
        };
      },
      contextCount: () => contexts.length,
    };
    window.__sceneTrace = api;
    HTMLCanvasElement.prototype.getContext = function (kind, ...args) {
      const gl = Reflect.apply(original, this, [kind, ...args]);
      if (!gl || !['webgl', 'webgl2', 'experimental-webgl'].includes(kind) || byCanvas.has(this)) return gl;
      if (contexts.length >= limits.maxContexts) return gl;
      const s = {
        canvas: this,
        kind,
        attributes: gl.getContextAttributes(),
        viewport: Array.from(gl.getParameter(gl.VIEWPORT)),
        programInfo: new Map(),
        bufferInfo: new Map(),
        issues: new Set(),
        program: null,
        arrayBuffer: null,
        indexBuffer: null,
        vao: null,
      };
      contexts.push(s);
      byCanvas.set(this, s);
      const handles = new WeakMap(),
        locations = new WeakMap(),
        matrices = new Map(),
        vaos = new Map();
      let next = 0,
        locationCount = 0;
      const id = (o) => {
        if (o === null) return null;
        if (!handles.has(o)) handles.set(o, ++next);
        return handles.get(o);
      };
      const issue = (t) => s.issues.add(t);
      const hook = (name, observe) => {
        const fn = gl[name];
        if (typeof fn !== 'function') return;
        gl[name] = function (...a) {
          const result = Reflect.apply(fn, this, a);
          try {
            observe(a, result);
          } catch {
            issue('Observer could not record ' + name);
          }
          return result;
        };
      };
      hook('createProgram', (_, r) => {
        const key = id(r);
        if (s.programInfo.size < limits.maxPrograms) s.programInfo.set(key, { id: key, uniformNames: [] });
        else issue('Program inventory limit');
      });
      hook('useProgram', (a) => (s.program = id(a[0])));
      hook('viewport', (a) => (s.viewport = Array.from(a)));
      hook('getUniformLocation', (a, r) => {
        if (!r) return;
        const program = id(a[0]),
          name = String(a[1]);
        if (!locations.has(r) && locationCount >= limits.maxUniforms) {
          issue('Uniform limit');
          return;
        }
        if (!locations.has(r)) locationCount++;
        locations.set(r, { program, name });
        const p = s.programInfo.get(program);
        if (p && !p.uniformNames.includes(name) && p.uniformNames.length < limits.maxUniforms)
          p.uniformNames.push(name);
      });
      for (const dimension of [2, 3, 4])
        hook('uniformMatrix' + dimension + 'fv', (a) => {
          const loc = locations.get(a[0]);
          if (!loc) return;
          if (!matrices.has(loc.program)) matrices.set(loc.program, new Map());
          const source = a[2],
            offset = a[3] || 0,
            count = a[4] || source.length - offset;
          if (count > 64) {
            issue('Matrix array exceeds bounded observation');
            return;
          }
          matrices.get(loc.program).set(loc.name, {
            name: loc.name,
            dimension,
            transpose: a[1],
            values: Array.from(source.slice(offset, offset + count)),
          });
        });
      hook('createBuffer', (_, r) => {
        const key = id(r);
        if (s.bufferInfo.size < limits.maxBuffers) s.bufferInfo.set(key, { id: key });
        else issue('Buffer inventory limit');
      });
      hook('bindBuffer', (a) => {
        if (a[0] === 34962) s.arrayBuffer = id(a[1]);
        if (a[0] === 34963) {
          s.indexBuffer = id(a[1]);
          if (!vaos.has(s.vao)) vaos.set(s.vao, { attributes: {} });
          vaos.get(s.vao).indexBuffer = s.indexBuffer;
        }
      });
      hook('bufferData', (a) => {
        const buffer = a[0] === 34962 ? s.arrayBuffer : a[0] === 34963 ? s.indexBuffer : null;
        const info = s.bufferInfo.get(buffer);
        if (info) {
          const source = a[1];
          Object.assign(info, {
            target: a[0],
            byteLength: typeof source === 'number' ? source : (source?.byteLength ?? null),
            componentType: source?.constructor?.name,
            usage: a[2],
          });
        }
      });
      hook('bindVertexArray', (a) => {
        s.vao = id(a[0]);
        if (!vaos.has(s.vao)) vaos.set(s.vao, { attributes: {} });
        s.indexBuffer = vaos.get(s.vao).indexBuffer ?? null;
      });
      hook('vertexAttribPointer', (a) => {
        if (!vaos.has(s.vao)) vaos.set(s.vao, { attributes: {} });
        vaos.get(s.vao).attributes[a[0]] = {
          buffer: s.arrayBuffer,
          size: a[1],
          type: a[2],
          normalized: a[3],
          stride: a[4],
          offset: a[5],
        };
      });
      for (const method of ['drawArrays', 'drawElements', 'drawArraysInstanced', 'drawElementsInstanced'])
        hook(method, (a) => {
          if (!active || active.state !== s) return;
          if (a[method.includes('Arrays') ? 2 : 1] <= 0 || (method.endsWith('Instanced') && a.at(-1) <= 0))
            return;
          active.drawCount++;
          // A continuous observer can reduce draws in place without retaining
          // the full geometry and matrix inventory of every animation frame.
          if (active.consumeDraw) {
            active.consumeDraw(frame, method, a, matrices.get(s.program), s.viewport);
            return;
          }
          if (!active.sampleFrames.has(frame) && active.sampleFrames.size >= limits.maxSampleFrames) return;
          if (active.samples.length >= limits.maxDrawSamples) {
            if (!active.issues.includes('Draw sample limit')) active.issues.push('Draw sample limit');
            return;
          }
          active.sampleFrames.add(frame);
          const refs = [];
          for (const matrix of matrices.get(s.program)?.values() || []) {
            const key = JSON.stringify(matrix);
            let ref = active.matrixKeys.get(key);
            if (ref === undefined) {
              if (active.matrices.length >= limits.maxMatrices) {
                if (!active.issues.includes('Matrix pool limit')) active.issues.push('Matrix pool limit');
                continue;
              }
              ref = active.matrices.length;
              active.matrixKeys.set(key, ref);
              active.matrices.push(matrix);
            }
            refs.push(ref);
          }
          const geometry = {
            vao: s.vao,
            indexBuffer: s.indexBuffer,
            attributes: { ...vaos.get(s.vao)?.attributes },
            method,
            args: a,
          };
          active.samples.push({
            atMs: performance.now(),
            frame,
            program: s.program,
            viewport: [...s.viewport],
            geometry,
            matrices: refs,
          });
        });
      hook('getExtension', (a, r) => {
        if (r && /vertex_array|instanced/i.test(a[0]))
          issue('Extension geometry methods are outside observation coverage');
      });
      this.addEventListener('webglcontextlost', () => issue('Context lost'), { once: true });
      return gl;
    };
  })();
}

export function summarizePhase(phase) {
  const programs = new Map(),
    geometry = new Map(),
    basis = new Map();
  const matrixSummary = phase.matrices.map((m, index) => {
    const v = m.values;
    if (m.dimension !== 4 || v.length !== 16 || v.some((x) => !Number.isFinite(x)))
      return { index, name: m.name, dimension: m.dimension, values: v };
    const scale = [
      Math.hypot(v[0], v[1], v[2]),
      Math.hypot(v[4], v[5], v[6]),
      Math.hypot(v[8], v[9], v[10]),
    ];
    const determinant3 =
      v[0] * (v[5] * v[10] - v[9] * v[6]) -
      v[4] * (v[1] * v[10] - v[9] * v[2]) +
      v[8] * (v[1] * v[6] - v[5] * v[2]);
    const result = {
      index,
      name: m.name,
      translation: [v[12], v[13], v[14]],
      basisScale: scale,
      determinant3,
      values: v,
    };
    if (/projection/i.test(m.name) && Math.abs(v[11] + 1) < 1e-4 && Math.abs(v[15]) < 1e-4) {
      result.perspective = {
        verticalFovDegrees: (2 * Math.atan(1 / v[5]) * 180) / Math.PI,
        aspect: v[5] / v[0],
        near: v[14] / (v[10] - 1),
        far: v[14] / (v[10] + 1),
      };
    }
    if (/modelView/i.test(m.name)) {
      const key = JSON.stringify(
        [v[0], v[1], v[2], v[4], v[5], v[6], v[8], v[9], v[10]].map((x) => Math.round(x * 1e5) / 1e5),
      );
      basis.set(key, (basis.get(key) || 0) + 1);
    }
    return result;
  });
  for (const draw of phase.drawSamples) {
    programs.set(draw.program, (programs.get(draw.program) || 0) + 1);
    const key = JSON.stringify(draw.geometry);
    geometry.set(key, (geometry.get(key) || 0) + 1);
  }
  const frames = new Set(phase.drawSamples.map((d) => d.frame));
  return {
    label: phase.label,
    requestedScroll: phase.requestedScroll,
    actualScroll: phase.scrollEnd,
    elapsedMs: phase.endMs - phase.startMs,
    nativeDrawCount: phase.drawCount,
    sampledDrawCount: phase.drawSamples.length,
    sampledFrameCount: frames.size,
    programDraws: [...programs].map(([id, count]) => ({ id, count })),
    geometryGroups: [...geometry].map(([signature, count]) => ({ signature, count })),
    modelViewBasisGroups: [...basis].map(([basis, count]) => ({ basis: JSON.parse(basis), count })),
    matrixSummary,
    limitations: [
      'Native buffer handles and draw signatures suggest shared geometry; they do not recover vertex positions or scene hierarchy.',
      'A model-view translation is in camera space. Camera pose requires independently known model transforms.',
      'Sampled frame windows do not establish complete motion, visual fidelity or successful reconstruction.',
    ],
  };
}

export function parseSceneArgs(argv) {
  const a = {};
  for (let i = 0; i < argv.length; i += 2) {
    const k = argv[i],
      v = argv[i + 1];
    if (
      ![
        '--url',
        '--selector',
        '--out',
        '--scrolls',
        '--executable',
        '--initial-wait-ms',
        '--settle-ms',
        '--sample-ms',
        '--viewport',
        '--dpr',
      ].includes(k) ||
      v === undefined ||
      k in a
    )
      throw Error('Expected unique --option value');
    a[k] = v;
  }
  if (!a['--url'] || !/^https?:$/.test(new URL(a['--url']).protocol) || !a['--selector'] || !a['--out'])
    throw Error('Use --url HTTP_URL --selector CSS --out NEW_DIR');
  const url = new URL(a['--url']);
  if (url.username || url.password) throw Error('Do not include URL credentials');
  const initialWaitMs = Number(a['--initial-wait-ms'] ?? 6000);
  if (!Number.isSafeInteger(initialWaitMs) || initialWaitMs < 0 || initialWaitMs > 20000)
    throw Error('Invalid initial wait');
  if (Object.values(a).some((v) => !v.trim()) || a['--scrolls']?.split(',').some((v) => !v.trim()))
    throw Error('Expected a nonempty value');
  const viewport = (a['--viewport'] || '1440x900').split('x').map(Number),
    deviceScaleFactor = Number(a['--dpr'] ?? 1);
  if (
    viewport.length !== 2 ||
    viewport.some((n, i) => !Number.isInteger(n) || n < 300 || n > (i ? 2160 : 3840)) ||
    !Number.isFinite(deviceScaleFactor) ||
    deviceScaleFactor < 0.5 ||
    deviceScaleFactor > 3
  )
    throw Error('Invalid viewport or DPR');
  const scrolls = (a['--scrolls'] || '1400,2300,5000').split(',').map(Number),
    settleMs = Number(a['--settle-ms'] ?? 700),
    sampleMs = Number(a['--sample-ms'] ?? 450);
  if (
    !scrolls.length ||
    scrolls.length > 8 ||
    scrolls.some((x) => !Number.isFinite(x) || x < 0 || x > 100000) ||
    !Number.isSafeInteger(settleMs) ||
    settleMs < 0 ||
    settleMs > 5000 ||
    !Number.isSafeInteger(sampleMs) ||
    sampleMs < 100 ||
    sampleMs > 2000
  )
    throw Error('Invalid bounded phase configuration');
  return {
    url: a['--url'],
    selector: a['--selector'],
    out: a['--out'],
    scrolls,
    initialWaitMs,
    settleMs,
    sampleMs,
    viewport: { width: viewport[0], height: viewport[1] },
    deviceScaleFactor,
    executable: a['--executable'],
  };
}

export const sceneLimits = {
  maxContexts: 8,
  maxPrograms: 64,
  maxUniforms: 256,
  maxBuffers: 8192,
  maxDrawSamples: 4000,
  maxMatrices: 4000,
  maxSampleFrames: 2,
};

export async function traceScene(options) {
  if (fs.existsSync(options.out)) throw Error('Choose a new output directory');
  const limits = sceneLimits;
  const { chromium, playwrightVersion } = loadMotionRuntime();
  const browser = await chromium.launch({
    executablePath: options.executable || process.env.UI_CLONE_CHROMIUM_PATH,
  });
  try {
    const page = await browser.newPage({
      viewport: options.viewport || { width: 1440, height: 900 },
      deviceScaleFactor: options.deviceScaleFactor ?? 1,
    });
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message.slice(0, 200)));
    await page.addInitScript(installSceneTrace, limits);
    const response = await page.goto(options.url, { waitUntil: 'domcontentloaded', timeout: 40000 });
    if (!response.ok()) throw Error('Navigation failed ' + response.status());
    const timing = {
      initialWaitMs: options.initialWaitMs ?? 6000,
      settleMs: options.settleMs,
      sampleMs: options.sampleMs,
    };
    await page.waitForTimeout(timing.initialWaitMs);
    const phases = [];
    const sequence = [...options.scrolls, ...options.scrolls.slice().reverse()];
    for (let i = 0; i < sequence.length; i++) {
      const y = sequence[i],
        label = i >= options.scrolls.length ? 'return-' + y : 'scroll-' + y;
      await page.evaluate((y) => (() => window.scrollTo({ top: y, behavior: 'instant' }))(), y);
      await page.waitForTimeout(options.settleMs);
      await page.evaluate(({ selector, label }) => (() => window.__sceneTrace.start(selector, label))(), {
        selector: options.selector,
        label,
      });
      await page.waitForTimeout(options.sampleMs);
      const phase = await page.evaluate(() => (() => window.__sceneTrace.stop())());
      phase.requestedScroll = y;
      phases.push(phase);
    }
    const report = {
      schemaVersion: 1,
      status: 'OBSERVATION_ONLY',
      acceptanceEligible: false,
      timing,
      url: options.url,
      selector: options.selector,
      createdAt: new Date().toISOString(),
      observerSha256: crypto
        .createHash('sha256')
        .update(fs.readFileSync(fileURLToPath(import.meta.url)))
        .digest('hex'),
      playwrightVersion,
      viewport: {
        ...(options.viewport || { width: 1440, height: 900 }),
        deviceScaleFactor: options.deviceScaleFactor ?? 1,
      },
      limits,
      errors,
      phases,
      summary: phases.map(summarizePhase),
    };
    fs.mkdirSync(options.out, { recursive: true });
    fs.writeFileSync(path.join(options.out, 'scene-trace.json'), JSON.stringify(report, null, 2) + '\n', {
      flag: 'wx',
    });
    fs.writeFileSync(
      path.join(options.out, 'summary.json'),
      JSON.stringify(
        {
          status: report.status,
          acceptanceEligible: false,
          timing,
          limits,
          errors,
          phases: report.summary,
        },
        null,
        2,
      ) + '\n',
      { flag: 'wx' },
    );
    console.log(
      JSON.stringify({
        status: report.status,
        phases: report.summary.map((p) => ({
          label: p.label,
          actualScroll: p.actualScroll,
          draws: p.nativeDrawCount,
          samples: p.sampledDrawCount,
          matrices: p.matrixSummary.length,
        })),
      }),
    );
    return report;
  } finally {
    await browser.close();
  }
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    await traceScene(parseSceneArgs(process.argv.slice(2)));
  } catch (error) {
    console.error(error.message);
    process.exitCode = 2;
  }
}
