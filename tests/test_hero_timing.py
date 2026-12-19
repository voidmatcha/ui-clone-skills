"""Deterministic controls for the diagnostic entry windows, outside a live browser."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_hero_timing_separates_two_clocks_and_rejects_unreliable_changes() -> None:
    program = """
import { describeSubjects } from './scripts/extract/hero-timing.mjs';
(() => {
  const trace = (shift = 0) => ({
    done: true, issues: [], maxGapMs: 16, cssEvents: [], dclMs: 500, fcpMs: 400 + shift,
    preDclSamples: [], samples: Array.from({length: 36}, (_, i) => ({
      ms: 16 * i, elapsedMs: 1,
      targets: [{ count: 1, identity: 1, visible: true, x: 16 * i >= 64 + shift ? 80 : 0 }],
    })),
  });
  const check = (c1, r1 = trace(), r2 = trace(16)) =>
    describeSubjects({selectors: ['.hero'], durationMs: 500, runs: {r1, c1, r2}})[0];
  const late = trace(304);
  const gap = trace();
  gap.samples[4].elapsedMs = 70;
  const other = trace();
  other.samples.forEach(({ targets }) => { targets[0].y = targets[0].x; targets[0].x = 0; });
  const missing = trace();
  missing.samples[3].targets[0].count = 0;
  const quiet = trace(600);
  const missed = {...quiet, cssEvents: [{indices:[0], type:'animationend'}]};
  console.log(JSON.stringify({
    late: check(late), noPaint: check({...late, fcpMs:null}), gap: check(gap),
    other: check(other), missing: check(missing), truncated: check({...late, preDclTruncated:true}),
    hidden: check({...late, issues:['hidden']}), frozen: check(quiet),
    missed: check(missed, missed, missed), sparse: check({...quiet, maxGapMs:100}),
  }));
})();
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", program],
        cwd=ROOT, capture_output=True, text=True, check=True, timeout=15,
    )
    rows = json.loads(result.stdout)
    assert rows["late"]["status"] == "motion-observed"
    assert rows["late"]["timing"]["deltaMs"] == [271, 321]
    assert rows["late"]["timing"]["afterPaintDeltaMs"] == [-17, 17]
    assert rows["noPaint"]["timing"]["deltaMs"] == [271, 321]
    assert rows["noPaint"]["timing"]["afterPaintDeltaMs"] is None
    assert rows["gap"]["visits"]["c1"]["timingIssue"] == "sampling-gap"
    assert rows["gap"]["visits"]["c1"]["firstChangeWindow"] == [48, 134]
    assert rows["other"]["timing"]["issue"] == "different-properties"
    assert rows["frozen"]["status"] == "candidate-static"
    for label in ("missed", "sparse", "hidden", "missing"):
        assert rows[label]["status"] == "unresolved"
    for label in ("gap", "hidden", "other", "missing", "truncated", "missed", "sparse", "frozen"):
        assert rows[label]["timing"]["deltaMs"] is None
        assert rows[label]["timing"]["afterPaintDeltaMs"] is None


def test_late_initial_sample_preserves_observations_without_onset_deltas() -> None:
    program = """
import { describeSubjects } from './scripts/extract/hero-timing.mjs';
(() => {
  const trace = () => ({
    done:true, issues:[], maxGapMs:20, cssEvents:[], dclMs:500, fcpMs:400,
    preDclSamples:[], samples:Array.from({length:48}, (_, i) => ({
      ms:i*20, elapsedMs:1, targets:[{count:1, identity:1, visible:true,
        x:80*Math.min(1, Math.max(0, (i*20-100)/400))}],
    })),
  });
  const check = (arm, mode) => {
    const runs = {r1:trace(), c1:trace(), r2:trace()};
    const run = runs[arm];
    if (mode === 'late') {
      run.samples = run.samples.slice(10);
      run.maxGapMs = 200;
    } else if (mode === 'slow-first-read') {
      run.samples[0].elapsedMs = 100;
    } else if (mode === 'pre-dcl') {
      run.preDclSamples = [{...run.samples[0], ms:-20}];
    }
    return describeSubjects({selectors:['.hero'], durationMs:900, runs})[0];
  };
  console.log(JSON.stringify({
    late:Object.fromEntries(['r1','c1','r2'].map(arm => [arm, check(arm, 'late')])),
    slow:check('c1', 'slow-first-read'), preDcl:check('c1', 'pre-dcl'),
  }));
})();
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", program],
        cwd=ROOT, capture_output=True, text=True, check=True, timeout=15,
    )
    rows = json.loads(result.stdout)
    for arm, row in rows["late"].items():
        assert row["status"] == "motion-observed"
        assert row["visits"][arm]["firstPresentMs"] == 200
        assert row["visits"][arm]["firstChangeWindow"] == [200, 221]
        assert row["visits"][arm]["timingIssue"] == "sampling-gap"
        assert row["timing"]["deltaMs"] is None
        assert row["timing"]["afterPaintDeltaMs"] is None
    assert rows["slow"]["visits"]["c1"]["timingIssue"] == "sampling-gap"
    assert rows["slow"]["timing"]["deltaMs"] is None
    assert rows["slow"]["timing"]["afterPaintDeltaMs"] is None
    assert rows["preDcl"]["timing"]["issue"] is None
    assert rows["preDcl"]["timing"]["deltaMs"] == [-21, 21]
    assert rows["preDcl"]["timing"]["afterPaintDeltaMs"] == [-21, 21]
