// Read-only reachability check. Supply a CSS selector and an optional reviewed dismissal.
(() => {
  const {selector, dismiss} = /* target options */ {};
  const targets = document.querySelectorAll(selector);
  const record = {origin: performance.timeOrigin, atMs: Math.round(performance.now()),
    count: targets.length, url: location.href};
  if (targets.length !== 1) return {...record, state:'ambiguous'};
  const target = targets[0], r = target.getBoundingClientRect();
  const visible = el => {
    const b = el.getBoundingClientRect();
    if (!b.width || !b.height || getComputedStyle(el).visibility !== 'visible') return false;
    for (let n = el; n; n = n.parentElement) if (Number(getComputedStyle(n).opacity) === 0) return false;
    return true;
  };
  const hit = b => document.elementFromPoint(b.left+b.width/2,b.top+b.height/2);
  const active = (el,subtree) => el.getAnimations({subtree}).some(a=>a.pending || a.playState==='running');
  record.moving = active(target,true);
  for (let n = target.parentElement; n; n = n.parentElement) record.moving ||= active(n,false);
  if (!visible(target)) return {...record,state:'hidden'};
  if (target.closest('[inert],[aria-disabled="true"]') || target.matches(':disabled'))
    return {...record,state:'disabled'};
  const top = hit(r);
  if (!top) return {...record,state:'offscreen'};
  const modal = 'dialog,[role="dialog"],[role="alertdialog"],[aria-modal="true"],[class*="modal" i],' +
    '[class*="cookie" i],[id*="cookie" i],[class*="consent" i],[id*="consent" i]';
  const tip = '[role="tooltip"],[class*="tooltip" i]';
  // A pointer-transparent tooltip can still obscure the screenshot.
  for (const node of document.querySelectorAll(tip)) {
    if (node.contains(target) || target.contains(node) || !visible(node)) continue;
    const b=node.getBoundingClientRect();
    if (r.left < b.right && r.right > b.left && r.top < b.bottom && r.bottom > b.top)
      return {...record,state:'tooltip'};
  }
  if (target.contains(top)) return {...record,state:'reachable'};
  let cover = top;
  while (cover && !cover.contains(target)) {
    if (cover.matches(modal)) {
      if (!dismiss) return {...record,state:'modal'};
      const choices = document.querySelectorAll(dismiss), el = choices[0];
      if (choices.length !== 1 || !(el instanceof HTMLButtonElement) || !cover.contains(el) ||
          el.form || el.matches(':disabled') || el.closest('[inert],a[href],[aria-disabled="true"]') ||
          !visible(el) || !el.contains(hit(el.getBoundingClientRect()))) {
        cover = cover.parentElement;
        continue;
      }
      const labels = [el.innerText,el.getAttribute('aria-label'),el.title].filter(s=>s && s.trim());
      const allowed = /^(?:(?:close|dismiss)(?: (?:dialog|modal|popup|banner))?|(?:decline|deny|reject)(?: all)?(?: cookies)?|no thanks|닫기|거절|모두 거부|×)$/i;
      if (!labels.length || !labels.every(s=>allowed.test(s.trim()))) return {...record,state:'unreviewed'};
      return {...record,state:'dismiss', label:labels[0].trim()};
    }
    if (cover.matches('[class*="loader" i],[data-loader],[data-preloader],[role="progressbar"]'))
      return {...record,state:'loader'};
    if (active(cover,false)) record.coverMoving = true;
    cover = cover.parentElement;
  }
  return {...record,state:record.coverMoving?'transition':'covered'};
})()
