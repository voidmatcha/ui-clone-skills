# Fast recon — the default capture driver

Read this file for a fresh baseline or standalone capture. Do not combine this
route with the manual runbook unless the driver reports a structured failure
or the caller names extra evidence recon does not take.

## Dependencies — preflight (run once per session)

`npx skills add` installs the SKILL files but skips system tooling. Run this check at session start; if anything is missing, halt and surface the bootstrap one-liner to the user (do **not** auto-execute a remote installer on their behalf).

```bash
miss=""
for c in agent-browser node; do command -v "$c" >/dev/null 2>&1 || miss+=" $c"; done
if [ -n "$miss" ]; then
  printf 'Missing system deps:%s\n\nFastest fix:\n  tmp=$(mktemp) && curl -LsSf -o "$tmp" https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh && bash "$tmp" && rm -f "$tmp"\n\nOr install manually:\n  npm i -g agent-browser   # plus Node.js\n' "$miss"
  exit 1
fi
```

`ffmpeg` is only needed for the optional recording evidence in
[manual-capture.md](manual-capture.md); the recon driver itself never shells
out to it.

## Driver inputs and result

Run the deterministic command in `SKILL.md`. Use `COMPONENT=capture` for the
minimal standalone prompt.

When the driver exits 0, report the canonical output directory
(`tmp/ref/<component>/`) and stop. A compact read-only status or inventory
check is allowed. Do not open another browser session or recapture artifacts
the driver already wrote.

A nonzero exit means `recon.json`'s top-level `captureStatus` is `error`: read
the failing step's `error` field before retrying by hand, and prefer rerunning
the driver once over improvising a parallel corpus. Resolve later helpers from
`$PLUGIN_ROOT`, not from the caller's cwd.
