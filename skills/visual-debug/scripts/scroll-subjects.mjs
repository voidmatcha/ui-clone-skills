/** Bind a fresh set of exact subjects immediately before one input leg. */
export function bindScrollSubjects(plan) {
  if (!Array.isArray(plan) || !plan.length || plan.length > 16)
    throw new TypeError('Expected 1 to 16 scroll subjects');
  const roles = new Set();
  for (const item of plan) {
    if (
      !item ||
      typeof item.role !== 'string' ||
      !/^[a-zA-Z0-9_-]{1,128}$/.test(item.role) ||
      roles.has(item.role) ||
      typeof item.selector !== 'string' ||
      !item.selector.trim() ||
      item.selector.length > 4096 ||
      (item.identity !== undefined &&
        (!item.identity || typeof item.identity !== 'object' || Array.isArray(item.identity)))
    )
      throw new TypeError('Invalid or duplicate scroll subject');
    roles.add(item.role);
  }
  const snapshot = (node) => {
    const keys = [
      'id',
      'data-w-id',
      'data-testid',
      'aria-label',
      'alt',
      'href',
      'src',
      'srcset',
      'sizes',
      'poster',
      'viewBox',
    ];
    return {
      tag: node.localName,
      attr: Object.fromEntries(
        keys.filter((key) => node.hasAttribute(key)).map((key) => [key, node.getAttribute(key)]),
      ),
      ...(node.currentSrc && (node.localName === 'img' || !node.hasAttribute('src'))
        ? { currentSrc: node.currentSrc }
        : {}),
      text: (node.innerText || node.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 4097),
      parent: node.parentElement?.localName ?? null,
      classes: [...node.classList]
        .filter((c) => !/^is-|^has-|active|animat|visible/.test(c))
        .slice(0, 5),
    };
  };
  const visible = (node) => {
    const b = node.getBoundingClientRect();
    if (
      b.width < 12 ||
      b.height < 8 ||
      b.y > innerHeight - 6 ||
      b.x > innerWidth - 6 ||
      b.y + b.height < 6 ||
      b.x + b.width < 6
    )
      return false;
    // A child can override inherited visibility. Opacities compose across ancestors.
    if (getComputedStyle(node).visibility !== 'visible') return false;
    let opacity = 1;
    for (let el = node; el; el = el.parentElement) {
      const css = getComputedStyle(el);
      opacity *= Number(css.opacity);
      if (opacity < 0.025 || css.display === 'none') return false;
    }
    return true;
  };
  const changes = (before, after, path = '') => {
    if (
      before &&
      after &&
      typeof before === 'object' &&
      typeof after === 'object' &&
      !Array.isArray(before) &&
      !Array.isArray(after)
    ) {
      return [...new Set([...Object.keys(before), ...Object.keys(after)])].flatMap((key) =>
        changes(before[key], after[key], path ? path + '.' + key : key),
      );
    }
    return JSON.stringify(before) === JSON.stringify(after)
      ? []
      : [{ field: path, expected: before, actual: after }];
  };
  const bound = [],
    seen = new Set();
  const subjects = plan.map((item) => {
    const row = {
      role: item.role,
      selector: item.selector,
      identity: null,
      issues: [],
      changedFields: [],
    };
    let matches;
    try {
      matches = document.querySelectorAll(item.selector);
    } catch {
      row.issues.push('invalid-selector');
      row.reason = row.issues[0];
      return row;
    }
    row.count = matches.length;
    if (matches.length !== 1) {
      row.issues.push(matches.length ? 'ambiguous' : 'missing');
      row.reason = row.issues[0];
      return row;
    }
    const node = matches[0];
    row.identity = snapshot(node);
    if (row.identity.text.length > 4096) row.issues.push('identity too long');
    row.visible = visible(node);
    if (item.identity !== undefined) {
      row.expectedIdentity = structuredClone(item.identity);
      row.differences = changes(row.expectedIdentity, row.identity);
      row.changedFields = row.differences.map((change) => change.field);
      if (row.changedFields.length) row.issues.push('identity mismatch');
    }
    if (!row.visible) row.issues.push('hidden');
    if (seen.has(node)) row.issues.push('duplicate-subject');
    if (row.issues.length) row.reason = row.issues[0];
    else {
      seen.add(node);
      bound.push({ node, row });
    }
    return row;
  });
  let frame = 0;
  const sample = (isolate, follow = false) => {
    const records = [];
    for (const { node, row: boundRow } of bound) {
      // A diagnostic read must not change the primary identity or frame index.
      const row = follow ? { ...boundRow, issues: [...boundRow.issues] } : boundRow;
      const { role, selector } = row;
      if (row.reason) {
        if (!isolate) throw new Error(row.reason + ': ' + role);
        continue;
      }
      const matches = document.querySelectorAll(selector);
      if (!node.isConnected || matches.length !== 1 || matches[0] !== node) {
        row.issues.push(matches.length > 1 ? 'ambiguous' : matches.length ? 'replaced' : 'missing');
      } else {
        const observed = snapshot(node);
        const differences = changes(row.identity, observed);
        if (differences.length) {
          row.issues.push('identity changed');
          row.observedIdentity = observed;
          row.differences = differences;
          row.changedFields = differences.map((change) => change.field);
        }
        if (!frame && !visible(node)) row.issues.push('hidden before input');
      }
      if (row.issues.length) {
        row.lostFrame = frame;
        row.reason = row.issues[0];
        if (!isolate) throw new Error('Scroll subject ' + row.reason + ': ' + role);
        continue;
      }
      const b = node.getBoundingClientRect();
      for (const axis of ['x', 'y', 'width', 'height']) {
        if (!Number.isFinite(b[axis])) throw new Error('Nonfinite scroll subject geometry: ' + role);
        records.push({ node, key: role + '.' + axis, value: b[axis], allowLoss: isolate });
      }
    }
    if (!follow) frame++;
    return records;
  };
  return {
    subjects,
    read: () => sample(false),
    readAvailable: () => sample(true),
    readFollow: () => sample(true, true),
  };
}
