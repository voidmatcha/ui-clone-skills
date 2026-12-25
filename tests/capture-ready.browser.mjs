import { after, before, test } from 'node:test';
import assert from 'node:assert/strict';
import { loadMotionRuntime } from '../scripts/extract/motion-runtime.mjs';
import { inspectCapture } from '../skills/ui-capture/scripts/capture-ready/index.js';

let browser;
before(async () => {
  const { chromium } = loadMotionRuntime();
  browser = await chromium.launch({
    headless: true,
    ...(process.env.UI_CLONE_CHROMIUM_PATH
      ? { executablePath: process.env.UI_CLONE_CHROMIUM_PATH }
      : { channel: 'chrome' }),
  });
});
after(async () => {
  await browser?.close();
});
const card = '<div id="card" style="width:100px;height:80px">Static card</div>';
async function fixture(html, run) {
  const context = await browser.newContext({ viewport: { width: 640, height: 360 } });
  // All fixtures are offline. Unexpected resource requests never reach a server.
  await context.route('**/*', (route) => route.abort('blockedbyclient'));
  const page = await context.newPage();
  try {
    await page.setContent(html, { waitUntil: 'domcontentloaded' });
    await run(page);
  } finally {
    await context.close();
  }
}
async function observe(page, status, reasons = [], selector = '#card') {
  const result = await inspectCapture(page, { selector });
  assert.equal(result.status, status);
  assert.equal(result.diagnosticOnly, true);
  assert.equal(result.acceptanceEligible, false);
  for (const reason of reasons) assert(result.reasons.includes(reason), JSON.stringify(result));
  return result;
}

test('loaded static target stays clear without DOM or global leakage', async () => {
  await fixture(card, async (page) => {
    const snapshot = () =>
      (() => ({
        html: document.documentElement.outerHTML,
        globals: Object.getOwnPropertyNames(window).sort(),
      }))();
    const before = await page.evaluate(snapshot);
    const result = await observe(page, 'clear');
    assert.deepEqual(result.reasons, []);
    assert.equal(result.metrics.activeAnimations, 0);
    assert.deepEqual(await page.evaluate(snapshot), before);
  });
});

test('original descendant CSS animation and ancestor animation block', async () => {
  await fixture(
    '<style>@keyframes pulse{to{opacity:.2}}#child{animation:pulse 1s infinite}</style>' +
      '<div id="card" style="width:100px;height:80px"><span id="child">Moving</span></div>',
    async (page) => {
      const result = await observe(page, 'blocked', ['active-animation']);
      assert.equal(result.metrics.infiniteAnimations, 1);
    },
  );
  await fixture('<section id="parent">' + card + '</section>', async (page) => {
    await page.evaluate(() =>
      (() => {
        document
          .querySelector('#parent')
          .animate([{ opacity: 1 }, { opacity: 0.2 }], { duration: 1000, iterations: Infinity });
      })(),
    );
    await observe(page, 'blocked', ['active-animation']);
  });
});

test('sibling animation and settled paused animation do not block target', async () => {
  await fixture(card + '<div id="sibling">Sibling</div>', async (page) => {
    await page.evaluate(() =>
      (() => {
        document
          .querySelector('#sibling')
          .animate([{ opacity: 1 }, { opacity: 0.2 }], { duration: 1000, iterations: Infinity });
      })(),
    );
    await observe(page, 'clear');
    await page.evaluate(async () =>
      (async () => {
        const a = document
          .querySelector('#card')
          .animate([{ opacity: 1 }, { opacity: 0.2 }], { duration: 1000, iterations: Infinity });
        a.pause();
        await a.ready;
      })(),
    );
    await observe(page, 'clear');
  });
});

test('hidden geometry, visibility, opacity and ancestor aria-busy block', async () => {
  for (const [html, reason] of [
    ['<section style="display:none">' + card + '</section>', 'hidden-target'],
    ['<section style="opacity:0">' + card + '</section>', 'hidden-target'],
    ['<section style="visibility:hidden">' + card + '</section>', 'hidden-target'],
    ['<section aria-busy="true">' + card + '</section>', 'aria-busy'],
  ])
    await fixture(html, (page) => observe(page, 'blocked', [reason]));
});

test('invalid, missing and ambiguous selectors remain inconclusive', async () => {
  await fixture(card + card, async (page) => {
    await observe(page, 'inconclusive', ['invalid-selector'], '[');
    await observe(page, 'inconclusive', ['missing-target'], '#missing');
    await observe(page, 'inconclusive', ['ambiguous-target']);
  });
});

test('real aborted image blocks, while a genuinely intercepted pending image remains pending', async () => {
  await fixture(
    '<div id="card" style="width:100px;height:80px"><img width="20" height="20" src="https://offline.invalid/fail.png"></div>',
    async (page) => {
      await page.evaluate(async () =>
        (async () => {
          const image = document.querySelector('img');
          if (!image.complete)
            await new Promise((resolve) => {
              image.onload = resolve;
              image.onerror = resolve;
            });
        })(),
      );
      const result = await observe(page, 'blocked', ['failed-image']);
      assert.equal(result.metrics.failedImages, 1);
    },
  );
  await fixture(card, async (page) => {
    let entered, release;
    const requested = new Promise((resolve) => {
      entered = resolve;
    });
    const gate = new Promise((resolve) => {
      release = resolve;
    });
    await page.route('https://offline.invalid/pending.png', async (route) => {
      entered();
      await gate;
      await route.abort('blockedbyclient');
    });
    try {
      await page.evaluate(() =>
        (() => {
          const image = document.createElement('img');
          image.width = image.height = 20;
          image.src = 'https://offline.invalid/pending.png';
          document.querySelector('#card').append(image);
        })(),
      );
      await requested;
      const result = await observe(page, 'blocked', ['pending-image']);
      assert.equal(result.metrics.pendingImages, 1);
    } finally {
      const failed = page.waitForEvent('requestfailed');
      release();
      await failed;
    }
  });
});

test('font loading and unavailable font/animation APIs preserve uncertainty', async () => {
  await fixture(card, async (page) => {
    await page.evaluate(() =>
      (() => {
        Object.defineProperty(document, 'fonts', { configurable: true, value: { status: 'loading' } });
      })(),
    );
    await observe(page, 'blocked', ['fonts-loading']);
    await page.evaluate(() =>
      (() => {
        Object.defineProperty(document, 'fonts', { configurable: true, value: undefined });
      })(),
    );
    await observe(page, 'inconclusive', ['fonts-unavailable']);
  });
  await fixture(card, async (page) => {
    await page.evaluate(() =>
      (() => {
        Element.prototype.getAnimations = undefined;
      })(),
    );
    await observe(page, 'inconclusive', ['animations-unavailable']);
  });
});

test('opaque, shadow and bounded subtree/ancestor scans remain inconclusive', async () => {
  await fixture('<div id="card" style="width:100px;height:80px"><canvas></canvas></div>', (page) =>
    observe(page, 'inconclusive', ['opaque-content']),
  );
  await fixture(card, async (page) => {
    await page.evaluate(() =>
      (() => {
        document.querySelector('#card').attachShadow({ mode: 'open' }).innerHTML = '<span>Shadow</span>';
      })(),
    );
    await observe(page, 'inconclusive', ['shadow-content']);
  });
  await fixture(
    '<div id="card" style="width:100px;height:80px">' + '<span>x</span>'.repeat(512) + '</div>',
    (page) => observe(page, 'inconclusive', ['subtree-limit']),
  );
  await fixture('<section>'.repeat(130) + card + '</section>'.repeat(130), (page) =>
    observe(page, 'inconclusive', ['ancestor-limit']),
  );
});

test('the visible area includes the intersection of nested scrollports', async () => {
  const panel = (offset) =>
    '<div style="overflow:hidden;width:80px;height:50px;position:relative">' +
    '<div style="width:150px;height:100px;overflow:auto">' +
    '<div id="card" style="width:120px;height:25px;transform:translateY(' +
    offset +
    'px)">item</div></div></div>';
  await fixture(panel(70), (page) => observe(page, 'blocked', ['clipped-target']));
  await fixture(panel(44), (page) => observe(page, 'clear'));
  await fixture(
    '<div style="overflow:clip;width:20px;height:20px">' +
      '<div id="card" style="position:fixed;top:120px;left:90px;width:20px;height:30px">fixed</div></div>',
    (page) => observe(page, 'clear'),
  );
});

test('hidden descendants cannot block a static card but visible busy descendants do', async () => {
  const markup =
    '<style>@keyframes spin {to{transform:rotate(1turn)}}</style>' +
    '<div id="card" style="width:100px;height:100px">Visible' +
    '<div style="opacity:0" aria-busy="true"><div style="animation:spin 1s infinite">hidden</div>' +
    '<img width="20" height="20" src="data:,broken"></div></div>';
  await fixture(markup, async (page) => {
    const result = await observe(page, 'clear');
    assert.equal(result.metrics.failedImages, 0);
    assert.equal(result.metrics.activeAnimations, 0);
  });
  await fixture('<div id="card"><span aria-busy="true">Loading</span></div>', (page) =>
    observe(page, 'blocked', ['aria-busy']),
  );
});

test('an opacity reveal starting at zero is still relevant while pending', async () => {
  await fixture(
    '<style>@keyframes reveal {from{opacity:0} to{opacity:1}}</style>' +
      '<div id="card">heading<span style="animation:reveal 2s 10s both">next</span></div>',
    (page) => observe(page, 'blocked', ['active-animation']),
  );
});

test('descendant assets and animation effects use their own clipping ancestors', async () => {
  const pageWith = (x) =>
    '<style>@keyframes tint{to{color:blue}}</style>' +
    '<div id="card" style="width:180px;height:60px">Card' +
    '<div style="overflow:hidden;width:80px;height:24px;position:relative">' +
    '<div style="animation:tint 2s infinite;position:absolute;left:' +
    x +
    'px;width:60px;height:20px">' +
    '<img width="40" height="16" src="data:,missing"></div></div></div>';
  await fixture(pageWith(110), (page) => observe(page, 'clear'));
  await fixture(pageWith(44), async (page) => {
    await page.waitForLoadState('load');
    await observe(page, 'blocked', ['failed-image', 'active-animation']);
  });
});

test('viewport and ancestor visibility can fail independently or at the same time', async () => {
  const panel = (overflow) =>
    '<div style="width:150px;height:40px;overflow:' +
    overflow +
    '">' +
    '<div id="card" style="width:120px;height:32px;transform:translateX(-300px)">item</div></div>';
  await fixture(panel('hidden'), (page) => observe(page, 'blocked', ['outside-viewport', 'clipped-target']));
  await fixture(panel('visible'), async (page) => {
    const report = await observe(page, 'blocked', ['outside-viewport']);
    assert.ok(!report.reasons.includes('clipped-target'));
  });
});

test('an entering card is not clear just because its animation starts outside a clip', async () => {
  for (const property of ['transform:translateX(140px)', 'translate:140px 0', 'left:140px']) {
    await fixture(
      '<style>@keyframes enter{from{' + property + '}}</style>' +
      '<div id="card" style="overflow:hidden;width:100px;height:60px;position:relative">' +
      '<div id="slide" style="left:0;position:absolute;width:80px;height:30px;animation:enter 2s 10s both">Card</div></div>',
      async (page) => {
        assert.ok(await page.evaluate(() => (() => {
          const box = (id) => document.getElementById(id).getBoundingClientRect();
          return box('slide').left >= box('card').right;
        })()));
        const result = await observe(page, 'blocked', ['active-animation']);
        assert.equal(result.metrics.activeAnimations, 1);
      },
    );
  }
});

test('seeking and unavailable video frames are distinguishable from an idle video', async () => {
  await fixture('<div id="card"><video width="160" height="90"></video></div>', async (page) => {
    await observe(page, 'inconclusive', ['opaque-content']);
    await page.evaluate(() => (() => {
      const video = document.querySelector('video');
      Object.defineProperties(video, {
        seeking: { value: true }, readyState: { value: 1 },
      });
    })());
    await observe(page, 'blocked', ['opaque-content', 'video-seeking', 'video-frame-pending']);
  });
  await fixture('<div id="card"><video src="data:video/mp4,broken"></video></div>', async (page) => {
    await page.waitForFunction(() => (() => !!document.querySelector('video').error)());
    await observe(page, 'blocked', ['video-error', 'opaque-content']);
  });
});

test('visible SVG SMIL motion remains inconclusive without claiming a CSS animation count', async () => {
  const drawing = (style = '', animation = true) =>
    '<svg id="card" width="200" height="100"><rect width="20" height="20" fill="red" style="' + style + '">' +
    (animation ? '<animateTransform attributeName="transform" type="translate" from="0 0" to="100 0" dur="1s" repeatCount="indefinite"/>' : '') +
    '</rect></svg>';
  await fixture(drawing(), async (page) => {
    assert.equal(await page.evaluate(() => (() => document.getAnimations().length)()), 0);
    const result = await observe(page, 'inconclusive', ['svg-animation']);
    assert.equal(result.metrics.activeAnimations, 0);
    await page.evaluate(() => (() => document.querySelector('svg').pauseAnimations())());
    await observe(page, 'inconclusive', ['svg-animation']);
  });
  await fixture(drawing('', false), (page) => observe(page, 'clear'));
  await fixture(drawing('display:none'), (page) => observe(page, 'clear'));
});

test('a completed SVG animation and a visibility reveal retain unsupported timing evidence', async () => {
  await fixture('<svg id="card" width="100" height="80"><rect width="20" height="20">' +
    '<animate attributeName="x" from="0" to="20" dur="1s" fill="freeze"/>' +
    '</rect></svg>', async (page) => {
    await page.evaluate(() => (() => {
      const svg = document.querySelector('svg');
      svg.pauseAnimations(); svg.setCurrentTime(2);
    })());
    await observe(page, 'inconclusive', ['svg-animation']);
  });
  await fixture('<svg id="card" width="100" height="80"><rect width="20" height="20" visibility="hidden">' +
    '<set attributeName="visibility" to="visible" begin="60s"/>' +
    '</rect></svg>', (page) => observe(page, 'inconclusive', ['svg-animation']));
});

test('local SMIL references affect their subject and preserve unrelated SVG targets', async () => {
  await fixture('<svg width="200" height="100"><rect id="card" width="20" height="20"/>' +
    '<rect id="other" x="50" width="20" height="20"/>' +
    '<animate href="#card" attributeName="x" from="0" to="30" dur="1s" repeatCount="indefinite"/>' +
    '</svg>', async (page) => {
    await observe(page, 'inconclusive', ['svg-animation']);
    await observe(page, 'clear', [], '#other');
  });
  await fixture('<svg width="200" height="100">' + '<g/>'.repeat(512) +
    '<rect id="card" width="20" height="20"/></svg>',
    (page) => observe(page, 'inconclusive', ['svg-animation-limit']));
});

test('a clipped SVG subject can enter while a clipped paint-only effect stays irrelevant', async () => {
  for (const [attribute, from, to, status] of [
    ['x', 200, 0, 'inconclusive'],
    ['fill', 'red', 'blue', 'clear'],
  ]) {
    await fixture('<div id="card" style="width:100px;height:80px;overflow:hidden"><svg width="300" height="80">' +
      '<rect x="200" width="20" height="20"><animate attributeName="' + attribute +
      '" from="' + from + '" to="' + to + '" begin="60s" dur="1s" fill="freeze"/>' +
      '</rect></svg></div>', (page) => observe(page, status, status === 'clear' ? [] : ['svg-animation']));
  }
});

test('CSS image references keep asset readiness unknown without refetching or mutating the target', async (t) => {
  for (const [label, css, expected] of [
    ['failed background', '#card{background-image:url(https://invalid.example/card.jpg)}', 'inconclusive'],
    ['nested image', '#card span{background-image:url(https://invalid.example/child.jpg)}', 'inconclusive'],
    ['generated image', '#card::before{content:url(https://invalid.example/before.jpg)}', 'inconclusive'],
    ['mask image', '#card{mask-image:url(https://invalid.example/mask.svg)}', 'inconclusive'],
    ['gradient with URL', '#card{background-image:linear-gradient(red,blue),url(https://invalid.example/card.jpg)}', 'inconclusive'],
    ['gradients only', '#card{background-image:linear-gradient(red,blue),radial-gradient(gray,white)}', 'clear'],
    ['hidden child', '#card span{display:none;background-image:url(https://invalid.example/card.jpg)}', 'clear'],
    ['literal text', '#card::before{content:"url(fictional.png)"}', 'clear'],
  ]) {
    await t.test(label, async () => fixture(
      '<style>' + css + '</style><div id="card" style="width:100px;height:80px"><span>child</span></div>',
      async (page) => {
        await page.waitForLoadState('load');
        const requests = [];
        page.on('request', (r) => requests.push(r.url()));
        const before = await page.content();
        const result = await inspectCapture(page, {selector:'#card'});
        assert.equal(result.status, expected);
        assert.deepEqual(result.reasons, expected === 'clear' ? [] : ['css-image-unverified']);
        assert.equal(result.acceptanceEligible, false);
        assert.equal(await page.content(), before);
        assert.deepEqual(requests, []);
      },
    ));
  }
});
