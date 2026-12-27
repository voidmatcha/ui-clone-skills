// One read-only sample. Control labels and selectors are observations, never click instructions.
(() => {
  const width = innerWidth, height = innerHeight;
  const findings = [];
  const root = document.documentElement, body = document.body;
  const locked = [root, body].some(el => /^(hidden|clip)$/.test(getComputedStyle(el).overflowY));
  const consent = /cookie|consent|tracking|analytics|privacy preferences|쿠키|개인정보/i;
  const dialog = 'dialog,[role="dialog"],[role="alertdialog"],[aria-modal="true"]';
  const controls = 'button,[role="button"],a[href],input[type="button"],input[type="submit"]';
  const tooltip = '[role="tooltip"],[popover]:popover-open,[class*="tooltip" i]';
  const candidates = document.querySelectorAll(controls + ',' + dialog +
    ',[class*="cookie" i],[id*="cookie" i],[class*="consent" i],[id*="consent" i],' +
    '[class*="loader" i],[data-loader],[data-preloader],[role="progressbar"],[data-notice],h1,h2,p,' +
    'iframe,object,embed,' + tooltip);
  let scanLimited = candidates.length > 1600;
  const clipped = el => {
    const b = el.getBoundingClientRect();
    return Math.max(0, Math.min(width,b.right) - Math.max(0,b.left)) *
      Math.max(0, Math.min(height,b.bottom) - Math.max(0,b.top)) / (width * height);
  };
  const keys = el => {
    const tag = el.localName;
    const names = [...el.classList].filter(n => n.length <= 48).slice(0, 4).map(n => '.' + CSS.escape(n));
    const id = el.id && el.id.length <= 96 ? '#' + CSS.escape(el.id) : '';
    return [...new Set([id, ...names.map(n => tag + n), tag + names.join('')])].filter(q => q && q !== tag);
  };
  const selector = el => {
    const unique = q => {
      if (q.length > 160) return false;
      const matches = document.querySelectorAll(q);
      return matches.length === 1 && matches[0] === el;
    };
    const leaf = keys(el);
    for (const q of [...leaf, el.localName]) if (unique(q)) return q;
    if (!el.matches(controls)) return null;
    for (const {name, value} of el.attributes) {
      if (!/^(?:aria-label$|data-.*(?:action|consent|cookie|testid|button))/.test(name) || !value || value.length > 96) continue;
      const named = el.localName + '[' + name + '="' + CSS.escape(value) + '"]';
      if (unique(named)) return named;
    }
    // A second copy may be in a separate preferences panel. Avoid positional guesses.
    const classes = el.getAttribute('class');
    if (classes && classes.length <= 96) {
      const exact = el.localName + '[class="' + CSS.escape(classes) + '"]';
      if (unique(exact)) return exact;
    }
    let parent = el.parentElement;
    for (let depth = 0; parent && parent !== body && depth < 3; depth++, parent = parent.parentElement) {
      for (const scope of keys(parent)) {
        if (document.querySelectorAll(scope).length !== 1) continue;
        for (const key of [...leaf, el.localName]) {
          const q = scope + ' ' + key;
          if (unique(q)) return q;
        }
      }
    }
    return null;
  };
  const seen = new Set();
  const center = document.elementFromPoint(width / 2, height / 2);
  for (let i = 0; i < Math.min(candidates.length, 1600); i++) {
    const el = candidates[i];
    if (!clipped(el) || getComputedStyle(el).visibility !== 'visible') continue;
    const control = el.matches(controls);
    const caption = el instanceof HTMLInputElement && el.matches(controls) ? el.value : el.innerText || '';
    const text = (caption.slice(0, 240) + ' ' + (el.getAttribute('aria-label') || '').slice(0, 120))
      .replace(/\s+/g, ' ').trim();
    let context = '', overlay = false, opacity = 1, centralCover = false;
    let centralPanel = false, lockedPanel = false, consentPanel = false;
    for (let n = el; n && n !== root; n = n.parentElement) {
      const css = getComputedStyle(n);
      opacity *= Number(css.opacity);
      const floating = css.position === 'fixed' || n.matches(dialog);
      overlay ||= floating;
      consentPanel ||= floating && n !== body && /cookie|consent/i.test(n.id + ' ' + n.getAttribute('class'));
      if (n !== body && n.contains(center) && !n.matches('main,[role="main"]')) {
        if (floating) {
          centralPanel = true;
          centralCover ||= n.matches('dialog:modal,[aria-modal="true"]') || clipped(n) >= .5;
        }
        // An entry screen can be a full-size layer inside a fixed app shell.
        lockedPanel ||= locked && css.position === 'absolute' && clipped(n) >= .5;
      }
      if (n !== body) context += ' ' + n.id.slice(0, 96) + ' ' + String(n.className).slice(0, 128);
      if (floating && n !== body) context += ' ' + (n.innerText || '').slice(0, 240);
    }
    if (!opacity) continue;
    // Icon fonts put private-use glyphs in front of the words.
    const words = s => s.replace(/[\uE000-\uF8FF]/g, '').trim();
    const label = words(el.getAttribute('aria-label') || caption);
    const entry = /^(?:enter\b|start (the )?(experience|tour)\b|click to (enter|begin)\b|입장|들어가기)/i;
    const choice = /^(?:accept|decline|deny|reject|allow|manage preferences|거절|동의|허용)/i;
    const privacy = consent.test(context + ' ' + text);
    // Any language: a control of the consent panel itself, but not its links to other pages.
    const panelControl = control && consentPanel && !/^(?!#)./.test(el.getAttribute('href') || '');
    let kind;
    if (el.matches('iframe,object,embed')) {
      kind = 'embedded';
    } else if (el.matches(tooltip)) {
      kind = 'tooltip';
    } else if (control && entry.test(label.trim()) && (locked || overlay || el.hasAttribute('data-enter'))) {
      kind = 'entry';
    } else if (control && /^(?:sound|audio|mute|unmute)\b/i.test(label.trim()) && (locked || overlay)) {
      kind = 'audio';
    } else if (privacy && (overlay || locked || (control && choice.test(label.trim()))) &&
        (control ? panelControl || choice.test(label.trim()) || consent.test(text) : el.matches(dialog) ||
         /cookie|consent/i.test(el.id + ' ' + el.className) && clipped(el) > 0.025)) {
      kind = 'consent';
    } else if (!control && /(?:need|require|support|enable|unavailable|disabled).{0,36}web(?:gl|gpu)|web(?:gl|gpu).{0,36}(?:unavailable|unsupported|disabled|not supported|required)/i.test(text)
        && (overlay || locked)) {
      kind = 'capability';
    } else if (el.matches(dialog)) {
      kind = 'dialog';
    } else if (overlay && el.matches('[class*="loader" i],[data-loader],[data-preloader],[role="progressbar"]')) {
      kind = 'loader';
    } else continue;
    if (!control && seen.has(kind)) continue;
    if (!control) seen.add(kind);
    const r = el.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    const target = selector(el);
    const button = el instanceof HTMLButtonElement && !el.form &&
      !el.matches(':disabled') && !el.closest('a[href],[inert],[aria-disabled="true"]');
    const normalize = s => s.trim().replace(/\s+/g,' ').toLowerCase();
    const conflictingLabel = control && [caption, el.title].some(s =>
      s && normalize(words(s)) && normalize(words(s)) !== normalize(label));
    // A centered consent panel can hide the primary target even when small.
    const blocksView = (kind === 'dialog' && centralCover) || (control && !!hit && el.contains(hit) &&
      ((kind === 'entry' && (centralCover || lockedPanel)) || (kind === 'consent' && centralPanel)));
    findings.push({kind, selector: target, control, blocksView, label: label.trim().replace(/\s+/g,' ').slice(0, 100),
      conflictingLabel,
      hit: !!hit && el.contains(hit), button, privacy, overlay});
    if (findings.length >= 24) { scanLimited = true; break; }
  }
  // An age gate is often made of plain elements. Name its choices for review, without calling it a blocker.
  if (locked && !findings.some(f => f.control)) {
    let cover = null;
    for (let n = center; n && n !== body && n !== root; n = n.parentElement)
      if (getComputedStyle(n).position === 'fixed' && clipped(n) >= .9 && !n.matches('main,[role="main"]')) cover = n;
    const inside = cover && (cover.innerText || '').trim().length <= 400 ? [...cover.querySelectorAll('div,span,p,li,b')].slice(0, 400) : [];
    const plain = inside.filter(n => getComputedStyle(n).cursor === 'pointer' && getComputedStyle(n).visibility === 'visible' && clipped(n) > 0 &&
      getComputedStyle(n.parentElement).cursor !== 'pointer' && !n.closest('a[href],button,form') && /^.{1,24}$/.test((n.innerText || '').trim()));
    if (plain.length && plain.length <= 4) for (const n of plain) {
      const place = [...n.parentElement.children].indexOf(n) + 1;
      const q = keys(n).concat(keys(n).map(k => k + ':nth-child(' + place + ')')).find(k => document.querySelectorAll(k).length === 1);
      findings.push({kind: 'entry', selector: selector(n) || q || null, control: true, blocksView: false, button: false,
        label: n.innerText.trim(), conflictingLabel: false, hit: true, privacy: false, overlay: true});
    }
  }
  const all = body.getElementsByTagName('*');
  for (let i = 0; i < Math.min(all.length, 12000); i++) {
    const host = all[i];
    if (!host.shadowRoot || !clipped(host) || getComputedStyle(host).visibility !== 'visible') continue;
    // A film player such as <mux-video> hides only its film there, not an entry screen.
    if (host.shadowRoot.querySelector('video,audio') && !host.shadowRoot.querySelector('iframe,' + dialog)) continue;
    if (findings.length < 24) findings.push({kind:'embedded', selector:selector(host), tag:host.localName, control:false});
    else scanLimited = true;
    break;
  }
  scanLimited ||= all.length > 12000;
  const blank = !(body.innerText || '').trim() && !body.querySelector('img,svg,canvas,video,iframe');
  return {schemaVersion: 1, width, height, atMs: Math.round(performance.now()), locked, blank,
    scanLimited, findings};
})()
