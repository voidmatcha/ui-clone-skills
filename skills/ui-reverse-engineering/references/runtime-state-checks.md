# Source-observed runtime states

A pixel or motion pass does not discharge separately observed state obligations.
Before final acceptance, replay `runtime-state-spec.json` against the source and
the generated implementation:

```bash
python -m ui_clone.fast.runtime_states <url> <impl-url> <ref-dir>/runtime-state-spec.json <ref-dir>/runtime-states.json --session <name> --impl-root impl
```

The specification uses `schemaVersion: 1` and a nonempty `cases` array. Each case
has a unique `id`, `sourceEvidence` (existing reference recording/capture file path, optionally
`#` plus an observation locator, relative to the specification), unique target `selector`, `styles` and/or `attributes` property lists (or
`video: true`), and ordered `steps`. Supported native actions are `wait`,
`scroll` (`direction`, `pixels`), `hover`/`click` (`selector`), and `move` (`x`,
`y`). Every step accepts `waitMs` (default 500). For example, a source-observed
header case can sample baseline, scroll down 51px, then scroll up 51px, comparing
the measured background color and relevant class attribute. Choose offsets and
properties from that reference rather than copying these example values.

For hover video, declare baseline, hover its observed control, wait, move outside
the control, then wait again. Wait intervals verify actual playback progress and
that paused media stops advancing, with time tolerance and loop-wrap handling;
`paused: false` alone cannot pass a frozen video. The checker never calls
`play()`/`pause()` or dispatches synthetic interaction events. Select only relevant
state properties; unrelated classes may legitimately differ between rebuilds.

Reports hash each source evidence file and retain reference/implementation traces, definition/spec hash, viewport,
URLs, capture time, and implementation fingerprint. `PASS` applies only to the
declared cases, never whole-site motion. `MISSING`, `MISMATCH`, or
`UNMEASURABLE` leaves the corresponding obligation unresolved. Keep each observed
case in `ROUTING.md` until a fresh result discharges it. Missing or stale reports
and source edits require replay; dropping a report from scoped QA does not erase
the obligation or justify whole-clone completion. Do not replace canonical
visual/motion comparisons with state-only checks.
