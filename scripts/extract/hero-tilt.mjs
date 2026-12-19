/** Local single-axis angles only. No world-space decomposition or parity claim. */
export function installHeroTilt({ token }) {
  const near = (a, b) => Math.abs(a - b) < 0.00001;
  window[token + 'tilt'] = (chain, truncated) => {
    const result = { tiltX: 0, tiltY: 0, tiltOwner: null, tiltIssue: null, perspective: [] };
    let rotation = null;
    for (const { css, identity } of chain) {
      if (css.perspective !== 'none') {
        const distancePx = Number.parseFloat(css.perspective);
        if (Number.isFinite(distancePx) && distancePx > 0)
          result.perspective.push({ owner: identity, distancePx });
        else result.tiltIssue = 'unsupported-perspective';
      }
      if (['rotate', 'scale', 'translate'].some(key => css[key] && css[key] !== 'none'))
        result.tiltIssue = 'independent-transform';
      if (css.transform === 'none') continue;
      const match = /^(matrix3d|matrix)\(([^)]+)\)$/.exec(css.transform);
      const values = match?.[2].split(',').map(Number);
      if (!values || values.some(v => !Number.isFinite(v))) {
        result.tiltIssue = 'unsupported-transform';
        continue;
      }
      if (match[1] === 'matrix' && values.length === 6 &&
          values.slice(0, 4).every((v, i) => near(v, [1, 0, 0, 1][i]))) continue;
      if (match[1] !== 'matrix3d' || values.length !== 16) {
        result.tiltIssue = 'composed-or-scaled-transform';
        continue;
      }
      const identityMatrix = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
      if (values.every((v, i) => near(v, identityMatrix[i]))) continue;
      let found = null;
      for (const axis of ['X', 'Y']) {
        const angle = axis === 'X' ? Math.atan2(values[6], values[5]) :
          Math.atan2(-values[2], values[0]);
        const c = Math.cos(angle), s = Math.sin(angle);
        const expected = axis === 'X' ?
          [1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1] :
          [c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1];
        // The signed principal angle is ambiguous at the half-turn boundary.
        if (Math.abs(angle) < Math.PI - 0.0001 &&
            values.every((v, i) => near(v, expected[i]))) found = { axis, angle };
      }
      if (!found || rotation) result.tiltIssue = 'composed-or-scaled-transform';
      else rotation = { ...found, identity };
    }
    if (truncated) result.tiltIssue = 'ancestor-limit';
    if (result.tiltIssue) result.tiltX = result.tiltY = null;
    else if (rotation) {
      result['tilt' + rotation.axis] = rotation.angle * 180 / Math.PI;
      result.tiltOwner = rotation.identity;
    }
    return result;
  };
}
