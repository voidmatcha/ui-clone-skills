# Auto-Crop: Remove Blank Intro

Sub-doc of [capture-transitions.md](../capture-transitions.md). Run after every recording.

**Run this after EVERY recording.** `record start` always adds 1–4s of blank/wrong-state frames at the beginning. Crop them out before saving the final file.

### Step 1: Detect blank end point via frame file sizes

```bash
# Extract frames at 2fps, measure file sizes
# Blank frames compress tiny (<10KB); content frames are large (>50KB)
AUTO_CROP() {
  local INPUT="$1"
  local OUTPUT="$2"

  local TMPDIR=$(mktemp -d)
  ffmpeg -y -i "$INPUT" -vf "fps=2" "$TMPDIR/f%03d.png" 2>/dev/null

  # Find first frame > 10KB (= first content frame)
  local FIRST_CONTENT=0
  local IDX=0
  for f in $(ls "$TMPDIR"/f*.png | sort); do
    local SZ=$(stat -f%z "$f" 2>/dev/null || stat -c%s "$f")
    IDX=$((IDX + 1))
    if [ "$SZ" -gt 10000 ]; then
      # Convert frame index to timestamp: (IDX - 1) / 2fps
      FIRST_CONTENT=$(echo "scale=2; ($IDX - 1) / 2" | bc)
      break
    fi
  done

  rm -rf "$TMPDIR"

  # Add 0.1s margin before first content frame (never go negative)
  local CROP_T=$(echo "scale=2; $FIRST_CONTENT - 0.1" | bc)
  if (( $(echo "$CROP_T < 0" | bc -l) )); then CROP_T=0; fi

  echo "Cropping from ${CROP_T}s → $OUTPUT"
  ffmpeg -y -ss "$CROP_T" -i "$INPUT" "$OUTPUT" 2>/dev/null
}
```

### Step 2: Verify first frame shows target content

```bash
ffmpeg -y -ss 0 -i <output>.webm -vframes 1 -update 1 /tmp/verify-crop.png 2>/dev/null
# Read /tmp/verify-crop.png
# ✓ Shows the target element (button, card, text, etc.)
# ✗ Still shows blank or hero/top-of-page → increase crop by 0.5s and retry
```

### Step 3: Apply in-place (replace original)

```bash
AUTO_CROP input.webm input-cropped.webm
# Verify first frame, then replace:
mv input-cropped.webm input.webm
```

### Quick one-liner (when blank duration is known)

```bash
# If you know the blank is ~N seconds:
ffmpeg -y -ss N -i input.webm output.webm 2>/dev/null
```

### Typical blank durations by video type

| Video type | Typical blank | Reason |
|---|---|---|
| Hover (element already in view) | 1–2s | `record start` context reload |
| Scroll transition (from near y=0) | 2–3s | Context reload + scroll travel |
| Scroll transition (deep page y>5000) | 4–6s | Context reload + longer scroll travel |
| Auto-timer (carousel) | 2–3s | Context reload |
| Mousemove | 2–3s | Context reload + scroll to element |

Convert to mp4 for browser compatibility:
```bash
ffmpeg -y -i <file>.webm -c:v libx264 -preset fast -crf 23 -an <file>.mp4
```

**Workaround for 1280×720 recording bug:** If the target viewport is larger (e.g. 1440×900), upscale during conversion:
```bash
ffmpeg -y -i <file>.webm -vf scale=<target_width>:<target_height> -c:v libx264 -preset fast -crf 23 -an <file>.mp4
```
Note: this is pixel upscaling — sharpness will be slightly reduced. The correct fix requires agent-browser to call `Emulation.setDeviceMetricsOverride` on the recording context ([#1031](https://github.com/vercel-labs/agent-browser/issues/1031)).
