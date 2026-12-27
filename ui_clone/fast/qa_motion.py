"""ui_clone.fast.qa_motion — compact motion/runtime checks for Fast QA.

Three runtime-behavior checks cover failures that the fast flow's
``ui_clone.fast.qa`` slice-compare does not reach: a
class-toggle keyframe that renders identically at rest but is wired to the
wrong ``@keyframes`` body, a scroll reveal that never fires (or a clone that
shows everything statically at load), and a CSS ``:hover``/``:focus``
transition that is declared but produces no measurable style change.
This module keeps their detection logic independent of the removed pipeline
plumbing (no ``transition-spec.json`` or bundle dump is required):

  keyframes-diff    (skills/visual-debug/scripts/keyframes-diff.sh)
  reveal-trigger    (skills/visual-debug/scripts/reveal-trigger-check.sh,
                     skills/visual-debug/scripts/scroll-state-machine-check.sh)
  transition-fires  (skills/visual-debug/scripts/transition-fires-check.sh)

Each check returns a row ``{"name", "pass", "detail", ...}``. All three run on
the two already-open, settled ref/impl agent-browser sessions
``run_motion_checks`` is handed — they scroll as needed and restore scroll
position to 0 before returning (mirrors ``ui_clone.fast.qa``'s per-width
convention of leaving sessions in a known state for the next phase).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ui_clone.fast.qa_hover import _run_transition_fires
from ui_clone.fast.qa_reveal import _run_reveal_trigger

from .keyframes import EXTRACT_JS as _KEYFRAMES_EXTRACT_JS
from .keyframes import NUMERIC_TOLERANCE as NUMERIC_TOLERANCE
from .keyframes import compare_captures
from .keyframes import keyframe_step_diffs as keyframe_step_diffs
from .keyframes import keyframes_diff_result as keyframes_diff_result
from .keyframes import values_equivalent as values_equivalent


def _run_keyframes_diff(ref_session: str, impl_session: str, qa: Any) -> dict[str, Any]:
    ref_raw = qa._unwrap_eval_json(qa._eval_text(ref_session, _KEYFRAMES_EXTRACT_JS))
    impl_raw = qa._unwrap_eval_json(qa._eval_text(impl_session, _KEYFRAMES_EXTRACT_JS))
    return compare_captures(ref_raw, impl_raw)


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------


def run_motion_checks(
    ref_session: str,
    impl_session: str,
    *,
    width: int,
    out_dir: Path,
    recon: dict[str, Any] | None,
    motion: dict[str, Any] | None,
    reveal_state_observers: Any = None,
    reveal_state_observer_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Run the three ported motion/runtime checks against the two
    already-open, settled ref/impl sessions. Scroll is restored to 0 before
    returning regardless of outcome."""
    from ui_clone.fast import qa as _qa

    rows: list[dict[str, Any]] = []
    try:
        rows.append(_run_keyframes_diff(ref_session, impl_session, _qa))
    except Exception as exc:  # noqa: BLE001 - one check's crash must not sink the others
        rows.append({"name": "keyframes-diff", "pass": False, "detail": f"check error: {exc}"})
    try:
        rows.append(_run_reveal_trigger(ref_session, impl_session, motion, out_dir, _qa,
                    **({"reveal_state_observers": reveal_state_observers,
                        **({"reveal_state_observer_root": reveal_state_observer_root} if reveal_state_observer_root is not None else {})}
                       if reveal_state_observers is not None else {})))
    except Exception as exc:  # noqa: BLE001
        rows.append({"name": "reveal-trigger", "pass": False, "detail": f"check error: {exc}"})
    try:
        rows.append(_run_transition_fires(ref_session, impl_session, motion, _qa))
    except Exception as exc:  # noqa: BLE001
        rows.append({"name": "transition-fires", "pass": False, "detail": f"check error: {exc}"})
    finally:
        try:
            _qa._scroll_to(ref_session, 0)
            _qa._scroll_to(impl_session, 0)
        except Exception:  # noqa: BLE001 - best-effort restore
            pass
    return rows
