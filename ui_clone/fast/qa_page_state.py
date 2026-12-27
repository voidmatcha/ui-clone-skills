"""ui_clone.fast.qa_page_state — Fast QA: what is moving on the page when a slice is photographed.

Pauses endless animations, seeks looping videos and script-driven reels to one
phase, and records which videos and images were visible in each frame.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from ui_clone.fast.qa_browser import _eval_text, _screenshot, _unwrap_eval_json

# "Same transform" for geometry-only pairing: matrix a-d within this absolute
# tolerance (about 3 degrees of tilt) and translation e/f within the px bound.
GEOMETRY_TRANSFORM_LINEAR_TOL = 0.05
GEOMETRY_TRANSFORM_TRANSLATE_TOL_PX = 4.0


def normalize_perpetual_dom_animations(session: str) -> dict[str, Any]:
    """Pause infinite CSS/WAAPI animations at a deterministic phase.

    Finite animations are deliberately left alone so scroll-triggered reveals
    can finish through :func:`wait_slice_settled`. Canvas/WebGL motion is not a
    DOM Animation and remains covered by the separate motion gates.
    """
    script = (
        "(() => { const animations = document.getAnimations();"
        " let found = 0; let normalized = 0;"
        " for (const animation of animations) {"
        "  let timing; try { timing = animation.effect && animation.effect.getTiming(); } catch (_) { continue; }"
        "  if (!timing || timing.iterations !== Infinity) continue;"
        "  found++; try { animation.pause(); animation.currentTime = 0; normalized++; } catch (_) {}"
        " }"
        " return JSON.stringify({found, normalized, ok: found === normalized}); })()"
    )
    try:
        result = _unwrap_eval_json(_eval_text(session, script))
    except Exception as exc:  # noqa: BLE001 - report unavailable normalization; screenshot remains authoritative
        return {"found": None, "normalized": 0, "ok": None, "reason": str(exc)}
    if not isinstance(result, dict):
        return {"found": None, "normalized": 0, "ok": None, "reason": "invalid eval response"}
    found = result.get("found")
    normalized = result.get("normalized")
    if not isinstance(found, int) or not isinstance(normalized, int):
        return {"found": None, "normalized": 0, "ok": None, "reason": "invalid eval response"}
    return {"found": found, "normalized": normalized, "ok": found == normalized}


def _normalized_screenshot(session: str, path: Path) -> tuple[bool, dict[str, Any]]:
    """Normalize perpetual DOM motion immediately before one screenshot."""
    normalization = normalize_perpetual_dom_animations(session)
    return _screenshot(session, path), normalization


# Every video in page order, also inside the open shadow root of a player element such as <mux-video>.
_ALL_VIDEOS_JS = """((root, out) => {
      const walk = node => { for (const el of node.querySelectorAll('*')) {
        if (el.tagName === 'VIDEO') out.push(el);
        if (el.shadowRoot) walk(el.shadowRoot);
      } };
      walk(root); return out;
    })(document, [])"""


def _visible_video_state(session: str) -> dict[str, Any]:
    """Record visible video playback state; this is evidence, not a mask."""
    script = """(() => { const all = ALL_VIDEOS; return JSON.stringify(all.filter(video => {
      const rect = video.getBoundingClientRect(); const style = getComputedStyle(video);
      return rect.width > 0 && rect.height > 0 && rect.right > 0 && rect.bottom > 0 &&
        rect.left < innerWidth && rect.top < innerHeight && style.display !== 'none' &&
        style.visibility !== 'hidden' && Number(style.opacity) > 0;
    }).slice(0, 8).map(video => {
      const rect = video.getBoundingClientRect();
      return {index: all.indexOf(video),
        src: (video.currentSrc || video.src || '').slice(0, 1024) || null, currentTime: video.currentTime,
        paused: video.paused, seeking: video.seeking, playbackRate: video.playbackRate,
        autoplay: video.autoplay, loop: video.loop,
        noSource: !video.srcObject && !video.hasAttribute('src') && !video.querySelector('source'),
        duration: Number.isFinite(video.duration) ? video.duration : null,
        readyState: video.readyState, bounds: {x: rect.x, y: rect.y,
          width: rect.width, height: rect.height}};
    })); })()""".replace("ALL_VIDEOS", _ALL_VIDEOS_JS)
    try:
        value = _unwrap_eval_json(_eval_text(session, script))
    except Exception as exc:  # noqa: BLE001 - diagnostic only; never change the pixel verdict
        return {"status": "unavailable", "reason": str(exc)}
    if not isinstance(value, list):
        return {"status": "unavailable", "reason": "invalid video-state response"}
    return {"status": "captured", "videos": value}


def _looping_video_candidates(observed: dict[str, Any]) -> dict[str, Any]:
    """Find visible autoplay reels in DOM order without changing playback.

    A page may take the source off a reel that it no longer needs. Such an element
    has no phase to match. When only one side did so, the counts still differ.
    """
    if observed.get("status") != "captured":
        return observed
    return {"status": "captured", "videos": [
        {"index": video.get("index", index), **video} for index, video in enumerate(observed["videos"])
        if video.get("autoplay") and video.get("loop") and video.get("noSource") is not True
    ]}


def _scripted_reels(observed: dict[str, Any]) -> list[dict[str, Any]]:
    """Find visible reels that a script, not the autoplay attribute, keeps playing."""
    return [{"index": video.get("index", index), **video} for index, video in enumerate(observed["videos"])
            if video.get("loop") and not video.get("autoplay") and video.get("paused") is False]


def _scripted_reels_mismatch(refs: list[dict[str, Any]], impls: list[dict[str, Any]]) -> str | None:
    """Say why the reels cannot be shown at one time, or None when they can."""
    def seconds(video: dict[str, Any]) -> float:
        value = video.get("duration")
        return float(value) if isinstance(value, int | float) and math.isfinite(value) else 0.0

    if len(refs) != len(impls):
        return f"the reference plays {len(refs)} looping video(s) here and the implementation {len(impls)}"
    for a, b in zip(refs, impls):
        if seconds(a) <= 0 or seconds(b) <= 0:
            return "the duration of a looping video is unknown"
        if abs(seconds(a) - seconds(b)) > 1 / 30:
            return (f"looping video durations differ: reference {seconds(a):.3f} s, "
                    f"implementation {seconds(b):.3f} s, limit {1 / 30:.3f} s")
    return None


# Sessions with reels that the page may not restart during the current slice.
_FILM_HOLDS: set[str] = set()
# Pages restart paused films on a timer or on `pause`. While held, `play()` does nothing.
_FILM_HOLD_JS = """if (!window.__uiCloneFilmHold) {
        const proto = HTMLMediaElement.prototype; const play = proto.play; const held = new Set();
        window.__uiCloneFilmHold = {play, held, resume: new Set()};
        proto.play = function () { return held.has(this) ? Promise.resolve() : play.call(this); };
      }"""


def _hold_scripted_reels(session: str, indexes: list[int]) -> None:
    """Keep the page from restarting these reels until they are released."""
    _FILM_HOLDS.add(session)
    _eval_text(session, """(() => {
      HOLD
      const videos = ALL_VIDEOS; const hold = window.__uiCloneFilmHold;
      for (const index of INDEXES) if (videos[index]) { hold.held.add(videos[index]); hold.resume.add(videos[index]); }
      return true;
    })()""".replace("HOLD", _FILM_HOLD_JS, 1).replace("ALL_VIDEOS", _ALL_VIDEOS_JS).replace("INDEXES", json.dumps(indexes)))


def _release_scripted_reels(session: str) -> None:
    if session not in _FILM_HOLDS:
        return
    _FILM_HOLDS.discard(session)
    _eval_text(session, """(() => {
      const hold = window.__uiCloneFilmHold; if (!hold) return false;
      HTMLMediaElement.prototype.play = hold.play; delete window.__uiCloneFilmHold;
      for (const video of hold.resume) if (video.isConnected) video.play().catch(() => {});
      return true;
    })()""")


def _seek_looping_video(session: str, index: int, phase: float) -> dict[str, Any]:
    """Pause, seek, and wait for the frame presented by the browser."""
    script = """(async () => {
      const video = (ALL_VIDEOS)[INDEX];
      if (!video) return JSON.stringify({ok: false, reason: 'video disappeared'});
      let active = true; let timer = null; let frameCallback = null; let onSeeked = null;
      let rejectPending = null; let needsSeek = null; let playbackResumed = false;
      let seekedEventObserved = false; let decodedFrameObserved = false;
      let lastPresentedTime = null;
      // Diagnostics cannot shorten the seek or establish a decoded-frame pass.
      const seekableSnapshot = () => {
        const snapshot = {status: 'unavailable', ranges: [], truncated: false, targetCovered: null};
        try {
          const seekable = video.seekable;
          const length = seekable.length;
          if (!Number.isSafeInteger(length) || length < 0) return snapshot;
          snapshot.truncated = length > 16;
          for (let i = 0; i < Math.min(length, 16); i++) {
            const start = seekable.start(i); const end = seekable.end(i);
            if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end < start
                || (i > 0 && start < snapshot.ranges[i - 1][1])) return snapshot;
            snapshot.ranges.push([start, end]);
          }
          if (snapshot.truncated) return snapshot;
          snapshot.status = 'captured';
          snapshot.targetCovered = snapshot.ranges.some(([start, end]) => start <= PHASE && PHASE <= end);
        } catch (_) {}
        return snapshot;
      };
      const seekableBefore = seekableSnapshot();
      const evidence = () => ({currentTime: video.currentTime, targetTime: PHASE,
        seekableBefore, seekableAfter: seekableSnapshot(),
        readyState: video.readyState, seeked: !video.seeking, paused: video.paused,
        needsSeek, seekedEventObserved, decodedFrameObserved, lastPresentedTime, playbackResumed});
      const onResume = () => {
        if (!active || video.paused) return;
        playbackResumed = true;
        if (rejectPending) rejectPending(new Error('playback resumed after pause'));
      };
      try {
        if (typeof video.requestVideoFrameCallback !== 'function') throw new Error('decoded frame callback unavailable');
        video.addEventListener('play', onResume);
        video.addEventListener('playing', onResume);
        if (typeof HTMLMediaElement === 'function') {
          HOLD
          window.__uiCloneFilmHold.held.add(video);
        }
        video.pause();
        if (!video.paused) {
          playbackResumed = true;
          throw new Error('playback resumed after pause');
        }
        // A video already paused at PHASE presents no new frame, so a frame
        // callback would never fire; its current frame is the phase frame.
        needsSeek = Math.abs(video.currentTime - PHASE) > 0.001 || video.seeking;
        if (needsSeek) {
          await new Promise((resolve, reject) => {
            let settled = false;
            const finish = error => {
              if (!active || settled) return;
              settled = true;
              if (error) reject(error); else resolve(true);
            };
            rejectPending = finish;
            const ready = () => {
              if (!video.paused || playbackResumed) {
                playbackResumed = true;
                finish(new Error('playback resumed after pause'));
              } else if (seekedEventObserved && video.readyState < 2) {
                finish(new Error('decoded frame unavailable'));
              } else if (seekedEventObserved && decodedFrameObserved && !video.seeking) {
                finish();
              }
            };
            const observe = (_, metadata) => {
              frameCallback = null;
              // Cancellation may race a callback already queued by the browser.
              if (!active || settled) return;
              lastPresentedTime = Number.isFinite(metadata.mediaTime) ? metadata.mediaTime : null;
              if (lastPresentedTime !== null && Math.abs(lastPresentedTime - PHASE) <= 1 / 30) {
                decodedFrameObserved = true;
              }
              ready();
              if (!settled && !decodedFrameObserved) {
                try { frameCallback = video.requestVideoFrameCallback(observe); }
                catch (error) { finish(error); }
              }
            };
            onSeeked = () => {
              if (!active || settled || video.seeking) return;
              seekedEventObserved = true;
              ready();
            };
            // One deadline avoids an unobserved rejection from a second promise.
            timer = setTimeout(() => {
              if (!video.paused || playbackResumed) {
                playbackResumed = true;
                finish(new Error('playback resumed after pause'));
              } else finish(new Error(seekedEventObserved ? 'decoded frame timeout' : 'seeked timeout'));
            }, 4000);
            video.addEventListener('seeked', onSeeked);
            frameCallback = video.requestVideoFrameCallback(observe);
            video.currentTime = PHASE;
          });
        }
        if (!video.paused || playbackResumed) throw new Error('playback resumed after pause');
        if (video.readyState < 2) throw new Error('decoded frame unavailable');
        return JSON.stringify({ok: true, ...evidence()});
      } catch (error) {
        return JSON.stringify({ok: false, reason: String(error), ...evidence()});
      } finally {
        active = false;
        rejectPending = null;
        if (timer !== null) clearTimeout(timer);
        if (frameCallback !== null && typeof video.cancelVideoFrameCallback === 'function') {
          try { video.cancelVideoFrameCallback(frameCallback); } catch (_) {}
        }
        if (typeof video.removeEventListener === 'function') {
          for (const [name, listener] of [['seeked', onSeeked], ['play', onResume], ['playing', onResume]]) {
            if (listener) { try { video.removeEventListener(name, listener); } catch (_) {} }
          }
        }
      }
    })()""".replace("HOLD", _FILM_HOLD_JS, 1).replace("ALL_VIDEOS", _ALL_VIDEOS_JS).replace("INDEX", str(index)).replace("PHASE", repr(phase))
    _FILM_HOLDS.add(session)
    try:
        value = _unwrap_eval_json(_eval_text(session, script))
    except Exception as exc:  # noqa: BLE001 - receipt carries browser failure
        return {"ok": False, "reason": str(exc)}
    return value if isinstance(value, dict) else {"ok": False, "reason": "invalid seek response"}


def sync_looping_video_phase(
    ref_session: str, impl_session: str, ref_state: dict[str, Any], impl_state: dict[str, Any],
) -> dict[str, Any]:
    """Synchronize visible looping reels or explain why pixels cannot be graded.

    Reels that a script plays join only when both pages play the same number with
    equal durations. Otherwise, or when one cannot be held, they run on and the
    slice is compared as it is.
    """
    if ref_state.get("status") == impl_state.get("status") == "captured":
        scripted = (_scripted_reels(ref_state), _scripted_reels(impl_state))
        mismatch = _scripted_reels_mismatch(*scripted)
        if mismatch:
            plain = _sync_reels(ref_session, impl_session, ref_state, impl_state, ([], []))
            return {**plain, "scriptedReelsNotPaired": mismatch}
        if scripted[0]:
            for session, reels in zip((ref_session, impl_session), scripted):
                _hold_scripted_reels(session, [int(reel["index"]) for reel in reels])
            receipt = _sync_reels(ref_session, impl_session, ref_state, impl_state, scripted)
            if receipt["status"] == "synced":
                return {**receipt, "scriptedReels": len(scripted[0])}
            for session in (ref_session, impl_session):
                _release_scripted_reels(session)
            plain = _sync_reels(ref_session, impl_session, ref_state, impl_state, ([], []))
            return {**plain, "scriptedReelsNotHeld": receipt["reason"]}
    return _sync_reels(ref_session, impl_session, ref_state, impl_state, ([], []))


def _sync_reels(
    ref_session: str, impl_session: str, ref_state: dict[str, Any], impl_state: dict[str, Any],
    scripted: tuple[list[dict[str, Any]], list[dict[str, Any]]],
) -> dict[str, Any]:
    ref = _looping_video_candidates(ref_state)
    impl = _looping_video_candidates(impl_state)
    receipt: dict[str, Any] = {"refCandidates": ref, "implCandidates": impl}
    if ref["status"] != "captured" or impl["status"] != "captured":
        return {**receipt, "status": "unmeasurable", "reason": "looping-video detection unavailable"}
    if bool(ref["videos"]) != bool(impl["videos"]):
        return {**receipt, "status": "unmeasurable", "reason": "looping-video missing on one side"}
    if len(ref["videos"]) != len(impl["videos"]):
        return {**receipt, "status": "unmeasurable", "reason": "looping-video count mismatch"}
    for side, reels in zip((ref, impl), scripted):
        side["videos"] = [*side["videos"], *reels]
    refs, impls = ref["videos"], impl["videos"]
    if not refs:
        return {**receipt, "status": "no-paired-looping-video"}
    pairs = []

    def seek_failure_reason(default: str, pair: dict[str, Any]) -> str:
        unsupported = []
        for side in ("ref", "impl"):
            seek = pair[side]
            snapshot = seek.get("seekableAfter")
            if seek.get("ok") or not isinstance(snapshot, dict) \
                    or snapshot.get("status") != "captured" or snapshot.get("truncated") is not False \
                    or snapshot.get("targetCovered") is not False:
                continue
            ranges = snapshot.get("ranges")
            target = pair["targetTime"]
            if not isinstance(ranges, list) or len(ranges) > 16:
                continue
            if all(isinstance(item, list) and len(item) == 2
                   and all(isinstance(value, int | float) and not isinstance(value, bool)
                           and math.isfinite(value) for value in item)
                   and 0 <= item[0] <= item[1] and not item[0] <= target <= item[1]
                   for item in ranges):
                unsupported.append(side)
        if unsupported:
            return (f"{default}; {', '.join(unsupported)} requested video time outside reported seekable ranges: "
                    "check media readiness and HTTP byte-range support in the local/static server before remeasuring "
                    "(range evidence does not establish a unique cause)")
        failed = [side for side in ("ref", "impl") if not pair[side].get("ok")]
        shown, wanted = pair[failed[0]].get("lastPresentedTime") if len(failed) == 1 else None, pair["targetTime"]
        if isinstance(shown, int | float) and math.isfinite(shown):
            return (f"{default}; only {failed[0]} failed: asked for the frame at {wanted:.6f} s it showed the one at {shown:.6f} s"
                    + (". Compare the frame times of both files; a repaired film can be measured" if failed[0] == "impl" else ""))
        return default

    for ref_video, impl_video in zip(refs, impls):
        ref_duration, impl_duration = ref_video.get("duration"), impl_video.get("duration")
        if not isinstance(ref_duration, int | float) or not isinstance(impl_duration, int | float) \
                or ref_duration <= 0 or impl_duration <= 0:
            return {**receipt, "status": "unmeasurable", "reason": "looping-video duration unavailable"}
        frame = 1 / 30
        if abs(ref_duration - impl_duration) > frame:
            return {**receipt, "status": "unmeasurable", "reason": "looping-video duration mismatch"}
        phase = min(2.0, ref_duration / 2)
        ref_seek = _seek_looping_video(ref_session, int(ref_video["index"]), phase)
        impl_seek = _seek_looping_video(impl_session, int(impl_video["index"]), phase)
        pair = {"targetTime": phase, "ref": ref_seek, "impl": impl_seek}
        # A requested time can fall between encoded presentation timestamps,
        # especially below 30fps. Re-seek the identical frame observed on both
        # sides, then require the ordinary decoded-frame proof at that time.
        def quantized_frame(seek: dict[str, Any]) -> float | None:
            presented = seek.get("lastPresentedTime")
            requested = seek.get("currentTime")
            # Only retry within one 23.976 fps frame of the requested instant.
            # Matching callbacks for stale frames cannot select a new phase.
            if seek.get("ok") or seek.get("reason") != "Error: decoded frame timeout" \
                    or not seek.get("paused") or not seek.get("seeked") \
                    or not seek.get("seekedEventObserved") or seek.get("readyState", 0) < 2 \
                    or seek.get("playbackResumed") \
                    or not isinstance(presented, int | float) or not math.isfinite(presented) \
                    or not 0 < presented < phase or not frame < phase - presented <= 1001 / 24000 \
                    or not isinstance(requested, int | float) or not math.isfinite(requested) \
                    or abs(requested - phase) > 0.001:
                return None
            return float(presented)

        ref_frame, impl_frame = quantized_frame(ref_seek), quantized_frame(impl_seek)
        if ref_frame is not None and impl_frame is not None and abs(ref_frame - impl_frame) <= 0.000001:
            pair["requestedTime"] = phase
            pair["quantizedSeek"] = {"ref": ref_seek, "impl": impl_seek}
            phase = ref_frame
            pair["targetTime"] = phase
            ref_seek = _seek_looping_video(ref_session, int(ref_video["index"]), phase)
            impl_seek = _seek_looping_video(impl_session, int(impl_video["index"]), phase)
            pair.update(ref=ref_seek, impl=impl_seek)
            if not all(seek.get("decodedFrameObserved") and seek.get("seekedEventObserved")
                       and not seek.get("playbackResumed")
                       and isinstance(seek.get("currentTime"), int | float)
                       and abs(seek["currentTime"] - phase) <= 0.001
                       and isinstance(seek.get("lastPresentedTime"), int | float)
                       and abs(seek["lastPresentedTime"] - phase) <= 0.000001
                       for seek in (ref_seek, impl_seek)):
                pairs.append(pair)
                return {**receipt, "status": "unmeasurable", "reason": seek_failure_reason("quantized video frame not confirmed", pair), "pairs": pairs}
        pairs.append(pair)
        if not ref_seek.get("ok") or not impl_seek.get("ok"):
            return {**receipt, "status": "unmeasurable", "reason": seek_failure_reason("looping-video seek or decoded frame failed", pair), "pairs": pairs}
        if not all(seek.get("seeked") and seek.get("paused") and seek.get("readyState", 0) >= 2
                   for seek in (ref_seek, impl_seek)):
            return {**receipt, "status": "unmeasurable", "reason": "looping-video frame is not ready and paused", "pairs": pairs}
        ref_time, impl_time = ref_seek.get("currentTime"), impl_seek.get("currentTime")
        if not isinstance(ref_time, int | float) or not isinstance(impl_time, int | float) \
                or not math.isfinite(ref_time) or not math.isfinite(impl_time) \
                or abs(ref_time - impl_time) > frame:
            return {**receipt, "status": "unmeasurable", "reason": "looping-video phase differs by more than a frame", "pairs": pairs}
    return {**receipt, "status": "synced", "pairs": pairs}


def _synced_phase_stable(sync: dict[str, Any], ref: dict[str, Any], impl: dict[str, Any]) -> bool:
    if sync["status"] != "synced":
        return True
    if ref.get("status") != "captured" or impl.get("status") != "captured":
        return False
    for pair, ref_candidate, impl_candidate in zip(
        sync["pairs"], sync["refCandidates"]["videos"], sync["implCandidates"]["videos"],
    ):
        for state, candidate in ((ref, ref_candidate), (impl, impl_candidate)):
            video = next((v for v in state["videos"] if v.get("index") == candidate["index"]), None)
            if video is None or not video.get("paused") or video.get("readyState", 0) < 2:
                return False
            observed_time = video.get("currentTime")
            if not isinstance(observed_time, int | float) or not math.isfinite(observed_time) \
                    or abs(observed_time - pair["targetTime"]) > 1 / 30:
                return False
    return True


def _media_phase_receipt(
    ref_before: dict[str, Any], ref_after: dict[str, Any],
    impl_before: dict[str, Any], impl_after: dict[str, Any],
) -> dict[str, Any]:
    """Flag possible temporal attribution errors without changing pixel scores."""
    receipt = {"refBefore": ref_before, "refAfter": ref_after,
               "implBefore": impl_before, "implAfter": impl_after}
    if any(state.get("status") != "captured" for state in receipt.values()):
        status = "unavailable"
    else:
        refs = ref_before.get("videos") or []
        refs_after = ref_after.get("videos") or []
        impls = impl_before.get("videos") or []
        impls_after = impl_after.get("videos") or []
        if bool(refs) != bool(refs_after) or bool(impls) != bool(impls_after):
            status = "video-visibility-changed-during-capture"
        elif refs and not impls:
            status = "reference-video-missing-in-implementation"
        elif not refs and not impls:
            status = "no-visible-video"
        elif not refs:
            status = "implementation-only-video"
        else:
            # currentTime alone cannot certify matching frame content. Keep
            # the full before/after bounds for later media-specific analysis.
            status = "visible-video-phase-unverified"
    return {"status": status, "pixelVerdictUnchanged": True, **receipt}


def _visible_image_state(session: str) -> dict[str, Any]:
    """Bounded image evidence, including CSS carousel slides; never align or mask."""
    script = """(() => {
      const images = []; let scanned = 0; let visibleScanned = 0; let truncated = false;
      for (const node of document.querySelectorAll('body *')) {
        if (++scanned > 20000) { truncated = true; break; }
        const rect = node.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0 || rect.right <= 0 || rect.bottom <= 0 ||
            rect.left >= innerWidth || rect.top >= innerHeight) continue;
        if (++visibleScanned > 3000) { truncated = true; break; }
        const style = getComputedStyle(node);
        const source = node.tagName === 'IMG' ? (node.currentSrc || node.src || '') : style.backgroundImage;
        if (!source || source === 'none' || (node.tagName !== 'IMG' && !source.includes('url('))) continue;
        let opacity = 1; let visible = style.visibility === 'visible';
        for (let ancestor = node; ancestor; ancestor = ancestor.parentElement) {
          const css = getComputedStyle(ancestor);
          opacity *= Number(css.opacity);
          if (css.display === 'none') { visible = false; break; }
        }
        if (!visible || opacity <= 0) continue;
        if (images.length >= 24) { truncated = true; break; }
        images.push({kind: node.tagName === 'IMG' ? 'img' : 'background', source: source.slice(0, 1024),
          sourceTruncated: source.length > 1024, opacity: Math.round(opacity * 1000) / 1000,
          transform: style.transform.slice(0, 256),
          bounds: {x: Math.round(rect.x), y: Math.round(rect.y),
            width: Math.round(rect.width), height: Math.round(rect.height)}});
      }
      return JSON.stringify({status: 'captured', images, truncated, scanned, visibleScanned});
    })()"""
    try:
        value = _unwrap_eval_json(_eval_text(session, script))
    except Exception as exc:  # noqa: BLE001 - diagnostics must never affect pixel verdicts
        return {"status": "unavailable", "reason": str(exc)[:512]}
    if not isinstance(value, dict) or not isinstance(value.get("images"), list):
        return {"status": "unavailable", "reason": "invalid image-state response"}
    return value


def _image_observed_screenshot(session: str, path: Path) -> tuple[bool, dict[str, Any], dict[str, Any]]:
    normalization = normalize_perpetual_dom_animations(session)
    before = _visible_image_state(session)
    captured = _screenshot(session, path)
    after = _visible_image_state(session)
    return captured, normalization, {"before": before, "after": after}


def _image_pair_signatures(images: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Image state keyed by asset file name instead of the full source URL.

    A clone serves its own copy of each asset, so the origin and path prefix of
    the reference and implementation URLs differ by design. Pairing compares the
    file name (query and fragment stripped) plus kind, opacity, transform and
    bounds; a different file name stays unverified.
    """
    signatures = []
    for image in images:
        source = str(image.get("source") or "")
        match = re.search(r"url\(\s*[\"']?([^\"')]+)", source)
        url = match.group(1) if match else source
        name = url.split("#", 1)[0].split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
        signatures.append({**{key: value for key, value in image.items() if key not in ("source", "sourceTruncated")},
                           "asset": name or source})
    return signatures


_MATRIX_RE = re.compile(r"^matrix\(([^)]*)\)$")


def _transform_close(a: Any, b: Any) -> bool:
    if a == b:
        return True
    ma, mb = _MATRIX_RE.match(str(a).strip()), _MATRIX_RE.match(str(b).strip())
    if not (ma and mb):
        return False
    try:
        va = [float(v) for v in ma.group(1).split(",")]
        vb = [float(v) for v in mb.group(1).split(",")]
    except ValueError:
        return False
    if len(va) != 6 or len(vb) != 6:
        return False
    return all(
        abs(x - y) <= (GEOMETRY_TRANSFORM_LINEAR_TOL if i < 4 else GEOMETRY_TRANSFORM_TRANSLATE_TOL_PX)
        for i, (x, y) in enumerate(zip(va, vb, strict=True))
    )


def _geometry_only_pairs(
    left: list[dict[str, Any]], right: list[dict[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any]]] | None:
    """Pair images by asset name + occurrence order when only geometry differs.

    None when pairing is ambiguous (different counts or asset order) or when
    anything other than bounds and a near-equal transform differs (kind,
    opacity, asset).
    """
    a, b = _image_pair_signatures(left), _image_pair_signatures(right)
    if not a or [x["asset"] for x in a] != [x["asset"] for x in b]:
        return None
    for x, y in zip(a, b, strict=True):
        if x.get("kind") != y.get("kind") or x.get("opacity") != y.get("opacity"):
            return None
        if not _transform_close(x.get("transform"), y.get("transform")):
            return None
        if not all(isinstance((x.get("bounds") or {}).get(k), int | float)
                   and isinstance((y.get("bounds") or {}).get(k), int | float)
                   for k in ("x", "y", "width", "height")):
            return None
    return list(zip(a, b, strict=True))


def _geometry_delta(pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> float:
    return float(max(
        abs(x["bounds"][k] - y["bounds"][k]) for x, y in pairs for k in ("x", "y", "width", "height")
    ))


def geometry_only_delta(row: dict[str, Any]) -> float | None:
    """Ref-vs-impl geometry delta for a row whose ONLY unverified cause is geometry.

    None for any other image-phase state, so every other unverified reason
    stays ineligible for independent calibration.
    """
    phase = row.get("imagePhase") or {}
    if phase.get("status") != "attribution-unverified" or phase.get("reason") != "paired visible image state differs":
        return None
    try:
        pairs = _geometry_only_pairs(phase["ref"]["before"]["images"], phase["impl"]["before"]["images"])
    except (KeyError, TypeError):
        return None
    return _geometry_delta(pairs) if pairs else None


def is_geometry_noise_candidate(row: dict[str, Any]) -> bool:
    """A failing geometry-only row that no independent reload has judged worse."""
    if geometry_only_delta(row) is None:
        return False
    calibration = row.get("independentCalibration")
    return not (isinstance(calibration, dict) and calibration.get("measurable") is True
                and row.get("status") != "noise-bound")


def _image_phase_receipt(
    ref: dict[str, Any], refcal: dict[str, Any], impl: dict[str, Any],
) -> dict[str, Any]:
    """Report attribution uncertainty, not whether an image carousel is correct."""
    states = [shot[side] for shot in (ref, refcal, impl) for side in ("before", "after")]
    if any(state.get("status") != "captured" for state in states):
        status, reason = "unavailable", "image-state probe unavailable"
    elif any(state.get("truncated") or any(image.get("sourceTruncated") for image in state["images"])
             for state in states):
        status, reason = "attribution-unverified", "bounded image-state receipt truncated"
    elif any(shot["before"]["images"] != shot["after"]["images"] for shot in (ref, refcal, impl)):
        status, reason = "attribution-unverified", "visible image state changed during capture"
    elif ref["after"]["images"] != refcal["before"]["images"]:
        status, reason = "attribution-unverified", "reference image state changed before self-calibration"
    elif _image_pair_signatures(ref["before"]["images"]) != _image_pair_signatures(impl["before"]["images"]):
        status, reason = "attribution-unverified", "paired visible image state differs"
    elif not ref["before"]["images"]:
        status, reason = "no-observed-image", "no image observed within probe scope"
    else:
        status, reason = "observed-state-equal", "equal receipts do not certify matching active slides or pixels"
    return {"status": status, "reason": reason, "pixelVerdictUnchanged": True,
            "ref": ref, "refSelfcal": refcal, "impl": impl}
