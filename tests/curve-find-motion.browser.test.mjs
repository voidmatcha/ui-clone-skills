import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const command = fileURLToPath(new URL('../skills/visual-debug/scripts/find-motion.mjs', import.meta.url));
// Runs the command. With `out`, the result file is read back as well.
const call = (args, out) =>
  new Promise((done) => {
    const job = spawn(process.execPath, [command, ...args, ...(out ? ['--out', out] : [])]);
    let err = '';
    job.stderr.on('data', (d) => (err += d));
    job.on('close', (code) => {
      const file = out && join(out, 'result.json');
      done({ code, err, ...(file && existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : {}) });
    });
  });
// Three cards rise one after another, a box slides with a label that only rides on it, and a button opens a panel.
const page = ({ gap = 80, ease = 'ease-out', panel = '0px', blue = 255, clip = 100, far = 2600 } = {}) => `<!doctype html><style>
body{margin:0}.card{position:absolute;top:40px;width:80px;height:60px;animation:rise .4s ${ease} both}
@keyframes rise{from{transform:translateY(120px);opacity:0}}
#box{position:absolute;top:300px;left:0;width:200px;height:50px;animation:slide .5s linear both}@keyframes slide{to{transform:translateX(300px)}}
#panel{position:absolute;top:500px;left:${panel};width:100px;height:0;transition:height .2s linear}#panel.open{height:120px}
#far{position:absolute;top:${far}px;left:0;width:50px;height:50px}
#tint{position:absolute;top:600px;width:60px;height:30px;background:rgb(0,0,0);transition:background-color .2s linear}.open~#tint{background:rgb(0,0,${blue})}
#wipe{position:absolute;top:650px;width:60px;height:30px;background:#888;clip-path:inset(0 ${clip}% 0 0);transition:clip-path .2s linear}.open~#wipe{clip-path:inset(0 0% 0 0)}</style>
<ul>${[0, 1, 2].map((i) => `<li class="card" style="left:${i * 100}px;animation-delay:${i * gap}ms">Card ${i}</li>`).join('')}</ul>
<div id="box"><span id="label">rides</span></div><button id="go" style="position:absolute;top:400px">Open</button><div id="panel"></div><div id="tint"></div><div id="wipe"></div><canvas width="20" height="20"></canvas><div id="far"></div>
<script>document.querySelector('#go').onclick = () => document.querySelector('#panel').classList.add('open');
addEventListener('scroll', () => { document.querySelector('#far').style.transform = 'translateX(' + scrollY / 10 + 'px)'; });</script>`;

test('one command finds what moves and compares each element with a copy', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'find-motion-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const pages = {
    original: page(),
    same: page({ panel: '7px' }),
    late: page({ gap: 144 }),
    eased: page({ ease: 'ease-in' }),
    tinted: page({ blue: 155, clip: 60 }),
    short: page({ far: 2000 }),
  };
  for (const [name, html] of Object.entries(pages)) writeFileSync(join(dir, name + '.html'), html);
  const url = (name) => pathToFileURL(join(dir, name + '.html')).href;
  const run = (name, { copy, more = [], watch = '720' } = {}) =>
    new Promise((done) => {
      const out = join(dir, 'out-' + name),
        job = spawn(process.execPath, [
          command,
          '--url',
          url('original'),
          '--watch-ms',
          watch,
          '--out',
          out,
          ...(copy ? ['--copy', url(copy)] : []),
          ...more,
        ]);
      let stdout = '',
        stderr = '';
      job.stdout.on('data', (d) => (stdout += d));
      job.stderr.on('data', (d) => (stderr += d));
      job.on('close', (code) => done({ code, out, stderr, ...(stdout && JSON.parse(stdout)) }));
    });
  const [alone, same, late, eased, click, tinted, scroll, short, still] = await Promise.all([
    run('alone'),
    run('same', { copy: 'same', more: ['--strip'] }),
    run('late', { copy: 'late' }),
    run('eased', { copy: 'eased' }),
    run('click', { copy: 'same', more: ['--click', '#go', '--lead-ms', '800'], watch: '320' }),
    run('tinted', { copy: 'tinted', more: ['--click', '#go', '--lead-ms', '800'], watch: '320' }),
    run('scroll', { copy: 'same', more: ['--scroll-to', '1500', '--lead-ms', '800'], watch: '160' }),
    run('short', { copy: 'short', more: ['--scroll-to', '1500', '--lead-ms', '800'], watch: '160' }),
    run('still', { more: ['--reduced-motion', '--lead-ms', '800', '--scroll-to', '0'], watch: '160' }),
  ]);
  // The label does nothing itself and is left out. The three cards are one stagger.
  assert.deepEqual(
    [alone.code, alone.verdict, alone.moving, alone.elements.map((e) => e.selector.split(' > ').at(-1)).sort()],
    [0, 'moving', 4, ['#box', 'li:nth-of-type(1)', 'li:nth-of-type(2)', 'li:nth-of-type(3)']],
    alone.stderr,
  );
  assert.deepEqual(alone.staggers, [{ parent: 'body > ul', members: 3, intervalMs: 80 }]);
  assert.deepEqual(alone.elements.find((e) => e.selector === '#box').channels, { x: { from: 0, to: 300, startMs: 0, endMs: 512 } });
  assert.deepEqual([alone.diagnosticOnly, alone.acceptanceEligible], [true, false]);
  assert.deepEqual(
    [same.code, same.verdict, same.paired, same.mismatched, same.staggers[0].copyIntervalMs],
    [0, 'match', 4, 0, 80],
    same.stderr,
  );
  assert(existsSync(join(same.out, 'strip.png')) && same.strip.timesMs.length >= 2 && same.strip.timesMs.length <= 8);
  // A wrong delay: the same motion later, and another interval for the group.
  assert.deepEqual([late.code, late.verdict, late.mismatched, late.staggers[0].copyIntervalMs], [3, 'mismatch', 2, 144], late.stderr);
  assert.deepEqual(
    late.elements
      .filter((e) => e.copy.verdict === 'mismatch')
      .map((e) => e.copy.lagMs)
      .sort(),
    [128, 64],
  );
  // Another easing ends in the same place at the same time, and no shift in time explains it.
  assert.deepEqual([eased.code, eased.verdict, eased.mismatched, eased.staggers[0].copyIntervalMs], [3, 'mismatch', 3, 80], eased.stderr);
  assert(eased.elements.every((e) => e.copy.verdict === 'match' || e.copy.lagMs === undefined));
  assert.equal(JSON.parse(readFileSync(join(eased.out, 'result.json'), 'utf8')).elements.length, 4);
  // After the click the panel grows, a colour changes and a clip opens. The panel rests 7 px to the side in the copy, which is told apart from its motion.
  const of = (result, id) => result.elements.find((e) => e.selector === id);
  assert.deepEqual(
    [click.code, click.verdict, click.moving, of(click, '#panel').channels.height.to, click.notRead],
    [0, 'match', 3, 120, { canvasesInView: 1 }],
    click.stderr,
  );
  assert.deepEqual(of(click, '#panel').copy.restOffset, { x: 7 });
  assert.deepEqual([of(click, '#tint').channels.backgroundB.to, of(click, '#wipe').channels.clip2.from], [255, 100]);
  // Another end colour and another first clip are found, in the unit of each: a channel of 255 and a percentage.
  assert.deepEqual([tinted.code, tinted.verdict, tinted.mismatched], [3, 'mismatch', 2], tinted.stderr);
  assert.deepEqual(
    [
      [of(tinted, '#tint').copy.channel, of(tinted, '#tint').copy.largestDifference],
      [of(tinted, '#wipe').copy.channel, of(tinted, '#wipe').copy.largestDifference],
    ],
    [
      ['backgroundB', 100],
      ['clip2', 40],
    ],
  );
  // What a scroll moves at once is seen whichever frame it lands in.
  assert.deepEqual(
    [scroll.code, scroll.verdict, scroll.elements.map((e) => [e.selector, e.channels.x.to])],
    [0, 'match', [['#far', 150]]],
    scroll.stderr,
  );
  assert.deepEqual(scroll.pageScroll, { original: { from: 0, to: 1500 }, copy: { from: 0, to: 1500 }, varies: false });
  // A shorter copy cannot scroll as far. That is said first, and elements are not compared across two places.
  assert.deepEqual(
    [short.code, short.verdict, short.elementsCompared, short.pageScroll.originalAt, short.pageScroll.copyAt],
    [3, 'mismatch', false, 1500, 1150],
    short.stderr,
  );
  assert.match(short.reason, /original is at 1500 px and the copy at 1150 px/);
  assert.deepEqual([still.code, still.verdict], [2, 'not-measured'], still.stderr);
});

test('a style kept inside an element and a running clock do not hide its counterpart', { timeout: 60000 }, async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'find-motion-text-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const html = (inner, clock, word = 'Open for work') => `<!doctype html><style>
div{position:absolute;left:0;width:200px;height:40px;animation:rise .3s linear both}@keyframes rise{from{transform:translateY(90px)}}</style>
<div style="top:40px">${inner}<p>${word}</p></div><div style="top:200px">Local time ${clock} (GMT+1)</div>`;
  const pages = {
    original: html('<style>.dot{color:red}</style><script>/* player */</script>', '23:12:48'),
    same: html('', '23:12:44'),
    other: html('', '23:12:44', 'Closed'),
  };
  for (const [name, text] of Object.entries(pages)) writeFileSync(join(dir, name + '.html'), text);
  const url = (name) => pathToFileURL(join(dir, name + '.html')).href;
  const [same, other] = await Promise.all(
    ['same', 'other'].map((name) => call(['--url', url('original'), '--copy', url(name), '--watch-ms', '480'], join(dir, 'out-' + name))),
  );
  assert.equal(same.code, 0, same.err || same.reason);
  assert.deepEqual([same.verdict, same.paired], ['match', 2]);
  assert.equal(other.code, 3);
  assert.match(other.reason, /in one page only/);
});

test('wrong input is refused before a browser starts', async () => {
  for (const args of [
    [],
    ['--url', 'https://example.com', '--out', 'x', '--watch-ms', '50'],
    ['--url', 'example.com', '--out', 'x', '--watch-ms', '500'],
    ['--url', 'https://example.com', '--out', 'x', '--watch-ms', '500', '--click', '#a', '--scroll-to', '10'],
    ['--url', 'https://example.com', '--out', tmpdir(), '--watch-ms', '500'],
  ]) {
    const { code, err } = await call(args);
    assert.equal(code, 1, err);
  }
});

// The other engines run only where Playwright's builds of them are installed.
for (const engine of ['firefox', 'webkit']) {
  const { createRequire } = await import('node:module');
  const installed = existsSync(createRequire(import.meta.url)('playwright-core')[engine].executablePath());
  test(
    `find-motion gives the same verdicts in ${engine}`,
    { skip: !installed && `${engine} is not installed`, timeout: 60000 },
    async () => {
      const dir = mkdtempSync(join(tmpdir(), 'find-motion-engine-'));
      const css = (delay, blue) =>
        `<!doctype html><style>body{margin:0}i{position:absolute;top:20px;left:0;width:40px;height:40px;animation:go .2s linear both}i:nth-child(2){top:80px;animation-delay:${delay}ms}i:nth-child(3){top:140px;animation-delay:${2 * delay}ms}@keyframes go{from{transform:translateX(0);background:rgb(0,0,0)}to{transform:translateX(200px);background:rgb(0,0,${blue})}}</style><p><i></i><i></i><i></i></p>`;
      for (const [name, html] of [
        ['a', css(64, 255)],
        ['b', css(64, 255)],
        ['c', css(128, 155)],
      ])
        writeFileSync(join(dir, `${name}.html`), html);
      const file = (name) => pathToFileURL(join(dir, `${name}.html`)).href;
      const run = (copy) =>
        call(['--url', file('a'), '--copy', file(copy), '--watch-ms', '480', '--browser', engine], join(dir, `out-${copy}`));
      const [same, other] = await Promise.all([run('b'), run('c')]);
      assert.deepEqual(
        [same.code, same.verdict, same.browser, same.paired, same.staggers[0].intervalMs],
        [0, 'match', engine, 3, 64],
        same.err,
      );
      assert.deepEqual([other.code, other.verdict, other.staggers[0].copyIntervalMs], [3, 'mismatch', 128], other.err);
      rmSync(dir, { recursive: true, force: true });
    },
  );
}

test('a start shifted after a load is not measured, and after a click it is a difference', { timeout: 60000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), 'find-motion-shift-'));
  // Three boxes slide one after another on load, and one more slides after a click. `late` delays every one of them.
  const html = (
    late,
  ) => `<!doctype html><style>body{margin:0}i{position:absolute;left:0;width:40px;height:40px;background:#000;animation:go .2s linear both}
i:nth-of-type(1){top:20px;animation-delay:${late}ms}i:nth-of-type(2){top:80px;animation-delay:${late + 64}ms}i:nth-of-type(3){top:140px;animation-delay:${late + 128}ms}
@keyframes go{from{transform:translateX(0)}to{transform:translateX(200px)}}
b{position:absolute;top:300px;left:0;width:40px;height:40px;background:#000;transition:transform .2s linear ${late}ms}.on b{transform:translateX(200px)}</style>
<p><i></i><i></i><i></i></p><button id="go" onclick="document.body.className='on'">go</button><b></b>`;
  writeFileSync(join(dir, 'a.html'), html(0));
  writeFileSync(join(dir, 'b.html'), html(160));
  const file = (name) => pathToFileURL(join(dir, `${name}.html`)).href;
  const run = (name, more) => call(['--url', file('a'), '--copy', file('b'), '--watch-ms', '640', ...more], join(dir, name));
  const [load, click] = await Promise.all([run('load', []), run('click', ['--click', '#go', '--lead-ms', '1200'])]);
  assert.deepEqual([load.code, load.verdict, load.commonLagMs, load.sharedBy, load.mismatched], [2, 'not-measured', 160, 3, 3], load.err);
  assert.match(load.reason, /160 ms later in the copy\. After a load the start follows loading time/);
  assert.deepEqual([click.code, click.verdict, click.mismatched, click.elements[0].copy.lagMs], [3, 'mismatch', 1, 160], click.err);
  // This page is one screen tall, so a scroll of the window moves nothing. That is said, and the page at rest is not judged.
  const stuck = await run('stuck', ['--scroll-to', '900', '--lead-ms', '1200']);
  assert.deepEqual([stuck.code, stuck.verdict], [2, 'not-measured'], stuck.err);
  assert.match(stuck.reason, /window of the original did not scroll to 900 px/);
  rmSync(dir, { recursive: true, force: true });
});

test('a fixed wrapper that paints nothing is not a missing element, and one that paints still is', { timeout: 60000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), 'find-motion-empty-'));
  // A fixed element follows the scroll, so its place on the page changes. The wrapper holds only styles and a clearfix.
  const html = (wrapper) => `<!doctype html><style>body{margin:0;height:4000px}
#tag{position:fixed;top:0;left:0;width:40px;height:40px;background:#000}.w{position:fixed;top:0;left:0;width:100%}</style>${wrapper}<div id="tag"></div>`;
  const empty = '<style>.e::before,.e::after{content:" ";display:table}</style><section class="w"><div class="e"><style>.x{color:red}</style></div></section>';
  const paints = {
    child: '<section class="w"><div style="position:absolute;top:90px;width:50px;height:50px;background:red"></div></section>',
    shadow: '<section class="w" style="box-shadow:0 0 0 4px red"></section>',
    before: '<style>.w::before{content:"";position:absolute;top:90px;width:50px;height:50px;background:red}</style><section class="w"></section>',
    line: '<svg class="w" width="300" height="20" style="overflow:visible"><path d="M0 10H300" stroke="red" stroke-width="4"/></svg>',
  };
  writeFileSync(join(dir, 'copy.html'), html(''));
  const file = (name) => pathToFileURL(join(dir, `${name}.html`)).href;
  const run = (name, wrapper) => {
    writeFileSync(join(dir, `${name}.html`), html(wrapper));
    const more = ['--copy', file('copy'), '--scroll-to', '900', '--lead-ms', '200', '--watch-ms', '160'];
    return call(['--url', file(name), ...more], join(dir, `out-${name}`));
  };
  const nothing = await run('empty', empty);
  assert.deepEqual([nothing.code, nothing.verdict, nothing.missingInCopy], [0, 'match', []], nothing.err || nothing.reason);
  for (const [name, wrapper] of Object.entries(paints)) {
    const seen = await run(name, wrapper);
    assert.equal(seen.verdict, 'not-measured', `${name}: ${seen.err || seen.reason}`);
    assert.ok(seen.missingInCopy.length > 0, name);
  }
  rmSync(dir, { recursive: true, force: true });
});
