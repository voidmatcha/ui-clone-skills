/** Which renderer draws WebGL here, read on a blank page of its own so the pages under test see nothing.
 * A page can detect a software renderer and show a fallback without its 3D scene. */
export async function readWebglRenderer(browser) {
  const context = await browser.newContext();
  try {
    const page = await context.newPage();
    const renderer = await page.evaluate(() => {
      const gl = document.createElement('canvas').getContext('webgl2') ?? document.createElement('canvas').getContext('webgl');
      if (!gl) return null;
      const info = gl.getExtension('WEBGL_debug_renderer_info');
      return String(gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER) ?? '');
    });
    return { renderer, software: renderer === null || /swiftshader|llvmpipe|lavapipe|softpipe|software|basic render|\bwarp\b/i.test(renderer) };
  } catch {
    return { renderer: null, software: null };
  } finally {
    await context.close();
  }
}
