"""Runtime inventory contracts for WAAPI time and scroll-driven timelines."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

PROBE = Path(__file__).resolve().parents[1] / "skills/ui-reverse-engineering/scripts/probes/motion-probe.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is required")

HARNESS = r"""
const { motionProbe } = require(process.argv[2]);
global.window = { innerWidth: 800, innerHeight: 600, devicePixelRatio: 1 };
global.location = { href: 'https://timeline.test/' };
global.document = {
  body: {}, styleSheets: [], querySelector() { return null; },
  querySelectorAll() { return []; },
};
global.getComputedStyle = () => ({ transitionDuration: '0s', animationTimeline: 'auto' });
class CSSUnitValue {
  constructor(value, unit) { this._value = value; this._unit = unit; }
  get value() { return this._value; }
  get unit() { return this._unit; }
}
class CSSMathSum { toString() { return 'calc(20% + 2px)'; } }
class DocumentTimeline {}
class ScrollTimeline {}
class ViewTimeline extends ScrollTimeline {}
function element(id) { return { tagName: 'DIV', id, className: '' }; }
function animation(timeline, currentTime, progress = 0.375) {
  return {
    timeline, currentTime, playState: 'running', playbackRate: 1,
    effect: {
      target: element('animated'),
      getTiming() { return { duration: 1000, easing: 'ease-in' }; },
      getKeyframes() { return [{ offset: 0, opacity: '0', easing: 'ease-out' }]; },
      getComputedTiming() { return { progress }; },
    },
  };
}
"""


def _inventory(tmp_path: Path, setup: str) -> dict[str, Any]:
    harness = tmp_path / "timeline-harness.js"
    harness.write_text(HARNESS + setup + "\nprocess.stdout.write(JSON.stringify(motionProbe()));", encoding="utf-8")
    result = subprocess.run(
        ["node", str(harness), str(PROBE)],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    return cast(dict[str, Any], json.loads(result.stdout))


def test_document_time_keeps_milliseconds_and_easing(tmp_path: Path) -> None:
    report = _inventory(tmp_path, """
const timeline = new DocumentTimeline();
timeline.currentTime = 1200;
document.timeline = timeline;
document.getAnimations = () => [animation(timeline, 375), animation(null, null, null)];
""")
    row, detached = report["waapi"]
    assert row["currentTime"] == 375
    assert row["timeline"] == {
        "kind": "DocumentTimeline", "source": None, "subject": None, "axis": None,
        "inset": None, "startOffset": None, "endOffset": None, "currentTime": 1200,
    }
    assert row["computedTiming"] == {"progress": 0.375}
    assert row["timing"]["easing"] == "ease-in"
    assert row["keyframes"][0]["easing"] == "ease-out"
    assert row["rangeStart"] is None and row["rangeEnd"] is None
    assert detached["timeline"]["kind"] == "unknown"
    assert detached["currentTime"] is None
    assert detached["computedTiming"]["progress"] is None
    assert report["scrollTimelines"] == []


def test_scroll_and_view_units_ranges_and_css_inventory_coexist(tmp_path: Path) -> None:
    report = _inventory(tmp_path, """
const scroll = Object.assign(new ScrollTimeline(), {
  source: element('scroller'), axis: 'inline', currentTime: new CSSUnitValue(37.5, 'percent'),
});
const view = Object.assign(new ViewTimeline(), {
  source: element('scroller'), subject: element('subject'), axis: 'block',
  startOffset: new CSSUnitValue(80, 'px'), endOffset: new CSSUnitValue(880, 'px'),
});
const a = animation(scroll, new CSSUnitValue(37.5, 'percent'));
a.rangeStart = 'normal';
a.rangeEnd = { rangeName: 'entry', offset: new CSSUnitValue(75, 'percent') };
const b = animation(view, new CSSUnitValue(0, 'percent'), 0);
b.rangeStart = { rangeName: 'cover', offset: new CSSMathSum() };
document.getAnimations = () => [a, b];
const css = element('css-view');
document.querySelectorAll = (selector) => selector === '*' ? [css] : [];
global.getComputedStyle = () => ({
  transitionDuration: '0s', animationTimeline: 'view()', animationRange: 'entry 0% cover 100%',
});
""")
    scroll, view = report["waapi"]
    percent = {"type": "CSSUnitValue", "value": 37.5, "unit": "percent"}
    assert scroll["currentTime"] == percent
    assert scroll["timeline"]["currentTime"] == percent
    assert scroll["timeline"]["source"] == "[id='scroller']"
    assert scroll["timeline"]["axis"] == "inline"
    assert scroll["rangeStart"] == "normal"
    assert scroll["rangeEnd"] == {
        "rangeName": "entry", "offset": {"type": "CSSUnitValue", "value": 75, "unit": "percent"},
    }
    assert view["timeline"]["kind"] == "ViewTimeline"
    assert view["timeline"]["subject"] == "[id='subject']"
    assert view["timeline"]["inset"] is None
    assert view["timeline"]["startOffset"] == {"type": "CSSUnitValue", "value": 80, "unit": "px"}
    assert view["timeline"]["endOffset"] == {"type": "CSSUnitValue", "value": 880, "unit": "px"}
    assert view["currentTime"] == {"type": "CSSUnitValue", "value": 0, "unit": "percent"}
    assert view["computedTiming"]["progress"] == 0
    assert view["rangeStart"] == {
        "rangeName": "cover", "offset": {"type": "CSSMathSum", "cssText": "calc(20% + 2px)"},
    }
    signals = report["scrollTimelines"]
    assert len(signals) == 3
    assert [(s["source"], s["waapiIndex"]) for s in signals[:2]] == [("waapi", 0), ("waapi", 1)]
    assert signals[0]["timeline"] == scroll["timeline"]
    assert signals[1]["rangeStart"] == view["rangeStart"]
    assert signals[2] == {
        "target": "[id='css-view']", "timeline": "view()", "range": "entry 0% cover 100%",
    }


def test_throwing_getters_keep_other_fields_and_later_animations(tmp_path: Path) -> None:
    report = _inventory(tmp_path, """
const timeline = new ViewTimeline();
timeline.subject = element('visible-subject');
timeline.axis = 'block';
Object.defineProperty(timeline, 'source', { get() { throw new Error('unsupported source'); } });
Object.defineProperty(timeline, 'inset', { get() { throw new Error('unsupported inset'); } });
const broken = animation(timeline, null);
Object.defineProperty(broken, 'currentTime', { get() { throw new Error('unsupported time'); } });
Object.defineProperty(broken, 'rangeStart', { get() { throw new Error('unsupported range'); } });
broken.effect.getComputedTiming = () => { throw new Error('unsupported timing'); };
const exposed = Object.assign(new ViewTimeline(), { inset: [new CSSUnitValue(10, 'px'), 'auto'] });
document.getAnimations = () => [broken, animation(exposed, new CSSMathSum())];
""")
    broken, later = report["waapi"]
    assert broken["timeline"]["source"] is None
    assert broken["timeline"]["inset"] is None
    assert broken["timeline"]["subject"] == "[id='visible-subject']"
    assert broken["timeline"]["axis"] == "block"
    assert broken["currentTime"] is None and broken["rangeStart"] is None
    assert broken["computedTiming"]["progress"] is None
    assert set(broken["unavailableFields"]) == {
        "timeline.source", "timeline.inset", "currentTime", "rangeStart", "computedTiming",
    }
    assert broken["timing"]["easing"] == "ease-in"
    assert later["currentTime"] == {"type": "CSSMathSum", "cssText": "calc(20% + 2px)"}
    assert later["timeline"]["inset"] == [{"type": "CSSUnitValue", "value": 10, "unit": "px"}, "auto"]
    assert later["unavailableFields"] == []
    assert len(report["scrollTimelines"]) == 2
    assert not any(note.startswith("WAAPI scan failed:") for note in report["notes"])
