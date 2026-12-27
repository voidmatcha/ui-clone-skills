// Kept apart from curve-find-motion.browser.test.mjs: each browser file has its own time limit.
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { call } from './find-motion-call.mjs';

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
  const [load, click, stuck] = await Promise.all([
    run('load', []),
    run('click', ['--click', '#go', '--lead-ms', '1200']),
    run('stuck', ['--scroll-to', '900', '--lead-ms', '1200']),
  ]);
  assert.deepEqual([load.code, load.verdict, load.commonLagMs, load.sharedBy, load.mismatched], [2, 'not-measured', 160, 3, 3], load.err);
  assert.match(load.reason, /160 ms later in the copy\. After a load the start follows loading time/);
  assert.deepEqual([click.code, click.verdict, click.mismatched, click.elements[0].copy.lagMs], [3, 'mismatch', 1, 160], click.err);
  // This page is one screen tall, so a scroll of the window moves nothing. That is said, and the page at rest is not judged.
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
  const names = Object.keys(paints);
  const [nothing, ...painted] = await Promise.all([run('empty', empty), ...names.map((name) => run(name, paints[name]))]);
  assert.deepEqual([nothing.code, nothing.verdict, nothing.missingInCopy], [0, 'match', []], nothing.err || nothing.reason);
  for (const [i, name] of names.entries()) {
    const seen = painted[i];
    assert.equal(seen.verdict, 'not-measured', `${name}: ${seen.err || seen.reason}`);
    assert.ok(seen.missingInCopy.length > 0, name);
  }
  rmSync(dir, { recursive: true, force: true });
});
