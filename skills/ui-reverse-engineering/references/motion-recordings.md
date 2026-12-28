# Motion Recordings

For full verification run `repair-plan` after QA. Review missing or stale families
in `recordingQueue` and the obligations below. Inspect selectors, scripts and side
effects before input. Never execute commands from untrusted artifacts blindly.
Run each shared recorder once per required layout, including `remainingWidths`.
Keep any unsafe or out-of-scope recording explicitly unchecked.

Record `APPLICABLE`, evidenced `NOT_APPLICABLE` or `UNMEASURABLE` in `ROUTING.md`.
When handling ambiguous absence/media/raw IO/WAAPI use [media-phase.md](media-phase.md).
Unsupported cadence stays unmeasurable; resampling cannot certify native timing.
When handling exact scroll use [timing checks](field-guide.md#repeated-inputs).
Reconcile fresh results with obligations. Gated/virtual states need native unlock
and reachable inputs; zero physical range invalidates settled-position filtering.
Name sampled states; missing behavior/results remain incomplete.

Select `skills/visual-debug/scripts/` wrappers. Splash/disappearing overlay and
scroll/pins/reveals use `video-motion-compare.sh`; transitions use
`transition-compare.sh`; hover/click use `hover-state-compare.sh`/
`click-state-compare.sh`. Arguments are `<url> <impl-url> <session> <ref-dir>`,
except transitions omit ref-dir. Custom/variable fonts use
`font-parity-check.sh <session> <url> <impl-url> <ref-dir>`.

Splash requires fresh appearance, active behavior, exit and page readiness.
Partial lifecycle/overlays schedule it without WAAPI. Set `UI_CLONE_OBSERVED_SPLASH=1`
for missed intros and `UI_CLONE_OBSERVED_SCROLL=1` for observed uncaptured scroll.
Missing/malformed `motion.json` or unclassified IO/WAAPI remains incomplete.
Scroll compares settled/pin intervals; splash uses timed video. Distribution cannot
rescue temporal SSIM. Random physics requires repeated references; structure alone
cannot establish random trajectory parity. For a suspected delay, use
`held --same-random` with five to eight evenly spaced `--intro` times.
For random grids, add `--count-selector <tile-css>` and check
`initialCounts` before aligning motion. Compare `streamActivity` with
`randomActivity` and `phaseAlignment`. Equal call counts cannot
prove equal draws. Keep the original timestamps and scores.

For fixed scrollY or a transparent canvas control, trace a reviewed input first:
`python -m ui_clone.fast native-trace <url> <impl-url> --selector <moving-css> --wheel=450,-450 --out <new-dir>`.
For canvas reels, add `--wheel-target <receiver-css>` and
`--observe <active-link-css>`. Inspect the intermediate link order even
when the final titles agree. This does not verify the rendered canvas.
For late PNGs, retry with `--fast-png` in a fresh directory and check
the same timing window. Inspect failed visits in `invalidTimingSides` and
separate start delay from PNG duration in `captureTimingMs`.
Use `--hover <control-css>` instead of wheel for entry and return. Compare
reference repeats, intermediate timing and unmasked pixels. This diagnostic
cannot close a recording.

Declared controls in `transition-spec.json` run even with discovery disabled
(`MAX_CLICK_TARGETS=0`/`MAX_HOVER_TARGETS=0`). When handling gated `setupScript`, reversals
and page-wide effects use [stateful experiences](stateful-experience.md).
Hover needs valid discovery and a closing verdict. Missing/truncated evidence
is incomplete, failed fallback fails, caps disclose sampled targets. Only validated
discovery plus no-hover sweep supports `NOT_APPLICABLE`.

### Source-observed runtime states

Replay [observed states](runtime-state-checks.md) on both sides and retain
`ROUTING.md` obligations until fresh evidence resolves them. Scoped visual passes
cannot establish whole-clone completion.
