import test from 'node:test';
import assert from 'node:assert/strict';
import {
  compareTracks,
  describe,
  judge,
  lagOf,
  matchTracks,
  ownMotion,
  staggers,
  scrollGap,
} from '../skills/visual-debug/scripts/find-motion.mjs';

const times = [0, 16, 32, 48, 64, 80];
const ease = [0, 4, 16, 36, 64, 100],
  line = [0, 20, 40, 60, 80, 100];
const track = (ys, more = {}) => ({
  selector: 'body > div',
  parent: 'body',
  up: -1,
  own: true,
  tag: 'div',
  label: 'div',
  text: '',
  rows: ys.map((y) => (y === null ? null : [10, y, 50, 20, 1])),
  ...more,
});

test('a child that its moving parent carries is left out', () => {
  const parent = track(ease),
    carried = track(
      ease.map((y) => y + 5),
      { up: 0 },
    ),
    idle = track([0, 9, 30, 50, 70, 100], { up: 0, own: false });
  const scaled = { ...track(ease, { up: 4 }), rows: ease.map((y) => [10 + (50 + y) / 2, 0, (50 + y) / 5, 4, 1]) },
    grows = { ...track(ease), rows: ease.map((y) => [10, 0, 50 + y, 20, 1]) };
  const fades = { ...track(ease, { up: 0 }), rows: ease.map((y, i) => [10, y, 50, 20, i / 5]) },
    apart = track(line, { up: 0 });
  assert.deepEqual(ownMotion([parent, carried, idle, scaled, grows, fades, apart]), [parent, grows, fades, apart]);
});

test('each property gets its ends and the times around its change', () => {
  const held = track([0, 0, 0, 50, 100, 100]);
  assert.deepEqual(describe(held, times), { y: { from: 0, to: 100, startMs: 32, endMs: 64 } });
  assert.deepEqual(describe(track([null, null, 0, 50, 100, 100]), times).present, { from: false, to: true, startMs: 16, endMs: 32 });
});

test('pairs share their text, or else their tag and resting place', () => {
  const a = [
    track(ease, { text: 'Read more' }),
    track(ease, { text: 'Read more', rows: ease.map((y) => [800, y, 50, 20, 1]) }),
    track(ease, { tag: 'img' }),
    track(ease, { text: 'Only here' }),
  ];
  const b = [
    track(line, { tag: 'img' }),
    track(line, { text: 'Read more', tag: 'a', rows: line.map((y) => [806, y, 50, 20, 1]) }),
    track(line, { text: 'Read more', tag: 'a' }),
    track(line, { text: 'Other' }),
  ];
  assert.deepEqual(
    matchTracks(a, b).map(({ i, j, by }) => [i, j, by]),
    [
      [0, 2, 'text'],
      [1, 1, 'text'],
      [2, 0, 'position'],
    ],
  );
  // Without text, another tag or a place 61 px away is another element.
  assert.deepEqual(matchTracks([track(ease)], [track(ease.map((y) => y + 61))]), []);
});

test('two tracks are compared once their resting places are aligned', () => {
  const moved = track(ease.map((y) => y + 7));
  assert.deepEqual(compareTracks(track(ease), moved, times), {
    largestDifference: 0,
    channel: null,
    atMs: null,
    scaled: 0,
    restOffset: { y: 7 },
  });
  const other = compareTracks(track(ease), track(line), times);
  assert.deepEqual([other.largestDifference, other.channel, other.atMs, other.scaled], [24, 'y', 32, 24]);
  const faded = compareTracks(track(ease), { ...track(ease), rows: ease.map((y, i) => [10, y, 50, 20, i === 2 ? 0.9 : 1]) }, times);
  assert.deepEqual([faded.largestDifference, faded.channel, faded.scaled > 9.9], [0.1, 'opacity', true]);
  // Present at different times: no number says how far apart that is.
  assert.deepEqual(compareTracks(track(ease), track([null, null, 16, 36, 64, 100]), times), {
    largestDifference: null,
    channel: 'present',
    atMs: 0,
    scaled: Infinity,
    restOffset: {},
  });
});

test('the same motion at another time is told apart from another motion', () => {
  const long = Array.from({ length: 40 }, (_, i) => i * 16),
    curve = (lag) =>
      track(
        long.map((ms) => {
          const u = Math.min(1, Math.max(0, (ms - 96 - lag) / 320));
          return 300 * u * u * (3 - 2 * u);
        }),
      );
  assert.deepEqual(
    [4, 16, -16, 48, -160].map((lag) => lagOf(curve(0), curve(lag), long, 0.5)),
    [4, 16, -16, 48, -160].map((ms) => ({ ms, exact: true })),
  );
  const other = track(long.map((ms) => Math.min(300, Math.max(0, ((ms - 96) / 320) * 300))));
  assert.equal(lagOf(curve(0), other, long, 0.5, compareTracks(curve(0), other, long).scaled), null);
  // A start too steep to place between two reads: the shift is named, and is not called exact.
  const snap = (lag) => track(long.map((ms) => (ms < 96 + lag ? 0 : 300 - 300 * Math.exp(-(ms - 96 - lag) / 40))));
  assert.deepEqual([lagOf(snap(0), snap(35), long, 0.5), lagOf(snap(0), snap(35), long, 0.5, 200)], [null, { ms: 34, exact: false }]);
  const answer = (lag) => judge({ original: [[curve(0)], [curve(0)]], copy: [[curve(lag)], [curve(lag)]], times: long, budget: 0.5 });
  const [near, far] = [answer(16), answer(48)];
  assert.deepEqual(
    [near.verdict, near.withinOneStep, near.elements[0].copy.verdict, near.elements[0].copy.lagMs],
    ['match', 1, 'within-one-step', 16],
  );
  assert.match(near.reason, /1 of them only after a shift in time of at most one 16 ms step/);
  assert.deepEqual([far.verdict, far.elements[0].copy.verdict, far.elements[0].copy.lagMs], ['mismatch', 'mismatch', 48]);
  assert.match(far.reason, /each the same motion at another time/);
});

const late = (n) => [...Array(n).fill(0), ...line].slice(0, 6);
const letters = (step, more = {}) =>
  [0, 1, 2].map((i) =>
    track(late(i * step), {
      selector: `body > h1 > span:nth-of-type(${i + 1})`,
      parent: 'body > h1',
      tag: 'span',
      text: 'abc'[i],
      ...more,
    }),
  );

test('siblings that start one after another have an interval', () => {
  const [group] = staggers(letters(1), times);
  assert.deepEqual([group.key, group.members.length, group.intervalMs], ['body > h1 | span | y', 3, 16]);
  assert.deepEqual(staggers(letters(1).slice(0, 2), times), []);
});

test('the visits become one answer that never says more than was read', () => {
  const twice = (tracks) => [tracks, tracks.map((t) => ({ ...t, rows: t.rows.map((r) => r && [...r]) }))];
  const answer = (original, copy) => judge({ original: twice(original), copy: copy && twice(copy), times, budget: 0.5 });
  const same = answer(letters(1), letters(1, { tag: 'i' }));
  assert.deepEqual([same.verdict, same.paired, same.mismatched, same.staggers[0].copyIntervalMs], ['match', 3, 0, 16]);
  // Each start is known to one step, so an interval one step away is no finding.
  assert.deepEqual(answer(letters(1), letters(2)).staggers[0], {
    parent: 'body > h1',
    members: 3,
    intervalMs: 16,
    copyMembers: 3,
    copyIntervalMs: 32,
  });
  assert.doesNotMatch(answer(letters(1), letters(2)).reason, /staggers/);
  const long = Array.from({ length: 12 }, (_, i) => i * 16),
    wide = (step) =>
      letters(0).map((t, i) => ({
        ...t,
        rows: [...Array(i * step).fill(0), ...line, ...Array(12).fill(100)].slice(0, 12).map((y) => [10, y, 50, 20, 1]),
      }));
  const slower = judge({ original: twice(wide(1)), copy: twice(wide(3)), times: long, budget: 0.5 });
  assert.deepEqual([slower.verdict, slower.staggers[0].intervalMs, slower.staggers[0].copyIntervalMs], ['mismatch', 16, 48]);
  assert.match(slower.reason, /1 staggers have another interval/);
  assert.equal(slower.elements[0].copy.verdict, 'mismatch');
  // An element with text that moves in one page only is a difference.
  const gone = answer(letters(1), letters(1).slice(0, 2));
  assert.deepEqual([gone.verdict, gone.missingInCopy.length, gone.staggers[0].copyIntervalMs], ['mismatch', 1, null]);
  // Without text the pairing itself may have failed, so nothing is concluded.
  const bare = answer([track(ease, { tag: 'img' })], [track(ease, { tag: 'img', rows: ease.map((y) => [500, y, 50, 20, 1]) })]);
  assert.deepEqual([bare.verdict, bare.missingInCopy.length, bare.extraInCopy.length], ['not-measured', 1, 1]);
  // What differs between two visits of the same page is named and left out.
  const noisy = track(ease, { selector: 'body > canvas', text: 'noise' }),
    shifted = track(line, { selector: 'body > canvas', text: 'noise' });
  const random = judge({
    original: [
      [...letters(1), noisy],
      [...letters(1), shifted],
    ],
    copy: twice(letters(1)),
    times,
    budget: 0.5,
  });
  assert.deepEqual([random.verdict, random.moving, random.variesBetweenVisits.length], ['match', 3, 1]);
  assert.match(random.reason, /1 more, counted in both pages, differ between two visits/);
  const alone = answer(letters(1));
  assert.deepEqual([alone.verdict, alone.moving, alone.staggers[0].intervalMs], ['moving', 3, 16]);
  assert.deepEqual([answer([]).verdict, answer([], []).verdict], ['not-measured', 'not-measured']);
});

test('pages at different scroll positions are reported before any element', () => {
  const times = [-16, 0, 16, 32];
  // The same place on both pages and on both visits.
  assert.deepEqual(
    scrollGap(
      [
        [0, 0, 500, 900],
        [0, 0, 500, 900],
      ],
      [
        [0, 0, 500, 900],
        [0, 0, 500, 900],
      ],
      times,
      0.5,
    ),
    { original: { from: 0, to: 900 }, copy: { from: 0, to: 900 }, varies: false },
  );
  // The copy lags behind: the largest gap, when, and where each page was.
  assert.deepEqual(
    scrollGap(
      [
        [0, 0, 500, 900],
        [0, 0, 500, 900],
      ],
      [
        [0, 0, 200, 900],
        [0, 0, 200, 900],
      ],
      times,
      0.5,
    ),
    {
      original: { from: 0, to: 900 },
      copy: { from: 0, to: 900 },
      varies: false,
      largestGapPx: 300,
      atMs: 16,
      originalAt: 500,
      copyAt: 200,
    },
  );
  // A page that lands elsewhere on its second visit cannot be compared with anything.
  assert.equal(
    scrollGap(
      [
        [0, 0, 500, 900],
        [0, 0, 500, 640],
      ],
      [
        [0, 0, 500, 900],
        [0, 0, 500, 900],
      ],
      times,
      0.5,
    ).varies,
    true,
  );
  assert.deepEqual(
    scrollGap(
      [
        [0, 0],
        [0, 0],
      ],
      null,
      [0, 16],
      0.5,
    ),
    { original: { from: 0, to: 0 }, varies: false },
  );
});
