# Capture with a browser alone

## Repeat an input

Use one trace per visit. Before interacting, choose the viewport, target,
actual scrolling element, input location and samples relative to the event.
Record a neutral frame, the event, the first visible response, intermediate
frames, the settled state and the return. Preserve actual capture times and
offsets. A listener or a class change can precede the visible response.

For short states start recording before the input. If recording is unavailable,
queue screenshots during the interaction. A screenshot taken after waiting for
the final element cannot establish a transient. Keep the original PNGs and
sampled timestamps. Mark uncovered intervals explicitly. Repeat only a
variable or missed path and keep both attempts.

## Compare two visits

Repeat the recorded actions on the other page. Pair the same viewport, input
modality and direction. For scroll, record both page and container offsets.
Compare the trigger, onset interval, movement and reversal separately. If a
menu uses focus, record the active element and visible outline independently.
A mouse and a keyboard can focus the same button with different outlines.

For a capture-only request, return the paired paths, measured differences and
gaps. For a standalone HTML report, show both sets of original files and label
any missing metrics. Never invent a QA row. With an installed `visual-debug`
skill, hand off the index and the two evidence roots for diagnosis.

## Optional full installation

Only with a verified plugin or checkout, resolve the following paths from its
root. Use `docs/motion-repeat.md` for multi-visit CLI plans,
`skills/visual-debug/SKILL.md` for metric helpers and
`skills/ui-reverse-engineering/references/final-qa.md` for page acceptance.
Without that installation, stop after reporting local evidence.
