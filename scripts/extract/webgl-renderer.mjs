// Generated WebGL renderer. Original application code is not required.
export async function mountWebgl(
  canvas,
  {
    captureUrl = new URL('./capture.json', import.meta.url),
    phaseMs = 0,
    autoplay = true,
    loopSampled = false,
    allowAffineApproximation = {},
  } = {},
) {
  const capture = await fetch(captureUrl).then((r) => {
    if (!r.ok) throw Error('Capture unavailable');
    return r.json();
  });
  if (!capture.analysis.rebuildEligible) throw Error('Capture cannot be rebuilt');
  const record = capture.record,
    analysis = capture.analysis;
  canvas.width = record.canvas.width;
  canvas.height = record.canvas.height;
  const gl = canvas.getContext(record.kind, record.attributes);
  if (!gl) throw Error('Observed GL context unavailable');
  const refs = new Map(),
    images = await Promise.all(
      record.assets.map(async (a) => {
        if (!/^asset-[0-9]+\.(?:png|jpg|webp|avif)$/.test(a.file)) throw Error('Invalid local asset name');
        const image = new Image();
        image.src = new URL(a.file, captureUrl);
        await image.decode();
        if (
          image.naturalWidth !== (a.decodedWidth ?? a.width) ||
          image.naturalHeight !== (a.decodedHeight ?? a.height)
        )
          throw Error('Texture geometry differs');
        return image;
      }),
    );
  const decode = (v) => {
    if (!v || typeof v !== 'object') return v;
    if ('ref' in v) {
      if (!refs.has(v.ref)) throw Error('Missing GL resource ' + v.ref);
      return refs.get(v.ref);
    }
    if ('asset' in v) return images[v.asset];
    if ('typed' in v) {
      const constructors = {
        Uint8Array,
        Int8Array,
        Uint16Array,
        Int16Array,
        Uint32Array,
        Int32Array,
        Float32Array,
        Float64Array,
        Uint8ClampedArray,
      };
      const C = constructors[v.typed];
      if (!C) throw Error('Unknown typed buffer');
      return new C(Uint8Array.from(v.bytes).buffer);
    }
    if (Array.isArray(v)) return v.map(decode);
    throw Error('Unknown encoded argument');
  };
  const invoke = (call) => {
    if (
      typeof call.method !== 'string' ||
      !/^[a-zA-Z0-9]+$/.test(call.method) ||
      call.method in Object.prototype
    )
      throw Error('Invalid GL method');
    if (typeof gl[call.method] !== 'function') throw Error('Unsupported GL method ' + call.method);
    const result = gl[call.method](...call.args.map(decode));
    if (call.result) refs.set(call.result, result);
    if ('numericResult' in call && result !== call.numericResult) throw Error('Attribute location differs');
    return result;
  };
  for (const call of record.commands) invoke(call);
  for (const call of record.commands.filter((x) => x.method === 'compileShader'))
    if (!gl.getShaderParameter(refs.get(call.args[0].ref), gl.COMPILE_STATUS))
      throw Error('Recovered shader failed to compile');
  for (const call of record.commands.filter((x) => x.method === 'linkProgram'))
    if (!gl.getProgramParameter(refs.get(call.args[0].ref), gl.LINK_STATUS))
      throw Error('Recovered program failed to link');
  for (const track of analysis.tracks) {
    const allowed = allowAffineApproximation[track.name];
    if (allowed === undefined) continue;
    if (!Number.isFinite(allowed) || allowed <= 0 || allowed > 16)
      throw Error('Affine approximation needs a residual bound between 0 and 16ms');
    for (const c of track.components || [])
      if (c.mode === 'sampled') {
        if (!c.slope || (c.residual / Math.abs(c.slope)) * 1000 > allowed)
          throw Error('Affine residual exceeds requested bound');
        c.mode = 'affine-approximation';
      }
    if (track.components?.every((c) => c.mode !== 'sampled')) track.mode = 'affine-approximation';
  }
  const frame = record.samples[0],
    duration = analysis.lastSampleMs - analysis.firstSampleMs;
  let disposed = false,
    raf = 0,
    started = performance.now(),
    last = null;
  const status = {
    scope: 'live reconstructed WebGL',
    draws: 0,
    context: record.kind,
    phaseModel: 'observed uniform tracks',
    acceptanceEligible: false,
    issues: [],
    approximations: analysis.tracks
      .filter((t) => t.mode === 'affine-approximation')
      .map((t) => ({
        name: t.name,
        residualMs: Math.max(
          ...t.components.map((c) => (c.slope ? (c.residual / Math.abs(c.slope)) * 1000 : 0)),
        ),
        allowedResidualMs: allowAffineApproximation[t.name],
      })),
  };
  function renderAt(ms) {
    if (disposed) throw Error('Renderer disposed');
    if (!Number.isFinite(ms) || ms < 0) throw Error('Use a nonnegative phase');
    const hasSampled = analysis.tracks.some((t) => t.mode === 'sampled');
    if (hasSampled && ms > duration && !loopSampled) {
      status.issues = ['Requested phase exceeds captured nonlinear tracks'];
      return false;
    }
    const at = hasSampled && loopSampled ? ms % duration : ms;
    gl.useProgram(refs.get(frame.program));
    for (const track of analysis.tracks) {
      const call = { ...track.call, args: [...track.call.args] };
      const payload =
        track.payloadArgument === undefined ? null : decode(call.args[track.payloadArgument]);
      if (track.components)
        for (let n = 0; n < track.components.length; n++) {
          const c = track.components[n];
          let value;
          if (c.mode === 'constant' || c.mode === 'affine' || c.mode === 'affine-approximation')
            value = c.intercept + c.slope * (at / 1000);
          else {
            // Hold the last observed value until the next submission.
            let i = 0;
            while (
              i + 1 < record.samples.length &&
              record.samples[i + 1].atMs - analysis.firstSampleMs <= at
            )
              i++;
            value = c.values[i];
          }
          if (payload) payload[n] = value;
          else call.args[n + 1] = value;
        }
      if (payload)
        call.args[track.payloadArgument] = Array.isArray(payload)
          ? payload
          : { typed: 'Float32Array', bytes: Array.from(new Uint8Array(payload.buffer)) };
      invoke(call);
    }
    for (const clear of record.commands.filter((c) => c.method === 'clear')) invoke(clear);
    invoke(frame);
    const error = gl.getError();
    if (error !== gl.NO_ERROR) throw Error('Recovered GL draw error ' + error);
    status.draws++;
    last = ms;
    return true;
  }
  function tick(now) {
    if (disposed) return;
    if (renderAt(phaseMs + Math.max(0, now - started))) raf = requestAnimationFrame(tick);
  }
  renderAt(phaseMs);
  if (autoplay) raf = requestAnimationFrame(tick);
  return {
    gl,
    status,
    renderAt,
    get phaseMs() {
      return last;
    },
    dispose() {
      disposed = true;
      cancelAnimationFrame(raf);
      const extension = gl.getExtension('WEBGL_lose_context');
      extension?.loseContext();
    },
  };
}
