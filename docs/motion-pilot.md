# Motion pilot · 14 December 2026

**Keep the measured motion workflow.** The smallest useful result was a property
curve showing a 14.77 px difference halfway through two 500 ms transitions.
Both controls reached the same endpoint. A reviewer can inspect the
[offline demo](motion-demo.html) and identify the swapped easing functions
without rebuilding the page.

[Recorded counts, fixture digests and tool versions](motion-pilot.json) ·
[Reproduction commands](motion.md#reproduce-the-local-checks)

## Local controls

| Test | Healthy results | Seeded changes detected | Inconclusive |
| --- | --- | --- | --- |
| One CSS scroll action | 3/3 matched | 4/4, easing, duration, distance and a stationary target | 0 |
| Native interactions | 3/3 passed | 3/3, hover exit, scroll threshold and frozen playback | 0 |

### Time to a result

| Browser | Seven cases, including startup, repeat and shutdown | Over 30 seconds |
| --- | --- | --- |
| System Chrome 159.0.8154.58 | 12.96–32.78 s | 6/7 |
| Playwright Chrome Headless Shell 160.0.8195.19 | 1.83–7.11 s | 0/7 |

Both browsers produced the same decisions. The two easing reports were
byte-identical. The runs shared a host with other tests, so the times describe
this setup only. On this Mac, Chrome sometimes paused during teardown.
A separate blank-page probe finished closing the context at 0.59 s, then logged
a teardown watchdog expiry. Browser shutdown finished at 30.62 s.
For repeated diagnostics, use the [optional headless shell](motion.md#optional-headless-shell)
and keep the same executable on both sides of a comparison.

### Frame delivery and a second, blinded check

The two complete runs above predate the extra observation second and frame
timeouts. Another installation of the same shell under `node_modules/.cache`
timed out twice at 180 seconds on healthy cases before the first track. We
stopped the third attempt and left four faults unrun. A visible blank page
delivered zero animation frames in 1.2 seconds there. An executable with the
same SHA-256 in a temporary directory delivered 73 frames in a separate probe.
The cause is unknown. With the new sampling timeout the stalled installation
returned `unmeasurable` in 9.70 seconds. A new temporary installation completed
all seven original cases in 1.83–3.06 seconds with the original decisions.

We also checked a separate multi-element page with a fixed `#status-note`
moving horizontally by 96 px in 640 ms. The recorder, fixtures and answer key
were hashed before scoring. We ran five blinded candidates in both orders,
then opened the key. Both healthy candidates matched on each run, including
one with equivalent CSS longhands. Linear easing, a 960 ms duration and an
unchanged position were each detected twice. The ten runs took 1.85–3.77 s
each. **These are five distinct candidates on one synthetic page.** The
[regression test](../tests/integration/test_motion_controls.py) reproduces the
same inputs and also checks that late activation and stalled frames stay
inconclusive. A stationary observation covers only the reference duration plus
one second. It cannot rule out movement after that window.

A fresh project dependency install and first single-element observation took
**13.36 s** with system Chrome, Node, npm, uv, Python and package caches already
available. This excludes a first-time browser download. The local targets were
under 30 s per element, under three minutes to first observation, under 5%
healthy false alarms and over 90% seeded fault detection. The system browser
missed the latency target. The counts meet the accuracy targets on these examples.
Three repeats of one control cannot estimate a population false-alarm rate.
A cold machine and live sites remain unmeasured.

A separate frame-loss check paired one of two expected frames. The sole pair
had SSIM 1.0, coverage was 50% and the headline mean and minimum were null.
Missing frames are an evidence failure and stay outside the motion detection counts.

## Blind diagnostic comparison

Four fresh reviewers used the same inherited model, one 360-second budget each,
the same five anonymized local URLs, a 1440 × 900 viewport and an instant
0 → 200 px scroll on `.action-label`. Each could observe rendered geometry in
Chrome. Source files, markup, CSS and response bodies were excluded from manual
inspection. Reviewers returned match, different or unmeasurable before scoring.
This exercise compares diagnoses of prepared pages. It did not generate four
websites or test each project's full workflow.

| Reviewer setup | Correct diagnoses | Evidence used |
| --- | --- | --- |
| Direct browser observation | 5/5 | Three geometry recordings per page |
| [JCodesMore comparison guidance](https://github.com/JCodesMore/ai-website-cloner-template/tree/d0aa509f43e6f73a06ec391f88f8ab4c2a8aa79c) | 5/5 | Three geometry recordings per page plus settled captures |
| [designlang 13.4.1](https://github.com/Manavarya09/design-extract/tree/a6e441460743aa0db478f01363b2c6876bbd761e) | 5/5 | Fidelity reports with runtime motion enabled plus three geometry recordings per page |
| ui-clone-skills 0.9.0 working tree | 5/5 | Replayed tracks plus two direct observations per page |

### Automatic output before reviewer interpretation

| Candidate | Known change | designlang overall | Initial `motion` | After stationary observation support |
| --- | --- | --- | --- | --- |
| a | 500 → 750 ms | 96% | different | different |
| b | Stayed at the initial state | 100% | unmeasurable | different |
| c | Unchanged | 100% | match | match |
| d | 80 → 120 px | 100% | different | different |
| e | Easing functions swapped | 100% | different | different |

The designlang score summarizes a broader set of features. A high score cannot
establish the trajectory of a particular node. The last column is a separate
post-fix control run on the same fixtures. It is **in-sample**. The original
stationary case remains inconclusive in the blind trial's CLI results.

The reviewers ran concurrently and used different observation windows.
Two recorded browser-script times were 65.766 s (plain) and 46.115 s
(JCodesMore). They cover only those scripts. Comparable end-to-end timing,
billed cost and tokens were unavailable. There is no speed, cost or model
ranking. The initial comparison used a mutable development checkout. The final
control manifest records the recorder file hashes. Use the
[full benchmark procedure](comparative-benchmark-run-procedure.md) with frozen
installations, serial runs and independent sites before making broader claims.
