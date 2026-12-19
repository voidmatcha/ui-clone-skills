/**
 * Capture a Chromium compositor frame without waiting for document.fonts.ready.
 * The caller must bracket this with the page clock, report pending assets,
 * verify the image dimensions and retain late frames as uncertain.
 */
export async function timedViewport(page, {optimizeForSpeed = true} = {}) {
  const session = await page.context().newCDPSession(page);
  return {
    async capture() {
      const {data} = await session.send('Page.captureScreenshot', {
        format: 'png', fromSurface: true, captureBeyondViewport: false, optimizeForSpeed,
      });
      const frame = Buffer.from(data, 'base64');
      if (frame.length < 24 || frame.readUInt32BE(0) !== 0x89504e47 ||
          frame.readUInt32BE(4) !== 0x0d0a1a0a) throw Error('Missing Chromium PNG frame');
      return frame;
    },
    close: () => session.detach(),
  };
}
