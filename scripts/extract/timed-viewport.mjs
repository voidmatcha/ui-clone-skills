/**
 * Wait and take the first clock reading in one browser task. Sleeping on
 * the host after a separate clock query adds the return trip to the delay.
 * The probe owns the origin (e.g. a scroll command or a trusted click).
 * Never correct its timestamps or replace a late reading.
 */
export async function readAt(probe, requestedMs, timeoutMs = 5000) {
  if (!Number.isFinite(requestedMs) || requestedMs < 0 || !Number.isFinite(timeoutMs) ||
      timeoutMs < 1 || requestedMs + timeoutMs > 2147483647) throw RangeError('Invalid clock budget');
  const start = performance.now();
  let timer;
  try {
    const {before, slept} = await Promise.race([
      probe.evaluate((clock, target) => (async () => {
        const now = clock.now();
        if (!Number.isFinite(now) || now < 0) throw Error('Missing capture origin');
        const delay = Math.ceil(target - now);
        const start = performance.now();
        if (delay > 0) await new Promise(resolve => setTimeout(resolve, delay));
        const slept = performance.now() - start;
        return {before: clock.read('before'), slept};
      })(), requestedMs),
      // A page can suspend or replace its timers. Do not wait indefinitely.
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(Error('Capture clock timed out')), requestedMs + timeoutMs);
      }),
    ]);
    return {before, beforeRead: Math.max(0, performance.now() - start - slept)};
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Capture a Chromium compositor frame without waiting for document.fonts.ready.
 * The caller must bracket this with the page clock, report pending assets,
 * verify the image dimensions and retain late frames as uncertain.
 */
export async function timedViewport(page, {optimizeForSpeed = true, timeoutMs = 5000} = {}) {
  if (typeof timeoutMs !== 'number' || !Number.isFinite(timeoutMs) || timeoutMs < 1 ||
      timeoutMs > 2147483647) throw TypeError('timeoutMs must be between 1 and 2147483647');

  // Every path consumes late responses and clears its timer. Cancellation cannot
  // cancel browser work, so a timed-out session is closed and never reused.
  function bounded(operation, label, onTimeout = () => {}) {
    let cancel;
    const promise = new Promise((resolve, reject) => {
      let settled = false;
      const finish = (callback, value) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        callback(value);
      };
      cancel = error => finish(reject, error);
      const timer = setTimeout(() => {
        finish(reject, Error(`Chromium viewport ${label} timed out after ${timeoutMs}ms`));
        onTimeout();
      }, timeoutMs);
      Promise.resolve().then(operation).then(
        value => finish(resolve, value), error => finish(reject, error),
      );
    });
    return {promise, cancel};
  }

  let expired = false;
  const opening = Promise.resolve().then(() => page.context().newCDPSession(page)).then(session => {
    if (expired) bounded(() => session.detach(), 'detach').promise.catch(() => {});
    return session;
  });
  const session = await bounded(() => opening, 'session', () => { expired = true; }).promise;
  let closed = false, busy = false, cancelCapture, detaching;
  const closedError = Error('Chromium viewport recorder closed');
  const detach = () => detaching ||= bounded(() => session.detach(), 'detach').promise;
  function close() {
    closed = true;
    cancelCapture?.(closedError);
    return detach();
  }
  return {
    async capture() {
      if (closed) throw closedError;
      if (busy) throw Error('Chromium viewport capture already in progress');
      busy = true;
      const operation = bounded(async () => {
        if (closed) throw closedError;
        // A narrow emulated viewport can share a wider Chromium window
        // surface. Request the full visible document rect at this scroll
        // position, including the metrics read in the same capture budget.
        const size = page.viewportSize?.();
        let clip;
        if (size) {
          const {visualViewport} = await session.send('Page.getLayoutMetrics');
          if (closed) throw closedError;
          const {pageX, pageY, scale} = visualViewport;
          clip = {
            x: pageX, y: pageY, scale,
            width: Math.ceil(size.width / scale), height: Math.ceil(size.height / scale),
          };
        }
        return session.send('Page.captureScreenshot', {
          format: 'png', fromSurface: true, captureBeyondViewport: false, optimizeForSpeed,
          ...(clip && {clip}),
        });
      }, 'capture', () => { close().catch(() => {}); });
      cancelCapture = operation.cancel;
      try {
        const {data} = await operation.promise;
        const frame = Buffer.from(data, 'base64');
        if (frame.length < 24 || frame.readUInt32BE(0) !== 0x89504e47 ||
            frame.readUInt32BE(4) !== 0x0d0a1a0a) throw Error('Missing Chromium PNG frame');
        return frame;
      } finally {
        busy = false;
        cancelCapture = undefined;
      }
    },
    close,
  };
}
