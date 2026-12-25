// Strict, controlled wheel trials. Keep the declared grid and all planned
// roles even when a clock, binding, pre-input reading or prediction is lost.
const tolerance = 0.5;
const axes = ['x', 'y', 'width', 'height'];
const finite = Number.isFinite;
const list = (v, n) => Array.isArray(v) && v.length === n;
const validBox = (b) => list(b, 4) && Array.from(b).every(finite) && b[2] >= 0 && b[3] >= 0;
const gap = (a, b) => {
  if (!a || !b) return null;
  const peak = Math.max(...a.map((v, j) => Math.abs(v - b[j])));
  return finite(peak) ? peak : null;
};

function metric(errors, first = 0) {
  const failedFrames = [],
    missingFrames = [];
  let maxErrorPx = null;
  for (let i = first; i < errors.length; i++) {
    const v = errors[i];
    if (!finite(v)) missingFrames.push(i);
    else {
      if (v > tolerance) failedFrames.push(i);
      maxErrorPx = Math.max(maxErrorPx ?? 0, v);
    }
  }
  const status = missingFrames.length ? 'unmeasured' : failedFrames.length ? 'fail' : 'pass';
  return { status, maxErrorPx, failedFrames, missingFrames };
}

function count(rows, key = 'status') {
  const passed = rows.filter((x) => x[key] === 'pass').length;
  const failed = rows.filter((x) => x[key] === 'fail').length;
  return { passed, failed, unmeasured: rows.length - passed - failed };
}

function jointStatus(geometry, scroll, exercised) {
  if (!exercised || geometry === 'unmeasured' || scroll === 'unmeasured') return 'unmeasured';
  return geometry === 'fail' || scroll === 'fail' ? 'fail' : 'pass';
}

function checkTiming(plan, side) {
  const { timesMs } = plan;
  if (side?.error) return 'missing capture';
  if (side?.kind === 'projection') {
    return list(side.timesMs, timesMs.length) && timesMs.every((ms, i) => side.timesMs[i] === ms)
      ? null
      : 'projection schedule';
  }
  const trace = side?.trace;
  if (!trace || trace.error || trace.status === 'incomplete') return 'missing capture';
  if (trace.lostKeys !== undefined && (!Array.isArray(trace.lostKeys) ||
      trace.lostKeys.some((entry) => !entry || typeof entry.key !== 'string' ||
        !Number.isInteger(entry.frame) || entry.frame < 1 || entry.frame > timesMs.length ||
        entry.key === 'documentPx'))) return 'lost capture key';
  const { input, frames, action, inputMs } = trace;
  if (
    action?.type !== 'wheel' ||
    action.deltaX !== 0 ||
    action.deltaMode !== 0 ||
    ['deltaY', 'clientX', 'clientY'].some((k) => action[k] !== plan[k])
  )
    return 'wheel input';
  if (
    !finite(inputMs) ||
    inputMs < 0 ||
    (plan.inputMs !== undefined && plan.inputMs !== inputMs) ||
    trace.previousRafMs !== inputMs ||
    trace.eventMs !== inputMs ||
    input?.frame !== 0 ||
    input.ms !== inputMs ||
    (input.endMs !== undefined && input.endMs !== inputMs) ||
    input.rafMs !== null
  )
    return 'input clock';
  if (!list(frames, timesMs.length)) return 'frame count';
  for (const [i, ms] of timesMs.entries()) {
    const f = frames[i];
    if (
      f?.frame !== i + 1 ||
      !finite(f.ms) ||
      f.rafMs !== f.ms ||
      (f.endMs !== undefined && f.endMs !== f.ms) ||
      f.ms - inputMs !== ms
    )
      return 'frame clock ' + (i + 1);
  }
  return null;
}

function subject(side, role) {
  const matches = Array.isArray(side?.subjects) ? side.subjects.filter((s) => s?.role === role) : [];
  if (matches.length !== 1) return { reason: matches.length ? 'ambiguous subject' : 'missing subject' };
  const row = matches[0];
  if (row.reason) return row;
  const lost = side.trace?.lostKeys;
  if (
    row.lostFrame !== undefined ||
    (Array.isArray(lost) && lost.some((entry) => axes.some((axis) => entry?.key === role + '.' + axis)))
  )
    return { reason: 'lost subject' };
  if (
    row.visible !== true ||
    row.count !== 1 ||
    row.issues?.length ||
    row.changedFields?.length ||
    typeof row.identity?.tag !== 'string' ||
    !row.identity.tag.trim() ||
    typeof row.selector !== 'string' ||
    !row.selector.trim() ||
    (row.expectedIdentity !== undefined && !sameIdentity(row.expectedIdentity, row.identity)) ||
    side.subjects.some((s) => s !== row && !s?.reason && s?.selector === row.selector)
  )
    return { reason: 'unverified subject' };
  return row;
}

// Compare serialized identity fields without depending on object insertion order.
function sameIdentity(a, b) {
  if (a === b) return true;
  if (
    !a ||
    !b ||
    typeof a !== 'object' ||
    typeof b !== 'object' ||
    Array.isArray(a) !== Array.isArray(b)
  )
    return false;
  const keys = Object.keys(a);
  return (
    keys.length === Object.keys(b).length &&
    keys.every((k) => Object.hasOwn(b, k) && sameIdentity(a[k], b[k]))
  );
}

function samples(side, size) {
  if (side?.kind === 'projection')
    return {
      offsets: list(side.offsetsPx, size) ? side.offsetsPx : [],
      boxes: (role) => {
        const track = side.boxes?.[role];
        return list(track, size)
          ? Array.from(track, (b) => (validBox(b) ? b : null))
          : Array(size).fill(null);
      },
    };
  const frames = [side.trace.input, ...side.trace.frames];
  return {
    offsets: frames.map((f) => f.px?.documentPx),
    boxes: (role) =>
      frames.map((f, i) => {
        const box = axes.map((k) => f.px?.[role + '.' + k]);
        return validBox(box) && (i || (box[2] > 0 && box[3] > 0)) ? box : null;
      }),
  };
}

function changes(boxes, offsets) {
  return boxes.map((b, i) => {
    if (!b || !boxes[0] || (offsets && (!finite(offsets[i]) || !finite(offsets[0])))) return null;
    const d = b.map((v, j) => v - boxes[0][j]);
    if (offsets) d[1] += offsets[i] - offsets[0];
    return d.every(finite) ? d : null;
  });
}

const distance = (a, b) => a.map((v, i) => gap(v, b[i]));
const exercisedScroll = (offsets) =>
  !!offsets && finite(offsets[0]) && offsets.some((v) => finite(v) && Math.abs(v - offsets[0]) > tolerance);
const moved = (values) => values.some((d) => d.some((v) => Math.abs(v) > tolerance));
function onset(values, times) {
  if (values.includes(null)) return null;
  const i = values.findIndex((d) => d.some((v) => Math.abs(v) > tolerance));
  return i < 1 ? null : times[i - 1];
}

function measure(role, times, left, right, reason) {
  const blanks = Array(times.length + 1).fill(null);
  const a = left ? left.boxes(role) : blanks;
  const b = reason || !right ? blanks : right.boxes(role);
  const absolute = distance(a, b);
  const av = changes(a),
    bv = changes(b);
  const ar = changes(a, left?.offsets),
    br = changes(b, right?.offsets);
  const group = ar.includes(null)
    ? 'unknown'
    : !moved(av)
      ? 'static'
      : moved(ar)
        ? 'additional'
        : 'scroll-only';
  const score = metric(absolute);
  return {
    role,
    group,
    status: score.status,
    reason: reason || (score.missingFrames.length ? 'missing box' : null),
    layoutErrorPx: absolute[0],
    absolute: score,
    postInput: metric(absolute, 1),
    relative: metric(distance(av, bv)),
    residual: metric(distance(ar, br)),
    referenceOnsetMs: onset(av, times),
    candidateOnsetMs: onset(bv, times),
    referenceResidualOnsetMs: onset(ar, times),
    candidateResidualOnsetMs: onset(br, times),
  };
}

function checkPlan(plan) {
  const { roles, timesMs, deltaY, clientX, clientY } = plan ?? {};
  if (
    !Array.isArray(roles) ||
    !roles.length ||
    roles.length > 16 ||
    new Set(roles).size !== roles.length ||
    Array.from(roles).some((k) => typeof k !== 'string' || !/^[a-zA-Z0-9_-]{1,128}$/.test(k)) ||
    !Array.isArray(timesMs) ||
    !timesMs.length ||
    timesMs.length > 256 ||
    Array.from(timesMs).some((ms, i) => !finite(ms) || ms <= (timesMs[i - 1] ?? 0)) ||
    (plan.inputMs !== undefined && (!finite(plan.inputMs) || plan.inputMs < 0)) ||
    ![deltaY, clientX, clientY].every(finite) ||
    !deltaY
  )
    throw new TypeError('Invalid wheel plan');
}

/** Score one vertical wheel leg against an independently declared schedule. */
export function compareScrollLayers({ plan, reference, candidate }) {
  checkPlan(plan);
  const { roles, timesMs } = plan;
  if (reference?.kind === 'projection') throw new TypeError('Expected an observed reference');
  const projection = candidate?.kind === 'projection';
  const a = checkTiming(plan, reference),
    b = checkTiming(plan, candidate);
  const aligned = !a && !b,
    size = timesMs.length + 1;
  const left = a ? null : samples(reference, size);
  const right = aligned ? samples(candidate, size) : null;
  const scroll = metric(
    Array.from({ length: size }, (_, i) => {
      const x = left?.offsets[i],
        y = right?.offsets[i];
      return finite(x) && finite(y) ? Math.abs(x - y) : null;
    }),
  );
  // Identical stalled documents supply no evidence of a scroll response.
  const exercised = exercisedScroll(left?.offsets);
  const rows = roles.map((role) => {
    const ref = subject(reference, role);
    const other = projection ? ref : subject(candidate, role);
    let reason =
      a || ref.reason
        ? 'reference: ' + (a || ref.reason)
        : b || other.reason
          ? 'candidate: ' + (b || other.reason)
          : null;
    if (!reason && (ref.selector !== other.selector || !sameIdentity(ref.identity, other.identity)))
      reason = 'identity mismatch';
    const row = measure(role, timesMs, ref.reason ? null : left, right, reason);
    return { ...row, jointStatus: jointStatus(row.status, scroll.status, exercised) };
  });
  const absolute = count(rows);
  const measured = roles.length - absolute.unmeasured;
  const groups = (key) =>
    Object.fromEntries(
      ['static', 'scroll-only', 'additional', 'unknown'].map((group) => [
        group,
        count(rows.filter((r) => r.group === group), key),
      ]),
    );
  const joint = count(rows, 'jointStatus');
  return {
    diagnosticOnly: true,
    acceptanceEligible: false,
    kind: projection ? 'projection' : 'capture',
    status: joint.unmeasured ? 'unmeasured' : joint.failed ? 'fail' : 'pass',
    timing: { status: aligned ? 'aligned' : 'unmeasured', reference: a, candidate: b },
    coverage: { planned: roles.length, measured, unmeasured: absolute.unmeasured },
    tolerancePx: tolerance,
    frames: timesMs.length,
    scroll: { ...scroll, exercised },
    absolute,
    groups: groups('status'),
    joint,
    jointGroups: groups('jointStatus'),
    rows,
    visual: 'unmeasured',
  };
}

// Compare every pair. A difference from just the first visit can miss two
// trajectories on opposite sides of it. Never realign or discard a visit.
export function compareScrollRepeats({ plan, captures }) {
  if (
    !Array.isArray(captures) ||
    captures.length < 2 ||
    captures.length > 8 ||
    captures.some((c) => c?.kind === 'projection')
  )
    throw new TypeError('Expected 2 to 8 observed captures');
  const pairs = [];
  for (const [i, reference] of captures.entries()) {
    for (const candidate of captures.slice(i + 1)) {
      const pair = compareScrollLayers({ plan, reference, candidate });
      const sameEpoch = reference?.trace?.inputMs === candidate?.trace?.inputMs;
      const bothMoved = pair.timing.status === 'aligned' && pair.scroll.exercised &&
        exercisedScroll(samples(candidate, plan.timesMs.length + 1).offsets);
      pairs.push({ pair, sameEpoch, bothMoved });
    }
  }
  const aligned = ({ pair, sameEpoch }) => pair.timing.status === 'aligned' && sameEpoch;
  const sameClock = pairs.every(aligned);
  const sameScroll = sameClock && pairs.every(({ pair: { scroll }, bothMoved }) =>
    bothMoved && scroll.status === 'pass' && scroll.maxErrorPx === 0,
  );
  const rows = plan.roles.map((role, i) => {
    const measured = pairs.filter((p) => aligned(p) && p.bothMoved && p.pair.rows[i].jointStatus !== 'unmeasured');
    const complete = measured.length === pairs.length;
    const failedPairs = measured.filter((p) => p.pair.rows[i].jointStatus === 'fail').length;
    const row = {
      role,
      status: !complete ? 'unmeasured' : failedPairs ? 'fail' : 'pass',
      measuredPairs: measured.length,
      failedPairs,
      minimumWorstErrorPx: null,
      incompatibleFrames: null,
    };
    if (sameScroll && complete) {
      // Any one prediction shared by all visits is at least half the range
      // away from an extreme at this frame and axis (triangle inequality).
      const boxes = captures.map((c) => samples(c, plan.timesMs.length + 1).boxes(role));
      const spread = boxes[0].map((_, frame) =>
        Math.max(...axes.map((_, j) => {
          const values = boxes.map((track) => track[frame][j]);
          return Math.max(...values) - Math.min(...values);
        })),
      );
      row.minimumWorstErrorPx = Math.max(...spread) / 2;
      row.incompatibleFrames = spread.flatMap((px, index) => px > 2 * tolerance ? [index] : []);
    }
    return row;
  });
  const joint = count(rows);
  return {
    diagnosticOnly: true,
    acceptanceEligible: false,
    kind: 'repeats',
    status: joint.unmeasured ? 'unmeasured' : joint.failed ? 'fail' : 'pass',
    visual: 'unmeasured',
    tolerancePx: tolerance,
    visits: captures.length,
    pairCount: pairs.length,
    sameClock,
    sameScroll,
    joint,
    rows,
  };
}

// Compare observations within each virtual tick. A native scroll event in
// this interval is evidence of ordering, not proof of the cause of motion.
function pairedSchedule(capture, holdMs) {
  const { trace, marks, follow, events, wall } = capture;
  const n = trace.frames.length;
  if (
    trace.input.endMs !== trace.inputMs || capture.paired !== true ||
    capture.problem || capture.hold !== holdMs ||
    !list(marks, n + 1) || !list(follow, n) || !list(wall, n) ||
    !Array.isArray(events) || events.length >= 1000
  ) return null;
  const scrolls = events.filter((e) => e?.kind === 'scroll');
  if (scrolls.some((e, i) => e.trusted !== true || e.serial !== i + 1)) return null;
  if (marks[0]?.tick !== 0 || marks[0].ms !== trace.inputMs || marks[0].serial !== 0) return null;
  const scrollEventFrames = [];
  let previous = 0;
  for (let i = 0; i < n; i++) {
    const frame = i + 1, a = trace.frames[i], b = follow[i], mark = marks[frame], w = wall[i];
    if (
      a.endMs !== a.ms || mark?.tick !== frame || mark.ms !== a.ms || !Number.isInteger(mark.serial) ||
      mark.serial < previous || b?.frame !== frame || b.ms !== a.ms || b.endMs !== a.ms ||
      !Number.isInteger(b.serial) || b.serial < mark.serial || b.serial > scrolls.length ||
      !finite(a.px?.documentPx) || b.px?.documentPx !== a.px.documentPx ||
      w?.frame !== frame || !finite(w.hold) || w.hold < holdMs - Math.min(2, holdMs / 2)
    ) return null;
    for (let j = previous; j < b.serial; j++) {
      const event = scrolls[j];
      if (j < mark.serial) {
        if (event.tick !== i || !finite(event.ms) || event.ms < marks[i].ms || event.ms > a.ms)
          return null;
      } else if (event.tick !== frame || event.ms !== a.ms) return null;
    }
    if (b.serial > mark.serial) scrollEventFrames.push(frame);
    previous = b.serial;
  }
  return previous === scrolls.length ? scrollEventFrames : null;
}

/** Diagnostic only. The second read never supplies a replacement frame. */
export function inspectScrollPhases({ plan, capture, holdMs }) {
  checkPlan(plan);
  if (!Number.isSafeInteger(holdMs) || holdMs <= 0 || capture?.kind === 'projection')
    throw new TypeError('Expected a positive hold in ms and an observed capture');
  const clock = checkTiming(plan, capture);
  const size = plan.timesMs.length + 1;
  const first = clock ? null : samples(capture, size);
  const reason = clock || (!first.offsets.every(finite) || !exercisedScroll(first.offsets)
    ? 'missing scroll motion' : null);
  const events = reason ? null : pairedSchedule(capture, holdMs);
  const second = events && samples({ trace: { input: capture.trace.input, frames: capture.follow } }, size);
  const rows = plan.roles.map((role) => {
    const problem = reason || (!events ? 'invalid paired schedule' : subject(capture, role).reason);
    const shift = problem ? null : distance(first.boxes(role), second.boxes(role));
    if (!shift || shift.includes(null)) return {
      role, status: 'unmeasured', reason: problem || 'missing box',
      maxShiftPx: null, changedFrames: null, changedWithScroll: null,
    };
    const changedFrames = shift.flatMap((v, i) => v > tolerance ? [i] : []);
    return {
      role, status: changedFrames.length ? 'changed' : 'stable', reason: null,
      maxShiftPx: Math.max(...shift), changedFrames,
      changedWithScroll: changedFrames.filter((frame) => events.includes(frame)),
    };
  });
  return {
    diagnosticOnly: true, acceptanceEligible: false, visual: 'unmeasured',
    status: rows.some((r) => r.status === 'unmeasured') ? 'unmeasured'
      : rows.some((r) => r.status === 'changed') ? 'changed' : 'stable',
    holdMs, scrollEventFrames: events, rows,
  };
}
