#!/usr/bin/env node
/** Recover a bounded single-pass WebGL renderer from observed native submissions. */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { loadMotionRuntime } from './motion-runtime.mjs';

export function installWebglCapture(options) {
  return (() => {
    const records = [],
      tracked = new WeakMap();
    window.__webglRebuild = {
      records,
      finish(selector) {
        const nodes = document.querySelectorAll(selector);
        if (nodes.length !== 1) throw Error('Expected one canvas for selector');
        const record = tracked.get(nodes[0]);
        if (!record) throw Error('No observed WebGL context for selector');
        record.done = true;
        record.canvas = {
          width: nodes[0].width,
          height: nodes[0].height,
          rect: nodes[0].getBoundingClientRect().toJSON(),
          selector,
        };
        return record;
      },
    };
    const context = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (kind, ...args) {
      const gl = Reflect.apply(context, this, [kind, ...args]);
      if (!gl || !['webgl', 'experimental-webgl', 'webgl2'].includes(kind) || tracked.has(this)) return gl;
      const r = {
        kind,
        attributes: gl.getContextAttributes(),
        commands: [],
        samples: [],
        issues: [],
        assets: [],
        uniformNames: {},
        done: false,
        truncated: false,
        startMs: options.startMs,
        endMs: options.endMs,
      };
      records.push(r);
      tracked.set(this, r);
      const objects = new WeakMap(),
        programs = new WeakMap(),
        uniforms = new Map(),
        lastState = new Map();
      let id = 0,
        currentProgram = null,
        sampled = false,
        bytes = 0;
      const issue = (text) => {
        if (!r.issues.includes(text)) r.issues.push(text);
      };
      function encode(v) {
        if (v === null || typeof v === 'boolean' || typeof v === 'string') return v;
        if (typeof v === 'number') {
          if (!Number.isFinite(v)) {
            issue('Nonfinite argument');
            return null;
          }
          return v;
        }
        if (objects.has(v)) return { ref: objects.get(v) };
        if (ArrayBuffer.isView(v)) {
          bytes += v.byteLength;
          if (bytes > options.maxBytes) {
            r.truncated = true;
            issue('Data byte limit reached');
            return null;
          }
          return {
            typed: v.constructor.name,
            bytes: Array.from(new Uint8Array(v.buffer, v.byteOffset, v.byteLength)),
          };
        }
        if (v instanceof ArrayBuffer) return encode(new Uint8Array(v));
        if (Array.isArray(v)) return v.map(encode);
        if (v instanceof HTMLImageElement) {
          const url = v.currentSrc || v.src;
          if (!/^https?:/.test(url)) {
            issue('Unsupported image URL');
            return null;
          }
          let asset = r.assets.find((a) => a.url === url);
          if (!asset) {
            asset = { id: r.assets.length, url, width: v.naturalWidth, height: v.naturalHeight };
            r.assets.push(asset);
          }
          if (!v.complete || !v.naturalWidth) issue('Texture image incomplete');
          return { asset: asset.id };
        }
        issue('Unsupported argument ' + (v?.constructor?.name || typeof v));
        return null;
      }
      const setters = new Set([
        'activeTexture',
        'attachShader',
        'bindAttribLocation',
        'bindBuffer',
        'bindTexture',
        'blendColor',
        'blendEquation',
        'blendEquationSeparate',
        'blendFunc',
        'blendFuncSeparate',
        'bufferData',
        'bufferSubData',
        'clear',
        'clearColor',
        'clearDepth',
        'clearStencil',
        'colorMask',
        'compileShader',
        'cullFace',
        'depthFunc',
        'depthMask',
        'depthRange',
        'detachShader',
        'disable',
        'disableVertexAttribArray',
        'enable',
        'enableVertexAttribArray',
        'frontFace',
        'generateMipmap',
        'hint',
        'lineWidth',
        'linkProgram',
        'pixelStorei',
        'polygonOffset',
        'scissor',
        'shaderSource',
        'stencilFunc',
        'stencilFuncSeparate',
        'stencilMask',
        'stencilMaskSeparate',
        'stencilOp',
        'stencilOpSeparate',
        'texImage2D',
        'texSubImage2D',
        'texParameterf',
        'texParameteri',
        'useProgram',
        'validateProgram',
        'vertexAttrib1f',
        'vertexAttrib2f',
        'vertexAttrib3f',
        'vertexAttrib4f',
        'vertexAttribPointer',
        'viewport',
        'bindVertexArray',
        'vertexAttribDivisor',
      ]);
      const creators = new Set([
        'createProgram',
        'createShader',
        'createBuffer',
        'createTexture',
        'createVertexArray',
      ]);
      const forbidden = new Set([
        'bindFramebuffer',
        'framebufferTexture2D',
        'framebufferRenderbuffer',
        'copyTexImage2D',
        'copyTexSubImage2D',
        'readPixels',
        'drawBuffers',
        'blitFramebuffer',
        'transformFeedbackVaryings',
        'beginTransformFeedback',
        'bindTransformFeedback',
        'drawArraysInstanced',
        'drawElementsInstanced',
        'compressedTexImage2D',
        'compressedTexSubImage2D',
        'texImage3D',
        'texStorage2D',
        'texStorage3D',
        'bindSampler',
        'bindBufferBase',
        'bindBufferRange',
        'uniformBlockBinding',
      ]);
      const prototypes = [];
      for (let p = Object.getPrototypeOf(gl); p && p !== Object.prototype; p = Object.getPrototypeOf(p))
        prototypes.push(p);
      for (const name of new Set(prototypes.flatMap((p) => Object.getOwnPropertyNames(p)))) {
        let original;
        try {
          original = gl[name];
        } catch {
          continue;
        }
        if (typeof original !== 'function') continue;
        gl[name] = function (...values) {
          if (r.done) return Reflect.apply(original, this, values);
          const result = Reflect.apply(original, this, values);
          const at = performance.now();
          if (at >= options.endMs) r.done = true;
          if (r.commands.length >= options.maxCommands) {
            r.truncated = true;
            issue('Command limit reached');
            return result;
          }
          if (creators.has(name)) {
            if (!result) {
              issue('Native resource creation failed');
              return result;
            }
            const ref = ++id;
            objects.set(result, ref);
            r.commands.push({ method: name, args: values.map(encode), result: ref });
            return result;
          }
          if (name === 'getUniformLocation') {
            if (result) {
              const ref = ++id;
              objects.set(result, ref);
              programs.set(result, values[0]);
              r.uniformNames[ref] = values[1];
              r.commands.push({ method: name, args: values.map(encode), result: ref });
            }
            return result;
          }
          if (name === 'getAttribLocation') {
            r.commands.push({ method: name, args: values.map(encode), numericResult: result });
            return result;
          }
          if (name === 'getExtension' && result) {
            for (const k of Object.getOwnPropertyNames(Object.getPrototypeOf(result) || {})) {
              if (typeof result[k] !== 'function') continue;
              const fn = result[k];
              try {
                result[k] = function (...a) {
                  issue('Extension method ' + k);
                  return Reflect.apply(fn, this, a);
                };
              } catch {
                issue('Unobservable extension methods');
              }
            }
            r.commands.push({ method: name, args: values.map(encode) });
            return result;
          }
          if (name.startsWith('uniform') && name !== 'uniformBlockBinding') {
            const loc = values[0];
            if (loc == null) return result;
            if (!objects.has(loc)) {
              issue('Unobserved uniform location');
              return result;
            }
            uniforms.set(objects.get(loc), {
              method: name,
              args: values.map(encode),
              program: objects.get(programs.get(loc)),
            });
            return result;
          }
          if (name === 'drawArrays' || name === 'drawElements') {
            if (at >= options.startMs && at < options.endMs) {
              sampled = true;
              if (r.samples.length >= options.maxSamples) {
                r.truncated = true;
                issue('Draw sample limit reached');
                return result;
              }
              r.samples.push({
                atMs: at,
                scrollY,
                program: objects.get(currentProgram),
                method: name,
                args: values.map(encode),
                uniforms: [...uniforms.values()].filter((u) => u.program === objects.get(currentProgram)),
                canvasWidth: this.canvas.width,
                canvasHeight: this.canvas.height,
              });
            }
            return result;
          }
          if (forbidden.has(name) && !(name === 'bindFramebuffer' && values[1] == null))
            issue('Unsupported rendering operation ' + name);
          if (setters.has(name)) {
            if (name === 'useProgram') currentProgram = values[0];
            const encoded = values.map(encode),
              serialized = JSON.stringify(encoded);
            if (sampled && lastState.get(name) !== serialized)
              issue('State mutation during sampled motion ' + name);
            lastState.set(name, serialized);
            if (!sampled) r.commands.push({ method: name, args: encoded });
          }
          if (
            !setters.has(name) &&
            !forbidden.has(name) &&
            /^(create|delete|bind|draw|clear|copy|tex|framebuffer|renderbuffer|vertexAttrib|transformFeedback|begin|end|pause|resume|fence|wait|clientWait)/.test(
              name,
            )
          )
            issue('Unsupported state operation ' + name);
          return result;
        };
      }
      this.addEventListener('webglcontextlost', () => issue('Context lost'), { once: true });
      return gl;
    };
  })();
}

// Float vector/matrix calls carry numeric data separately from upload metadata.
// Keep transpose and WebGL2 source offsets fixed rather than fitting them as motion.
function floatUniformPayload(call) {
  const argument = /^uniform[1-4]fv$/.test(call.method)
    ? 1
    : /^uniformMatrix[234](?:x[234])?fv$/.test(call.method)
      ? 2
      : null;
  if (argument === null) return null;
  const payload = call.args[argument];
  let values;
  if (Array.isArray(payload)) values = payload;
  else if (
    payload?.typed === 'Float32Array' &&
    Array.isArray(payload.bytes) &&
    payload.bytes.length % 4 === 0 &&
    payload.bytes.every((v) => Number.isInteger(v) && v >= 0 && v <= 255)
  )
    values = Array.from(new Float32Array(Uint8Array.from(payload.bytes).buffer));
  else throw Error('Unsupported float uniform payload');
  if (!values.length || !values.every((v) => typeof v === 'number' && Number.isFinite(v)))
    throw Error('Invalid float uniform values');
  return {
    argument,
    values,
    shape: JSON.stringify({
      type: Array.isArray(payload) ? 'array' : payload.typed,
      length: values.length,
      metadata: call.args.filter((_, i) => i !== argument),
    }),
  };
}

export function analyzeCapture(record) {
  const issues = [...(record.issues || [])],
    samples = record.samples || [];
  if (record.truncated) issues.push('Capture truncated');
  if (samples.length < 3) issues.push('At least three draw samples required');
  const programs = new Set(samples.map((s) => s.program));
  if (programs.size !== 1 || programs.has(undefined)) issues.push('One observed drawing program required');
  const methods = new Set(samples.map((s) => JSON.stringify([s.method, s.args])));
  if (methods.size !== 1) issues.push('Draw geometry changed');
  const sizes = new Set(samples.map((s) => JSON.stringify([s.canvasWidth, s.canvasHeight])));
  if (sizes.size !== 1) issues.push('Drawing buffer resized during samples');
  if (samples.some((s, i) => i && s.atMs - samples[i - 1].atMs < 1))
    issues.push('Multiple draws within one rendering interval');
  if (samples.some((s) => s.uniforms.length !== samples[0]?.uniforms.length))
    issues.push('Uniform set changed during samples');
  if ((record.commands || []).some((c) => c.method === 'enable' && [3042, 2929, 2960].includes(c.args[0])))
    issues.push('Blend, depth or stencil accumulation is unsupported');
  const tracks = [];
  const first = samples[0],
    last = samples.at(-1);
  if (first && last) {
    for (const u of first.uniforms) {
      const location = u.args[0]?.ref;
      const rows = samples.map((s) => s.uniforms.find((x) => x.args[0]?.ref === location));
      if (
        rows.some(
          (x) =>
            !x ||
            x.method !== u.method ||
            JSON.stringify(x.args.slice(1).map((a) => typeof a)) !==
              JSON.stringify(u.args.slice(1).map((a) => typeof a)),
        )
      ) {
        issues.push('Inconsistent uniform track ' + location);
        continue;
      }
      let payloads;
      try {
        payloads = rows.map(floatUniformPayload);
      } catch (error) {
        issues.push(error.message + ' ' + location);
        continue;
      }
      const payload = payloads[0];
      if (payload && payloads.some((p) => !p || p.shape !== payload.shape)) {
        issues.push('Inconsistent uniform payload or upload metadata ' + location);
        continue;
      }
      const numbers = payload ? payloads.map((p) => p.values) : rows.map((x) => x.args.slice(1));
      if (numbers.some((a) => a.some((x) => typeof x !== 'number'))) {
        if (new Set(rows.map((x) => JSON.stringify(x.args))).size > 1)
          issues.push('Dynamic typed uniform unsupported ' + location);
        tracks.push({ location, name: record.uniformNames[location], mode: 'constant', call: u });
        continue;
      }
      const components = [];
      for (let component = 0; component < numbers[0].length; component++) {
        const xs = samples.map((s) => (s.atMs - first.atMs) / 1000),
          ys = numbers.map((a) => a[component]);
        const meanX = xs.reduce((a, b) => a + b, 0) / xs.length,
          meanY = ys.reduce((a, b) => a + b, 0) / ys.length;
        const variance = xs.reduce((a, b) => a + (b - meanX) ** 2, 0);
        const slope = variance
          ? xs.reduce((a, b, i) => a + (b - meanX) * (ys[i] - meanY), 0) / variance
          : 0;
        const intercept = meanY - slope * meanX,
          residual = Math.max(...ys.map((y, i) => Math.abs(y - intercept - slope * xs[i])));
        const constant = Math.max(...ys) - Math.min(...ys) <= 1e-7;
        const affine = !constant && xs.at(-1) >= 0.2 && residual <= Math.max(1e-5, Math.abs(slope) * 0.002);
        components.push({
          mode: constant ? 'constant' : affine ? 'affine' : 'sampled',
          intercept: constant ? ys[0] : intercept,
          slope: constant ? 0 : slope,
          residual,
          values: ys,
        });
      }
      tracks.push({
        location,
        name: record.uniformNames[location],
        mode: components.every((c) => c.mode === 'constant')
          ? 'constant'
          : components.every((c) => c.mode !== 'sampled')
            ? 'affine'
            : 'sampled',
        call: u,
        ...(payload ? { payloadArgument: payload.argument } : {}),
        components,
      });
    }
  }
  return {
    schemaVersion: 1,
    scope: 'observed single-pass WebGL reconstruction',
    rebuildEligible: issues.length === 0,
    acceptanceEligible: false,
    wholeCloneCertified: false,
    issues: [...new Set(issues)],
    sampleCount: samples.length,
    firstSampleMs: first?.atMs,
    lastSampleMs: last?.atMs,
    tracks,
    limitations: [
      'Observed submissions and affine fits do not prove the original control logic.',
      'Pointer, wheel, scroll, resize and offscreen behavior require separate captures.',
      'Wall-clock startup and native animation phase are not synchronized by this module.',
    ],
  };
}

export function rendererSource() {
  return fs.readFileSync(new URL('./webgl-renderer.mjs', import.meta.url), 'utf8');
}

export async function captureWebgl(options) {
  const out = path.resolve(options.out);
  if (fs.existsSync(out)) throw Error('Choose a new output directory');
  const { chromium } = loadMotionRuntime();
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.mkdirSync(out);
  const executablePath = options.executable || process.env.UI_CLONE_CHROMIUM_PATH;
  const browser = await chromium.launch(
    executablePath ? { executablePath } : { channel: process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome' },
  );
  const receipt = {
    rendererSha256: crypto.createHash('sha256').update(rendererSource()).digest('hex'),
    url: options.url,
    selector: options.selector,
    createdAt: new Date().toISOString(),
    viewport: { width: 1440, height: 900, deviceScaleFactor: 1 },
    observerSha256: crypto
      .createHash('sha256')
      .update(fs.readFileSync(fileURLToPath(import.meta.url)))
      .digest('hex'),
    issues: [],
  };
  try {
    const p = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
    p.on('pageerror', (e) => receipt.issues.push(e.message.slice(0, 240)));
    const imageResponses = new Map();
    // Retain response handles only. Read bytes for the selected canvas textures.
    p.on('response', (response) => {
      if (response.request().resourceType() !== 'image' || !response.ok()) return;
      const url = response.url();
      imageResponses.set(url, imageResponses.has(url) ? null : response);
    });
    const startMs = options.settleMs,
      endMs = startMs + options.durationMs;
    await p.addInitScript(installWebglCapture, {
      startMs,
      endMs,
      maxCommands: 20000,
      maxBytes: 20 * 1024 * 1024,
      maxSamples: 600,
    });
    const response = await p.goto(options.url, { waitUntil: 'domcontentloaded', timeout: 40000 });
    if (!response.ok()) throw Error('Navigation failed ' + response.status());
    await p.waitForFunction((t) => (() => performance.now() >= t)(), endMs + 100, {
      timeout: endMs + 15000,
    });
    const record = await p.evaluate(
      (selector) => (() => window.__webglRebuild.finish(selector))(),
      options.selector,
    );
    const analysis = analyzeCapture(record);
    if (!Array.isArray(record.assets) || record.assets.length > 64)
      throw Error('Invalid texture inventory');
    const decoder = await browser.newPage();
    let totalBytes = 0;
    const supported = new Map([
      ['image/png', 'png'],
      ['image/jpeg', 'jpg'],
      ['image/webp', 'webp'],
      ['image/avif', 'avif'],
    ]);
    for (const [index, asset] of record.assets.entries()) {
      if (asset.id !== index) throw Error('Invalid texture identity');
      const observed = imageResponses.get(asset.url);
      if (!observed) throw Error('Original texture response missing or ambiguous');
      const contentType = observed.headers()['content-type']?.split(';')[0].trim().toLowerCase();
      const extension = supported.get(contentType);
      if (!extension) throw Error('Unsupported texture format');
      const bytes = await observed.body();
      totalBytes += bytes.length;
      if (bytes.length > 12 * 1024 * 1024 || totalBytes > 64 * 1024 * 1024)
        throw Error('Texture byte limit exceeded');
      asset.responseProvenance = {
        source: 'original-page-image-response',
        status: observed.status(),
        contentType,
      };
      // Density descriptors can change naturalWidth. Decode the exact recorded bytes
      // in an isolated page so a second network response cannot change dimensions.
      const dimensions = await decoder.evaluate(
        async (src) =>
          (async () => {
            const image = new Image();
            image.src = src;
            await image.decode();
            return { decodedWidth: image.naturalWidth, decodedHeight: image.naturalHeight };
          })(),
        'data:' + contentType + ';base64,' + bytes.toString('base64'),
      );
      Object.assign(asset, dimensions);
      asset.file = 'asset-' + index + '.' + extension;
      asset.sha256 = crypto.createHash('sha256').update(bytes).digest('hex');
      asset.byteLength = bytes.length;
      fs.writeFileSync(path.join(out, asset.file), bytes, { flag: 'wx' });
    }
    await decoder.close();
    if (receipt.issues.length) analysis.issues.push('Original page errors were observed');
    if (analysis.issues.length) analysis.rebuildEligible = false;
    fs.writeFileSync(
      path.join(out, 'capture.json'),
      JSON.stringify({ receipt, record, analysis }, null, 2) + '\n',
      { flag: 'wx' },
    );
    fs.writeFileSync(path.join(out, 'renderer.mjs'), rendererSource(), { flag: 'wx' });
    fs.writeFileSync(
      path.join(out, 'index.html'),
      '<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><title>Recovered WebGL surface</title><style>html,body{margin:0}canvas{width:100vw;height:100vh;display:block}</style><canvas></canvas><script type="module">import {mountWebgl} from "./renderer.mjs";window.renderer=await mountWebgl(document.querySelector("canvas"));<\/script>',
      { flag: 'wx' },
    );
    console.log(
      JSON.stringify({
        rebuildEligible: analysis.rebuildEligible,
        samples: analysis.sampleCount,
        issues: analysis.issues,
        assets: record.assets.length,
      }),
    );
    return { receipt, record, analysis };
  } finally {
    await browser.close();
  }
}

export function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i += 2) {
    const key = argv[i],
      value = argv[i + 1];
    if (
      !['--url', '--selector', '--out', '--settle-ms', '--duration-ms', '--executable'].includes(key) ||
      !value ||
      value.startsWith('--') ||
      key in args
    )
      throw Error('Expected unique --option value');
    args[key] = value;
  }
  if (
    !args['--url'] ||
    !/^https?:$/.test(new URL(args['--url']).protocol) ||
    !args['--selector'] ||
    !args['--out']
  )
    throw Error('Use --url HTTP_URL --selector CSS --out NEW_DIR');
  const url = new URL(args['--url']);
  if (url.username || url.password) throw Error('Expected an HTTP(S) URL without credentials');
  const settleMs = Number(args['--settle-ms'] ?? 6000),
    durationMs = Number(args['--duration-ms'] ?? 1500);
  if (
    !Number.isFinite(settleMs) ||
    settleMs < 0 ||
    settleMs > 30000 ||
    !Number.isFinite(durationMs) ||
    durationMs < 300 ||
    durationMs > 5000
  )
    throw Error('Invalid capture interval');
  return {
    url: args['--url'],
    selector: args['--selector'],
    out: args['--out'],
    settleMs,
    durationMs,
    executable: args['--executable'],
  };
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const capture = await captureWebgl(parseArgs(process.argv.slice(2)));
    if (!capture.analysis.rebuildEligible) process.exitCode = 2;
  } catch (error) {
    console.error(error.message);
    process.exitCode = 2;
  }
}
