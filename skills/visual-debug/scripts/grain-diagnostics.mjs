// Compare measured opaque grayscale layers using declared absolute tolerances.
// Single-frame statistics cannot establish randomness or temporal behavior.
const fields = ['mean', 'variance', 'horizontalDelta', 'verticalDelta', 'levels'];
const sides = ['ref', 'repeat', 'impl'];

function inspect(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return ['missing-measurement'];
  if (value.supported === false || value.error) return ['unsupported-measurement'];
  const {width, height, colored, translucent, levels, mean, variance, horizontalDelta, verticalDelta} = value;
  const count = width * height;
  if (![width, height].every(v => Number.isInteger(v) && v >= 2 && v <= 8192) ||
      count > 4194304) return ['invalid-dimensions'];
  if (![colored, translucent].every(v => Number.isInteger(v) && v >= 0 && v <= count) ||
      !Number.isInteger(levels) || levels < 1 || levels > Math.min(256, count) ||
      ![mean, horizontalDelta, verticalDelta].every(v => Number.isFinite(v) && v >= 0 && v <= 255) ||
      !Number.isFinite(variance) || variance < 0 || variance > mean * (255 - mean) + 1e-8 ||
      (levels === 1) !== (variance === 0)) return ['invalid-statistics'];
  return [];
}

export function compareGrain(measurements, limits) {
  if (!limits || fields.some(k => !Number.isFinite(limits[k]) || limits[k] < 0))
    throw TypeError('Declare finite nonnegative absolute grain limits for every field');
  const result = {
    status:'unresolved', diagnosticOnly:true, acceptanceEligible:false,
    limits:Object.fromEntries(fields.map(k => [k, limits[k]])),
    observations:{}, pairs:{}, issues:[],
    limitations:['Single-frame statistics do not prove randomness, motion, texture identity or pixel fidelity.'],
  };
  const invalid = new Set();
  for (const side of sides) {
    const raw = measurements?.[side];
    const issues = inspect(raw);
    result.observations[side] = raw && typeof raw === 'object' && !Array.isArray(raw) ? {...raw} : null;
    if (issues.length) invalid.add(side);
    for (const reason of issues) result.issues.push({side, reason});
  }
  for (const [left, right] of [['ref','repeat'], ['ref','impl'], ['repeat','impl']]) {
    const a = result.observations[left], b = result.observations[right];
    const deltas = Object.fromEntries(fields.map(k => [k,
      Number.isFinite(a?.[k]) && Number.isFinite(b?.[k]) ? Math.abs(a[k] - b[k]) : null]));
    const dimensionsMatch = !invalid.has(left) && !invalid.has(right) &&
      a.width === b.width && a.height === b.height;
    const exceeded = fields.filter(k => deltas[k] !== null && deltas[k] > limits[k]);
    result.pairs[left + '-' + right] = {left, right, dimensionsMatch, deltas, exceeded,
      status:!dimensionsMatch ? 'unresolved' : exceeded.length ? 'outside-limits' : 'within-limits'};
    if (!invalid.has(left) && !invalid.has(right) && !dimensionsMatch)
      result.issues.push({pair:left + '-' + right, reason:'different-dimensions'});
  }
  if (invalid.size || result.issues.length) return result;
  for (const side of sides) {
    const row = result.observations[side];
    for (const [reason, present] of [
      ['colored-layer', row.colored > 0], ['translucent-layer', row.translucent > 0],
      ['flat-layer', row.levels === 1],
    ]) if (present) result.issues.push({side, reason});
  }
  if (result.issues.some(issue => issue.side !== 'impl')) return result;
  if (result.issues.length) result.status = 'different';
  else if (result.pairs['ref-repeat'].exceeded.length) result.status = 'reference-variable';
  else if (['ref-impl','repeat-impl'].some(key => result.pairs[key].exceeded.length)) result.status = 'different';
  else result.status = 'within-limits';
  return result;
}
