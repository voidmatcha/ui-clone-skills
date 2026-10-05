(() => {
  const limit = Number(globalThis.__UI_CLONE_SCROLL_LIMIT__);
  if (!(limit > 0)) return "";

  const lenis = window.lenis || window.__lenis;
  const scroll = lenis && Number.isFinite(Number(lenis.scroll))
    ? Number(lenis.scroll)
    : Number(window.scrollY || 0);
  const points = new Set();
  const addInterval = (start, travel) => {
    if (!(travel >= window.innerHeight * 0.25)) return;
    for (const fraction of [0.25, 0.5, 0.75]) {
      const pct = Math.round(((start + travel * fraction) / limit) * 10000) / 100;
      if (pct > 0 && pct < 100) points.add(pct);
    }
  };

  for (const spacer of document.querySelectorAll(".pin-spacer")) {
    const rect = spacer.getBoundingClientRect();
    addInterval(rect.top + scroll, rect.height - window.innerHeight);
  }

  for (const sticky of document.querySelectorAll("*")) {
    const style = getComputedStyle(sticky);
    if (style.position !== "sticky") continue;
    const stickyRect = sticky.getBoundingClientRect();
    let container = sticky.parentElement;
    while (container) {
      const containerRect = container.getBoundingClientRect();
      const travel = containerRect.height - stickyRect.height;
      if (travel >= window.innerHeight * 0.25) {
        const inset = Number.parseFloat(style.top) || 0;
        addInterval(containerRect.top + scroll - inset, travel);
        break;
      }
      container = container.parentElement;
    }
  }

  return [...points].sort((a, b) => a - b).join(" ");
})()
