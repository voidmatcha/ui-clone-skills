function wallDate(epochMs) {
  if (!Number.isInteger(epochMs) || Math.abs(epochMs) > 8.64e15)
    throw TypeError('Invalid wall time');
  return new Date(epochMs);
}

// For authored displays with one text node per glyph. The caller owns
// the animation loop and supplies wall time, never time since navigation.
export function clockReading(epochMs, {utc = false, seconds = false, separator = ':'} = {}) {
  const date = wallDate(epochMs);
  if (typeof utc !== 'boolean' || typeof seconds !== 'boolean' ||
      typeof separator !== 'string' || separator.length > 8)
    throw TypeError('Invalid clock reading');
  const parts = utc ? [date.getUTCHours(), date.getUTCMinutes()] : [date.getHours(), date.getMinutes()];
  if (seconds) parts.push(date.getUTCSeconds());
  return parts.map(n => String(n).padStart(2,'0')).join(separator);
}

// Only use a source-confirmed daily schedule. The caller owns any explicit
// user override and the mapping from the default theme to an absent attribute.
export function clockTheme(epochMs, {lightMinute, darkMinute, utc = false}) {
  const date = wallDate(epochMs);
  if (![lightMinute,darkMinute].every(t => Number.isInteger(t) && t >= 0 && t < 1440) ||
      lightMinute === darkMinute || typeof utc !== 'boolean')
    throw TypeError('Invalid theme schedule');
  const minute = utc ? 60 * date.getUTCHours() + date.getUTCMinutes()
    : 60 * date.getHours() + date.getMinutes();
  const light = lightMinute < darkMinute
    ? minute >= lightMinute && minute < darkMinute
    : minute >= lightMinute || minute < darkMinute;
  return light ? 'light' : 'dark';
}

// Seconds that have started in this minute. Keep the previous minute only
// for a measured exit. Absolute keys distinguish two overlapping "00"s.
export function elapsedSeconds(epochMs, retainMs = 0) {
  wallDate(epochMs);
  if (!Number.isFinite(retainMs) || retainMs < 0 || retainMs >= 60000)
    throw TypeError('Invalid clock interval');
  const minute = Math.floor(epochMs / 60000) * 60000;
  const first = epochMs - minute < retainMs ? minute - 60000 : minute;
  const count = Math.floor((epochMs - first) / 1000) + 1;
  return Array.from({length:count}, (_, i) => ({
    startMs:first + i * 1000, second:i % 60, ageMs:epochMs - first - i * 1000,
  }));
}

// A randomized stagger belongs to the cycle that created the elements.
// Keep both orders while one cycle exits and the next enters. The caller
// supplies the source cycle ID for each element, including outgoing ones.
export function createCycleRanks(size, random = Math.random) {
  if (!Number.isInteger(size) || size < 1 || size > 4096 || typeof random !== 'function')
    throw TypeError('Invalid stagger configuration');
  const orders = new Map();
  return (cycle, index) => {
    if (!Number.isSafeInteger(cycle) || !Number.isInteger(index) || index < 0 || index >= size)
      throw TypeError('Invalid cycle or element index');
    let ranks = orders.get(cycle);
    if (!ranks) {
      ranks = Array.from({length:size}, (_, i) => i);
      for (let i = size - 1; i > 0; i--) {
        const value = random();
        if (!Number.isFinite(value) || value < 0 || value >= 1) throw RangeError('Invalid random sample');
        const j = Math.floor(value * (i + 1));
        [ranks[i], ranks[j]] = [ranks[j], ranks[i]];
      }
      if (orders.size === 2) orders.delete(orders.keys().next().value);
    } else {
      orders.delete(cycle);
    }
    orders.set(cycle, ranks);
    return ranks[index];
  };
}

export function bindClockDigits(nodes, {format = {}, transition} = {}) {
  const digits = Array.from(nodes);
  if (digits.length !== Array.from(clockReading(0,format)).length ||
      new Set(digits).size !== digits.length ||
      digits.some(el => !(el instanceof HTMLSpanElement) || el.childElementCount || !el.parentElement))
    throw Error('Expected one dedicated span per clock glyph');
  if (transition) {
    const {durationMs, staggerMs, offsetPercent, easing, outgoingClass} = transition;
    if (![durationMs,staggerMs,offsetPercent].every(Number.isFinite) ||
        durationMs <= 0 || durationMs > 10000 || staggerMs < 0 || staggerMs > 1000 ||
        Math.abs(offsetPercent) > 500 || typeof easing !== 'string' ||
        !/^(?:linear|ease(?:-in|-out|-in-out)?|(?:cubic-bezier|linear|steps)\([^()]+\))$/.test(easing) ||
        !CSS.supports('animation-timing-function', easing) ||
        typeof outgoingClass !== 'string' || !/^[a-zA-Z_-][\w-]*$/.test(outgoingClass))
      throw Error('Invalid clock transition');
  }
  const active = new Map();
  let last;
  function release(el) {
    const pair = active.get(el);
    if (!pair) return;
    active.delete(el);
    pair.incoming.cancel();
    pair.outgoing.cancel();
    pair.old.remove();
  }
  function update(epochMs, reduced = false) {
    const text = clockReading(epochMs,format);
    if (reduced) digits.forEach(release);
    if (last === text) return;
    let changed = 0;
    Array.from(text).forEach((value,i) => {
      const el = digits[i];
      if (el.textContent === value) return;
      release(el);
      const prior = el.textContent;
      el.textContent = value;
      if (!transition || last === undefined || reduced) return;
      const {durationMs, staggerMs, offsetPercent, easing, outgoingClass} = transition;
      const old = document.createElement('span');
      old.textContent = prior;
      old.className = el.className;
      old.classList.add(outgoingClass);
      old.setAttribute('aria-hidden','true');
      el.before(old);
      const timing = {duration:durationMs, delay:changed++ * staggerMs, easing};
      const shift = value => ({transform:'translateY(' + value + '%)'});
      const incoming = el.animate([shift(offsetPercent),shift(0)], {...timing,fill:'backwards'});
      const outgoing = old.animate([shift(0),shift(-offsetPercent)], {...timing,fill:'forwards'});
      active.set(el, {old,incoming,outgoing});
      outgoing.onfinish = () => {
        if (active.get(el)?.old === old) release(el);
      };
    });
    last = text;
  }
  return {update, dispose:() => digits.forEach(release)};
}
