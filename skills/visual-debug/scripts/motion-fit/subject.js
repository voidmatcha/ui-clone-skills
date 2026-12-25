// Apply the same identity contract before any normalization or curve fitting.
export function subjectGuard() {
  let first,
    initialized = false;
  return (key) => {
    if (key !== undefined && (typeof key !== 'string' || !key.trim()))
      throw new Error('Expected a nonempty string subjectKey');
    if (initialized && key !== first)
      throw new Error('Missing or changed subjectKey within one motion recording');
    first = key;
    initialized = true;
  };
}

export function validSubjects(rows) {
  const check = subjectGuard();
  try {
    for (const row of rows) check(row.subjectKey);
    return true;
  } catch {
    return false;
  }
}
