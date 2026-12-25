import test from 'node:test';
import assert from 'node:assert/strict';
import {
  compareScrollLayers,
  observeInputFrames,
} from '../skills/visual-debug/scripts/motion-fit/index.js';
import { bindScrollSubjects } from '../skills/visual-debug/scripts/scroll-subjects.mjs';

test(
  'each input binds exact visible subjects and preserves all identity refusal evidence',
  {
    skip: !process.env.UI_CLONE_CHROMIUM_PATH && 'Set UI_CLONE_CHROMIUM_PATH for offline Chromium',
  },
  async () => {
    const { loadMotionRuntime } = await import('../scripts/extract/motion-runtime.mjs');
    const { chromium } = loadMotionRuntime();
    const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
    try {
      const page = await browser.newPage({ offline: true, viewport: { width: 800, height: 600 } });
      await page.setContent(
        '<style>body{margin:0}div,video{display:block;width:80px;height:40px}</style><div id="card">Card</div><video id="media" src="blob:https://site.test/a"></video>',
      );
      const bind = (plan) =>
        page.evaluate(
          '(() => { const b = (' +
            bindScrollSubjects.toString() +
            ')(' +
            JSON.stringify(plan) +
            '); return {subjects:b.subjects, keys:b.read().map(r=>r.key)}; })()',
        );
      const initial = await bind([
        { role: 'card', selector: '#card' },
        { role: 'media', selector: '#media' },
      ]);
      assert.equal(initial.subjects.length, 2);
      assert.equal(initial.subjects[0].reason, undefined);
      assert.deepEqual(initial.keys, [
        'card.x',
        'card.y',
        'card.width',
        'card.height',
        'media.x',
        'media.y',
        'media.width',
        'media.height',
      ]);
      const expected = initial.subjects[1].identity;
      await page.evaluate(() =>
        (() => {
          document.querySelector('video').setAttribute('src', 'blob:https://site.test/b');
        })(),
      );
      const mismatch = await bind([{ role: 'media', selector: '#media', identity: expected }]);
      assert.deepEqual(mismatch.subjects[0].changedFields, ['attr.src']);
      assert.equal(mismatch.subjects[0].identity.attr.src, 'blob:https://site.test/b');
      assert.equal(mismatch.subjects[0].expectedIdentity.attr.src, 'blob:https://site.test/a');
      assert.deepEqual(mismatch.keys, []);
      await page.evaluate(() =>
        (() => {
          document.querySelector('video').style.display = 'none';
        })(),
      );
      const both = await bind([{ role: 'media', selector: '#media', identity: expected }]);
      assert.deepEqual(both.subjects[0].issues, ['identity mismatch', 'hidden']);
      const absent = await bind([
        { role: 'missing', selector: '#missing' },
        { role: 'ambiguous', selector: 'style,div' },
        { role: 'invalid', selector: '[' },
      ]);
      assert.deepEqual(
        absent.subjects.map((s) => s.reason),
        ['missing', 'ambiguous', 'invalid-selector'],
      );
      assert.deepEqual(absent.keys, []);
      const duplicate = await bind([
        { role: 'card', selector: '#card' },
        { role: 'copy', selector: 'div' },
      ]);
      assert.equal(duplicate.subjects[1].reason, 'duplicate-subject');
      assert.equal(duplicate.keys.length, 4);
      const replacement = await page.evaluate(
        '(() => { const b = (' +
          bindScrollSubjects.toString() +
          ')([{role:"card",selector:"#card"}]); document.querySelector("#card").replaceWith(document.querySelector("#card").cloneNode(true)); try{b.read();return null}catch(e){return e.message} })()',
      );
      assert.match(replacement, /replaced/);
      const returnLeg = await bind([
        { role: 'card', selector: '#card', identity: initial.subjects[0].identity },
      ]);
      assert.equal(returnLeg.subjects[0].reason, undefined);
      const lateHidden = await page.evaluate(
        '(() => { const b = (' +
          bindScrollSubjects.toString() +
          ')([{role:"card",selector:"#card"}]); document.querySelector("#card").style.opacity="0"; try{b.read();return null}catch(e){return e.message} })()',
      );
      assert.match(lateHidden, /hidden before input/);
      await page.evaluate(() =>
        (() => {
          document.querySelector('#card').style.opacity = '1';
        })(),
      );
      await assert.rejects(
        bind([
          { role: 'same', selector: '#card' },
          { role: 'same', selector: '#card' },
        ]),
        /duplicate/,
      );
      await assert.rejects(
        bind(Array.from({ length: 17 }, (_, i) => ({ role: 'item' + i, selector: '#card' }))),
        /1 to 16/,
      );
      const reordered = {
        classes: expected.classes,
        parent: expected.parent,
        text: expected.text,
        attr: expected.attr,
        tag: expected.tag,
      };
      await page.evaluate(() =>
        (() => {
          const v = document.querySelector('video');
          v.style.display = 'block';
          v.setAttribute('src', 'blob:https://site.test/a');
        })(),
      );
      assert.equal(
        (await bind([{ role: 'media', selector: '#media', identity: reordered }])).subjects[0].reason,
        undefined,
      );
      for (const replace of [false, true]) {
        await page.evaluate(`(() => {
        const bound = (${bindScrollSubjects})([{role:'card', selector:'#card'}]);
        window.__scrollSubjectRun = (${observeInputFrames})('wheel', bound.read, 2, 1500).catch(error => ({
          error: error.message, partial: error.partial,
        }));
        if (${replace}) document.querySelector('#card').replaceWith(document.querySelector('#card').cloneNode(true));
      })()`);
        await page.mouse.move(20, 20);
        await page.mouse.wheel(0, 100);
        const result = await page.evaluate(() => (() => window.__scrollSubjectRun)());
        if (replace) {
          assert.match(result.error, /replaced/);
          assert.equal(result.partial.acceptanceEligible, false);
          assert.equal(result.partial.frames.length, 0);
        } else {
          assert.equal(result.frames.length, 2);
          assert.equal(result.acceptanceEligible, false);
          assert.equal(result.action.deltaY, 100);
          assert.deepEqual(Object.keys(result.input.px), [
            'card.x',
            'card.y',
            'card.width',
            'card.height',
          ]);
        }
      }
    } finally {
      await browser.close();
    }
  },
);

test(
  'controlled wheel capture compares the initial layout and all 60 updates across fresh pages',
  {
    skip: !process.env.UI_CLONE_CHROMIUM_PATH && 'Set UI_CLONE_CHROMIUM_PATH for offline Chromium',
    timeout: 20000,
  },
  async () => {
    const { loadMotionRuntime } = await import('../scripts/extract/motion-runtime.mjs');
    const { chromium } = loadMotionRuntime();
    const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
    const plan = {
      roles: ['card'],
      timesMs: Array.from({ length: 60 }, (_, i) => 16 * (i + 1)),
      deltaY: 120,
      clientX: 40,
      clientY: 40,
    };
    const record = async (left) => {
      const page = await browser.newPage({ offline: true });
      try {
        const epoch = Date.UTC(2026, 0, 1);
        await page.clock.install({ time: new Date(epoch) });
        await page.goto(
          'data:text/html,' +
            encodeURIComponent(
              '<!DOCTYPE html><body style="height:3000px"><div id="card" style="width:150px;height:90px">Card</div>',
            ),
        );
        await page.clock.pauseAt(new Date(epoch + 16000));
        await page.mouse.move(40, 40);
        await page.evaluate(`(() => {
        const card = document.querySelector('#card');
        card.style.marginLeft = '${left}px';
        addEventListener('wheel', e => {
          e.preventDefault();
          window.received = true;
          let tick = 0;
          const move = () => {
            card.style.marginLeft = '0px';
            scrollTo(0, 2 * ++tick);
            card.style.transform = 'translateY(' + tick + 'px)';
            if (tick < 60) requestAnimationFrame(move);
          };
          requestAnimationFrame(move);
        }, {passive:false, once:true});
        const {subjects, read} = (${bindScrollSubjects})([{role:'card',selector:'#card'}]);
        const root = document.scrollingElement;
        window.run = (${observeInputFrames})('wheel', () => [
          {node:root,key:'documentPx',value:root.scrollTop}, ...read()
        ],60).then(trace => ({trace,subjects}));
      })()`);
        await page.clock.runFor(64);
        await page.mouse.wheel(0, 120);
        for (let i = 0; i < 100; i++) {
          if (await page.evaluate(() => (() => window.received)())) break;
          await page.waitForTimeout(10);
        }
        assert.equal(await page.evaluate(() => (() => window.received)()), true);
        await page.clock.runFor(960);
        return await page.evaluate(() => (() => window.run)());
      } finally {
        await page.close();
      }
    };
    try {
      const reference = await record(0);
      const equal = compareScrollLayers({ plan, reference, candidate: await record(0) });
      assert.equal(equal.status, 'pass', JSON.stringify(equal.timing));
      assert.equal(equal.groups.additional.passed, 1);
      const changed = compareScrollLayers({ plan, reference, candidate: await record(4) });
      assert.equal(changed.rows[0].layoutErrorPx, 4);
      assert.equal(changed.rows[0].absolute.failedFrames[0], 0);
      assert.equal(changed.status, 'fail');
    } finally {
      await browser.close();
    }
  },
);

test('distinguish recycled content, selected media, long labels and inherited visibility', {
  skip: !process.env.UI_CLONE_CHROMIUM_PATH && 'Set UI_CLONE_CHROMIUM_PATH for offline Chromium',
}, async () => {
  const { loadMotionRuntime } = await import('../scripts/extract/motion-runtime.mjs');
  const { chromium } = loadMotionRuntime();
  const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
  try {
    const page = await browser.newPage({ offline: true });
    await page.setContent('<section style="visibility:hidden"><div id="card" style="height:80px;visibility:visible">Label</div></section><img width="50" height="50" id="img">');
    const result = await page.evaluate(`(async () => {
      const bind = (${bindScrollSubjects});
      const card = document.querySelector('#card'), image = document.querySelector('#img');
      const original = 'a'.repeat(120);
      card.textContent = original + 'A';
      const check = bind([{role:'card',selector:'#card'}]);
      check.read();
      card.textContent = original + 'B';
      let error;
      try { check.read(); } catch (e) { error = e.message; }
      const changed = bind([{role:'card',selector:'#card',identity:check.subjects[0].identity}]);
      const svg = color => 'data:image/svg+xml,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="50" height="50"><rect width="50" height="50" fill="'+color+'"/></svg>');
      image.src = svg('red');
      await image.decode();
      const previous = bind([{role:'media',selector:'#img'}]).subjects[0].identity;
      image.srcset = svg('blue')+' 1x';
      await image.decode();
      const media = bind([{role:'media',selector:'#img',identity:previous}]).subjects[0];
      return { visible:check.subjects[0].visible, error, changed:changed.subjects[0].reason, media };
    })()`);
    assert.equal(result.visible, true);
    assert.match(result.error, /identity changed/);
    assert.equal(result.changed, 'identity mismatch');
    assert.equal(result.media.reason, 'identity mismatch');
    assert.ok(result.media.changedFields.includes('attr.srcset'));
    assert.ok(result.media.changedFields.includes('currentSrc'));
  } finally {
    await browser.close();
  }
});
