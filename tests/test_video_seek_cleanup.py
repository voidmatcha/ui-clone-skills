"""Controlled media callbacks exercise seek cleanup without a live browser."""

import json
import shutil
import subprocess
from typing import Any, cast

import pytest

from ui_clone.fast import qa_page_state

HARNESS = r"""
(async () => {
  const scenario = __SCENARIO__;
  const rangeConfig = __RANGE_CONFIG__;
  let seekableReads = 0; let rangeReads = 0;
  const timers = new Map(); const frames = new Map(); const listeners = new Map();
  const queuedFrames = []; const timerDelays = []; const cancelledFrames = [];
  let sequence = 0; let frameRequests = 0;
  global.setTimeout = (callback, delay) => {
    timerDelays.push(delay); const id = ++sequence; timers.set(id, callback); return id;
  };
  global.clearTimeout = id => timers.delete(id);
  const video = {
    tagName: 'VIDEO',
    time: scenario === 'already-at-phase' ? 2 : 0.5,
    seeking: false, readyState: 4, paused: false,
    get seekable() {
      const ranges = rangeConfig.snapshots[Math.min(seekableReads++, rangeConfig.snapshots.length - 1)];
      if (rangeConfig.error === 'getter') throw new Error('seekable unavailable');
      if (rangeConfig.missing) return undefined;
      return {
        length: rangeConfig.length === undefined ? ranges.length : rangeConfig.length,
        start(i) {
          rangeReads++;
          if (rangeConfig.error === 'start') throw new Error('range start unavailable');
          return ranges[i][0];
        },
        end(i) {
          if (rangeConfig.error === 'end') throw new Error('range end unavailable');
          return ranges[i][1];
        },
      };
    },
    get currentTime() { return this.time; },
    set currentTime(value) {
      if (scenario === 'seek-assignment-error') throw new Error('seek assignment failed');
      this.time = value; this.seeking = true;
    },
    pause() { this.paused = true; },
    requestVideoFrameCallback(callback) {
      if (scenario === 'frame-registration-error') throw new Error('frame registration failed');
      frameRequests++;
      const id = ++sequence; frames.set(id, callback); queuedFrames.push(callback); return id;
    },
    cancelVideoFrameCallback(id) { cancelledFrames.push(id); frames.delete(id); },
    addEventListener(name, callback) {
      if (!listeners.has(name)) listeners.set(name, new Set());
      listeners.get(name).add(callback);
    },
    removeEventListener(name, callback) { listeners.get(name)?.delete(callback); },
  };
  const emit = name => {
    for (const callback of [...(listeners.get(name) || [])]) callback();
  };
  const seeked = () => { video.seeking = false; emit('seeked'); };
  const frame = mediaTime => {
    const [id, callback] = frames.entries().next().value;
    frames.delete(id); callback(0, {mediaTime});
  };
  const timeout = () => {
    const [id, callback] = timers.entries().next().value;
    timers.delete(id); callback();
  };
  global.document = {querySelectorAll: () => [video]};
  const pending = __SEEK_SCRIPT__;
  switch (scenario) {
    case 'seek-first': seeked(); frame(2); break;
    case 'frame-first': frame(2); seeked(); break;
    case 'decoded-timeout': seeked(); timeout(); break;
    case 'seek-timeout': frame(2); timeout(); break;
    case 'wrong-frame-timeout': seeked(); frame(0.5); timeout(); break;
    case 'playback-resumed':
      video.paused = false; emit('play'); video.paused = true; seeked(); break;
    case 'playing-resumed':
      video.paused = false; emit('playing'); video.paused = true; seeked(); break;
    case 'resumed-without-event': video.paused = false; seeked(); break;
    case 'ready-state-regressed': video.readyState = 1; seeked(); break;
  }
  const receipt = JSON.parse(await pending);
  const requestsAtCompletion = frameRequests;
  // A browser may already have queued a callback when cancellation occurs.
  for (const callback of queuedFrames) callback(0, {mediaTime: 0.25});
  emit('seeked'); emit('play'); emit('playing');
  process.stdout.write(JSON.stringify({receipt, frameRequests, requestsAtCompletion,
    timerDelays, cancelledFrames, seekableReads, rangeReads, pendingTimers: timers.size, pendingFrames: frames.size,
    listenerCount: [...listeners.values()].reduce((sum, entries) => sum + entries.size, 0)}));
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


def _run_seek(
    monkeypatch: pytest.MonkeyPatch, scenario: str, range_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    scripts: list[str] = []

    def capture(_session: str, script: str) -> str:
        scripts.append(script)
        return '{"ok": true}'

    monkeypatch.setattr(qa_page_state, "_eval_text", capture)
    monkeypatch.setattr(qa_page_state, "_unwrap_eval_json", json.loads)
    qa_page_state._seek_looping_video("fixture", 0, 2.0)
    harness = HARNESS.replace("__SCENARIO__", json.dumps(scenario)).replace(
        "__SEEK_SCRIPT__", scripts[0]
    ).replace("__RANGE_CONFIG__", json.dumps(range_config or {"snapshots": [[[0, 10]]]}))
    completed = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=10, check=False
    )
    assert completed.returncode == 0, completed.stderr
    return cast(dict[str, Any], json.loads(completed.stdout))


@pytest.mark.skipif(shutil.which("node") is None, reason="node required")
@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("seek-first", None),
        ("frame-first", None),
        ("already-at-phase", None),
        ("decoded-timeout", "decoded frame timeout"),
        ("seek-timeout", "seeked timeout"),
        ("wrong-frame-timeout", "decoded frame timeout"),
        ("playback-resumed", "playback resumed after pause"),
        ("playing-resumed", "playback resumed after pause"),
        ("resumed-without-event", "playback resumed after pause"),
        ("ready-state-regressed", "decoded frame unavailable"),
        ("seek-assignment-error", "seek assignment failed"),
        ("frame-registration-error", "frame registration failed"),
    ],
)
def test_seek_outcome_and_cleanup(
    monkeypatch: pytest.MonkeyPatch, scenario: str, reason: str | None,
) -> None:
    outcome = _run_seek(monkeypatch, scenario)
    receipt = outcome["receipt"]
    assert receipt["ok"] is (reason is None)
    if reason is not None:
        assert reason in receipt["reason"]
    assert outcome["pendingTimers"] == 0
    assert outcome["pendingFrames"] == 0
    assert outcome["listenerCount"] == 0
    assert outcome["frameRequests"] == outcome["requestsAtCompletion"]
    assert outcome["timerDelays"] == ([] if scenario == "already-at-phase" else [4000])
    if scenario in {"seek-first", "frame-first"}:
        assert receipt["seekedEventObserved"] is True
        assert receipt["decodedFrameObserved"] is True
        assert receipt["lastPresentedTime"] == 2
    elif scenario == "already-at-phase":
        assert receipt["needsSeek"] is False
        assert outcome["frameRequests"] == 0
    elif scenario == "decoded-timeout":
        # Neither readyState nor seeked is decoded-frame evidence.
        assert receipt["readyState"] == 4
        assert receipt["seekedEventObserved"] is True
        assert receipt["decodedFrameObserved"] is False
        assert len(outcome["cancelledFrames"]) == 1
    elif scenario == "seek-timeout":
        assert receipt["seekedEventObserved"] is False
        assert receipt["decodedFrameObserved"] is True
    elif scenario in {"playback-resumed", "playing-resumed"}:
        # Re-pausing before the receipt must not erase the observed resumption.
        assert receipt["paused"] is True
        assert receipt["playbackResumed"] is True


@pytest.mark.skipif(shutil.which("node") is None, reason="node required")
@pytest.mark.parametrize(("ranges", "covered"), [
    ([[0, 10]], True), ([[0, 0]], False), ([], False),
    ([[0, 1], [3, 10]], False), ([[0, 1], [2, 10]], True),
])
def test_seekable_receipts_do_not_change_timeout(
    monkeypatch: pytest.MonkeyPatch, ranges: list[list[int]], covered: bool,
) -> None:
    outcome = _run_seek(monkeypatch, "decoded-timeout", {"snapshots": [ranges]})
    assert outcome["receipt"]["ok"] is False
    assert outcome["receipt"]["reason"] == "Error: decoded frame timeout"
    for key in ("seekableBefore", "seekableAfter"):
        assert outcome["receipt"][key] == {
            "status": "captured", "ranges": ranges, "truncated": False, "targetCovered": covered,
        }
    assert outcome["seekableReads"] == 2
    assert outcome["timerDelays"] == [4000]


@pytest.mark.skipif(shutil.which("node") is None, reason="node required")
def test_seekable_receipts_capture_readiness_change(monkeypatch: pytest.MonkeyPatch) -> None:
    outcome = _run_seek(monkeypatch, "seek-first", {"snapshots": [[[0, 0]], [[0, 10]]]})
    assert outcome["receipt"]["seekableBefore"]["targetCovered"] is False
    assert outcome["receipt"]["seekableAfter"]["targetCovered"] is True
    assert outcome["receipt"]["ok"] is True


@pytest.mark.skipif(shutil.which("node") is None, reason="node required")
@pytest.mark.parametrize("config", [
    {"missing": True}, {"error": "getter"}, {"error": "start"}, {"error": "end"},
    {"length": -1}, {"length": 1.5}, {"length": "1"},
    {"snapshots": [[[3, 1]]]}, {"snapshots": [[[-1, 3]]]},
    {"snapshots": [[[0, None]]]}, {"snapshots": [[["0", 3]]]},
    {"snapshots": [[[0, float("inf")]]]}, {"snapshots": [[[0, float("nan")]]]},
    {"snapshots": [[[3, 10], [0, 1]]]}, {"snapshots": [[[0, 3], [2, 10]]]},
    {"snapshots": [[[0, 10]] * 17]},
])
def test_unknown_seekable_receipt_cannot_change_success(
    monkeypatch: pytest.MonkeyPatch, config: dict[str, Any],
) -> None:
    outcome = _run_seek(monkeypatch, "seek-first", {"snapshots": [[[0, 10]]], **config})
    assert outcome["receipt"]["ok"] is True
    for key in ("seekableBefore", "seekableAfter"):
        snapshot = outcome["receipt"][key]
        assert snapshot["targetCovered"] is None
        assert snapshot["status"] == "unavailable"
        assert len(snapshot["ranges"]) <= 16
    assert outcome["rangeReads"] <= 32
