/** Collect the existing lossless CDP diagnostic on this isolated page, without a debugging port. */
import { join } from 'node:path';
import { writeFile } from 'node:fs/promises';
import { recordPng } from '../verify/lib/record_cdp_png.mjs';

const events = ['Inspector.detached', 'Page.screencastVisibilityChanged', 'Page.frameNavigated',
  'Page.navigatedWithinDocument', 'Page.frameStoppedLoading',
  'Page.frameStartedLoading', 'Page.loadEventFired', 'Page.screencastFrame'];

export function connectionFor(session, id) {
  return {
    pageEndpointId: id,
    send: (method, params) => session.send(method, params),
    onEvent(listener) {
      const handlers = events.map(method => {
        const handler = params => listener({method, params});
        session.on(method, handler);
        return () => session.off(method, handler);
      });
      return () => handlers.forEach(off => off());
    },
    close() {}, // The caller owns the session through the final clock sample.
  };
}

const readClock = page => page.evaluate(() => (() => {
  const before = performance.now();
  const wall = Date.now();
  return {before, wall, after: performance.now(), origin: performance.timeOrigin};
})());

export async function recordStream(page, directory, visit, perform) {
  const session = await page.context().newCDPSession(page);
  try {
    const {targetInfo} = await session.send('Target.getTargetInfo');
    const targetId = targetInfo.targetId;
    const stopFile = join(directory, 'stop');
    let ready;
    const started = new Promise(resolve => { ready = resolve; });
    // recordPng validates the endpoint, but the injected session never opens a socket.
    const capture = recordPng({
      targetId, endpoint: 'http://127.0.0.1', out: directory, stopFile, durationMs: 60000,
      maxFrames: 3000, maxBytes: 536870912,
    }, {connection: connectionFor(session, targetId), onReady: () => ready(true)});
    if (!await Promise.race([started, capture.then(() => false)])) {
      throw Error((await capture).error || 'Stream did not start');
    }
    try {
      visit.beforeClock = await readClock(page);
      await perform();
      visit.afterClock = await readClock(page);
    } finally {
      await writeFile(stopFile, 'done', {flag: 'wx'});
      const receipt = await capture;
      if (receipt.status !== 'captured' || receipt.stopReason !== 'stop-file')
        visit.issues.push(receipt.error || 'Stream ended before all inputs');
    }
  } finally {
    await session.detach();
  }
}
