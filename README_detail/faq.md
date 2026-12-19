<a id="faq"></a>

# UI Clone Skills FAQ

`ui-clone-skills` provides three Agent Skills for inspecting a live website,
rebuilding it in React + Tailwind, and comparing its appearance and motion.
This FAQ covers installation, measured fidelity, supported inputs, and limits.

### How do I turn a live website URL into React + Tailwind?

Install the plugin, then ask your coding agent to use `ui-reverse-engineering`
with the reference URL, required page or section, and output directory.
The workflow records reference evidence, implements the measured sections,
and verifies the generated code against the live page. Give it a page you own
or are authorized to reproduce.

```text
Use ui-reverse-engineering to recreate https://example.com in React + Tailwind.
Preserve the page's text, assets, layout, scroll reveals and hover behavior.
Write the implementation to ./out/ and report the remaining verification gaps.
```

Start with the [installation guide](install.md) and
[reverse-engineering skill](../skills/ui-reverse-engineering/SKILL.md).

### What is the difference between the skills and the CLI?

The skills guide a coding agent through capture, implementation, and diagnosis.
The CLI runs individual measurements and writes evidence files.
`node bin/ui-clone inspect URL` inspects a page, `motion` measures an element,
`compare` compares two URLs, and `clone` prepares a measured handoff for the
implementation agent. A complete clone also requires implementation and
source-bound verification.

Use checkout commands while npm publishing is paused. See the
[CLI contract](../docs/agent-cli.md#pick-the-smallest-useful-measurement)
for arguments, output paths, and completion requirements.

### Can I install it with skills.sh?

Yes. `npx skills add voidmatcha/ui-clone-skills` copies the selected skill
directories and their bundled files. It does not run this project's dependency
installer or include the shared `ui_clone` execution engine.

A named-state capture can use a browser already available to the agent.
Diagnosis can use supplied layout, timing or image measurements. A whole-site
rebuild, recon, CLI recording or final QA needs a complete checkout or plugin
installation and the relevant local dependencies.

The [skill-only installation instructions](install.md#skillmd-only-copy-no-hooks)
list these scopes and runtime setup. Hosts that do not register bundled hook
manifests also lack the plugin completion guard.

### Does it require MCP or WebMCP?

No. The default workflow uses local browser automation and command-line tools.
It requires no MCP server registration, WebMCP endpoint, or additional code on
the reference website. A skill-only installation still needs its local runtime
and browser dependencies. See [motion runtime setup](install.md#motion-runtime-in-installed-plugins).

### Can I use a video without access to the original page?

For one-axis motion, [track a patch in a local recording](../docs/compare-website-animations.md#can-i-estimate-easing-from-a-screen-recording-alone).
The report gives displacement over time, tracking gaps and an approximate
CSS curve when the evidence supports one. With a matching browser trace,
you can also compare the measured paths. Video alone cannot recover a site's
CSS, JavaScript, DOM or off-screen interaction states.

### How is this different from v0 / Lovable / Bolt.new?

`ui-clone-skills` starts with an existing live page. It captures rendered
structure, styles, public assets, and observable animation behavior, then helps
an agent implement and compare the result. This workflow fits a task with a
specific reference page and measurable fidelity requirements.

See [when to use it](../README.md#when-to-use-it) and the
[open-source comparison](../README.md#how-it-compares-with-open-source-alternatives)
for workflows with different inputs and outputs.

### How is this different from `screenshot-to-code` or Anima / Builder.io / Plasmic?

The required input is a live URL that a browser can load. This makes computed
styles, DOM structure, public files, and interaction states available for
inspection. A screenshot or design file can provide visual context, while the
recorders require access to the live page to observe its runtime behavior.

Choose an input-specific tool for screenshot-only or Figma-only work. See
[the input guide](../README.md#when-to-use-it) and the
[local motion pilot](../docs/motion-pilot.md) for the measured comparison scope.

### Does it work with Webflow / Framer / GSAP-built sites?

These sites can be inspected through their rendered DOM, CSS, public bundles,
and exposed animation state. The extraction workflow looks for Webflow IX2,
GSAP and ScrollTrigger, Framer Motion, Lenis, CSS keyframes, and Web Animations
parameters where observable.

Extraction and reproduction depend on the page. Minified bundles, custom
runtimes, inaccessible assets, and GPU rendering can leave values unresolved.
Inspect the recorded parameters and verify the rebuilt behavior. Framework
identification alone establishes no fidelity result. See the
[motion guide](../docs/motion.md) and [verification contract](../docs/agent-cli.md).

### Does it support Next.js and Tailwind v4?

The implementation workflow targets React + TypeScript and Tailwind, and can
preserve the reference page's CSS. A Next.js project can host that output when
its routes, client components, and assets are integrated and tested. Browser
animation code must execute in the client environment.

Check the generated project and its declared Tailwind version. Individual
CSS transforms, authored stylesheets, responsive rules, and animation libraries
still need rendered verification in the selected host framework. See the
[build workflow](../skills/ui-reverse-engineering/SKILL.md#3-build-the-tracks).

### Does it need OpenAI API or anything besides Claude / Codex?

It requires a supported coding agent and local dependencies. The default
workflow requires no separate OpenAI API key or additional model service.
Your agent's account, subscription, and usage charges remain applicable.
Node, Chrome, `agent-browser`, ImageMagick, `dssim`, `ffmpeg`, `uv`, and Python
provide local recording and verification. See [requirements](../README.md#requirements).

### What accuracy and benchmark results are available?

The [14 December 2026 local motion pilot](../docs/motion-pilot.md) reports
three healthy matches and four detected changes for one CSS scroll action,
and three healthy passes and three detected changes for native interactions.
The [machine-readable results](../docs/motion-pilot.json) include fixture hashes
and browser versions. The [local benchmark](../scripts/verify/motion-benchmark.py)
reproduces its motion controls.

These tests cover measurement helpers on synthetic inputs. Whole-site clone
accuracy, model costs and improvements over a previous release require their
own matched experiments. For a release comparison, pin the latest public
version's commit and the candidate archive, give both the same task and tools,
and freeze the scoring before execution. Report missing evidence and failures
alongside the paired results. See the
[comparison procedure](../docs/comparative-benchmark-run-procedure.md).

### Does SSIM 1 mean the whole website is identical?

SSIM describes the compared image samples under the recorded processing and
capture conditions. Record absolute pixel error (AE), RGB-exact counts,
requested and measured frame counts, and any masks alongside it.
Motion between samples, unvisited states, inaccessible surfaces, and independent
video playback still need their own evidence.

For scroll and hover, compare input delivery, elapsed time, scroll owner,
position, and resulting state. Check reference repeat variation and missing
frames. The [motion guide](../docs/motion.md#guard-a-repair-against-regressions)
separates fixed-time images, response progress, scroll positions, and settled
states. [Final completion](../docs/agent-cli.md#completion-tiers) also requires
fresh evidence bound to the current implementation and declared scope.

### How does the "no vision tokens" claim work — when *do* you use vision tokens?

Routine verification uses local pixel, style, structure, and motion measurements.
The agent can inspect screenshots or diff images during diagnosis when those
measurements leave the cause unclear. Such inspection consumes the host model's
normal context and image usage. Read the
[visual debugging workflow](../skills/visual-debug/SKILL.md#required-invariants)
for when to inspect an image and how to retain the measured result.

### Is the output production-ready?

Review and test the generated React + Tailwind code before deployment. Check
recorded verification gaps, application behavior, accessibility, performance,
and asset licenses for your intended use. A fidelity result covers its declared
measurement scope. Public deployment also requires the relevant permissions
for source designs, brands, fonts, and media. See [responsible use](responsible-use.md).

### Can static QA pass while the initial transition fails?

Yes. Settled layout, working controls, and motion at specific times answer
different questions. A loader, font, image, script, or video can become ready
at a different time even when the eventual layout matches.

Use the [animation comparison guide](../docs/compare-website-animations.md)
to choose between elapsed time, scroll position and input replay.
Observe dependency readiness, reveal onset, input delivery, and exit separately.
Preserve failed or late captures and compare equivalent event anchors on both
sides. Check reference repeats before attributing a difference to the clone.
The [repeat audit](../docs/motion.md#repeat-an-input-experiment) and
[repair guard](../docs/motion.md#guard-a-repair-against-regressions) describe the
required evidence.

### Does more verification necessarily mean more model tokens?

Local recording and image comparisons consume compute and elapsed time.
Model usage increases when the agent reads outputs, inspects images, generates
code, or repeats diagnosis. Keep full evidence on disk and read compact results
before opening a failing target's DOM, styles, or bundle excerpt.

Compare costs only across equivalent scopes, tool versions, and measured usage.
The [local pilot](../docs/motion-pilot.md) reports its timing and coverage limits.
It provides no comparable end-to-end cost or model ranking.

### What happens when extraction fails or the site uses paid fonts / DRM canvas?

Recon records failed steps and errors in `recon.json`. Authentication,
anti-bot responses, restricted media, missing font rights, and inaccessible
rendering surfaces can prevent a valid capture or reproduction. Record the
specific gap and preserve usable evidence. Obtain the required access and
licenses before using protected assets.

An unresolved measurement remains visible in the scoped result. Use the
[completion tiers](../docs/agent-cli.md#completion-tiers) to distinguish passing
checks, documented checker limits, and incomplete work. See
[security](security.md) and [responsible use](responsible-use.md) for input and
permission boundaries.
