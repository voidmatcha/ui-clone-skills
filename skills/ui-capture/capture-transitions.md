# Transition Capture

Capture each region from `regions.json`. Apply trigger type to choose the correct activation method.

## Critical: `record start` behavior

**`agent-browser --session <project> record start` always creates a fresh browser context** — it navigates to the URL from scratch and resets scroll position to 0, regardless of where the current session is. This means:

- Pre-scrolling before `record start` has NO effect on the recording
- Any `eval` scroll commands issued AFTER `record start` DO work, but only appear in the recording after a delay while the page reloads (~3-5s)
- **Verify the recorded frame size after `record start` before trusting the clip.** Some agent-browser builds launch the recording context with a fixed window size that does not inherit the active session viewport. `set viewport` can still control CSS layout, but captured frames may be cropped if the recorder window is smaller than the target layout. Inspect the first frame or metadata and, when needed, crop/upscale after recording as a workaround (see below).

**Correct pattern for deep-page elements:**
```bash
agent-browser --session <project> record start <path>.webm   # fresh context, page at y=0
agent-browser --session <project> set viewport 1440 900
agent-browser --session <project> wait 3000                  # wait for page to load in recording context
agent-browser --session <project> eval "(() => { document.querySelector('<selector>').scrollIntoView({block:'start'}); return window.scrollY; })()"
agent-browser --session <project> wait 1000                  # wait for scroll to settle in recording
# verify with screenshot before proceeding
agent-browser --session <project> screenshot /tmp/verify.png
# NOW the recording shows the correct position
```

**Crop to target section, not just blank removal:**

The `stdev > 8` method only removes blank frames — but for deep-page sections (scroll grid, flip cards, playground, etc.), the recording starts at y=0 (hero) which also has stdev > 8. This means hero footage appears at the start of every clip even after cropping.

**Correct approach: record a timestamp when the scroll reaches the target y, then use that as the crop point.**

```bash
# Step 1: Before scrolling, note the wall-clock offset from record start.
# record start happens at t=0; page loads in ~3s; scroll command runs after wait 3000.
# Measure actual scroll arrival time:
agent-browser --session <project> record start <path>.webm
agent-browser --session <project> set viewport 1440 900
agent-browser --session <project> wait 3000
# Save timestamp before scroll (recording elapsed ≈ 3s so far)
SCROLL_T=3.5   # conservative: 3s load + 0.5s margin
agent-browser --session <project> eval "(() => { window.scrollTo(0, <target_y>); return window.scrollY; })()"
agent-browser --session <project> wait 1000
# At this point recording is at ~4.5s — use 4.5 as crop point
```

```bash
# Step 2: Crop using the scroll arrival time as start point
# Formula: crop_t = 3.0 (load) + 0.5 (margin) + 1.0 (scroll settle) = 4.5s minimum
# For sections below y=5000 (playground, flip cards, scale), add +0.5s → 5.0s
ffmpeg -y -ss <crop_t> -i <file>.webm -c:v libx264 -preset fast -crf 23 -an <file>.mp4
```

**Crop point rule:** measure the target section's arrival in the current recording instead of using a site-specific table. Record the wall-clock time before the scroll command, wait until the target selector is visible in a verification screenshot, then crop from that measured arrival time plus a small settle margin (usually 0.5-1.0s). Deep sections, smooth-scroll engines, pinned ranges, and scrubbed scroll scenes can all make arrival time non-linear, so target y alone is not a reliable crop predictor.

**Verify the crop worked:** Always read the first frame of the output mp4:
```bash
ffmpeg -y -ss 0 -i <file>.mp4 -vframes 1 -update 1 /tmp/verify-crop.png 2>/dev/null
# Read /tmp/verify-crop.png — must show target section, NOT hero/y=0
```
If hero is still visible, increase crop_t by 1.0s and reconvert. Repeat until target section is visible.

---

## Before every recording: Fresh state protocol

**Always** ensure clean state before hitting record:
1. Start recording first: `agent-browser --session <project> record start <path>.webm`
2. Set viewport: `agent-browser --session <project> set viewport 1440 900`
3. Wait for page load: `agent-browser --session <project> wait 3000`
4. Scroll to target section via eval
5. Wait for scroll to settle: `agent-browser --session <project> wait 1000`
6. Take a screenshot to verify the recording context shows correct content
7. Proceed with interaction/sweep
8. After stopping: crop blank start with ffmpeg (see Auto-crop below)

---

## Step 2B: Scroll transitions

Two phases: exploration (video) → verification (element screenshots), with Steps 2B-1 and 2B-2. Read [references/capture-scroll.md](references/capture-scroll.md).

## Step 2C: Hover / interactive transitions

Capture idle/active two states via eval + selector screenshot; use video only when mid-transition frames matter. Choose the activation method from `triggerType`:

- `css-hover`: read [references/capture-hover.md](references/capture-hover.md).
- Swiper carousel, `js-class`, `intersection`: read [references/capture-js-triggers.md](references/capture-js-triggers.md).

## Step 2C-click: Click-Toggle / Click-Cycle Capture

For `triggerType: "click-toggle"` or `"click-cycle"`, plus the `regions.json` schema and validation: read [references/capture-click.md](references/capture-click.md).

## Step 2C-swap: Click-Content-Swap Transition Capture

> **If clicking an element swaps page content** (changes URL via pushState, changes column count, or replaces >50% of visible images) — read `capture-click-content-swap.md` for the video + 100ms-DOM-structure capture procedure and the `content-swap-<name>-structure.json` output. Otherwise skip — toggle/cycle clicks are covered by Steps 2C-toggle / 2C-cycle above.

## Step 2D: Mousemove / cursor-reactive

Steps 2D and 2E: read [references/capture-mousemove-timer.md](references/capture-mousemove-timer.md).

## Step 2E: Auto-timer transitions

See Step 2D above (same sub-doc).

## Validation checklist after each recording

```
□ ffprobe duration > 1s
□ File size > 50KB
□ Read first frame: not blank/white
□ Duration matches expected: hover ~5s, scroll ~6s, mousemove ~13s, timer = interval×3
□ If duration is 0 or > 60s → re-record (recording got stuck or never started)
```

## Auto-crop: remove blank intro from every transition video

Run after EVERY recording (`record start` adds 1–4s of blank frames): read [references/capture-autocrop.md](references/capture-autocrop.md).
