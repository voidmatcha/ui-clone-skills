# Incomplete section specs

`recon.json` records `sectionSpecCoverage.incompleteSpecs` when a section
probe fails, returns invalid structure, or reaches its element limit. The
`section-specs` step and overall `captureStatus` are then incomplete, even if
all scroll-sweep screenshots exist. Preserve the raw partial spec and error.

For each row, inspect its selector, bounds, reason, and action. Recon retries
only element-limited specs once at a bounded 3,000-element cap and preserves
both the initial partial file and the retry receipt in `boundedRetries`.
Coverage becomes complete only when that retry returns a valid, untruncated
tree. A still-truncated page-sized wrapper needs bounded child regions covering
the observed content; capture their structure separately and map the missing
content into `ROUTING.md`. Retry a probe error only after resolving its cause.
A small valid single-section page needs no subdivision.

`dynamicSectionStates` records bounded extra specs when a sweep finds at least
20 new descendants in a section. A saved tree is a separate state, not a
replacement for the settled spec: integrate its markup/assets and measure its
entry, exit, and controls. `scanLimited`, an invalid spec, or a probe error is
incomplete evidence. Equal-sized scene swaps evade count-based detection;
compare screenshots and click states even when this record is empty.

For each width, read `dynamicSectionStates.budgets`. Small trees can share
18,000 elements across up to 18 attempts. Each probe can capture at most
3,000 elements. Failed and truncated probes consume their full reservation.
If `skipped` is positive, start a focused follow-up at the selector, index
and scroll offset in `firstSkipped`. Check later growth too. The first
omission is only a starting point. Preserve the original partial result.
