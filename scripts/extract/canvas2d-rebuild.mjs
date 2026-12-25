// Install before application code in a fresh browser context. A read returns
// drawing instructions for one measured state, never a bitmap or page code.
export function installCanvas2DProbe({ recordProgress = false, verifyClearEdges = false } = {}) {
  const proto = globalThis.CanvasRenderingContext2D?.prototype;
  if (!proto || globalThis.__ucsCanvas2D) throw Error('Canvas 2D probe unavailable');
  const records = new WeakMap();
  const gradients = new WeakMap();
  for (const [kind, method] of Object.entries({linear:'createLinearGradient', radial:'createRadialGradient', conic:'createConicGradient'})) {
    const original = proto[method];
    if (!original) continue;
    proto[method] = function (...args) {
      const gradient = Reflect.apply(original, this, args);
      const {a,b,c,d,e,f} = this.getTransform();
      gradients.set(gradient, {kind, args, matrix:[a,b,c,d,e,f], stops:[],
        invalid:!args.every(Number.isFinite)});
      return gradient;
    };
  }
  const gradientProto = globalThis.CanvasGradient?.prototype;
  if (gradientProto) {
    const original = gradientProto.addColorStop;
    gradientProto.addColorStop = function (...args) {
      const result = Reflect.apply(original, this, args);
      const data = gradients.get(this);
      if (data) {
        if (args.length < 2 || !Number.isFinite(args[0]) || typeof args[1] !== 'string' ||
            args[1].length > 512 || data.stops.length >= 256) data.invalid = true;
        else data.stops.push(args.slice(0,2));
      }
      return result;
    };
  }
  const stateKeys = ['globalAlpha', 'globalCompositeOperation', 'lineWidth', 'lineCap',
    'lineJoin', 'miterLimit', 'lineDashOffset', 'shadowBlur', 'shadowColor', 'shadowOffsetX',
    'shadowOffsetY', 'imageSmoothingEnabled', 'imageSmoothingQuality'];
  const textKeys = ['font', 'direction', 'textAlign', 'textBaseline', 'fontKerning',
    'fontStretch', 'fontVariantCaps', 'letterSpacing', 'wordSpacing', 'textRendering'];
  const paths = ['beginPath', 'closePath', 'moveTo', 'lineTo', 'bezierCurveTo',
    'quadraticCurveTo', 'arc', 'arcTo', 'ellipse', 'rect'];
  const paints = ['fill', 'stroke', 'fillRect', 'strokeRect', 'fillText', 'strokeText', 'drawImage'];
  const unsupported = ['clip', 'putImageData', 'roundRect', 'drawFocusIfNeeded'];
  function clear(row) {
    row.ops = [];
    row.error = null;
    row.layers = [];
    row.inputs = new WeakMap();
    row.layerPixels = 0;
    row.layerOps = 0;
    row.patterns = [];
    row.patternIndex = new Map();
    row.argBytes = 0;
    row.paintBytes = 0;
    row.progress = [];
    row.progressClipped = false;
    row.version = (row.version || 0) + 1;
  }
  function state(canvas) {
    let row = records.get(canvas);
    if (!row) {
      row = {};
      clear(row);
      // Setting either dimension clears the context even at the same size.
      // Drain synchronous attribute writes before a following draw or read.
      row.observer = new MutationObserver(() => clear(row));
      row.observer.observe(canvas, { attributes: true, attributeFilter: ['width', 'height'] });
      records.set(canvas, row);
    }
    if (row.observer.takeRecords().length) clear(row);
    return row;
  }
  function read(canvas, layer = false) {
    const fail = reason => ({ supported: false, reason });
    if (!records.has(canvas)) return fail('no observed 2D drawing');
    const row = state(canvas);
    if (row.error) return fail(row.error);
    if (layer && row.layers.length) return fail('nested canvas');
    if (!row.patterns.length) return fail('no paint calls');
    const ctx = canvas.getContext('2d');
    const attrs = ctx?.getContextAttributes();
    if (!attrs || attrs.colorSpace !== 'srgb' || ctx.isContextLost()) return fail('unsupported or lost context');
    if (!canvas.width || !canvas.height || canvas.width > 8192 || canvas.height > 8192 ||
        canvas.width * canvas.height > 16777216) return fail('canvas dimensions');
    return { supported: true, width: canvas.width, height: canvas.height, alpha: attrs.alpha,
      willReadFrequently: attrs.willReadFrequently,
      ...(!layer && recordProgress ? { progress: structuredClone(row.progress), progressClipped: row.progressClipped } : {}),
      ...structuredClone({
        ops: row.ops, patterns: row.patterns, layers: row.layers,
      }) };
  }
  function clearsSurface(ctx, matrix, args) {
    const {a,b,c,d,e,f} = matrix;
    if (b || c || e || f || a <= 0 || d <= 0 || args[0] !== 0 || args[1] !== 0 ||
        !Number.isFinite(args[2]) || !Number.isFinite(args[3])) return false;
    const {width, height} = ctx.canvas;
    const x = a * args[2], y = d * args[3];
    if (a === 1 && d === 1 && x === width && y === height) return true;
    // CSS dimensions can round to a backing store one pixel wider or taller.
    // Rounding a clear up unconditionally loses real edge pixels. Read only
    // the uncertain strips after the native clear, in diagnostic visits.
    if (!verifyClearEdges || Math.abs(x - width) >= 1 || Math.abs(y - height) >= 1 ||
        !width || !height || width > 8192 || height > 8192 || !ctx.getContextAttributes().alpha)
      return false;
    const transparent = (x,y,w,h) => {
      const data = ctx.getImageData(x,y,w,h).data;
      for (let i = 3; i < data.length; i += 4) if (data[i]) return false;
      return true;
    };
    return transparent(width-1,0,1,height) && transparent(0,height-1,width,1);
  }
  function record(ctx, row, name, args) {
    row.version++;
    if (name === 'reset') { clear(row); return; }
    if (row.error) return;
    if (unsupported.includes(name)) { row.error = name; return; }
    const transform = ctx.getTransform();
    const { a, b, c, d, e, f } = transform;
    if (name === 'clearRect' && clearsSurface(ctx, transform, args)) {
      // Clearing the bitmap leaves the current path in place.
      const start = row.ops.findLastIndex(op => op.name === 'beginPath');
      const path = row.ops.slice(Math.max(0, start)).filter(op => paths.includes(op.name));
      clear(row);
      row.ops = path;
      return;
    }
    if (name === 'beginPath') {
      while (row.ops.length && paths.includes(row.ops.at(-1).name)) row.ops.pop();
    }
    if (row.ops.length >= 49152) { row.error = 'operation limit'; return; }
    const op = { name, args, matrix: [a, b, c, d, e, f] };
    if (name === 'drawImage') {
      const input = args.shift();
      if (input instanceof HTMLCanvasElement && input !== ctx.canvas) {
        const source = state(input);
        const version = source.version;
        const cached = row.inputs.get(input);
        if (cached?.version === version) op.layer = cached.index;
        else {
          row.layerPixels += input.width * input.height;
          row.layerOps += source.ops.length;
          if (row.layers.length >= 192 || row.layerPixels > 4194304 || row.layerOps > 49152) {
            row.error = 'layer budget'; return;
          }
          const layer = read(input, true);
          if (!layer.supported) { row.error = 'canvas input: ' + layer.reason; return; }
          op.layer = row.layers.push(layer) - 1;
          row.inputs.set(input, { version, index: op.layer });
        }
      } else if (input instanceof HTMLImageElement && input.complete && input.naturalWidth &&
                 /^https?:\/\//.test(input.currentSrc) && input.currentSrc.length <= 4096) {
        op.asset = { url: input.currentSrc, width: input.naturalWidth, height: input.naturalHeight };
      } else { row.error = 'unsupported drawImage source'; return; }
    }
    const isText = name.endsWith('Text');
    if (args.length > 8 || !args.every((v, i) => Number.isFinite(v) || typeof v === 'boolean'
        || v === 'evenodd' || v === 'nonzero' || (isText && i === 0 && typeof v === 'string' && v.length <= 2048))) {
      row.error = 'unsupported arguments for ' + name;
      return;
    }
    if (paints.includes(name)) {
      const keys = [...stateKeys];
      if (name !== 'drawImage') {
        const paint = name.startsWith('fill') ? 'fillStyle' : 'strokeStyle';
        if (typeof ctx[paint] !== 'string' && !gradients.has(ctx[paint])) {
          row.error = 'gradient or pattern'; return;
        }
        keys.push(paint);
      }
      if (isText) keys.push(...textKeys);
      if ((ctx.filter && ctx.filter !== 'none') || ctx.getLineDash().length > 64) {
        row.error = 'unsupported filter or dash';
        return;
      }
      op.style = Object.fromEntries(keys.map(k => [k, ctx[k]]));
      for (const paint of ['fillStyle','strokeStyle']) {
        if (!(paint in op.style) || typeof op.style[paint] === 'string') continue;
        const data = gradients.get(op.style[paint]);
        if (!data || data.invalid) { row.error = 'unsupported gradient'; return; }
        // Color stops remain mutable after assignment. Each paint owns its
        // observed value, including duplicate offsets and their insertion order.
        op.style[paint] = structuredClone(data);
        delete op.style[paint].invalid;
      }
      if (op.style.direction === 'inherit') op.style.direction = getComputedStyle(ctx.canvas).direction;
      op.dash = ctx.getLineDash();
      // Repeated tiles and glyphs share immutable paint state. Keep every
      // coordinate and the original draw order, including overdraw.
      delete op.args;
      const key = JSON.stringify(op);
      let pattern = row.patternIndex.get(key);
      if (pattern === undefined) {
        if (row.patterns.length >= 2048) { row.error = 'paint limit'; return; }
        row.paintBytes += key.length * 2;
        if (row.paintBytes > 1048576) { row.error = 'paint budget'; return; }
        pattern = row.patterns.push(op) - 1;
        row.patternIndex.set(key, pattern);
      }
      row.argBytes += isText ? args[0].length * 2 : 0;
      if (row.argBytes > 1048576) { row.error = 'text budget'; return; }
      row.ops.push([pattern, ...args]);
      if (recordProgress && !row.progressClipped) {
        // Keep the last submitted draw in each navigation-relative time bin.
        const ms = performance.now();
        const last = row.progress.at(-1);
        if (last && Math.floor(last.ms / 16) === Math.floor(ms / 16)) row.progress.pop();
        if (row.progress.length >= 600) row.progressClipped = true;
        else row.progress.push({ ms, count: row.ops.length });
      }
      return;
    }
    row.ops.push(op);
  }
  for (const name of [...paths, ...paints, ...unsupported, 'clearRect', 'reset']) {
    const original = proto[name];
    if (!original) continue;
    proto[name] = function (...args) {
      const result = Reflect.apply(original, this, args);
      let row;
      try {
        row = state(this.canvas);
        record(this, row, name, args);
      } catch {
        if (row) row.error = 'unreadable drawing';
      }
      return result;
    };
  }
  globalThis.__ucsCanvas2D = canvas => read(canvas);
}

const sizes = { beginPath: 0, closePath: 0, moveTo: 2, lineTo: 2, bezierCurveTo: 6,
  quadraticCurveTo: 4, arc: 5, arcTo: 5, ellipse: 7, rect: 4, fill: 0, stroke: 0,
  fillRect: 4, strokeRect: 4, clearRect: 4, fillText: 3, strokeText: 3, drawImage: 2 };
const numeric = ['globalAlpha', 'lineWidth', 'miterLimit', 'lineDashOffset', 'shadowBlur', 'shadowOffsetX', 'shadowOffsetY'];
const strings = ['globalCompositeOperation', 'lineCap', 'lineJoin', 'shadowColor', 'imageSmoothingQuality'];
const textKeys = ['font', 'direction', 'textAlign', 'textBaseline', 'fontKerning',
  'fontStretch', 'fontVariantCaps', 'letterSpacing', 'wordSpacing', 'textRendering'];

function checkArgs(name, args) {
  const n = sizes[name];
  const option = (name === 'arc' || name === 'ellipse') ? typeof args[n] === 'boolean'
    : name === 'fill' && ['evenodd', 'nonzero'].includes(args[n]);
  if (name === 'drawImage') return [2, 4, 8].includes(args.length) && args.every(Number.isFinite);
  if (name.endsWith('Text')) return [3, 4].includes(args.length) && typeof args[0] === 'string' &&
    args[0].length <= 2048 && args.slice(1).every(Number.isFinite);
  return (args.length === n || (args.length === n + 1 && option)) && args.slice(0, n).every(Number.isFinite)
    && (!['arc', 'ellipse'].includes(name) || args[2] >= 0) && (name !== 'ellipse' || args[3] >= 0)
    && (name !== 'arcTo' || args[4] >= 0);
}

function prepareGradient(value, ctx) {
  if (!value || typeof value !== 'object') throw Error('Invalid canvas gradient');
  const {kind,args,matrix,stops} = value;
  const sizes = {linear:4, radial:6, conic:3};
  if (typeof kind !== 'string' || !Object.hasOwn(sizes,kind) ||
      !Array.isArray(args) || args.length !== sizes[kind] ||
      !args.every(Number.isFinite) || !Array.isArray(matrix) || matrix.length !== 6 ||
      !matrix.every(Number.isFinite) || !Array.isArray(stops) || stops.length > 256 ||
      (kind === 'radial' && (args[2] < 0 || args[5] < 0)) || stops.some(stop =>
        !Array.isArray(stop) || stop.length !== 2 || !Number.isFinite(stop[0]) ||
        stop[0] < 0 || stop[0] > 1 || typeof stop[1] !== 'string' || stop[1].length > 512))
    throw Error('Invalid canvas gradient');
  // Construct on a detached context so invalid native colors or methods fail
  // before resizing, clearing or painting the destination canvas.
  const method = {linear:'createLinearGradient',radial:'createRadialGradient',conic:'createConicGradient'}[kind];
  if (!ctx || typeof ctx[method] !== 'function') throw Error('Unsupported canvas gradient');
  try {
    ctx.setTransform(...matrix);
    const gradient = ctx[method](...args);
    for (const [offset,color] of stops) gradient.addColorStop(offset,color);
    return gradient;
  } catch { throw Error('Invalid canvas gradient'); }
}

// Validate before changing the target. Asset keys are never fetched here.
// Callers supply decoded, locally verified assets keyed by the reference URL.
function prepare(pose, assets, layer = false) {
  if (pose?.supported !== true || ![pose.width, pose.height].every(v => Number.isInteger(v) && v > 0 && v <= 8192)
      || pose.width * pose.height > 16777216 || typeof pose.alpha !== 'boolean'
      || !Array.isArray(pose.ops) || !pose.ops.length || pose.ops.length > 49152
      || !Array.isArray(pose.layers) || pose.layers.length > (layer ? 0 : 192)
      || !Array.isArray(pose.patterns) || pose.patterns.length > 2048) throw Error('Missing or invalid canvas pose');
  let draws = 0, layerPixels = 0, layerOps = 0;
  const inputs = pose.layers.map(item => {
    layerOps += item?.ops?.length || 0;
    if (layerOps > 49152) throw Error('Invalid canvas layer budget');
    const render = prepare(item, assets, true);
    layerPixels += item.width * item.height;
    if (layerPixels > 4194304) throw Error('Invalid canvas layer budget');
    const surface = document.createElement('canvas');
    render(surface);
    return surface;
  });
  const gradientPaints = new WeakMap();
  let gradientContext;
  const commands = pose.ops.map(entry => {
    const packed = Array.isArray(entry);
    if (packed && (!Number.isInteger(entry[0]) || entry[0] < 0 || entry[0] >= pose.patterns.length))
      throw Error('Invalid canvas paint index');
    const op = packed ? pose.patterns[entry[0]] : entry;
    const args = packed ? entry.slice(1) : op.args;
    const { name, matrix, style, dash } = op;
    if (typeof name !== 'string' || !Object.hasOwn(sizes, name) || !Array.isArray(args) || !checkArgs(name, args)
        || !Array.isArray(matrix) || matrix.length !== 6 || !matrix.every(Number.isFinite)) throw Error('Invalid canvas operation');
    let input;
    const gradients = {};
    const keys = [];
    if (/^(fill|stroke)/.test(name) || name === 'drawImage') {
      keys.push(...strings);
      if (name !== 'drawImage') keys.push(name.startsWith('fill') ? 'fillStyle' : 'strokeStyle');
      if (name.endsWith('Text')) keys.push(...textKeys);
      if (!style || !numeric.every(k => Number.isFinite(style[k])) ||
          !keys.every(k => ((k === 'fillStyle' || k === 'strokeStyle') && typeof style[k] === 'object') ||
            (typeof style[k] === 'string' && style[k].length <= 512))
          || typeof style.imageSmoothingEnabled !== 'boolean' || !Array.isArray(dash)
          || dash.length > 64 || !dash.every(v => Number.isFinite(v) && v >= 0)) throw Error('Invalid canvas style');
      keys.push(...numeric, 'imageSmoothingEnabled');
      for (const key of ['fillStyle','strokeStyle']) {
        if (keys.includes(key) && typeof style[key] !== 'string') {
          if (!gradientPaints.has(style[key])) {
            gradientContext ??= document.createElement('canvas').getContext('2d');
            gradientPaints.set(style[key], prepareGradient(style[key], gradientContext));
          }
          gradients[key] = gradientPaints.get(style[key]);
        }
      }
      draws++;
    }
    if (name === 'drawImage') {
      if (Number.isInteger(op.layer) && !op.asset && inputs[op.layer]) {
        input = inputs[op.layer];
      } else if (op.layer === undefined && op.asset) {
        input = assets.get(op.asset.url);
        if (!(input instanceof HTMLImageElement) || !input.complete || !input.naturalWidth ||
            input.naturalWidth !== op.asset.width || input.naturalHeight !== op.asset.height) throw Error('Missing or mismatched canvas asset');
      } else throw Error('Invalid canvas layer');
    }
    return { name, args, matrix, style, dash, keys, input, gradients };
  });
  if (!draws) throw Error('No canvas paint');
  let previous = 0;
  return (canvas, end = commands.length) => {
    const ctx = canvas.getContext('2d', { alpha: pose.alpha, willReadFrequently: pose.willReadFrequently === true });
    if (!ctx || ctx.getContextAttributes().alpha !== pose.alpha) throw Error('Expected a dedicated 2D canvas');
    if (canvas.width !== pose.width || canvas.height !== pose.height) {
      canvas.width = pose.width;
      canvas.height = pose.height;
      previous = 0;
    } else if (!previous || end < previous) {
      ctx.reset();
      previous = 0;
    }
    for (let i = previous; i < end; i++) {
      const { name, args, matrix, style, dash, keys, input, gradients } = commands[i];
      ctx.setTransform(...matrix);
      if (keys.length) {
        for (const key of keys) ctx[key] = gradients[key] ?? style[key];
        ctx.setLineDash(dash);
      }
      ctx[name](...(input ? [input, ...args] : args));
    }
    previous = end;
  };
}

export function drawCanvas2DPose(canvas, pose, assets = new Map()) {
  prepare(pose, assets)(canvas);
}

// Diagnostic only. A histogram alone cannot establish a noise generator.
// Keep arbitrary pixel writes unsupported in the vector recorder.
export function measureGrain(canvas) {
  const {width, height} = canvas;
  if (!width || !height || width * height > 4194304) throw Error('Unsupported grain dimensions');
  const ctx = canvas.getContext('2d');
  if (!ctx || ctx.isContextLost()) throw Error('Expected a readable grain canvas');
  const pixels = ctx.getImageData(0,0,width,height).data;
  let colored = 0, translucent = 0, sum = 0, square = 0, across = 0, down = 0;
  const counts = new Uint32Array(256);
  for (let i = 0; i < pixels.length; i += 4) {
    const c = pixels[i];
    if (c !== pixels[i+1] || c !== pixels[i+2]) colored++;
    if (pixels[i+3] !== 255) translucent++;
    counts[c]++;
    sum += c;
    square += c*c;
    if (i % (4 * width)) across += Math.abs(c - pixels[i-4]);
    if (i >= 4 * width) down += Math.abs(c - pixels[i - 4 * width]);
  }
  const n = width * height;
  return {width, height, colored, translucent, levels:counts.filter(Boolean).length,
    mean:sum/n, variance:square/n - (sum/n)**2,
    horizontalDelta:width > 1 ? across / (n - height) : null,
    verticalDelta:height > 1 ? down / (n - width) : null};
}

// Use only for a reviewed uniform, opaque, grayscale source. Generate a
// fresh texture on a dedicated layer, leaving CSS to animate its placement.
export function drawUniformGrain(canvas, {width, height}) {
  if (![width,height].every(v => Number.isInteger(v) && v > 0 && v <= 8192) ||
      width * height > 4194304) throw Error('Unsupported grain dimensions');
  const ctx = canvas.getContext('2d');
  if (!ctx || ctx.isContextLost()) throw Error('Expected a dedicated grain canvas');
  const frame = ctx.createImageData(width,height);
  const pixels = frame.data;
  for (let i = 0; i < pixels.length; i += 4) {
    const gray = Math.floor(Math.random() * 256);
    pixels[i] = pixels[i+1] = pixels[i+2] = gray;
    pixels[i+3] = 255;
  }
  if (canvas.width !== width) canvas.width = width;
  if (canvas.height !== height) canvas.height = height;
  ctx.putImageData(frame,0,0);
}

// For cumulative drawings, compile once and submit only new calls on a
// forward seek. A backward seek resets and redraws the measured prefix.
// A full clear starts a new history; this covers only the retained interval.
export function canvas2DProgress(canvas, pose, assets = new Map()) {
  const steps = pose?.progress;
  if (pose?.progressClipped !== false || !Array.isArray(steps) || !steps.length || steps.length > 600)
    throw Error('Missing or clipped drawing progress');
  let previous = -1, count = 0;
  for (const step of steps) {
    if (!Number.isFinite(step?.ms) || step.ms < 0 || step.ms <= previous ||
        !Number.isSafeInteger(step.count) || step.count <= count || step.count > pose.ops.length)
      throw Error('Invalid drawing progress');
    previous = step.ms;
    count = step.count;
  }
  const render = prepare(pose, assets);
  return ms => {
    if (!Number.isFinite(ms)) throw Error('Invalid canvas time');
    const step = steps.findLast(s => s.ms <= ms);
    if (!step || ms > previous) return false;
    render(canvas, step.count);
    return true;
  };
}

// Run after mounting the verified local @font-face rules. Include the actual
// glyphs so a unicode-range subset needed only by the canvas gets loaded.
export async function loadCanvas2DFonts(pose, fonts = document.fonts) {
  if (!pose?.supported || !Array.isArray(pose.layers) || pose.layers.length > 192)
    throw Error('Invalid canvas font source');
  const requests = new Map();
  let count = 0;
  for (const part of [pose, ...pose.layers]) {
    if (!Array.isArray(part.ops) || (count += part.ops.length) > 98304) throw Error('Canvas font budget');
    for (const op of part.ops) {
      if (!Array.isArray(op)) continue;
      const pattern = part.patterns[op[0]];
      if (!['fillText', 'strokeText'].includes(pattern?.name)) continue;
      const font = pattern.style.font;
      if (typeof font !== 'string' || font.length > 512 || typeof op[1] !== 'string' || op[1].length > 2048)
        throw Error('Invalid text draw');
      if (!requests.has(font)) requests.set(font, new Set());
      const glyphs = requests.get(font);
      for (const glyph of op[1]) glyphs.add(glyph);
      if (requests.size > 256 || glyphs.size > 4096) throw Error('Canvas font budget');
    }
  }
  return Promise.all([...requests].map(async ([font, glyphs]) => {
    const faces = await fonts.load(font, [...glyphs].join(''));
    return { font, matchedFaces: faces.length };
  }));
}

// Use measured times relative to one declared clock. Do not synthesize
// intermediate paths, wrap the last frame or search for a better match.
export function canvas2DTrack(canvas, samples, assets = new Map()) {
  if (!Array.isArray(samples) || !samples.length || samples.length > 600) throw Error('Invalid canvas samples');
  let previous = -1;
  for (const sample of samples) {
    if (!Number.isFinite(sample?.ms) || sample.ms < 0 || sample.ms <= previous || sample.pose?.supported !== true)
      throw Error('Invalid canvas sample');
    previous = sample.ms;
  }
  let last = -1;
  return ms => {
    if (!Number.isFinite(ms)) throw Error('Invalid canvas time');
    const index = samples.findLastIndex(sample => sample.ms <= ms);
    if (index < 0 || ms > previous) return false;
    if (last !== index) drawCanvas2DPose(canvas, samples[index].pose, assets);
    last = index;
    return true;
  };
}
