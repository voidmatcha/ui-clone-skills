const precisionPx = 1 / 64;

function freeze(value) {
  if (value && typeof value === 'object') {
    for (const child of Object.values(value)) freeze(child);
    Object.freeze(value);
  }
  return value;
}

function box(value) {
  if (!Array.isArray(value) || value.length !== 4 || !Array.from(value).every(Number.isFinite))
    throw new TypeError('Expected four finite box coordinates');
  if (value[2] < 0 || value[3] < 0) throw new RangeError('Negative box dimensions');
  return [...value];
}

function read(rows) {
  if (!Array.isArray(rows) || rows.length < 2 || rows.length > 257)
    throw new RangeError('Expected 2 to 257 calibration records including the initial record');
  const copy = Array.from(rows, (r) => {
    if (!r || !Number.isFinite(r.scrollPx)) throw new TypeError('Missing or invalid scroll record');
    return { scrollPx: r.scrollPx, box: box(r.box) };
  });
  const offsets = copy.map((r) => r.scrollPx);
  const span = Math.max(...offsets) - Math.min(...offsets);
  if (!Number.isFinite(span) || span <= 0.5) throw new RangeError('Insufficient measured scroll motion');
  return copy;
}

function transformed(rows, lag, basis) {
  return rows.map((r, i) => {
    const value = [...r.box];
    value[1] += basis * r.scrollPx;
    return { scrollPx: rows[Math.max(0, i - lag)].scrollPx, box: box(value) };
  });
}

function knots(rows) {
  const groups = new Map();
  for (const r of rows) {
    if (!groups.has(r.scrollPx)) groups.set(r.scrollPx, []);
    groups.get(r.scrollPx).push(r.box);
  }
  return [...groups]
    .sort((a, b) => a[0] - b[0])
    .map(([scrollPx, values]) => {
      // Average as divided terms to avoid overflowing a finite coordinate sum.
      const mean = [0, 1, 2, 3].map((j) => values.reduce((n, b) => n + b[j] / values.length, 0));
      const spreadPx = Math.max(
        ...[0, 1, 2, 3].map(
          (j) => Math.max(...values.map((b) => b[j])) - Math.min(...values.map((b) => b[j])),
        ),
      );
      if (!Number.isFinite(spreadPx)) throw new RangeError('Unsafe calibration spread');
      return { scrollPx, box: box(mean), spreadPx };
    });
}

function interpolate(points, scrollPx) {
  if (points.length < 2 || scrollPx < points[0].scrollPx || scrollPx > points.at(-1).scrollPx)
    return null;
  const right = points.findIndex((p) => p.scrollPx >= scrollPx);
  const b = points[right];
  if (b.scrollPx === scrollPx) return [...b.box];
  const a = points[right - 1];
  const fraction = (scrollPx - a.scrollPx) / (b.scrollPx - a.scrollPx);
  return box(a.box.map((v, j) => v * (1 - fraction) + b.box[j] * fraction));
}

function error(a, b) {
  const result = Math.max(...a.map((v, j) => Math.abs(v - b[j])));
  if (!Number.isFinite(result)) throw new RangeError('Unsafe calibration error');
  return result;
}

function crossValidate(rows) {
  if (rows.length < 16) return null;
  let maxErrorPx = 0,
    observed = 0;
  for (let fold = 0; fold < 5; fold++) {
    const points = knots(rows.filter((_, i) => i % 5 !== fold));
    for (let i = fold; i < rows.length; i += 5) {
      const value = interpolate(points, rows[i].scrollPx);
      if (!value) continue;
      observed++;
      maxErrorPx = Math.max(maxErrorPx, error(value, rows[i].box));
    }
  }
  if (observed < rows.length * 0.8) return null;
  return { maxErrorPx, observed, planned: rows.length };
}

function curve(rows) {
  // A direct curve remains the default. A lag needs accurate first-visit
  // interpolation on all held-out calibration folds, with enough coverage.
  let selected = { lag: 0, basis: 0, validation: null, knots: knots(rows) };
  let best = Infinity;
  for (const lag of [0, 1]) {
    for (const basis of [0, 1]) {
      const transformedRows = transformed(rows, lag, basis);
      const validation = crossValidate(transformedRows);
      if (!validation || validation.maxErrorPx >= best) continue;
      best = validation.maxErrorPx;
      if (lag === 0 || validation.maxErrorPx <= precisionPx)
        selected = { lag, basis, validation, knots: knots(transformedRows) };
    }
  }
  return {
    ...selected,
    rangePx: [Math.min(...rows.map((r) => r.scrollPx)), Math.max(...rows.map((r) => r.scrollPx))],
  };
}

function follows(direction, offsets) {
  const sign = direction === 'down' ? 1 : -1;
  return offsets.every((v, i) => !i || sign * (v - offsets[i - 1]) >= 0);
}

function sufficient(direction, offsets) {
  return offsets.length >= 16 && new Set(offsets).size >= 8 && follows(direction, offsets);
}

function validateDirection(model, direction, rows) {
  const offsets = rows.map((r) => r.scrollPx);
  const predictions = model.kind === 'leg' && !follows(direction, offsets)
    ? Array(rows.length).fill(null)
    : projectScrollLayer(model, direction, offsets).boxes;
  let observed = 0,
    passing = 0,
    maxErrorPx = null,
    relativeMaxErrorPx = null;
  for (const [i, row] of rows.entries()) {
    const prediction = predictions[i];
    if (!prediction) continue;
    observed++;
    const absolute = error(prediction, row.box);
    maxErrorPx = Math.max(maxErrorPx ?? 0, absolute);
    if (absolute <= 0.5) passing++;
    if (predictions[0]) {
      const relative = error(
        prediction.map((v, j) => v - predictions[0][j]),
        row.box.map((v, j) => v - rows[0].box[j]),
      );
      relativeMaxErrorPx = Math.max(relativeMaxErrorPx ?? 0, relative);
    }
  }
  const unsupported = rows.length - observed;
  const failed = observed - passing;
  return {
    status: failed ? 'fail' : sufficient(direction, offsets) && !unsupported ? 'pass' : 'insufficient',
    planned: rows.length,
    observed,
    unsupported,
    passing,
    failed,
    maxErrorPx,
    layoutErrorPx: predictions[0] ? error(predictions[0], rows[0].box) : null,
    relativeMaxErrorPx,
  };
}

function validate(model, visit) {
  const directions = Object.fromEntries(
    ['down', 'up'].map((direction) => [direction, validateDirection(model, direction, visit[direction])]),
  );
  const values = Object.values(directions);
  const sum = (key) => values.reduce((total, v) => total + v[key], 0);
  const maximum = (key) => {
    const measured = values.map((v) => v[key]).filter((v) => v !== null);
    return measured.length ? Math.max(...measured) : null;
  };
  return {
    status: values.some((v) => v.status === 'fail')
      ? 'fail'
      : values.every((v) => v.status === 'pass')
        ? 'pass'
        : 'insufficient',
    tolerancePx: 0.5,
    planned: sum('planned'),
    observed: sum('observed'),
    unsupported: sum('unsupported'),
    passing: sum('passing'),
    failed: sum('failed'),
    maxErrorPx: maximum('maxErrorPx'),
    maxLayoutErrorPx: maximum('layoutErrorPx'),
    relativeMaxErrorPx: maximum('relativeMaxErrorPx'),
    directions,
  };
}

// Opposite wheel directions can fill each other's sparse intervals. Only
// share knots if a separate round trip supports the same response on both
// legs. Never add validation positions to the calibration or extend a range.
function reversible(model, rows, visit) {
  const { down, up } = model.directions;
  if (down.lag || up.lag || model.validation.unsupported) return model;
  const points = knots([...rows.down, ...rows.up]);
  if (points.length > 257 || points.some((p) => p.spreadPx > precisionPx)) return model;
  const shared = (curve) => ({ ...curve, basis: 0, validation: null, knots: points });
  const candidate = { ...model, directions: { down: shared(down), up: shared(up) } };
  const validation = validate(candidate, visit);
  if (validation.status !== 'pass' || model.validation.maxErrorPx <= 0.5) return model;
  return {
    ...candidate,
    validation,
    reversible: {
      observed: validation.observed,
      maxErrorPx: validation.maxErrorPx,
      directionalMaxErrorPx: model.validation.maxErrorPx,
    },
  };
}

// An offscreen return must not become synthetic training evidence. Verify a
// single direction on a separate visit and leave the opposite leg unsupported.
export function fitScrollLeg(direction, training, confirmation) {
  if (!['down', 'up'].includes(direction) || training === confirmation)
    throw new TypeError('Expected a direction and two independent visits');
  const rows = read(training);
  if (!sufficient(direction, rows.map((r) => r.scrollPx)))
    throw new RangeError('Insufficient monotone training coverage');
  const model = {
    schemaVersion: 1,
    diagnosticOnly: true,
    acceptanceEligible: false,
    kind: 'leg',
    direction,
    curve: curve(rows),
  };
  // A second visit at the mean can agree exactly even when repeated
  // offsets within the training visit cannot share a single prediction.
  const calibration = validateDirection(model, direction, rows);
  const validation = validateDirection(model, direction, read(confirmation));
  return freeze({
    diagnosticOnly: true,
    acceptanceEligible: false,
    calibration,
    validation,
    model: calibration.status === 'pass' && validation.status === 'pass' ? model : null,
  });
}

export function fitScrollLayer(down, up, { validation } = {}) {
  const directions = { down: read(down), up: read(up) };
  const visit =
    validation === undefined ? null : { down: read(validation.down), up: read(validation.up) };
  const finish = (model) => {
    if (!visit) return freeze(model);
    const checked = { ...model, validation: validate(model, visit) };
    return freeze(model.kind === 'curves' ? reversible(checked, directions, visit) : checked);
  };
  const origin = directions.down[0];
  for (const kind of ['fixed', 'document']) {
    if (
      Object.values(directions).every((rows) =>
        rows.every((r) => {
          const expected = origin.box.map((v, j) =>
            j === 1 && kind === 'document' ? v - (r.scrollPx - origin.scrollPx) : v,
          );
          return error(r.box, expected) <= precisionPx;
        }),
      )
    )
      return finish({
        schemaVersion: 1,
        diagnosticOnly: true,
        acceptanceEligible: false,
        kind,
        origin,
      });
  }
  const model = {
    schemaVersion: 1,
    diagnosticOnly: true,
    acceptanceEligible: false,
    kind: 'curves',
    directions: { down: curve(directions.down), up: curve(directions.up) },
  };
  return finish(model);
}

function checkedCurve(value) {
  if (
    !value ||
    ![0, 1].includes(value.lag) ||
    ![0, 1].includes(value.basis) ||
    !Array.isArray(value.knots) ||
    value.knots.length < 2 ||
    value.knots.length > 257 ||
    !Array.isArray(value.rangePx) ||
    value.rangePx.length !== 2 ||
    !Array.from(value.rangePx).every(Number.isFinite) ||
    value.rangePx[1] - value.rangePx[0] <= 0.5
  )
    throw new TypeError('Invalid layer curve');
  let previous = -Infinity;
  for (const point of value.knots) {
    if (
      !point ||
      !Number.isFinite(point.scrollPx) ||
      point.scrollPx <= previous ||
      !Number.isFinite(point.spreadPx) ||
      point.spreadPx < 0
    )
      throw new TypeError('Invalid layer knots');
    previous = point.scrollPx;
    box(point.box);
  }
  if (
    value.lag &&
    (!value.validation ||
      !Number.isFinite(value.validation.maxErrorPx) ||
      value.validation.maxErrorPx < 0 ||
      value.validation.maxErrorPx > precisionPx ||
      !Number.isInteger(value.validation.observed) ||
      !Number.isInteger(value.validation.planned) ||
      value.validation.planned < 16 ||
      value.validation.observed < value.validation.planned * 0.8 ||
      value.validation.observed > value.validation.planned)
  )
    throw new TypeError('Unverified layer lag');
  return value;
}

export function projectScrollLayer(model, direction, offsetsPx) {
  if (
    !model ||
    model.schemaVersion !== 1 ||
    model.diagnosticOnly !== true ||
    model.acceptanceEligible !== false ||
    !['fixed', 'document', 'curves', 'leg'].includes(model.kind)
  )
    throw new TypeError('Invalid diagnostic layer model');
  if (!['down', 'up'].includes(direction)) throw new TypeError('Expected down or up direction');
  if (
    !Array.isArray(offsetsPx) ||
    offsetsPx.length < 2 ||
    offsetsPx.length > 257 ||
    !Array.from(offsetsPx).every(Number.isFinite)
  )
    throw new TypeError('Expected 2 to 257 finite offsets including the initial offset');
  if (model.kind === 'leg' && (direction !== model.direction || !follows(direction, offsetsPx)))
    throw new TypeError('Unsupported scroll direction for one-way model');
  const source = model.kind === 'curves' ? checkedCurve(model.directions?.[direction])
    : model.kind === 'leg' ? checkedCurve(model.curve) : null;
  const origin = source ? null : model.origin;
  if (!source && (!origin || !Number.isFinite(origin.scrollPx)))
    throw new TypeError('Missing layer origin');
  if (origin) box(origin.box);
  const boxes = Array.from(offsetsPx, (offset, i) => {
    if (!source)
      return box(
        origin.box.map((v, j) =>
          j === 1 && model.kind === 'document' ? v - (offset - origin.scrollPx) : v,
        ),
      );
    if (offset < source.rangePx[0] || offset > source.rangePx[1]) return null;
    const value = interpolate(source.knots, offsetsPx[Math.max(0, i - source.lag)]);
    if (value) value[1] -= source.basis * offset;
    return value ? box(value) : null;
  });
  let maxLagEffectPx = source ? null : 0;
  const maxCalibrationSpreadPx = source ? Math.max(...source.knots.map((point) => point.spreadPx)) : 0;
  if (source?.lag) {
    const effects = offsetsPx.map((offset, i) => {
      if (!boxes[i]) return null;
      const immediate = interpolate(source.knots, offset);
      if (!immediate) return null;
      immediate[1] -= source.basis * offset;
      if (!immediate.every(Number.isFinite)) return null;
      const effect = Math.max(...boxes[i].map((value, j) => Math.abs(value - immediate[j])));
      return Number.isFinite(effect) ? effect : null;
    });
    // An uncovered frame cannot establish a bound for the complete input.
    if (effects.every((value) => value !== null)) maxLagEffectPx = Math.max(...effects);
  }
  return freeze({
    diagnosticOnly: true,
    acceptanceEligible: false,
    boxes,
    sensitivity: { maxLagEffectPx, maxCalibrationSpreadPx },
  });
}
