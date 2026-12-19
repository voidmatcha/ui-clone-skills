// Apply only to a detached parse of the corresponding scroll snapshot.
// Resolve and check every run before splitting any text. Never insert HTML.
export function restoreAdjacentText(root, evidence) {
  if (!root || (root.isConnected && root.ownerDocument?.defaultView)
      || evidence?.supported !== true || evidence.truncated !== false
      || !Array.isArray(evidence.entries) || evidence.entries.length > 256) {
    throw new Error("Expected a detached snapshot with complete text evidence");
  }
  const pending = [];
  const seen = new Set();
  for (const { parentPath, tagName, id, className, gap, parts } of evidence.entries) {
    if (!Array.isArray(parentPath) || !Number.isSafeInteger(gap) || gap < 0
        || !Array.isArray(parts) || parts.length < 2 || parts.length > 256
        || !parts.every(part => typeof part === "string")) {
      throw new Error("Invalid adjacent text run");
    }
    let parent = root;
    for (const index of parentPath) {
      if (!Number.isSafeInteger(index) || index < 0 || !parent.children[index]) {
        throw new Error("Missing text parent");
      }
      parent = parent.children[index];
    }
    if (parent.tagName !== tagName || parent.getAttribute("id") !== id
        || parent.getAttribute("class") !== className
        || parent.closest("script, style, noscript, template")) {
      throw new Error("Text parent changed");
    }
    let position = 0;
    const nodes = [];
    for (const node of parent.childNodes) {
      if (node.nodeType !== 3) position += 1;
      else if (position === gap) nodes.push(node);
      if (position > gap) break;
    }
    if (!nodes.length || seen.has(nodes[0]) || nodes.map(n => n.data).join("") !== parts.join("")) {
      throw new Error("Text changed, missing or duplicated");
    }
    seen.add(nodes[0]);
    if (nodes.length === parts.length && nodes.every((n, i) => n.data === parts[i])) continue;
    if (nodes.length !== 1) throw new Error("Unexpected text segmentation");
    pending.push({ text: nodes[0], parts });
  }
  for (const { text, parts } of pending) {
    let rest = text;
    for (const part of parts.slice(0, -1)) rest = rest.splitText(part.length);
  }
  return pending.length;
}
