// Optional measured time-response model. Every result remains diagnostic.
const AXES = 4;
const LIMIT = 257;
const HISTORY_LIMIT = 1025;
function freeze(value) {
  if (value && typeof value === 'object') {
    for (const child of Object.values(value)) freeze(child);
    Object.freeze(value);
  }
  return value;
}
function records(rows, withBox, limit = LIMIT) {
  if (!Array.isArray(rows) || rows.length < 2 || rows.length > limit)
    throw new RangeError('Invalid record count including the initial record');
  const out = Array.from(rows, (r) => {
    if (!r || !Number.isFinite(r.ms) || !Number.isFinite(r.scrollPx))
      throw new TypeError('Expected finite elapsed time and scroll coordinates');
    const result = { ms: r.ms, scrollPx: r.scrollPx };
    if (withBox) {
      if (!Array.isArray(r.box) || r.box.length !== AXES || !Array.from(r.box).every(Number.isFinite))
        throw new TypeError('Expected four finite box coordinates');
      if (r.box[2] < 0 || r.box[3] < 0) throw new RangeError('Negative box size');
      result.box = [...r.box];
    }
    return result;
  });
  if (out[0].ms !== 0) throw new RangeError('Initial elapsed time must be zero');
  const cadence = out[1].ms;
  if (!(cadence > 0) || out.some((r, i) => Math.abs(r.ms - cadence * i) > 1e-7))
    throw new RangeError('Expected a constant positive sampling cadence');
  return { rows: out, cadence };
}
function latent(rows, alpha, lag, history = []) {
  let state = rows[0].scrollPx;
  if (history.length) {
    state = history[0].scrollPx;
    for (let j = 1; j < history.length; j++)
      state = (1 - alpha) * state + alpha * history[Math.max(0, j - lag)].scrollPx;
  }
  return rows.map((_, i) => {
    if (i) {
      const index = i - lag;
      const offset =
        index >= 0
          ? rows[index].scrollPx
          : history.length
            ? history[Math.max(0, history.length - 1 + index)].scrollPx
            : rows[0].scrollPx;
      state = (1 - alpha) * state + alpha * offset;
    }
    if (!Number.isFinite(state)) throw new RangeError('Unsafe latent scroll state');
    return state;
  });
}
function cell(knots, state) {
  if (state < knots[0] || state > knots.at(-1)) return null;
  let right = knots.findIndex((p) => p >= state);
  right = Math.max(1, right);
  const weight = (state - knots[right - 1]) / (knots[right] - knots[right - 1]);
  return { left: right - 1, right, weight };
}
function predict(model, rows, history) {
  return latent(rows, model.alpha, model.lag, history).map((state) => {
    if (state < model.supportPx[0] || state > model.supportPx[1]) return null;
    const c = cell(model.knots, state);
    if (!c) return null;
    const b = model.boxes[c.left].map((v, j) => v * (1 - c.weight) + model.boxes[c.right][j] * c.weight);
    return b.every(Number.isFinite) && b[2] >= 0 && b[3] >= 0 ? b : null;
  });
}
// Linear interpolation and a second-difference penalty produce a symmetric
// matrix with bandwidth two. Banded Cholesky keeps fitting linear in knots.
function solve(diagonal, rhs) {
  const n = diagonal.length;
  const l = Array.from({ length: n }, () => [0, 0, 0]);
  for (let i = 0; i < n; i++) {
    for (let j = Math.max(0, i - 2); j <= i; j++) {
      let value = diagonal[i][i - j];
      for (let k = Math.max(0, i - 2, j - 2); k < j; k++) value -= l[i][i - k] * l[j][j - k];
      if (i === j) {
        if (!(value > 0) || !Number.isFinite(value)) throw new RangeError('Unsafe calibration system');
        l[i][0] = Math.sqrt(value);
      } else l[i][i - j] = value / l[j][0];
    }
  }
  const result = rhs.map((b) => [...b]);
  for (let i = 0; i < n; i++)
    for (let a = 0; a < AXES; a++) {
      for (let j = Math.max(0, i - 2); j < i; j++) result[i][a] -= l[i][i - j] * result[j][a];
      result[i][a] /= l[i][0];
    }
  for (let i = n - 1; i >= 0; i--)
    for (let a = 0; a < AXES; a++) {
      for (let j = i + 1; j < Math.min(n, i + 3); j++) result[i][a] -= l[j][j - i] * result[j][a];
      result[i][a] /= l[i][0];
      if (!Number.isFinite(result[i][a])) throw new RangeError('Unsafe calibration solution');
    }
  return result;
}
function fitBase(legs, alpha, lag, cadenceMs, overrideKnots) {
  const offsets = legs.flatMap((leg) => leg.rows.map((r) => r.scrollPx));
  const min = Math.min(...offsets),
    max = Math.max(...offsets);
  const count = overrideKnots?.length || Math.min(73, Math.max(3, Math.floor(offsets.length / 4)));
  const knots =
    overrideKnots || Array.from({ length: count }, (_, i) => min + ((max - min) * i) / (count - 1));
  const matrix = Array.from({ length: count }, () => [1e-10, 0, 0]);
  const rhs = Array.from({ length: count }, () => [0, 0, 0, 0]);
  const support = [];
  for (const leg of legs) {
    const states = latent(leg.rows, alpha, lag, leg.history);
    support.push(...states);
    states.forEach((state, i) => {
      const c = cell(knots, state);
      if (!c) throw new RangeError('Calibration outside latent range');
      const ids = [c.left, c.right],
        weights = [1 - c.weight, c.weight];
      for (let a = 0; a < 2; a++) {
        const p = ids[a],
          wa = weights[a];
        for (let ax = 0; ax < AXES; ax++) rhs[p][ax] += wa * leg.rows[i].box[ax];
        for (let b = 0; b <= a; b++) matrix[p][p - ids[b]] += wa * weights[b];
      }
    });
  }
  for (let k = 0; k < count - 2; k++) {
    const left = knots[k + 1] - knots[k],
      right = knots[k + 2] - knots[k + 1];
    // On a nonuniform grid the two neighboring slopes need equal
    // influence. This penalty vanishes for every affine response.
    const weights = overrideKnots
      ? [(2 * right) / (left + right), -2, (2 * left) / (left + right)]
      : [1, -2, 1];
    for (let a = 0; a < 3; a++)
      for (let b = 0; b <= a; b++) matrix[k + a][a - b] += 0.0025 * weights[a] * weights[b];
  }
  return {
    alpha,
    lag,
    cadenceMs,
    knots,
    boxes: solve(matrix, rhs),
    supportPx: [Math.min(...support), Math.max(...support)],
  };
}
function fit(legs, alpha, lag, cadenceMs) {
  if (!legs.some((leg) => leg.history?.length)) return fitBase(legs, alpha, lag, cadenceMs);
  const offsets = legs.flatMap((leg) => leg.rows.map((r) => r.scrollPx));
  const min = Math.min(...offsets),
    max = Math.max(...offsets);
  let knots = Array.from({ length: 13 }, (_, i) => min + ((max - min) * i) / 12);
  for (;;) {
    const model = fitBase(legs, alpha, lag, cadenceMs, knots);
    if (knots.length === 73) return model;
    const options = [];
    for (const leg of legs) {
      const states = latent(leg.rows, alpha, lag, leg.history);
      const boxes = predict(model, leg.rows, leg.history);
      for (let i = 0; i < states.length; i++) {
        if (!boxes[i] || knots.some((k) => Math.abs(k - states[i]) < 1e-5)) continue;
        options.push({ state: states[i], error: error(boxes[i], leg.rows[i].box) });
      }
    }
    options.sort((a, b) => b.error - a.error);
    let added = 0;
    for (const option of options) {
      if (knots.some((k) => Math.abs(k - option.state) < 1e-5)) continue;
      knots.push(option.state);
      added++;
      if (added === 5 || knots.length === 73) break;
    }
    if (!added) return model;
    knots.sort((a, b) => a - b);
  }
}
function direction(rows) {
  let sign = 0;
  for (let i = 1; i < rows.length; i++) {
    const current = Math.sign(rows[i].scrollPx - rows[i - 1].scrollPx);
    if (!current) continue;
    if (sign && sign !== current) throw new RangeError('Expected a monotone scroll leg');
    sign = current;
  }
  if (!sign) throw new RangeError('Scroll direction is indeterminate');
  return sign;
}
function checkedHistory(value, cadence, start) {
  const history = records(value, false, HISTORY_LIMIT);
  if (Math.abs(history.cadence - cadence) > 1e-7 || history.rows.at(-1).scrollPx !== start)
    throw new RangeError('History cadence or return origin differs');
  if (direction(history.rows) !== 1) throw new RangeError('Expected a preceding downward history');
  return history.rows;
}
function error(a, b) {
  return Math.max(...a.map((v, i) => Math.abs(v - b[i])));
}
function trajectoryDiagnostics(model, leg, boxes) {
  const states = latent(leg.rows, model.alpha, model.lag, leg.history);
  const result = {
    trialIndex: leg.trialIndex,
    direction: leg.sign > 0 ? 'down' : 'up',
    planned: boxes.length,
    observed: 0,
    passing: 0,
    unmeasured: 0,
    outsideSupport: 0,
    maxErrorPx: null,
    peakMiss: null,
    unsupportedRanges: [],
  };
  boxes.forEach((box, i) => {
    const statePx = states[i],
      ms = leg.rows[i].ms;
    if (!box) {
      result.unmeasured++;
      const gap = Math.max(model.supportPx[0] - statePx, statePx - model.supportPx[1]);
      if (gap > 0) {
        result.outsideSupport++;
        const previous = result.unsupportedRanges.at(-1);
        if (previous && previous.endFrame === i - 1) {
          previous.endFrame = i;
          previous.endMs = ms;
          previous.minStatePx = Math.min(previous.minStatePx, statePx);
          previous.maxStatePx = Math.max(previous.maxStatePx, statePx);
          previous.maxSupportGapPx = Math.max(previous.maxSupportGapPx, gap);
        } else {
          result.unsupportedRanges.push({
            startFrame: i,
            endFrame: i,
            startMs: ms,
            endMs: ms,
            minStatePx: statePx,
            maxStatePx: statePx,
            maxSupportGapPx: gap,
          });
        }
      }
      return;
    }
    result.observed++;
    const errorPx = error(box, leg.rows[i].box);
    result.maxErrorPx = Math.max(result.maxErrorPx ?? 0, errorPx);
    if (errorPx <= 0.5) result.passing++;
    else if (!result.peakMiss || errorPx > result.peakMiss.errorPx)
      result.peakMiss = { frame: i, ms, statePx, errorPx };
  });
  return result;
}
function evaluate(model, legs, details = false) {
  let observed = 0,
    planned = 0,
    passing = 0,
    maxErrorPx = 0;
  const trajectories = [];
  for (const leg of legs) {
    const boxes = predict(model, leg.rows, leg.history);
    planned += boxes.length;
    boxes.forEach((b, i) => {
      if (!b) return;
      observed++;
      const delta = error(b, leg.rows[i].box);
      if (!Number.isFinite(delta)) throw new RangeError('Unsafe inertia validation error');
      maxErrorPx = Math.max(maxErrorPx, delta);
      if (delta <= 0.5) passing++;
    });
    if (details) trajectories.push(trajectoryDiagnostics(model, leg, boxes));
  }
  return {
    observed,
    planned,
    passing,
    maxErrorPx: observed ? maxErrorPx : null,
    ...(details ? { trajectories } : {}),
  };
}
export function fitScrollInertia(trials) {
  if (!Array.isArray(trials) || trials.length < 3 || trials.length > 16)
    throw new RangeError('Expected 3 to 16 independently measured trials');
  let cadence;
  let withHistory;
  const legs = [];
  for (const [trialIndex, trial] of trials.entries()) {
    const down = records(trial?.down, true),
      up = records(trial?.up, true);
    if (down.rows.length < 16 || up.rows.length < 16)
      throw new RangeError('Insufficient calibration records');
    cadence ??= down.cadence;
    if (Math.abs(down.cadence - cadence) > 1e-7 || Math.abs(up.cadence - cadence) > 1e-7)
      throw new RangeError('Calibration cadences differ');
    const hasHistory = trial.returnHistory !== undefined;
    withHistory ??= hasHistory;
    if (hasHistory !== withHistory)
      throw new TypeError('Calibration histories must be supplied consistently');
    const history = hasHistory
      ? checkedHistory(trial.returnHistory, cadence, up.rows[0].scrollPx)
      : undefined;
    if (
      history &&
      (history.length < down.rows.length ||
        down.rows.some((r, i) => r.ms !== history[i].ms || r.scrollPx !== history[i].scrollPx))
    )
      throw new RangeError('History does not preserve the preceding measured down leg');
    const distance = up.rows[0].scrollPx - down.rows[0].scrollPx;
    if (!Number.isFinite(distance) || distance <= 0.5)
      throw new RangeError('Insufficient scroll excursion');
    for (const [leg, sign] of [
      [down, 1],
      [up, -1],
    ]) {
      if (Math.abs(leg.rows.at(-1).scrollPx - leg.rows[0].scrollPx) <= 0.5)
        throw new RangeError('Insufficient measured scroll motion');
      if (leg.rows.some((r, i) => i && sign * (r.scrollPx - leg.rows[i - 1].scrollPx) < 0))
        throw new RangeError('Expected a monotone scroll leg');
      legs.push({
        rows: leg.rows,
        distance,
        trialIndex,
        sign,
        history: sign < 0 ? history : undefined,
      });
    }
  }
  const groups = [...new Set(legs.map((leg) => leg.distance))];
  if (groups.length < 3) throw new RangeError('Expected three distinct measured distances');
  const folds = groups.map((distance) => {
    const train = legs.filter((leg) => leg.distance !== distance);
    const test = legs.filter((leg) => leg.distance === distance);
    const s = train.flatMap((leg) => leg.rows.map((r) => r.scrollPx));
    const lower = Math.min(...s),
      upper = Math.max(...s);
    // Selection uses complete trajectories inside independently measured
    // training bounds. Unsupported extreme-distance folds remain in validation.
    const selected = test.filter((leg) =>
      leg.rows.every((r) => r.scrollPx >= lower && r.scrollPx <= upper),
    );
    return { train, test, selected };
  });
  let best;
  function candidate(exponent, lag) {
    const alpha = 1 - Math.exp(-1 / 2 ** exponent);
    let loss = 0,
      observed = 0;
    for (const fold of folds) {
      if (!fold.selected.length) continue;
      const model = fit(fold.train, alpha, lag, cadence);
      const check = evaluate(model, fold.selected);
      if (check.observed !== check.planned) return;
      loss = Math.max(loss, check.maxErrorPx ?? Infinity);
      observed += check.observed;
    }
    if (observed && (!best || loss < best.loss)) best = { loss, exponent, lag, alpha };
  }
  for (let lag = 0; lag <= 3; lag++) for (let e = 0; e <= 10; e++) candidate(e, lag);
  if (!best) throw new RangeError('No supported held-distance selection trajectories');
  for (const radius of [0.5, 0.125, 0.03125, 0.0078125, 0.001953125, 0.00048828125]) {
    const center = best.exponent;
    for (let lag = 0; lag <= 3; lag++)
      for (let i = -4; i <= 4; i++) {
        const e = center + (i * radius) / 4;
        if (e >= 0 && e <= 10) candidate(e, lag);
      }
  }
  const validation = {
    observed: 0,
    planned: 0,
    passing: 0,
    maxErrorPx: 0,
    distanceGroups: groups.length,
    method: 'leave-one-distance-out',
    independent: false,
    folds: [],
  };
  for (const fold of folds) {
    const model = fit(fold.train, best.alpha, best.lag, cadence);
    const c = evaluate(model, fold.test, true);
    // Some of these folds select alpha and lag. Their errors are development
    // diagnostics, even when every held-distance trajectory passes.
    validation.folds.push({
      distancePx: fold.test[0].distance,
      trainingDistancesPx: [...new Set(fold.train.map((leg) => leg.distance))],
      supportPx: [...model.supportPx],
      usedForModelSelection: fold.selected.length > 0,
      trajectories: c.trajectories,
    });
    for (const field of ['observed', 'planned', 'passing']) validation[field] += c[field];
    validation.maxErrorPx = Math.max(validation.maxErrorPx, c.maxErrorPx ?? 0);
  }
  if (!validation.observed) validation.maxErrorPx = null;
  validation.status =
    validation.observed === validation.planned && validation.passing === validation.planned
      ? 'sufficient'
      : 'insufficient';
  return freeze({
    schemaVersion: 1,
    kind: 'scroll-inertia',
    diagnosticOnly: true,
    acceptanceEligible: false,
    ...fit(legs, best.alpha, best.lag, cadence),
    validation,
    calibration: { trials: trials.length, distanceGroups: groups.length, withHistory },
  });
}
export function projectScrollInertia(model, rows, options = {}) {
  if (
    !model ||
    model.schemaVersion !== 1 ||
    model.kind !== 'scroll-inertia' ||
    model.diagnosticOnly !== true ||
    model.acceptanceEligible !== false
  )
    throw new TypeError('Expected diagnostic scroll inertia model');
  if (
    !Number.isFinite(model.alpha) ||
    model.alpha <= 0 ||
    model.alpha > 1 ||
    !Number.isInteger(model.lag) ||
    model.lag < 0 ||
    model.lag > 3 ||
    !Number.isFinite(model.cadenceMs) ||
    model.cadenceMs <= 0
  )
    throw new TypeError('Invalid inertia parameters');
  if (
    !Array.isArray(model.knots) ||
    model.knots.length < 3 ||
    model.knots.length > 73 ||
    !Array.from(model.knots).every((v, i) => Number.isFinite(v) && (!i || v > model.knots[i - 1]))
  )
    throw new TypeError('Invalid inertia knots');
  if (
    !Array.isArray(model.boxes) ||
    model.boxes.length !== model.knots.length ||
    !Array.from(model.boxes).every(
      (b) => Array.isArray(b) && b.length === 4 && Array.from(b).every(Number.isFinite),
    )
  )
    throw new TypeError('Invalid inertia boxes');
  if (
    !Array.isArray(model.supportPx) ||
    model.supportPx.length !== 2 ||
    !Array.from(model.supportPx).every(Number.isFinite) ||
    model.supportPx[0] < model.knots[0] ||
    model.supportPx[1] > model.knots.at(-1) ||
    model.supportPx[0] >= model.supportPx[1]
  )
    throw new TypeError('Invalid inertia support');
  const v = model.validation,
    c = model.calibration;
  const integer = (x, min, max) => Number.isInteger(x) && x >= min && x <= max;
  if (
    !c ||
    typeof c.withHistory !== 'boolean' ||
    !integer(c.trials, 3, 16) ||
    !integer(c.distanceGroups, 3, c.trials) ||
    !v ||
    v.distanceGroups !== c.distanceGroups ||
    !integer(v.planned, c.trials * 32, c.trials * 2 * LIMIT) ||
    !integer(v.observed, 0, v.planned) ||
    !integer(v.passing, 0, v.observed)
  )
    throw new TypeError('Invalid inertia validation counts');
  const expectedStatus = v.passing === v.planned ? 'sufficient' : 'insufficient';
  const consistentError =
    v.observed === 0
      ? v.maxErrorPx === null
      : Number.isFinite(v.maxErrorPx) &&
        v.maxErrorPx >= 0 &&
        v.maxErrorPx <= 0.5 === (v.passing === v.observed);
  if (v.status !== expectedStatus || !consistentError)
    throw new TypeError('Invalid inertia validation evidence');
  const input = records(rows, false);
  if (Math.abs(input.cadence - model.cadenceMs) > 1e-7)
    throw new RangeError('Prediction cadence differs from calibration');
  if (!options || typeof options !== 'object' || Array.isArray(options))
    throw new TypeError('Invalid projection options');
  let history;
  if (model.calibration.withHistory) {
    const sign = direction(input.rows);
    if (sign < 0) history = checkedHistory(options.history, model.cadenceMs, input.rows[0].scrollPx);
    else if (options.history !== undefined)
      throw new TypeError('Downward projections cannot use return history');
  } else if (options.history !== undefined)
    throw new TypeError('Model was calibrated without return history');
  return freeze({
    diagnosticOnly: true,
    acceptanceEligible: false,
    boxes: predict(model, input.rows, history),
  });
}
