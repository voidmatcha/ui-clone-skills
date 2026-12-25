// A fractional cadence can round adjacent timestamps in opposite directions.
// Accept this only if the entire clock exactly matches one regular construction.
function regularFrames(samples, period, key) {
  if (Number.isInteger(period)) return false;
  const origin = samples[0][key];
  if (samples.every((row, i) => row[key] === origin + i * period)) return true;
  const hz = Math.round(1000 / period);
  return (
    Number.isSafeInteger(hz) &&
    hz > 0 &&
    period === 1000 / hz &&
    samples.every((row, i) => row[key] === origin + (i * 1000) / hz)
  );
}

// MotionGap.decode. readTrack and the option checks exclude negative and
// nonfinite inputs. Both signs of zero give zero ticks. The scale is 2^-1074.
const bits = new DataView(new ArrayBuffer(8));
export function ticks(ms) {
  bits.setFloat64(0, ms);
  const encoded = bits.getBigUint64(0);
  const exponent = (encoded >> 52n) & 2047n;
  const fraction = encoded & ((1n << 52n) - 1n);
  return exponent === 0n ? fraction : ((1n << 52n) + fraction) << (exponent - 1n);
}

// Signed times are valid for a pre-input observation or an exit window.
// Never subtract an input offset before testing a raw clock for gaps.
const signed = (ms) => (ms < 0 ? -ticks(-ms) : ticks(ms));

// MotionGap.acceptsFrom. Only a complete, exact fractional cadence may
// account for a bounded rounding excess. A missing frame invalidates it.
export function frameGap(samples, limit, key = 'ms') {
  let regular, budget;
  return (i) => {
    const a = samples[i - 1][key],
      b = samples[i][key];
    // A strictly smaller rounded difference cannot conceal a true excess.
    if (b - a < limit) return false;
    budget ??= ticks(limit);
    const current = signed(b),
      previous = signed(a);
    const excess = current - previous - budget;
    const magnitude = current > -previous ? current : -previous;
    return (
      excess > 0n &&
      (excess > magnitude >> 51n ||
        excess > budget / 1_000_000_000_000n ||
        !(regular ??= regularFrames(samples, limit, key)))
    );
  };
}
