"""Regression coverage for queryable selectors emitted by tokens-probe.js."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PROBE = Path("skills/ui-reverse-engineering/scripts/probes/tokens-probe.js")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required to execute tokens-probe.js")
def test_tailwind_utility_classes_emit_queryable_same_node_selectors(tmp_path: Path) -> None:
    harness = tmp_path / "tokens-selector-harness.js"
    harness.write_text(
        r"""
const { tokensProbe } = require(process.argv[2]);

function element(tag, opts) {
  opts = opts || {};
  return {
    nodeType: 1,
    tagName: tag.toUpperCase(),
    id: opts.id || "",
    className: opts.className || "",
    textContent: opts.text || "",
    children: [],
    parentElement: null,
    getBoundingClientRect() {
      return { x: 0, y: opts.top || 0, width: 1200, height: opts.height || 180 };
    },
  };
}

const body = element("body", { height: 720 });
const sections = [
  element("section", { className: "px-[60px] max-sm:px-0", top: 0, height: 181 }),
  element("section", { className: "bg-white/10 unique-surface", top: 181, height: 182 }),
  element("section", { id: "hero:main", className: "ordinary", top: 363, height: 183 }),
];
body.children = sections;
for (const section of sections) section.parentElement = body;

function matches(node, selector) {
  // Deliberately reject the broken pre-fix form (`.px-[60px]`) like a browser.
  if (/\.(?:[^\\.\s>]*[\[\]/:])/.test(selector)) throw new SyntaxError("invalid raw utility class");
  if (selector.includes(" > ") || selector.includes(":nth-of-type")) return false;
  const tag = selector.match(/^[a-z][a-z0-9-]*/i);
  if (tag && node.tagName.toLowerCase() !== tag[0].toLowerCase()) return false;
  const id = selector.match(/\[id='((?:\\.|[^'])*)'\]/);
  if (id && node.id !== id[1].replace(/\\'/g, "'").replace(/\\\\/g, "\\")) return false;
  const tokens = [];
  const classPattern = /\[class~='((?:\\.|[^'])*)'\]/g;
  let match;
  while ((match = classPattern.exec(selector))) {
    tokens.push(match[1].replace(/\\'/g, "'").replace(/\\\\/g, "\\"));
  }
  const classes = node.className.split(/\s+/).filter(Boolean);
  return tokens.every((token) => classes.includes(token));
}

const document = {
  body,
  documentElement: { scrollHeight: 546 },
  styleSheets: [],
  querySelector(selector) {
    return sections.find((node) => matches(node, selector)) || null;
  },
  querySelectorAll(selector) {
    if (selector === "*") return sections;
    if (selector === "main > *, body > section, section, [class*=section], footer") return sections;
    return [];
  },
};
body.querySelectorAll = document.querySelectorAll.bind(document);

global.window = { innerWidth: 1440, innerHeight: 900, devicePixelRatio: 1, scrollY: 0 };
global.document = document;
global.location = { href: "https://example.test/utility-fixture" };
global.getComputedStyle = function () {
  return new Proxy({}, {
    get(_target, prop) {
      const values = {
        color: "rgb(0, 0, 0)", backgroundColor: "rgb(255, 255, 255)",
        borderTopWidth: "0px", backgroundImage: "none", fontFamily: "sans-serif",
        fontWeight: "400", fontSize: "16px", lineHeight: "24px", letterSpacing: "normal",
        textTransform: "none", borderTopLeftRadius: "0px", boxShadow: "none",
        filter: "none", backdropFilter: "none", mixBlendMode: "normal", zIndex: "auto",
        position: "static", maxWidth: "none", borderRadius: "0px", padding: "0px",
        borderTopStyle: "none", borderTopColor: "rgb(0, 0, 0)", transitionProperty: "all",
        transitionDuration: "0s", transitionTimingFunction: "ease", marginBottom: "0px",
      };
      return Object.prototype.hasOwnProperty.call(values, prop) ? values[prop] : "0px";
    },
  });
};

const report = tokensProbe({ minCount: 1 });
const rows = report.page.sections.map((row, index) => ({
  selector: row.selector,
  height: row.height,
  resolvesSameNode: document.querySelector(row.selector) === sections[index],
}));
process.stdout.write(JSON.stringify(rows));
""",
        encoding="utf-8",
    )

    result = subprocess.run(
        ["node", str(harness), str(PROBE.resolve())],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    rows = json.loads(result.stdout)

    assert [row["height"] for row in rows] == [181, 182, 183]
    assert all(row["resolvesSameNode"] for row in rows)
    assert rows[0]["selector"] == "section[class~='px-[60px]'][class~='max-sm:px-0']"
    assert rows[1]["selector"] == "section[class~='bg-white/10'][class~='unique-surface']"
    assert rows[2]["selector"] == "[id='hero:main']"
