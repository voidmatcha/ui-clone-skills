# Changelog

## [0.9.3] - 2026-12-26

- Surface brief native motion differences between 20 ms samples. Show
  the observed frames, interpolation and source variation separately
  without changing repair scores or QA verdicts.

- Screen nested wrappers, transparent text and generated content before
  ranking native motion repairs. Flag a separate overlapping canvas when
  the DOM target has no apparent paint.

- Check native trace screenshot order and requested input gaps. Report
  which visits missed a deadline and how much time capture consumed.

- Check saved wheel dispatches and receipt counts against the raw input
  plan during reanalysis. Name the affected visit and retain counts when
  timing cannot be measured.

- Flag competing text transitions and disjoint dwell intervals for review
  even when rendered text passes. Keep sample indices and timing evidence
  in the text artifact without changing QA verdicts.

- Replay the same hover entry point across source and clone visits and
  repair attempts. Use `--hover-at x,y` for a reviewed visible point when
  the target center is clipped or covered.

- Retain raw wheel receipts when the browser drops or merges inputs. Show
  counts, withhold ambiguous frame pairs and stop replay of a broken trace.

- Keep partially covered motion targets and containers with only hidden
  children out of repair shortlists. Report the samples behind wheel drift
  and put preceding frame times on the same clock as wheel receipts.

- Check for covered or empty motion targets at each screenshot and restrict
  response overlap to the subject's bounds. Explain reference wheel jitter
  with observed scroll positions and timing windows without changing scores.

- Guard native repairs with source-defined target crops, visible responses
  and raw pixel comparisons. Detect gallery jumps before interpolation and
  support measured wheel periods. Dispatch wheel events on fixed deadlines
  while retaining the original browser delivery checks.

- Preflight reviewed motion targets by ID and file digest. Use `motion-loop`
  to check the original before comparing isolated repairs on physical scroll,
  native wheel and hover. Keep unsupported actions and missing evidence open.

- Check guard diagnostics directly so an early pipe close cannot report a
  missing error message in the CI drift tests.

- Probe the visible part of clipped hover targets and replay the same point.
  Match repeated reveal labels within their section and article. Keep missing
  scroll samples and unobserved transitions on layout matches unresolved.

- Seek films that become ready during the held capture wait and skip the
  wait for failed sources. Add optional `native-trace --input-gap-ms` to
  isolate subsequent steps from screenshot delays.

- Show vertical gaps left by scroll snapping and count unique viewport
  coverage on each page. Keep raw scores and official QA verdicts intact.
  Distinguish unsampled intermediate states from observed order changes,
  check every candidate triple for intro alignment and preserve native
  trace evidence across invalid screenshot times or stalled browser cleanup.

- Compare starting element counts and active random streams across intro
  visits. Identify late screenshots by visit and separate start delay from
  capture duration.

- Diagnose constant intro delays separately from random call counts across
  repeat visits. Trace wheel delivery and intermediate text, link and state
  changes on canvas controls. Offer faster lossless PNG encoding for late
  screenshots. Keep the timing window and QA verdicts unchanged.

- Retain the visible canvas comparison for diagnosis when hiding the canvas
  leaves a flat reference. Keep that slice unmeasurable. Show the weakest
  screen beside its DOM and reference repeat scores. Require the visual
  average to hold after discounting overlap at the page end.

- Show a separate VISUAL grade for settled screens at each width. A pass needs
  verified source inputs, complete coverage, at least two screens, mean SSIM
  of 0.99 or higher and no screen below 0.95. Keep the official QA and
  completion results unchanged.
- Report an unknown video time when a canvas in view receives a video outside
  the held players. This includes detached WebGL video textures. The held
  diagnostic keeps the pixel scores and leaves the QA verdict alone.
- Flag scroll positions where two repeats of the same URL land on opposite
  sides of the threshold. A single calibration capture can miss variation.
  Keep both SSIM scores and the original verdict.
- Measure hover on a label that clips or slides itself away, if its link or
  button stays hovered at the same point. Record the browser's colour scheme in
  Fast QA and mention a dark one in `repair-plan`. Open both pages again after
  the page checks, so a scene that depends on its scroll history is captured in
  the same state on both. Show the score of the composited layer when only that
  layer fails. Drop a section name that scrolling put in the address before a
  text capture. Scroll the text capture to the end of pages up to about
  58,000 px, once the first copy has stopped appearing, and list the words that
  differ. Give `held` more time for a long intro. When scroll ranges differ by
  a few pixels, the trajectory report names that first. Name the address that was
  read when a text capture ends on another page. When a preloader locks
  scrolling, `find-motion` suggests a longer `--lead-ms`.
- Pair the copies of a repeated text, as in a marquee, when both pages lay them out
  alike, and pair a live clock with the clone's clock. `reveal-trigger` used to leave
  each of them unresolved. Judge a block whose words appear on scroll by those
  words, not by a heading in it that never hides. That was a false failure.
- Accept random letters while a text is scrambled in or out, if both pages settle
  on the same text. `held` calls four identical pictures identical even when a
  playing film could not be moved to a set time.
- Stop hover and click recordings after two targets in a row for which the
  recording encoder fell behind or frames kept missing (three for clicks, which are
  not retried), and name `held` instead. Each further target used to take minutes
  and end the same way.
- When a scroll position differs, `transition-trajectory-compare.sh` visits the
  reference again. A page that tilts cards at random or runs a marquee differs from
  itself there, so the position is reported as unmeasurable, never as a pass, and
  the dense scroll comparison still runs. It used to be skipped.
- When a page shows a second copy of a layer that stays for good, such as a fixed
  logo, stop waiting for the first one to leave once the intro is over. Fast QA
  ended with `intro readiness not established` and measured nothing.
- Hide a canvas beside a hover target while its hover is recorded. The crop has a
  margin, and a running canvas in it differed on every visit, so an equal button
  failed. A canvas that the target touches is still compared.
- `held` says when a pressed link left the page, and why it refuses a negative
  `--wheel` distance.
- `held` holds a film that an earlier row already left at the set time, and an
  unfinished picture that is fully transparent no longer blocks a row.
- Reveal pairing tells a wrapper from its child with the same text when the clone
  has another root element.
- The QA verdict line names the checks that did not pass, and the repair plan says
  which classification the scroll recorder needs before it starts.
- A motion plan stays valid when QA gets the address that redirects to the recorded
  one, an unmeasurable scroll recording is no longer reported as a failure, and
  `held` says when a selector matches several elements.
- The text check accepts a terminal that prints lines, clears and starts again when
  both pages were seen doing so, even if one of them ended between two rounds.
- The keyframe check reads a stylesheet from another origin when its server lets
  anyone fetch it. A CDN stylesheet used to keep the row unmeasurable.
- Recorders say which target they record. After the verdict they delete clips cut
  from a kept recording, and the intro keeps only failing frames and a sample. One
  target could take 300 MB.
- Name a hover target by the words a visitor can read. A `<style>` inside a
  button used to be part of its name, so a clone that keeps that style in its
  stylesheet got `no matching hover target identity`.
- `find-motion` leaves out an element that has no area and paints nothing, such as
  a fixed wrapper of `<style>` elements. It used to follow the scroll and make
  every comparison `not-measured` when the copy left it out.
- `find-motion` and `native-trace` record which renderer draws WebGL, and
  `native-trace` warns when it is software. A page that checks for a graphics card
  then shows a fallback, and a selector for its 3D canvas matched nothing without
  saying why.
- Pair stacked canvases with the reference when it stacks them too: the same
  number, the same known kinds in the same order, each in the same place. Fast QA
  used to reject every stack as ambiguous, so a faithful copy of one could never
  pass. Any difference still fails, and motion and palette are still compared.
  `stackPairing` records the pair or why there is none.
- Pin a video that gets its source after the scroll recorder froze the page. Its
  `autoplay` attribute started it again, and the two sides showed different frames.
- The CSS preservation guide warns that a build's CSS minifier can change which
  captured rule wins, and that `body >` selectors need direct children of the body.
- Match a repeated reveal text when the same tag stands at the same full DOM path
  with the same position and size on both pages, and only once on each. Two
  products that share a heading used to leave every such row unmeasured. Any
  difference keeps the row unresolved.
- Tell a loader from its namesakes by the note that recon now keeps. Without that
  note a selector shared by several elements still decides nothing.
- Report `NO_TARGETS` when recon identified no WebGL or WebGPU surfaces.
  Preserve the composite gate and expose how many entries it did not check.
- Compare final QA eligibility changes backed by reference variability.
  Reject unexplained vetoes and changes to diagnostic or replay scope.
- Compare reviewed routes, widths and scroll offsets with `state-check`.
  Repeat both builds and the source, flag unavailable pages and retain
  regressions separately from repairs. Surface readiness risks in `repair-plan`.
- Record hover responses outside the target, nested and transformed scroll
  drivers, reversals and GPU timing uncertainty. Extra hover input is opt-in
  and restricted to iteration reports. Compare saved QA across sites with
  `scripts/verify/clone-qa-matrix.py`. Keep all of these diagnostics outside grading.
- Draft motion targets from reference observations. Recheck enclosing controls
  for hover, sample aligned snap positions separately and expose missing
  recordings in `repair-plan`. Diagnose changing text and GPU sequences.
- Add `held --moving-at` and `--scroll-container` for intermediate frames and
  nested scrollers. Record video frame times and verify pointer delivery.
  Compare repeated official reports with `scripts/verify/clone-qa-benchmark.py`.
  Diagnostic samples never count toward acceptance.
- Trace trusted wheel and hover inputs with `native-trace`. Compare intermediate
  geometry, speed and unmasked frames with two source visits. Suggest reviewed
  inputs and matching source lines in `repair-plan`. Verify hover owners, native
  scroll limits and post-seek frame callbacks. Flag out-of-range measurements
  even when the two benchmark baselines differ.

- Add `ui-clone find-motion`, which needs no selector. It holds the page's
  clock, performs one load, click or scroll and reads the box, opacity, colours and
  `clip-path` of every element in view at each step. It also records where each
  page is scrolled to, and reports pages at different places before any element.
  A whole sequence that only starts earlier or later after a load is reported
  as a start that was not measured, not as different motion. `--browser firefox` and
  `--browser webkit` run it in Playwright's build of those engines. It lists the elements that move by
  themselves, leaves out children that a moving parent carries, and gives the
  interval of each stagger. With `--copy` it pairs each element with the
  copy's, compares them at the same times and names a different easing, a
  delay (`lagMs`), a stagger with another interval and an element that moves
  in one page only. `--strip` saves the movement as one picture. Each page is
  read twice, and what differs between the two visits is listed and left out.
  The result is diagnostic and changes no completion verdict.

- In `auto-diagnose`, compare what each page paints on top at points spread over
  the whole failed slice, and name the element that covers the reference
  content first. It read only the reference page and only the top rows before, so
  a hero that stayed pinned over the next section was reported as a font.
  `repair-plan` lists every failing slice of a width in `failingSlices`, not
  only the worst. Both are diagnostic and change no verdict.

- After a page snaps away from a requested scroll offset, sample every remaining
  position the two pages both reach, not only four, and list those below the
  limits. The width stays unmeasurable and official slices are unchanged.

- Compare repeated words that GSAP `SplitText` wraps in `<div>` elements. Each
  word is paired with the same occurrence in the clone's identical paragraph and
  keeps its own verdict. Unequal counts and ambiguous paragraphs stay unresolved.

- Report page-wide `gsap.defaults` values in the bundle extraction, with the
  number of tweens that name no duration or ease of their own. A copy that
  missed them ran those tweens at the library's 0.5 s.

- Let `readHeld` run a callback after each read while the page stands still.

- Intro readiness no longer waits for a recorded overlay whose selector names
  several elements now. Autoplaying full-screen slides that share one class
  kept a real page, the original included, from ever being ready, so QA gave
  no scores. Such rows are listed under `sharedSelectorMatches`.

- In the `held` diagnosis, wait only for images that the browser itself counts
  as on screen, and name an image that is late. A lazy image clipped by an
  ancestor is never fetched, and it made every row of a real page `not-held`.

- Lint the JavaScript with oxlint in the local CI, with only the rules for code
  that is certainly wrong, plus an undefined name and an import that the other
  file does not export. Remove the unused imports and variables it found.

- Name every GitHub action by its commit, give the CI read-only access, keep
  the checkout token off disk, and check the workflow files with actionlint
  and zizmor in CI. Add `.gitattributes` so that text files keep LF endings.

- Test the npm archive itself: unpack it and run each Node command from
  outside the checkout, so a script missing from the `files` list fails here.

- Give each selector one place in `motion-targets.draft.json`. An element seen
  by several sources took several places, so on one page 64 leads named 31
  elements and left 111 groups out. Capture a sticky canvas while the box it
  sticks inside is on screen, not at the top of its section. Read a `box-shadow` keyframe
  the same with or without its zero blur and spread. When only the time shown by
  a clock differs, the text check says so and still fails. Scroll the reveal
  check to the document end, which the cap of 12 steps left out on a tall page.
  In `find-motion`, leave a `<style>` or `<script>` kept inside an element out of
  its text, and pair a clock that shows another time. Before each capture of the
  scroll trajectory, wait until both pages stay at one place. A page that snaps
  was read on its way to the stop. Begin the scroll positions 8 seconds after
  the page opens, or after the measured intro when that is longer. A local copy
  loads sooner and was read inside its intro.
- Run `held` on Python 3.11 again. One line needed 3.12, so the command did
  not start in the hook environment. `.python-version` now makes local runs
  and CI test the oldest supported Python.
- Load the pinned `playwright-core` in `held` from the shared motion runtime,
  as the other recorders do. It failed on every install without a
  `node_modules` folder in the checkout.
- Stop waiting for a browser that does not close within 10 s in `held`, and
  keep the finished pictures. A capture that runs out of time now says how
  far it came.
- Move the pointer to the visible part of a `held --hover` target. A target
  outside the window is reported as not held. It used to count as a match.
- Compare a slice normally when both pages took the source off a looping
  video. One page doing so, or a video that failed to load, stays
  unmeasurable.
- Name a full-viewport loader in the teardown when it left after the overlay
  probe had stopped, instead of saying that none was seen.
- End the text sweep of `qa` where the page can scroll. A body pulled up by a
  negative margin is taller than that, so the sweep never finished and the
  text check stayed unmeasurable on both pages.
- Accept a text state that `qa` caught once in the middle of a slide change,
  when the samples before and after it show every one of its texts.
- Say in the `qa` report why script-driven videos could not be shown at one
  time, such as durations of 5.143 s and 5.009 s.
- Tell the agent in the stop message to deliver as `INCOMPLETE` when motion
  recordings were not run and the user did not ask for them. The message
  used to demand recordings that the skill says to run only on request.
- Record `finalUrl` in `recon.json` when the site redirects to another host.
- Say in the `held` output that a held clock can change load order, so
  positions come from ordinary visits.
- Keep Python bytecode out of the plugin folder in the documented setup.
- Judge a `held --hover` moment also on the hovered target with a small
  margin. A button that had lost its tilt used to match, because the rest
  of the window was equal.
- Follow a page that reloads after `held --click`, as consent buttons often
  do. The command used to stop with an error and lose the finished visits.
- List the controls of a consent panel in the entry survey whatever their
  language, and say when no decline option was recognized by its label.
- Name the files behind an `unknown` DOM strategy in the `qa` report.
- Do not wait for the slides of a carousel as if they were a loader. Slides
  hidden in one step, while a like slide stayed, used to stop `qa` before it
  graded anything, even with the reference on both sides.
- Do not count half-revealed words as other text in `qa`. A fragment is
  accepted only when the next sample shows a longer text at the same place
  that starts with it.
- Find the decline button of a consent notice when an icon-font glyph stands
  before its label, and canvases inside open shadow roots.
- Record the plain `div` blocks of a page as sections in `recon` when the named
  sections cover less than half of it. Pages from builders such as Webflow used
  to get one section and a coverage called complete. Sections that share their
  classes now each get a selector of their own.
- Link Webflow events to their actions when the minified configuration holds
  `!0`, `!1` or hexadecimal numbers, and say so when one could not be read.
- Do not count a clock with a blinking colon, or the random letters of a
  scramble effect that both pages show, as other text in `qa`.
- Read the Lenis options of a minified call such as `new x.default({...})`.
- Label a prerendered build `components` in `qa` when authored JSX accounts for
  its words. It was `unknown` before.
- Set the engine root from the loaded skill first, so that a session cannot pick
  another copy on the same computer.
- Go on scoring in `qa` when a page takes over the scroll and both pages come to
  rest at the same place further down. The report names that place. A scroll
  that does not move the page still stops the check.
- Call a slice `unmeasurable` in the completion list, not `failed`, when the
  reference does not match itself, and name `held --same-random` there.
- Recognize `Decline all` and like labels in the entry survey, and give consent
  buttons a selector from their `data-` attributes.
- Say `identical` in `held` when no pixel differs, and list its exit codes in
  `--help`.
- Tell how to add inline scripts to the bundle list, and stop naming an agent
  and a step that no longer exist.
- Read `)`, `;` and `|` in a command as the shell does, so the hooks no longer
  create a folder named `tmp/diag)`.
- Warn in the CSS preservation guide that Vite's CSS minifier can drop
  `rotate`, `scale` and `translate`, and say that a build without requested
  recordings is delivered as `INCOMPLETE`.
- Compare text that GSAP SplitText cuts into inline `div` letters by
  paragraph in `reveal-trigger`. Only `span` letters were grouped, so 423 of
  426 targets on esrbespoke.au stayed unmeasured. A visible word wrapper no
  longer makes its hidden letters count as shown.
- Report a steady difference below the QA limits as `clone-small` in `held`,
  with exit code 3. It was called `conditions`, which blamed the moment of
  the picture for a defect of the clone.
- Add `held --press SELECTOR`. It compares both pages 100, 300 and 1000 ms
  after a real click, and a second press can close what the first opened.
- Name the page and both frame times when only one film fails to reach a
  frame. A scroll check without a picture now gives the reason of the slice.
- Tell the builder to install the exact library version that recon reports.
- Do not wait for a layer that recon saw stay when it shares a class with a
  loader that left. Webflow puts `w-embed` on both, so `qa` stopped before
  the first picture on productionportugal.com, on the reference too.
- Accept a label that one sample caught cut by the window edge, and list the
  text that only one page showed when the scroll texts differ.
- Leave parts of a custom cursor out of the hover targets. They lie in a
  fixed layer that the pointer passes through.
- Ignore a lazy film without an address in `held`. It made every row
  `not-held` and blamed the server or the browser.
- List a tall `footer` among the recon sections.
- Find films inside the open shadow root of a player element such as
  `<mux-video>` in `qa` and `held`. The entry survey no longer asks to review
  such a player, and names the element when it asks.
- Check a page for random content when one slice has no picture. That single
  slice ended the check, so vivmgmt.com, which draws a new gallery on each
  visit, was reported as plain failures.
- Notice in recon that the first screen shows other images on another load,
  even when the colors stay alike. The teardown and the QA report then point
  to `held --same-random`.
- Stop suggesting `--same-random` in `held` when it is already on.
- Wait up to 5 s for an entry gate to leave before `qa` checks what lies
  behind it, and for its button to appear in the text check. A gate that
  fades for two seconds failed at random, also when a site was compared
  with itself.
- Score a screen where the page snaps or takes over the scroll, when both pages
  come to rest at the same place further down. `qa` stopped at the first such
  place before. A clone that rests elsewhere is still unmeasurable from there.

- Run the scroll entry, click binding and motion receipt steps with Python 3.11 when
  `python3` is older. Under the 3.9 of macOS they crashed, and the report blamed
  incomplete scroll evidence.
- Hold autoplaying loops while a screen is compared, as script-played ones already
  were. A page that restarts its paused films every few seconds left those
  screens unmeasurable.

- Say that the clone lacks a snap or scroll takeover when only the
  reference moved on from a scroll offset. The report blamed the driver.
- Warn in recon and the teardown when most pictures and films did not load.
  `qa` calls pictures that neither page received unmeasurable, not a pass.
- Offer a selector from `aria-label` for controls in the entry survey.
- Photograph a moving canvas on both pages at the same time. The clone came
  about 3 s later, after its entrance had ended, and failed on
  grail-app.com for that alone.
- Measure a fixed canvas that mounts on scroll where it draws most, not
  where a section covers it.
- Skip the hover check for a decorative canvas that the pointer passes
  through, unless a `:hover` rule around it styles it.
- Add `held --wheel` for a page that scrolls by its own code, and call an
  offset that no visit reached `not-held`. On santionispirits.com the first
  screen was compared and labelled 1360.
- Warn in recon when sections lie far below the end of the document.
- Accept a reviewed `--entry-selector` that is not a `<button>`: an element
  with a button role or a pointer cursor, also a clear one over a canvas.
  The entry survey lists such choices of an age gate for review.
- Find a canvas by a parent alias when it also has classes of its own.
- Start `qa` on a page that keeps its loader element for good. The layer
  counts as over when recon saw it outlast the last cover, and it is clear,
  lets the pointer through and covers nothing. mecha-xyz.webflow.io could
  not be measured at all.
- Measure a small canvas again until it stops growing before recon drops it.
  A scrub that lagged behind the scroll hid the WebGL model of that site.
- Fill the title, tags, child counts and text of the teardown.
- Compare the text around a running clock in `qa`. Both pages must show a
  clock that keeps time and tells the same time. A stopped clock, a wrong
  time zone or a counter still fails.
- Scroll `qa` to where a sticky canvas draws most when it starts below the
  top of its section. It used to be measured where it was not on screen. A
  canvas that never draws there stays unmeasurable.
- Report `clone-part` in `held` when the window as a whole is within the QA
  limits but a part visibly differs. Two missing heading lines used to be
  called `clone-small`, as was a difference of a few edge pixels.
- Tell a loader from other elements with the same class in `qa`. Recon notes
  what still answers to the loader's selector once it has left. On
  deltacafes.com the loader is a `.bg`, and so is every button background,
  so neither page ever counted as ready.
- Say in `held` when the same part of the window differs in three rows or
  more, as a consent bar does, and when a film was never loaded.
- Recognize a decline button in more European languages in the entry survey.

- Photograph a failed slice again with both page clocks held in `qa` when its
  receipts show another image or film state on the two pages, and say whether
  the pages match at that moment. This is a diagnosis. The slice still fails,
  because a static picture of one slide matches at one moment too.

- Accept a text that `qa` caught twice in one sample while a slide handed
  over to the next, and two carousels that turned in another order for one
  sample.

- Accept a count-up in `qa` that was read at other numbers on the two pages
  when it starts and ends at the same numbers, begins at about the same time,
  takes about as long and rests only where the other page rests. A page read
  every half second is too coarse to tell a stepped count from a smooth one.

- Find the Python environment of shell checks when `HOME` is not set.

- Treat an element with `visibility: visible` as visible inside a parent with
  `visibility: hidden`. Its hover was `unmeasurable` before.

- Say when `agent-browser` is too old to record at 60 fps (before 0.45.0), in
  the session setup, `doctor` and after the first recording. The click and hover recorders
  used to record every target before each one ended as unmeasurable.
- Accept a recording whose repeated frames all fall while the page rests.
  `agent-browser` 0.45 sends a frame only when the page paints, so every
  recording with a still moment was unmeasurable. Frames missing during motion
  are still refused.
- Compare a click or hover recording faster: read the free disk space once for
  many frames when there is plenty.
- `find-motion` and `check-motion` use the browser library that the installer
  keeps in the shared cache, so an installed plugin needs nothing extra.
- Point at the right element for a `:hover` inside `:is()`, `:where()` or
  `:has()`, and for a rule such as `a:active, a:hover`.
- Find the loader history when Fast QA checks a live canvas. A loader that stays
  in the page made the check fail, even for the original site.
- `held` names the hover owner field that differs. Clearing an element with an
  empty `innerHTML` no longer makes the DOM strategy unknown.

- Say "targeted iteration only" in the `qa` report only for a narrowed run.

- Read a clock that has one element for each number as one clock in `qa`.

- Name a decline option that is a link in the entry survey message, and say
  in the stop message to wait for a `qa` run that is in progress.

## [0.9.2] - 2026-12-25

- Rewrite the README in four languages around what a new visitor needs first,
  with a film of a demo page next to its rebuild. Requirements moved to the
  install guide and the project comparison to the FAQ.

- Ignore space around commas when `keyframes-diff` compares two values. A
  browser keeps the text of a value with `var()` as written, so a minified
  `var(--x),70vh` failed against `var(--x), 70vh`. Strings, unquoted urls and
  custom properties are still compared exactly.

- Print a read schedule for a stated width with `fit-motion --max-gap-ms`
  before any check read. Its times sit on the declared clock tick, more
  than a tick and a half from both training times, and rotate from gap to
  gap, so a time read on a 1 ms clock is found again and never refused. The
  plan names the width its reads reach, also after a seconds round trip,
  the gaps it leaves unread and a missing `resolutionMs`. Report beside the
  verdict in `readCoverage` how finely the time was read, and name a
  seconds round-trip excess apart from a read that is really missing. Name
  a read behind a clock refusal. The verdict and exit code are unchanged.

- Test the motion library in Matchakit and only the skill's own commands
  here. A hash check still fails when a vendored file is edited.

- Describe the check of a paused animation step by step in the motion-fit
  README, from the read spacing to the fields that decide and what to do
  after a failed check. Halve the training step while the rows do not
  predict each other within the budget, down to half the width. A test runs
  the documented commands.

- Add `check-motion.mjs`: one command that sorts the motion of a page element,
  reads it, finds a curve and tests it on planned reads. It answers `match`,
  `mismatch` or `not-measured` with a reason, and can compare a copy. Every
  value read counts toward the answer.
- Wait until 15 s of navigation time in ordinary recon, so that late consent
  panels and delayed entries are surveyed.
- Require Node.js 22 when `install.sh` installs agent-browser.
- Ask for a review, without failing recon, when a page is too large for the
  entry survey to scan whole.
- Do not pass a canvas that never changes against a reference that changes only
  slightly. The row is now incomplete.
- Wait for the measured intro before the hover check decides that a target is
  hidden.
- Label components as captured markup when their opening comment declares it.
- Add `python -m ui_clone.fast held`: it visits both pages twice with the clock
  and films held and tells whether a failed slice comes from the clone or from
  conditions that were not equal. It names the difference that stays within the
  QA limits, and `--same-random` gives both pages the same random numbers. It
  changes no score or verdict.
- Show `check-motion`, an excerpt of a QA report and three common questions in
  the README, and state that installation needs Node.js 22.
- Keep a hover transition's timing when the browser draws a frame late. QA
  could lose it and fail a correct clone.
- Look again, for up to 2 s, when only one page has shown a reveal. One look
  0.35 s after a scroll failed correct clones as "never reveals" on a slow
  computer. An element that stays hidden still fails.
- Compare reveals on pages with up to 1,919 hidden elements instead of 479. One
  long page went from no reveal measured to 174 matched pairs.
- Document `check-motion` in the CLI guide.
- Start the held page clock at 1 ms instead of 0. Webflow interactions take a
  start time of 0 for one that is not set, so their opening animation never moved
  and `held` blamed the clone. Say when a browser cannot play a film.
- Let the held page clock wait until observers and the work they start are done,
  so that a script that starts when its element comes into view starts in the
  same frame on every visit.
- Do not list an unmeasurable slice as failed as well.
- Cut the motion-fit guide from about 21,000 to 600 words. The sections moved
  unchanged to `motion-fit/guide/`, and links name the new files.

- Add `classifyMotion` and a guide that sort a motion before it is copied:
  time-based, dependent on frames, varying between visits or not moving. The
  guide names the measurement for each kind and what its result cannot claim.

- Accept `--pixel-step` with `--motion` for positions that the browser cut to
  a unit, such as 1/64 px for layout lengths in Chromium. Of 126 generated
  easings cut that way, 126 instead of 81 return their `cubic-bezier`. The
  error budget and every output without the flag stay as they were.

- Add `skills/visual-debug/scripts/page-clock.mjs`. It holds a page's
  animation frames, timers, clocks, CSS and Web Animations and moves them to
  chosen times, so that motion drawn by a script can be read like a paused
  animation. On 100 generated animations 98 clean ones passed their check,
  against 43 from recordings at 60 Hz. Motion that depends on the frame rate
  shows as a difference between two visits. Diagnostic only.

- Accept `--max-gap-ms` beside `--holdout` for rows recorded while an
  animation ran. A match becomes `partial` where no row was recorded for
  longer than the stated time, and `holdout.gaps` says where. A recording
  that had lost frames could hide a whole movement and still pass. Describe
  in the motion-fit README how to split and check such a recording. Without
  the flag nothing changes.

- Say in a motion-fit refusal which rows it is about, the training rows or
  those of `--holdout`, and name a time to look for: one out of order, one
  planned without a row, one read but not planned, one outside the window
  or one in both files. Start a JSON error with the name of the file. The
  refusals, their exit codes and the start of every other message are
  unchanged.

- Suggest new readings for interpolation errors and sparse coverage.
  Keep validation data separate. Check the declared input event and
  distinguish fractional frame schedules from actual sampling gaps.

- Share the Matchakit timing comparator with standalone visual-debug.
  Report motion between scheduled targets, including opposite excursions
  with identical endpoints and distance. Show both recorded and interpolated
  timestamps at the largest discrepancy without changing SSIM or acceptance.

- Compare fixed motion targets, random exit order and grain statistics
  across independent visits. Keep missing observations and raw SSIM
  separate. Preserve stagger order through overlapping cycles and withhold
  phase timers across unobserved loading intervals.

- Trace ordered Canvas 2D gradient stops and check fractional clears on
  opt-in diagnostic visits. Add authored clock, daily theme and grain
  helpers. Report video checkpoints separately from startup delays and
  require a continuous frame history through the first advancing frame
  before reporting startup latency.

- Recheck the reviewed entry in the same browser task as the scheduled
  scroll, closing the gap where an overlay could return between commands.

- Preserve muted click-to-play video loading behavior and distinguish
  the input clock from playback events and advancing frames. Restore a
  stable root theme and reviewed section activation from repeated entry
  observations, including a no-click control.

- Rebuild vertical wheel damping and sampled easing from repeated live
  controller observations. Generate user-triggered panel exits from two
  reviewed reference visits and a no-click control. Follow muted hero
  playback when revealing video behind an observed cover. Keep destination
  access and motion verification independent.

- Check for a shared capture interval across both original visits and
  the clone. Record scroll, document and trusted entry-click clocks
  separately. Preserve raw pixels when their timing is inconclusive.
- Detect centered consent controls and entry screens inside locked app
  shells. A solid-color screenshot cannot verify a visible entry button.

- Separate cover SSIM from body measurements. Require verified access to
  the same content landmark on layouts with a blocking entry. Count
  unmeasurable screenshots as missing even when they retain raw scores.

- Survey first-visit controls and late overlays before reloads or scroll.
  Route entry choices for review, preserve hero motion and diagnose real
  target access. Reject covered clicks before and after pointer movement.

- Pin the shared JavaScript and TypeScript declarations for motion fitting
  and capture diagnostics to reviewed Matchakit snapshots. Check both modules
  before syncing and preserve the standalone skill CLIs and offline installs.
- Check CSS animation receipts against both sides of every input-clock
  screenshot. Keep missing records unresolved and show verified animation
  counts per visit separately from native wheel evidence.
- Diagnose movement between the frame callback and a second read at
  the same virtual time and scroll position. Replay projected offsets
  against observed event order and inspect effect clocks in milliseconds
  or percentages. Keep the original callback score.
- Compare every pair of repeated wheel visits on a common clock. Report
  combined scroll and geometry results, incompatible frames, per-distance
  coverage and initial layout drift. Isolate lost or recycled subjects
  while retaining observations of the remaining roles. Verify a single
  scroll direction against every training and confirmation frame when a
  target is offscreen on return.
- Compare planned wheel layers from the pre-input box through every scheduled
  update. Report missing subjects, clock failures, scroll, layout and additional
  motion separately. Rebind on return and record changed identity fields.
- Support reversible geometry after a separate validation visit. Flag callback
  sensitivity and conflicting offsets. Add an opt-in inertia fit for repeated
  fixed-cadence runs with return history. These are diagnostic projections.

- Identify display and wall clocks before wheel input. Retain both frames
  of a corroborated sub-millisecond pair and report the repeated tick.
  Keep uncertain clocks unresolved. Bound controller readiness reads and distinguish
  destination rounding from comments and unrelated assignments.
- Replay source-verified scroll thresholds, overlapping tweens, numeric
  scrubs and reversal history. Keep controller, layer and combined results separate.
- Use Node 22 for jobs installing the browser dependency. Keep Node 20
  coverage for the base test job. Run Node regressions in bounded batches
  with limited concurrency under pytest.

### Evidence checks

- Forward termination received during process startup once the capture
  wrapper owns the child. Keep repeated signals from interrupting cleanup.

- Separate the browser clock, scroll controller and moving layer geometry.
  Add opt-in Chromium diagnostics for supported document scrollers and
  independent wheel and layer projections. Reject stale settings and clean
  up cancelled observations. These diagnostics cannot establish clone parity.

- Preserve the output budget or deadline error when a scroll action exits
  during cleanup. Surface permission failures for a running action.

- Preserve complete readings from interrupted input probes for diagnosis.
  Reject overlapping inputs of the armed type and keep incomplete runs
  out of motion comparisons.

- Record trusted pointer and wheel input separately from display ticks and
  layout reads. Predict fixed-update or time-based decay from the source
  rule and validate held-out frame positions separately from wall time.
- Plan fresh reads at missing source keyframes or unstable intervals without changing a stored fit. Recheck source validation errors, folds and prediction counts in saved reports. Unresolved source positions keep explanations unverified.
- Record drag state and visible layer geometry from pointer press through release and settling. Keep incomplete observations out of the comparator.
- Compare discrete state changes across two reference visits and the implementation, preserving transition windows and missing coverage.
- Recompute the document height check at completion and reject unsupported saved transform components and malformed sample indices.
- Preserve CSS image uncertainty on visible targets, descendants and generated content without extra network requests.
- Reject mixed subjects in direct curve fitting. Add optional `fit-motion --explain` and a diagnostic monotone interpolation helper.
- Support standalone diagnostic help and report broken module links before dispatch.

### Standalone skills

- Fail the local Tessl pack check on links that disappear in a single-skill run and keep the audit report for diagnosis.
- Run the private `motion-fit` and `capture-ready` 0.0.1 modules directly
  from visual-debug and ui-capture with Node 20+. No registry access is needed.
- Route a saved track or screenshot window with `diagnose`. Check matching
  local modules with `doctor` before invoking a full installation. Preserve
  missing helpers, inconclusive clocks and unverified fits in the result.

### Capture and verification

- Schedule a separate scroll sweep with `--cadence-ms auto`. Fix the input
  interval before navigation and report how many steps met their document
  deadlines across both reference visits and the implementation. Keep every
  missed step, including a late entry or approach.
- Measure time from the scroll command and bind a nested scroll root on the
  first input. Distinguish changing reference content from an implementation
  mismatch when comparing the identities of elements across scroll steps.
- Compare declared hover properties such as height, font size and SVG fill.
  Report missing transition endpoints and gaps in video reference tracks
  as unresolved.
- Distinguish a late scroll sample from a slow screenshot. Record host
  timings separately from the page clock, bound Chromium screenshot
  requests and release the font timer when readiness resolves.
- Capture the visible document area at each scroll position when Chromium's
  window is wider than the requested viewport. Include the layout read in
  the screenshot deadline and retain any invalid frame as incomplete.
- Attach [capture diagnostics](skills/ui-capture/scripts/capture-ready/README.md)
  to failed input recordings. Report clipped targets, entering slides,
  missing video frames and SVG animation coverage gaps without retrying
  or changing the original verdict. The private capture package includes an
  optional [Playwright attachment](skills/ui-capture/scripts/capture-ready/examples/after-failure.mjs)
  for unexpected test failures.

### Experimental motion fitting

- Run [`ui-clone fit-motion`](skills/visual-debug/scripts/motion-fit/README.md) on saved
  positions or a video report. Estimate easing, springs, delays, reversals,
  holds and steps. Replay a suggestion with CSS, Motion or GSAP.
- Check independent samples with `--holdout` and enforce a recorded sampling
  plan with `--schedule`. Retain missing folds, timing uncertainty and errors
  inside jump intervals. A suggested replay cannot establish clone fidelity.
- Supply an optional `subjectKey` to reject a switch between carousel items
  during a fit, a holdout or a seekable measurement.
- Use `inspectPlaybackClocks` to compare the same live positions with a fixed
  replay on both the input clock and the animation playhead. Report missing
  observations and partial overlap separately.
- Supply measured keyframes or a separate source clock. Keep requested times,
  native readings and estimated positions distinct. For seekable recordings,
  use spare reads to check short returns and changes between frames.
- Compare synchronized traces, inspect the largest error and run independent
  recordings in order with `--batch 1` or in parallel with `--batch 2` to
  `--batch 4`. Both JavaScript packages remain private.

### Maintenance

- Install uv for lockfile verification and use a Python environment with pip
  for Snyk. Keep security findings and unexpected scan errors blocking.
- Handle empty environment arguments on older Bash versions. Start the
  callback-order fixture on the first wheel input to isolate page startup.
- Run browser checks for capture failures, motion probes and hover
  transitions after CI installs the browser dependencies.
- Test both Matchakit packages from locally packed archives.

### Added

- Install with one command: `npx skills add voidmatcha/ui-clone-skills`. A skill
  that finds no plugin or checkout now runs the engine of its own release through
  `npx --yes ui-clone-cli@0.9.2`. `ui-clone doctor` names missing system programs
  with an install command for each.
- Add `ui-clone check-motion` and `ui-clone root`.
- Finish a clone with one short pass: `held`, then `qa`. Motion recordings run only on
  request and are otherwise reported as not checked. The instructions no longer lead an
  agent to retry unmeasurable rows or wait for a quieter computer.
- Compare load animation and hover with `held --intro` and `held --hover`. Both pages are
  photographed at equal times on one clock, so a busy computer does not matter. `held --moving` also compares 200 ms after
  every scroll, which finds a reveal whose delay or speed is wrong.
- Hold films that the page starts again as soon as they are paused, so `held` can answer on pages
  with many films.
- Add `bundle-extraction.sh <dir> --list`, which prints each distinct animation call in downloaded bundles
  on one line. The clone skill now starts there instead of reading whole minified chunks.
- Compare `held` rows in parallel. The results are the same.
- Prepare and photograph both pages at the same time in QA, report progress on stderr and keep measured rows
  in `slices/<width>/progress.json` when a run is stopped. A stopped run still has no verdict.
- Put the pointer at the same place on both pages before QA photographs them. Hover checks could leave layers
  that follow the pointer at different positions, which failed a matching clone.
- Treat one hover color written as `lab()` on one page and `oklab()` on the other as equal. Colors more than
  half an 8-bit step apart still differ.
- Hold films that a script plays at one time on both pages before QA photographs a slice.
  Films without an equal partner are compared as before, and the limits did not change.
- Follow a page that grows while QA scrolls it. The new height sets the reachable offsets, and
  the new end is compared too. One late offset no longer makes every slice unmeasurable.

### Removed

- Remove 40 scripts that no command, guide or other script used, with their tests.
- Remove support for old installations: the installer no longer cleans up global
  Codex hooks, linked skills, retired agents or marketplace paths written by
  earlier releases. Uninstall those with the release that created them.
- Remove `merge` and `remove` from the hook manager. Use `ui-clone hooks enable`
  and `disable` inside a project.

## [0.9.1] - 2026-12-20

- Fix the downloaded installer so a temporary script finds or clones the
  complete checkout. Preserve local changes and remove only the six retired
  Codex agent links that still point to missing files in that checkout.
- Load the shared Playwright runtime when recording scroll observations from
  installed plugins. Honor an explicit browser path, fall back to Chrome and
  handle symlinked script paths.
- Check ordered visible text in Fast QA, including nested links, lazy content
  and phase changes. Keep per-width evidence and a focused repair command.
  A changed heading or prefix can fail even when pixel thresholds pass.
- Run the full browser integration suite in CI, including the eight rendered
  text regressions. Schedule delayed test content by elapsed time from scroll
  input so varying frame rates do not change the intended delay.
- Update Pillow to 13.0.0. Audit the locked Python and npm dependencies, run
  Socket on an actual install and report missing Snyk coverage separately.

## [0.9.0] - 2026-12-19

### Release highlights

- Install any one public skill with its own capture, motion or diagnosis
  guidance. A copied skill can use existing tools for bounded work. Recon,
  shared extraction scripts and final QA require the complete runtime.
  The test suite checks each skill's local links and section anchors in isolation.
- Reproduce the [motion controls](docs/motion-pilot.md) from the README.
  Compare [referral traffic](docs/referral-measurement.md) across two published
  versions, with missing traffic kept separate from observed counts.
- Capture named states, diagnose saved measurements or inspect one interaction
  without starting a whole-site scan. Record entry and return on the same
  clock. Full clone completion still requires scoped QA.
- Find supporting guides under each skill's `references/` directory. Update
  bookmarks to the new paths when upgrading.

- Keep the default clone path under 2,500 words. The reading audit counts
  linked guides under `docs/` and distinguishes required from optional reading.
  [Choose a motion guide by symptom](docs/motion.md).
- Inspect loader exit and content visibility after the reveal class changes.
  The scroll report flags nearly solid clone frames when both original visits
  show more detail. The diagnostic leaves raw scores and acceptance unchanged.
- Keep the three public skills. The [measured workflow](README_detail/install.md#upgrading-to-090)
  replaces the retired strict pipeline and gate commands. Existing motion
  guide links still resolve. Captured markup remains distinct from a
  component rebuild.

### Implementation and measurement

- Flush the initial browser surface before recording hero frames at small
  viewports. Preserve all recorded frames and check their dimensions.
- Inspect [small-area activity](docs/motion-timing.md#inspect-small-area-motion)
  in selector recordings. Diagnostic intervals leave the original alignment
  and pass criteria unchanged. Compare opacity, visibility, clipping and
  transforms for every element when rebuilding interactions.
- Rebuild measured Canvas 2D paths, glyphs, repeated tiles and verified
  image draws. Preserve dynamic WebGL float vectors and matrices, including
  the original upload range. Keep unsupported surfaces explicit.
- Recover literal ScrollTrigger tweens and nested timing as a reusable
  GSAP factory. Validate selector identity before mounting any animation.
- Preserve verified nonvisual sibling positions without retaining script
  contents. Generate isolated Tailwind v4 imports for fresh captured markup,
  repair confirmed flex shifts and keep script-split paragraphs intact
  across a second HTML parse.

- Diagnose responsive display conflicts and changes to flex sizing when a
  removed sibling changes which element matches `:first-child`. Preserve
  escaped class tokens and reject unreadable layout captures.

- Flag single-color screenshots and locate dense local differences where
  both original visits agree. Preserve raw RGB counts and timing criteria.

- Use `--scroll-root` to check an inner scroll container through approach,
  outbound and return motion. Preserve the outer window position and flag
  replaced or ambiguous containers.

- Capture more small, nested sections as scrolling inserts content.
  Keep the per-width element budget and report the first skipped target
  when a sweep runs out of elements or attempts.

- Track when a loading layer disappears and the same node returns.
  Keep the first exit and flag ambiguous matches on later visits.

- Record seekable video ranges before and after synchronization. Flag
  failed seeks outside those ranges without relaxing frame checks.

- Measure scroll timing across visits from DOMContentLoaded. Use
  `--cadence-ms` to keep later commands on schedule and report late
  screenshots even when each local scroll wait looks correct.

- Compare hero motion over common observed intervals while preserving
  missing entry evidence. Distinguish looping and paused videos during
  scroll and report held playback times separately from box visibility.

- Capture fixed scroll frames with fast lossless PNG encoding. Verify
  the start and end of each screenshot across three visits and retain
  late pixels for diagnosis. Isolate oversized text targets so a large
  container cannot erase measurements of neighboring cards.

- Catch CSS visibility and zero-opacity differences in 21-sample replay
  comparisons, including hidden ancestors. Keep the existing denominator
  and require matching capture coverage across recordings.
- Distinguish hidden, offscreen, disconnected and replaced scroll targets.
  Inspect every stop on the return path and compare box states on a fixed
  50 ms grid. Include seeded exit and return controls in a local benchmark.

- Trace open cards, artwork and return states across ordered scroll stops
  with `--return`. Keep gaps and unstable reference states visible when
  comparing the same position in both directions.
- Report where both original captures agree but the clone differs.
  Flag missing reveals, easing changes and separated first observations
  even when a scroll ends on matching pixels. Keep sampled effect counts
  separate from variable delays and explain blocked endpoints. Compare
  the first three frame callbacks for early card or menu changes. Also
  flag later element arrivals without a CSS animation.
- Record which elements an intersection observer watches, when callbacks
  run and which elements change synchronously during each callback. Save
  observations from each viewport sweep separately from page load.
- Detect merged text nodes before inline labels. Preserve verified text
  boundaries when generating JSX from component captures.
- Compare timed scroll captures with natural per-target endpoints and a
  reference revisit. Inspect animation intervals, fractional box deltas
  and remaining pixel differences offline while preserving the QA result.
- Replay explicitly reviewed entry buttons on fresh scroll probes. Bind partial
  position comparisons to the QA attempt, the page visible after entry and
  the requested settle time. Report that wait alongside position scores.
- Separate unmeasurable motion from divergence. Show recorder delivery gaps,
  offer native diagnostics on verified splash cadence failures and identify
  missing samples by clock and source in the offline viewer.
- Exclude known regressions from candidate nomination, explain selection
  and adoption separately and recheck the baseline build after fresh QA.
- Keep the three public skill IDs and clarify capture, analysis, repair and
  diagnosis in their display names, prompts and shared routing examples.
- Preserve links from packaged Tessl guides back to skill documents and
  their section anchors.
- Nominate verified builds for fresh QA with `candidate-qa`. Separate
  provisional gains from adoption and retain frame regressions.
- Compare click-to-enter covers before checking the page. Recheck the gate
  after reloads and support paired native access to grouped disclosure targets.
- Add `completion --require-experience` for pinned responsive page checks.
  Report intro, real wheel input, click, hover and source repeatability
  independently and bind wrapper results to their QA run.

- Record wheel cancellation after dispatch and measure subject displacement
  when the window stays still. Keep these diagnostics separate from native
  document scroll coverage.
- Report bounded CSS and image request timing during optional hero readiness
  observation, including detached preloads. Keep URLs private and group
  repeated requests with visit-local IDs.
- Preserve adjacent text boundaries in full scroll snapshots. Restore them
  on a matching detached parse before resolving geometry paths or measuring
  counter labels. Reject incomplete and conflicting evidence.
- Record and verify browser environment across hero-film visits. Optional
  `--timezone` and `--locale` settings reproduce the earlier capture profile.
- Keep PNG recordings contiguous after a rejected frame. Count subsequent
  deliveries during teardown and charge each admitted payload only once,
  including when its acknowledgement is pending.
- Record repeated native wheel sample indices when the browser clock returns
  the same timestamp and all measured properties agree. Conflicting samples
  and backwards clocks keep the trace unmeasurable.
- Flag late, mismatched and malformed capture windows in frame diagnosis.
  Keep the 100 ms and 190 ms samples separate even when both visits run late.
- Stop reporting live WebGL contexts for 2D canvas and video samples.
  Retain their frame verdicts and skip redundant context probes.
- Measure horizontal wheel input and inner `scrollLeft` in repeat audits.
  Verify both input axes and keep a stationary carousel unresolved even if
  its active counter changes.
- Detect repeatable constant-speed wheel motion separately from damping.
  Reject partial traces, mismatched scroll owners and inconsistent durations.
- Reduce capture overhead for fixed-time viewport probes with faster lossless
  PNG encoding. Keep the previous encoder selectable for existing baselines.
- Keep grayscale SSIM in double precision for near-identical slices. Reject
  out-of-range scores in both the comparison and its reference calibration.
  Keep the exact SSIM threshold and the independent RGB difference count.
- Add `repair-cycle` to compare up to three measured proposals against a frozen
  plan. Keep earlier measurements immutable during later trials, reject shared
  coverage gaps and retain the baseline when timing evidence is insufficient.
- Withhold hero onset comparisons when sampling starts too late. Add a
  serial browser soak with per-round coverage and failure histories.
- Check CSS animation bindings, stagger order and active rule groups at the
  failing viewport. Preserve transform axes, units and cascaded offsets.
- Keep state timing and gaps visible alongside sequence and trajectory
  comparisons. Compare repeat WebGL visits by clock and direction.
- Reject stale or contradictory passing receipts and failed reference
  calibrations. Preserve separate composite and DOM measurements.
- Add nine local Tessl scenarios across capture, diagnosis, motion extraction
  and section reconstruction. Stage one suite or the full set, lint the
  package and check packed files and relative links. Test the browser tasks
  and explicit checkout selection for skills-only installs.
- Compare WebGL callback order on native and controlled clocks. Preserve
  separate visit and direction results, including ambiguous or missing draws.
- Clarify which requests need a working clone, a capture or a diagnosis.
  Include common diff commands in the visual debugging entrypoint and
  replace remote installer snippets in session setup with local steps.
  Store skill metadata as strings. Pattern lists use JSON strings.
  Release preparation keeps the three skill versions in sync.
- Replay trusted wheel input and reversal on a controlled JavaScript
  clock. Compare drawings before and after scroll updates using repeated
  visits, paired PNGs and independent pixel and matrix coverage. Flag
  different draw positions on comparable moving ticks across visits.
  Keep native frame delivery as a separate measurement.
- Inspect the first 600 ms of wheel motion in both directions. Separate
  the input, listener and first moving compositor sample. Report bounded
  four-visit skew, validate dual clocks and viewport size, and optionally
  schedule trusted wheel input after an animation frame callback.
- Follow a WebGL draw group during trusted wheel input and reversal. Compare
  time, travel, model-view rotation and delivered pixels on separate clocks.
  Keep the first reference, repeat reference and previous build visible.
- Show signed startup differences with delivery bounds, time from readiness
  and the range of observed starts across reference visits.
- Align native frames to a declared CSS start event and report raw onset
  differences, delivery delay and three-way coverage alongside the original
  clocks. Reject ambiguous events and undeclared pseudo-elements.
- Trace WebGL draw calls, projection and model-view matrices across scroll
  visits. Compare rotation, draw counts and repeated reference observations.
  Include a previous build in a GPU region audit with `--baseline`.
- Preserve native Chromium PNG frames, timestamps and receipts. Scrub raw
  navigation and readiness clocks in a local report. Track missing samples,
  narrow timing bounds and exact RGB independently. An optional splash
  recorder fallback leaves the original verdict intact.
- Rebuild supported single-pass WebGL surfaces with local textures, captured
  shader programs and measured uniform tracks. Check draw submissions
  independently of canvas presence and composited screen similarity.

- Report screen, interaction, timing and coverage independently with
  `completion --criteria`. Keep exact RGB comparisons separate from slice
  tolerances and show how much of each plan could be measured.
- Trace pointer-transparent hover subjects to a reachable control and record
  hidden disclosure targets. Native disclosure actions require explicit opt-in.
- Compare navigation, readiness, CSS starts and trusted wheel progress with
  timestamp ranges. Locate scroll pivots, clipping and opacity changes on
  both legs of a scroll. Inspect GPU surfaces on two independent reference
  visits and one implementation visit. These diagnostics preserve unresolved
  samples and leave the completion rules unchanged.
- Prepare one release step from a fetched upstream ref with
  `scripts/ci/prepare-release.py`. Keep repeated runs at the prepared version,
  update both lockfiles and reject partially missing version declarations
  in the release push guard.
- Add a reproducible animation comparison guide and a chart checked against
  21 recorded samples. Check local links in all four README languages.
- Track X, Y or simultaneous XY displacement in a local recording. Scrub both
  axes at the same presentation time, compare a browser trace and estimate
  CSS curves or bounded underdamped spring parameters with residuals.
- Inspect exposed ScrollTrigger timelines, nested tweens and pin geometry
  on forward and return visits. Distinguish differences from missing getters.
- Wait for a previous smooth scroll to stop before choosing a hover target.
  Preserve unstable baselines and unresolved input as measurement gaps.
  Replay nested panel scrolling on the paired target while preserving clipped
  ancestor offsets. Check actual positions for every slice including the hero.
- Recover chained GSAP tweens and adjacent constant configs. Link literal
  Webflow IX2 events to action lists and keyframes without executing bundles.
- Preserve fractional lifecycle timestamps and record sample order separately
  when an insertion and a periodic geometry check share a clock tick.
- Check signed hero tilt on simple rotating ancestors and measure the return
  from a held rotation even when the first and last poses match. Compare the complete
  computed font stack and distinguish fallback changes from rendered glyphs.
- Keep Chromium's native document load during return probes. Report blocked
  navigation, missing resource evidence and failed local scripts or styles
  as unresolved comparisons. Check form ownership on untyped hover toggles.
- Compare paired frames, timing distances, actions and errors before retaining
  a repair. Detect missing startup layers and inconsistent wheel damping.
- Record input gaps, nested scroll owners, public animation parameters, media
  state and separate hover, wheel burst, reverse and return observations.
- Preserve late return targets and compare delivered actions with observed
  effects. Run the timing-sensitive Chromium fixtures serially in CI.
- Record navigation timing and large startup layers at the first scroll
  command of each position sweep chunk. Keep visit frequency hints
  separate from observed re-entry behavior.
- Record fixed panels and control geometry in open shadow roots, even
  under zero-size hosts. Bound traversal and record incomplete coverage.
- Preserve pre-input observations for isolated wheel events. Report
  compositor crossings that straddle dispatch as censored intervals
  alongside the unmodified replay measurements.
- Flag a hero that jumps between matching endpoints when both reference
  visits show gradual movement. Record font readiness at sampled layout
  changes without suppressing findings.
- Verify loader ancestor classes, exit visibility, post-entry interaction
  and route changes during CSS-preserving captures.
- Keep DOM provenance unknown when substantial HTML appears only in build
  output. Identify captured entry markup separately from runtime injection.
- Preserve document-adopted stylesheets in cascade order and report
  unavailable or oversized CSSOM captures in stylesheet coverage. Surface
  open shadow hosts whose contents need separate reconstruction.
- Record signed wheel travel and bracket the time to 50% and 90% of each
  settled, one-way leg. Keep gaps and stationary windows unresolved and
  evaluate subject movement separately.
- Detect missing, reversed or reduced hero motion by property. Compare
  halfway times for settled one-way reveals against both references. Optional
  `hero-entry.mjs --observe` records font and media readiness, canvas identity
  and WebGL draw and scalar uniform submissions with onset intervals.
  Add timestamp-selected PNG films, checked AE/SSIM triplets for DCL and
  FCP, and activity comparisons between adjacent supported targets. Keep
  unsupported frames unscored and hero diagnostics separate from acceptance.
  Wait for late loads within capture limits and distinguish completed
  main-frame history updates from unfinished navigations.
- Add motion `repeat-audit` for three visits per side, separate input traces,
  stable screenshots, time and phase comparisons, and controlled WAAPI or
  GSAP poses. Optional timestamped PNG streams retain recording overhead and
  missing support. All pair scores and bounded alignment remain diagnostic.
  Report a single fitted input delay and the remaining trajectory error on
  common time support alongside the original measurements.
  Support inner scroll containers with an explicit `scrollTop` target and
  flag wheel observations whose scroll position never changes.
- Document first-visit state and HTML parsing checks for hydrated text wrappers,
  including cumulative row height drift.
  Separate skipped hero branches, per-element timing and late screenshots
  from evidence of a matching entrance.
  Add a screenshot-free `hero-entry.mjs` trace across three fresh visits to
  detect stationary candidates, absent targets and duplicate matches.
  Track SVG path changes separately from movement of the outer viewport.
  Record observed image readiness and warn about motion near the end of a trace.
  Capture CSS animation events delivered before DOMContentLoaded.
  Retain early geometry and CSS transitions in hero trace schema 2. Compare
  first-change intervals relative to DOMContentLoaded and first contentful
  paint, withhold timing estimates across gaps and keep raw observations.
  Add optional `--handoff` observations for loader removal and class-triggered
  reveals, with separate frame callback counts and elapsed time.
  Separate software-renderer posters, fixed 3D poses and live camera traces.
  Keep requested, clamped and observed scroll offsets for both visits.
  Reject failed or unreadable offset probes without reporting a false zero.
- Preserve body stylesheets in the ordered CSS inventory, including placement
  and media state for late component styles.

- Check declared discrete responses to virtual wheel input against a second
  reference run. A passing pixel comparison cannot hide a stuck gallery.
- Distinguish anonymous GPU layers by their named direct parents. A failed
  context request no longer counts as a live renderer.

- Keep reference-side CSS starts, inline changes and load-time layout shifts
  visible during recon. QA and completion report declared motion targets,
  saved input audits and missing evidence separately from the canonical tier.
- Test missing, delayed and altered transitions against rendered controls.
  Ignore identity-only transform serialization changes when finding onset.
  Keep original transforms and whole-frame pixel comparisons.
- Resolve the pinned motion recorder runtime from installed plugins and
  relocated packages. Support explicit installation and offline checks.
- Preserve storage-limit receipts when the decoder exits during shutdown.
  Keep signal errors visible for a running decoder.

- Report scroll and opacity at a shared checkpoint for each wheel direction.
  An optional `--wheel-boundary-px` brackets the onset of an opacity change
  against a known scroll threshold while preserving the raw comparison.
  If setup stops before replay, the report keeps the original failure reason.

- Check the browser's animation time readback for external seeks and
  require visible pixel changes for text or background-only motion.
  Record wheel dispatch and delivery timing separately. Unstable reference
  trajectories leave the comparison unresolved. The fixed input clock
  now uses a separate setup dwell so extending a recording preserves
  its starting phase.

- Added an opt-in input audit for scroll reveals. Record fixed input-time
  frames, callback order and independent native wheel traces. Inspect
  repeated reference variation, active frames and RGB differences separately.
  A guarded local delay trial rolls back changes that fail replay or a
  second input sequence. These diagnostics cannot grant completion.

- Added an opt-in motion timing audit for scroll reveals. Compare onset,
  reversal and re-entry across two reference visits and a candidate. Inspect
  live screenshots, settled pixels and separately aligned poses with raw
  capture windows and per-target RGB differences. These diagnostics never
  authorize completion.

- Compare native CSS hover timing on entry and exit even when the final
  styles match. Separate timing coverage from endpoint checks and unmeasured
  intermediate frames. Document first-visit and interrupted transition checks.

- Added paired native hover probes for covered controls, card links,
  navigation indicators and naturally advancing backgrounds. Opt-in routes
  record the input, CSS endpoints, reset and activation evidence on both pages.
- Documented separate native input, scroll position and settled pixel checks
  for exact motion comparisons, including repeated references and a negative
  control for small rendering differences.
- Separated per-width screenshot identity and SSIM from motion family and
  target coverage in Fast QA and refreshed completion reports.
- Added opt-in observation of ordered, naturally advancing states around
  screenshots and scroll samples, including position checks after reflow.
- Measured passive media through its hit-tested interactive control on both
  pages. Checked recorder subcommand capabilities and frame delivery receipts
  to reject held frames even when the encoded stream advertises the target FPS.
- Preserved full-precision slice SSIM and added exact RGB comparison before
  masks and resizing, including reference self-comparisons. Report unmatched
  capture sizes and distinguish small color changes from identical pixels.
- Recorded precise inline percentages from CSS Typed OM alongside scroll
  snapshots. Paired reveal candidates across semantic wrappers and verified
  hover targets, scroll positions, pointer actions, endpoints and resets.
- Added recorder FPS capability and encoded timestamp diagnostics to explain
  unsupported or irregular source cadence without relaxing video checks.
- Kept carousels and slideshows visible during scroll comparisons unless
  explicitly marked dynamic. Class-name guesses could hide a whole section
  on just one side of a comparison.

- Added standalone `inspect`, `motion` and `compare` commands and a `clone`
  handoff for the existing implementation skill. URL-only comparisons keep
  completion incomplete. Desktop QA uses 1440 px by default.
- Added repeated reference measurements, an offline trajectory explorer,
  simple DESIGN.md timing exports, and local motion and interaction controls.
  Stationary comparisons observe an extra second and retain frame coverage
  without a replay score. Stalled frame reads return an inconclusive result.
- Removed the optional MCP server and WebMCP discovery. Skills use the CLI
  directly for inspection, motion measurement, comparison and completion.
- When both looping videos report the same nearby encoded frame after a
  seek timeout, retry that timestamp and require new seek and decode events
  on both sides. Preserve the first receipts and the original pixel gates.
- Suppressed headline motion SSIM when frame coverage is incomplete. Added
  per-case coverage and optional cost reporting in comparative benchmarks.
- Pinned Playwright Core 1.66.0 and local agent-browser 0.45.0 for checkout runs.
- Fixed click discovery, candidate loading and navigation recovery by issuing
  separate `open` and `wait` commands on the same browser session.
  Compare navigation against the URL after initial redirects and exclude DOM
  changes from failed clicks when sampling same-page interactions.

- Scoped completion preserves excluded stale motion outcomes in
  `revalidationNeeded` instead of silently losing their historical limitations.
  Source-observed runtime state cases can replay real inputs and compare header,
  style, and media behavior with hashed reference evidence and implementation
  fingerprints. These checks supplement, rather than replace, visual QA.
- Hover verification can fall back to a separate target-local raster and style
  proof for an instantaneous text underline after video cannot resolve the
  reference change. It requires painted, stable, reversible states and rejects
  continuous motion, ambiguous evidence, and mismatched implementation pixels.

- Final CLI completion now uses the shared acceptance check, including source
  fingerprints and declared scope. Non-finite or out-of-range calibration
  metrics cannot waive failed comparisons. Stale optional motion receipts no
  longer contribute to current coverage or add new acceptance obligations.
- Intro readiness reserves observation time after its minimum settle delay,
  and transient loader selectors no longer classify ordinary static content
  as a permanent overlay. Anonymous lifecycle overlays receive structural paths
  and bounded identity metadata. Missing or mismatched identity on positioned
  candidates remains explicitly unmeasurable; selectors alone do not prove
  that a loader survived navigation.
- CLI Python launches exclude the workspace from implicit import paths,
  preventing a workspace package from shadowing the selected extraction engine.

- Reveal traversal can bind separate hashed boolean lifecycle observers for
  checkpoints while retaining exact initial geometry and raw numeric state.
  Missing or constant phases fail closed; pixel and motion obligations remain.

- A fresh Unbelievably Crap clone exposed truncated reveal inventories and
  transient canvas classes being used as permanent identities. Reveal matching
  now expands saturated inventories within a bounded budget and fails closed
  if collection remains incomplete. Canvas probes retain verified structural
  selectors, GPU matching rejects ambiguous overlapping renderers, and recon
  preserves large unaddressable surfaces as unresolved verification obligations.
  Declared click/hover targets can supply a bounded, hashed `setupScript` to
  reach gated states with real input on reference, clone, and calibration.
  Preparation receipts and failures are retained before affected-region checks.
  Distinct declared click states sharing a selector retain their individual
  obligations. Timing analysis retains sustained later motion after a settled
  gap instead of treating every later frame as an isolated change; diagnostics
  disclose admitted clusters without inferring that they belong to a transition.
  Observed virtual-scroll declarations now bind real forward/reverse inputs,
  checkpoints, dependencies, and fixed recording windows to native ref/impl/refcal
  video and per-frame pixel evidence. They do not waive static section coverage.
  Exact geometry can disambiguate repeated text only with complete inventories
  and aligned measured-state receipts; callers without those receipts retain
  conservative matching. Compositing guidance preserves global canvas hosts
  and ancestor stacking contexts so overlays cannot become trapped behind loaders.
  Splash recording parks the native pointer on a blank document before recording
  and navigation on all three sides; per-attempt preparation receipts fail closed
  when input setup fails rather than silently comparing different pointer states.
  Explicit caller-authored reveal state observers now capture virtual state and
  candidate geometry in the same evaluation, retain hashed provenance receipts,
  and reject incomplete, unstable, hidden, or mismatched measurements. Identity
  matching alone never promotes zero measured reveal transitions to a pass.
  Control timing crops now use each measured target's actual intersection with
  its captured ROI, including viewport-clamped edges and reference calibration,
  instead of stripping symmetric padding that could omit control pixels.
  Selector working clips now use lossless FFV1 so a second encoding cannot
  introduce false control-motion clusters. This preserves decoded source pixels;
  it does not undo loss in the original browser recording. A bounded diagnostic
  CDP recorder retains original PNG payloads and actual frame timestamps with
  explicit target binding, resource limits, and failure receipts. These captures
  do not substitute for canonical motion acceptance.
  Opt-in reveal traversals reuse hashed real-input plans and retain bounded
  state/geometry samples, input receipts, and release-versus-exposure evidence.
  Missing observations remain unresolved rather than being counted as passes.
  Encoded FPS receipts no longer claim to establish native browser delivery
  cadence: encoded-rate compatibility and unknown native cadence are recorded
  separately without changing the existing encoded-rate guard.

- A fresh Daybreak clone exposed a missing background sibling that changed
  both settled colors and a light-blended intro. CSS-preservation guidance now
  checks the compositing stack and source-backed initial HTML/paint lifecycle.
  Hover verification records an uncapped pool and per-viewport runtime inventory
  before declaring a genuinely empty scoped surface not applicable. Missing,
  capped, opaque, or failed discovery remains incomplete; zero measurements
  alone never establish a measured-hover pass.

- A fresh Vucko scaffold exposed settled `is-ready`/`is-inview` classes surviving
  extraction. CSS-preservation guidance now audits captured state classes and
  reconnects proven dynamic states to media, viewport, or input events instead
  of shipping an always-ready snapshot or stripping classes by name alone.
  Media guidance also checks source-backed preview/modal time handoff and
  pause/resume behavior instead of restarting an already playing showreel.
  Transform cleanup distinguishes animation state from masonry placement and
  checks item geometry instead of relying on matching document height alone.
  Import health checks recognize same-line minified named export lists while
  rejecting missing bindings and export-like text inside bundled payloads.
  Reveal matching includes article nodes and uses node kind and article heading
  to distinguish repeated labels while retaining unresolved ambiguous pairs.
  Video comparison now rejects mismatched or unreadable recording dimensions
  before ROI extraction, retaining geometry receipts rather than mislabeling a
  differently sized calibration recording as reference noise.

- GPU repair guidance now distinguishes sampling conditions, idle physics, and
  input-driven motion before rerunning full QA. Motion storage estimates remain
  advisory; bounded diagnostics do not replace required acceptance evidence.
  GPU comparisons retain sample context and motion summaries; hidden or unknown
  sampling visibility stays unmeasurable, and repair plans diagnose incomplete
  GPU measurements as well as failed comparisons.

- A fresh Pixelismo run exposed a recon delay being treated as loader readiness.
  QA now observes current readiness and retains bounded observation receipts;
  unresolved loading cannot certify a settled visual comparison. Slow references
  can use an explicit observation budget without changing fidelity thresholds.

- Restore desktop-default acceptance across clone, capture, and visual-debug
  guidance and QA/completion consumers. Responsive or custom viewport coverage
  is required only by the declared task scope; source responsive CSS remains
  preserved. Scoped repair subsets cannot certify missing required coverage.

- A fresh Allan Leone clone exposes desktop geometry baked into mobile JSX.
  With complete captured CSS, the scaffold restores proven implicit block
  and positioned widths, authored fixed-control geometry, and responsive
  display rules (including width-range media queries), while preserving
  intentional inline values and uncertain layout cases.
- Fresh-run preparation extends complete-CSS auto-width restoration to proven
  block flex containers and row flex items with auto basis. Unrelated simple
  ancestor selectors no longer veto this proof; explicit widths, unsupported
  selectors, column layouts, and non-auto flex bases remain guarded.
- Unresolved reveal checks retain attempt-local candidate and sample evidence
  without relaxing matching or verdicts. Final QA guidance freezes checker and
  implementation bytes and separates receipts after edits.
- Live clone iteration adds validated lexical Locomotive Scroll discovery and
  a bounded, explicitly labeled same-origin CSSOM fallback for stylesheet HTTP
  failures. Slice browser sessions use short unique suffixes for macOS socket
  limits. Public completion checks reject missing or inconsistent measurement
  rows instead of accepting summary-only results.
- Bundled hooks no longer poll the browser after every command; optional CLI
  tracking and completion guards remain. Regression fixtures are added;
  execution is deferred.
- WAAPI inventory retains timeline bindings, typed times/ranges, and computed
  progress. Focused `slice` diagnostics reuse canonical capture and metrics in
  separate immutable attempts without replacing acceptance reports. Looping-video
  seek receipts distinguish resumed playback from seek/frame timeouts and clean
  up pending callbacks. Interaction guidance records reset postconditions and
  dependent TOC visuals. Regression fixtures are added; execution is deferred.
- Fast QA reads CSS hover selectors from recon's `target` field as well as the
  legacy `example` field. Fresh transition captures now reach the runtime hover
  check instead of silently producing an empty candidate list.
- `hover-and-out` retains both entry and exit in its action-aligned comparison
  window. A recording that ends before the exit window is `UNMEASURABLE`;
  the prior five-second trim discarded the exit from a ten-second action.
- Completion consumers derive the combined Fast QA and motion tier from current evidence. Hover
  requires a closing verdict; a truncated result is incomplete, a failed fallback is a failure,
  and a capped sweep reports its sampled target count. A partial load lifecycle makes splash
  applicable and unmeasured until checked.
- Fast QA fails an implementation-uniform slice over reference content and marks a long-page
  sweep with repeated or perceptually identical slices `UNMEASURABLE`. Unusable reference
  self-calibration cannot rescue a transition into `PASS`; affected comparisons are
  `NOISE-BOUND`. These checker changes have focused tests, not a new live clone verdict.
- Route evidence distinguishes a clone's 404-looking page (`clone-missing`) from a home-page
  fallback. Paired looping videos seek to `min(2.0, duration / 2)` seconds before comparison.

- Reports record which checker code captured and graded them (`ui_clone/build_stamp.py`).
  - `fast-qa.json#checker` and `recon.json#checker` carry `{schema, treeSha256, fileCount, skippedUnreadable, gitHead?, dirty?}`;
    `fast-qa.json#completion.gradedBy` is the code that last derived the tier, so
    `python -m ui_clone.fast completion` re-grading a stored report no longer hides a different checker. The hash covers
    `ui_clone/**/*.py`, `scripts/verify`, `scripts/lib`, `skills/visual-debug/scripts` and `prompts`, and
    `skills/ui-reverse-engineering/scripts` (the recon probes) by path and bytes, and is equal for a checkout, a `git archive`
    extraction and the `cp -RL` Claude snapshot (no `.git` there). It is a checker-code version, not a whole-plugin
    one; `gitHead` identifies a commit only when `dirty` is false.
  - A stamp never stops a run: unreadable files are counted, non-UTF-8 names hash, and any failure becomes an
    `error` stamp. One `fast qa` run grades with its capture stamp unless the tree changed mid-run
    (`treeChangedDuringRun: true`).
  - New `python -m ui_clone.fast stamp [--root DIR]` (also `ui-clone stamp`) prints the stamp for any extracted commit.
    `fast-qa.md` and the `completion` output print `checker <h12>` and, when the grader differs, `graded by <h12> (captured by <h12>)`
    (informational only). Older reports without the fields load unchanged; motion wrapper result files are not stamped.
- Motion wrapper results keep what they measured and name the real cause (oumahi.art run 4).
  - `click-state-compare.sh` rewrote `click-state-result.txt` on every call, so a mobile-only rerun
    (`VIEWPORTS=390x844 CLICK_TARGET_IDS=...`) dropped the desktop cover row from the completion tier. A scoped rerun now
    keeps the complete earlier rows it did not rerun (`ui_clone.fast.motion_receipts merge-click`); closing counts and
    exit code cover every row, an unscoped run still replaces the file, and an interrupted run still leaves no closing
    verdict. Each row carries `# row generated: <UTC>` (a row kept from a file without one takes that file's
    `# generated:`), and `motion_coverage` judges a row by its own age, so a retained row older than the newest
    implementation input is `stale` and unresolved, never merged into freshness.
  - Click and hover families whose only problems are UNMEASURABLE rows report `unmeasurable` in `coverageText`
    (was `fail`); divergence, a declared hover selector with no verdict, a missing target id or incomplete discovery
    stay `fail`. The tier is unchanged: unmeasurable rows still block `PASS`.
  - `video-motion-compare.sh` printed "setup/extraction/window error, exit 2 — the recording must be re-run" for every
    exit 2, including a splash whose strict temporal SSIM cannot be certified. It prints the compare's own
    `UNMEASURABLE` cause and keeps the old text only when the compare named none. `click-state-compare.sh` does the same
    instead of "ROI/setup capture failed before any comparison" for a click that produced no visible change.
  - Click captures said "reference hover target ROI capture failed" (also "match index" / "scroll state"); the
    message names the action (`click` or `hover`).
  - `VIDEO_COMPARE_AFFECTED_SELECTOR=body` was applied (the ROI became the full viewport) but the log still printed only
    the click selector, so it looked ignored; the reference frames were identical after the click, so no ROI could show
    a change. The log prints `Measured over: <selector>`, the no-change message repeats it, and `final-qa.md` says it widens the ROI only.
  Fixtures and replays only; no live run.
- Fast QA keeps the reference's canvas-hide style across reloads. `install_gpu_toggle` injects a `<style>` that the
  strict DOM layer relies on, and a reload discards it. The reveal-trigger variance probe
  (`qa_motion._annotate_reveal_text_variance`) and its confirmation pass reload the reference after the style was
  installed, so the slice loop that followed hid canvases on the clone but not on the reference. oumahi.art 1440
  slice offset 0 compared a reference DOM frame full of live cover particles (stddev 51.0) with a flat clone frame,
  SSIM 0.318, and the 15 unresolved sphere-node reveal rows came from the same reload. `_reload` now reinstalls the
  style with the selectors it was built from; a failed reinstall is a failing `gpu-layer-hide` health row, never a
  silent no-op. No threshold or verdict rule changed.
- A transition retry no longer copies the whole prior attempt. `video-transition-compare.sh` archived the previous
  invocation by copying every file under `attempts/prior-*` (oumahi.art: ~2.3 GB per hover retry, ~2.9 GB for
  splash, then the recorders stopped on their disk guard). The snapshot now copies verdict-bearing files whole
  (result text, receipts, JSON, logs, recordings) and keeps at most 5 evenly spaced frames, first and last included,
  per frame directory (8+ images). `attempt-retention.json` in each snapshot records mode, bytes copied, and for
  every frame directory the retained names, dropped count, bytes and ranges, plus the size and sha256 of every
  frame present at archive time. Live paths are untouched. `UI_CLONE_VMC_ATTEMPT_FRAME_SAMPLES=<n>|all` tunes it;
  the free-space guard and reserve are unchanged and now price the bytes actually copied. Logic moved to
  `scripts/verify/lib/attempt_archive.py`.
- Shell recording wrappers recover from the same slow-load `open` timeout. `video-transition-compare.sh` (click,
  hover, video-motion, splash and refcal recordings), the hover presence probe and `ab_open_at_viewport` open
  through `ui_clone.fast.navigation_recovery open` (`scripts/lib/nav-recovery.sh`): a committed document
  continues, otherwise one retry, otherwise the row stays `UNMEASURABLE` with the reason. The CLI's timeout text
  stays in the output, a `↻ navigation-recovery` line is added to it, and each event is written to
  `navigation-recovery.json` beside the recording. Found on oumahi.art mobile clicks (reference `load` ~19-30s;
  five attempts all UNMEASURABLE). Fixtures with a fake `agent-browser` only; no live run.
- A failing splash row without a checker-limit receipt now says which condition refused it
  (`checker-limit receipt: none (failure not explained; <condition>)`), like the click network-probe verdict.
  oumahi.art splash replay: no receipt is correct, not a checker defect. The reference has no overlay with an exit
  (`#coverScreen` stays up, `exitMs` null), the clone lifecycle summary was never captured at the default
  `impl-recon` path, and the failing aligned frames 21-61 sit at SSIM 0.05-0.07 (reference still black, clone
  already showing content), below the 0.5 "different picture" floor. The pragadheesh splash receipt still
  qualifies unchanged. No threshold changed.
- The video comparison's normalization disk guard bounds each frame by its own PNG size (4x headroom) instead of
  the largest frame of the whole family. The oumahi hover run priced 897 delta frames of ~0.7 MB at the 1.7 MB
  outlier (6.3 GB projected, 6.05 GB free) for ~0.6 GB actually written, and stopped as
  `INCOMPLETE_RESOURCE_BLOCKED`. The reserve, the raster cap and the per-frame write guards are unchanged.
- Recon, Fast QA and the click probe survive slow loads. `agent-browser open`/`reload` wait a fixed ~25s for
  navigation and neither `AGENT_BROWSER_DEFAULT_TIMEOUT` nor a per-command `--timeout` changes it (measured on
  agent-browser 0.37.1 against a local page with a stalled subresource: both still failed at ~26s, leaving the
  committed document in `readyState: loading`). On that timeout the document is now probed: if one exists the
  run continues after a bounded wait for `interactive`; otherwise the command is retried once after a 3s
  backoff, and a second timeout with no document ends recon `captureStatus: "incomplete"` with the reason in
  the `open` step. Every timeout and recovery is recorded: `detail.loadEvents` on the step that issued the
  load, a top-level `navigationTimeouts` in `recon.json`, and `navigationTimeouts` in the Fast QA report (an
  unrecovered one adds a failing `page-navigation` health check). A recovered load still goes through the
  blocked-page probe; non-timeout failures are not retried. Found on oumahi.art (`load` after ~23-30s).
  Fixtures only; no live run, and the pilot artifacts were not re-processed.
- Recon no longer records a rate-limit or error page as a valid capture. After every load it probes the
  navigation status, URL, title and short body text; a status of 400 or more, a `chrome-error://` document, a
  known block title/text, or no sections in a viewport-height document with nothing to render (no canvas,
  video or iframe) sets `captureStatus: "blocked"` and lists each hit in `blockedCaptures` (width, load index,
  phase, status, title, url, evidence). Recon then issues no further loads and writes no section specs.
  Fast QA stops with a failing `reference-capture` health check, the default-done hook blocks, and the
  teardown report names the blocked loads. `--load-pause-ms` / `UI_CLONE_LOAD_PAUSE_MS` spaces loads for a
  rate-limiting host (default 0, unchanged); there is no retry, identity rotation or bypass. Found on
  ronnsquare (serial6): attempt 1 read `ok` over an "HTTP 429" page (0 sections, 900 px), attempt 2 over Chrome
  error pages from the fourth load. Fixtures reproduce both shapes; no live run, and the pilot artifacts were
  not re-processed.
- Reveal-trigger groups split-text spans (one per character or word, two or more under
  the same text-bearing parent) and compares the paragraph: identical clone text
  and the group's any-member-visible reveal timing. Un-groupable candidates and groups
  without an unambiguous counterpart stay unresolved (a group is one entry with its
  `fragments` count). Run4 replay: 55 single-character entries became 1 unresolved group;
  the saved JSON has no parent text, so its verdict is unchanged.
- Click rows left without a receipt record `network-probe-verdict.json` naming the failed
  condition; the run4 `awards-cert` row failed `failing-frame-window` (its failure is an
  `arc(cal)` verdict, 800 ms against a 521.7 ms fetch plus 250 ms slack, with no frame rows).
  No threshold changed.
- Hover and click target loops read their target file on descriptor 3. A body command that read
  stdin (ffmpeg, a browser CLI) had consumed the start of the next target line, which cut
  `.nav-link` to `v-link`, `.nav-icon` to `con` and `.expertise-card` to `xpertise-card`. The
  `unmeasurable-after-retry` status on those rows came from the measurements, not from the cut name.
- The hover affected-selector fallback no longer derives targets a pointer can never reach:
  `:not(:hover)` rules, markers inside `:has()/:is()/:where()/:not()`, and pseudo-element
  targets are skipped, so the next rule or the activation itself is measured. Run5 pragadheesh:
  `.expertise-card` was rewritten to `.expertise-list:has(.expertise-card) .expertise-card:not(:hover)`,
  which drops the hovered card after pointer movement (`found:false`), and `.nav-icon` to
  `.nav-icon::after`, which `querySelectorAll` never matches. `validation_error` is unchanged.
- A Fast QA `PASS` no longer survives a failing, unmeasurable or unrun applicable motion check: `with_motion` makes it `INCOMPLETE` (found on pragadheesh run5, where click and hover failed yet the stored tier read `PASS`). Motion rows all covered by receipts turn a Fast QA `PASS` into `PASS_WITH_CHECKER_LIMITS`.
- The completion tier is derived in one place (`motion_receipts.final_completion`) from the Fast QA
  rows and the motion files as they are now; `python -m ui_clone.fast completion <component>`
  rewrites the stored block after the motion checks and prints the one final tier. A motion result
  older than the newest implementation input is `stale` and cannot keep a limit tier.

- Fast QA treats a uniform (single-colour, grayscale stddev <= 0.5) reference slice over clone content as an invalid measurement: the reference is recaptured once after the intro/lifecycle settles (larger of `introSettleMs` and the last overlay exit in `load-lifecycle-summary.json`, 15 s cap), both attempts go into the row's `frameUniformity` receipt, and a frame that stays flat makes the row `UNMEASURABLE` (`reference-frame-uniform`, no pixel metric), never FAIL, PASS or a checker limit (tier stays `INCOMPLETE`). A flat clone slice over reference content stays a FAIL (`implementation-frame-uniform`, never noise-bound); both sides flat with a settled intro still compare normally. Replayed on the risk.film evidence (3 attempts, 6 widths): 10 flat-reference DOM rows (4 in the final attempt: 1024@900, 1280@0, 1440@900, 1600@0, previously diff ~0.005 / SSIM ~0.025 FAIL) become `UNMEASURABLE`, the 1 flat clone row (768@21600) stays FAIL, and 85 both-flat pairs (84 feconf-2026 white, 1 risk black) among 10773 saved slice pairs are unchanged. `wait_intro_settle` returns whether the intro settled.
- Add completion tiers `PASS` / `PASS_WITH_CHECKER_LIMITS` / `INCOMPLETE` (`fast-qa.json#completion`, `repair-plan.json#completion`, `ui_clone/fast/checker_limits.py`). The limit tier needs zero failing rows, a receipt for every non-passing row and all applicable checks run; it is never a pass (`pass` false, exit 1, `notMeasured` listed). Reasons: `reference-baseline-outlier` (the clone matches every independent reference reload while only the first capture differs; replayed on pragadheesh 1440 offsets 6300/7200: clone-vs-reload diff 0.0 on 3/3 reloads) and `load-latency-driven` (splash with the same overlay sequence, a load-event/exit gap of 500 ms or more, and a matching settled tail; replayed on pragadheesh). `default_done` re-derives the tier from the stored rows, so an unexplained `UNMEASURABLE` row, a failing row, or an edited receipt still blocks. Generic `noise-bound` rows carry no reason and stay `INCOMPLETE`. The Fast QA markdown no longer labels a noise-bound `section-quick` row `FAIL`.
- Wire the checker-limit tier into the live flow. `video-motion-compare.sh` writes a `load-latency-driven` receipt (`video-motion/splash/checker-limit.json`) after a splash divergence and `click-state-compare.sh` records a first-fetch probe and a `network-latency-driven` receipt (`click_probe.py`, `motion_receipts.py`) when fetch timing, byte equality and the settled open state all hold; repair-plan and `default_done` consume receipts bound to the recording's `result.txt` instead of deriving them by hand. `completion` gains `fastQaTier`, `coverage` and `coverageText`: `PASS_WITH_CHECKER_LIMITS` now needs every applicable motion check run with its failing rows covered, so Fast QA alone cannot reach it past a failed or unrun splash, scroll, click or hover check, and the Stop hook names what the tier covered and blocks the limit tier on motion results older than the implementation. The `reveal-trigger` row records `reasonCounts` and `singleCharacterTexts` (no new limit), and the Fast QA report records `machine` load for diagnosis. `repair-plan --impl-recon-dir` is gone; set `UI_CLONE_IMPL_LIFECYCLE` for the splash receipt.
- Transition frame extraction uses a guarded native-frame stream with lossless duplicate sharing and a receipt that distinguishes active scratch from the advisory full-family cost. Hover and click comparisons retain failing frames plus a bounded passing sample and record dropped frames and bytes.
- Hover/click frame retention also bounds failing rows: each frame directory keeps the worst-scoring half plus an even spread of failing rows (first and last included, default 24, `--failure-limit`) with jitter neighbours, and `frame-retention.json` records total/retained/dropped failing rows, dropped failing vs passing frames, and a PNG/video/other byte footprint. Per-frame disk guards run the producer directly when free space clearly exceeds the reserve (the Python guard stays the fallback and the only receipt writer), cutting a 252-frame delta pass from 52 s to 9 s with identical pixels. When the ref-vs-refcal series is unusable (most rows below the SSIM threshold) the failures are `NOISE-BOUND` instead of an implementation divergence, and hover skips the redundant retry for such a first attempt. Fast QA renders unmeasurable checks as `UNMEASURABLE` and prints the real independent-reload calibration receipt on noise-bound rows.
- Fast QA calibrates failed rendered-canvas rows against independent reference reloads, marking bounded differences `noise-bound` without awarding a pass. DOM strategy detection permits small static SVG icon literals assigned to `innerHTML` while continuing to flag page markup injection.
- Hover discovery records and excludes hidden speculative targets from the measured candidate set. Reveal-trigger receipts identify `text-differs-per-load` only when the same reference node changes text on an independent reload; grading remains unmeasurable.
- Add `python -m ui_clone.fast routes`: an evidence-only route coverage report (reference home links, rendered fingerprints, `match` / `differs` / `clone-fallback` / `reference-unreachable` / `unmeasurable`; never a pass) and a `routeGatedLikely` hint on source-compare `refOnly` ranges whose selectors are absent from the captured DOM.
- Opt-in `skills/visual-debug/scripts/transition-envelope.sh` and `ui_clone/transition_envelope.py`: for transitions whose source shows randomness, repeat the video compare N>=3 times per side and compare onset/duration spread (`envelope-consistent` / `envelope-exceeded` / `unmeasurable`; range-consistent, not frame-equal, not a pass; provisional margins). Default flows unchanged.
- Fast scroll driver adds a dominant inner-scroller fallback for pages whose document cannot scroll (for example content inside a fixed `overflow-y-auto` container): recon and QA height/scroll/position share one selection rule, QA records `scrollDriver` per width, and a reference/clone driver mismatch is reported `UNMEASURABLE` instead of compared.
- Fast QA `runtime-image-validity` is reference-relative: clone-broken images that are also broken in the reference (same asset name and width, matched one-to-one) are reported as faithful and no longer fail; clone-only breakage still fails, and an unavailable reference probe falls back to the absolute judgment.
- Fast QA adds `stochastic.sourceCompare`: a deterministic comparison of the
  reference's random primitives and literal ranges against the clone source, with
  parse coverage and `ranges-covered` / `ranges-missing` / `unparseable`; a
  `source-range-gap` repair-plan issue lists reference-only ranges. Evidence only:
  never a pass, no exit-code change.
- Fast QA classifies reload-stochastic widths, records randomness-source evidence,
  and (opt-in via `UI_CLONE_QA_ENVELOPE=1`, off by default) judges them with a
  separate aggregate `envelope` (`envelope-consistent` is range-consistent, not a pass), with a
  `checker-limit-stochastic` repair-plan issue; row grades and exit codes are unchanged.
- Fast QA independent-reload calibration now takes K reloads per width (default 3,
  `UI_CLONE_QA_RELOAD_SAMPLES`) and judges rows against the worst sample, with
  per-sample records and the reload count in the report.
- Fast QA independent-reload calibration now also covers rows whose only
  image-phase problem is a bounds-only difference (same assets, per-load
  scatter/tilt), graded against the reload's own image geometry delta; repair
  plans list noise-bound issues last and target a non-noise row first.
- Fast QA gains an independent-reload reference calibration (one reload per
  width, only for failing rows the same-session calibration could not widen)
  and a distinct `noise-bound` grade: neither pass nor fail, never counted
  toward PASS or `acceptanceEligible`, surfaced in the report, repair plan, and
  stderr. Click ROIs whose reference fails its own second recording report
  `UNMEASURABLE` (noise-bound) instead of divergence; nothing is masked.
- Transition recording now estimates PNG frame space up front (fps x duration x
  resolution, ~121 KB/frame at 1440x900, including delta sets) and stops before
  recording with what to free; `transition-frames-clean.sh` is an opt-in
  dry-run/`--apply` cleanup of recomputable delta frame PNGs.
- Review hardening: the completion guard now recognizes `node bin/ui-clone`,
  `npx ui-clone-cli`, and option-first or `sh -c`-wrapped invocations, honors
  the payload cwd for relative `--ref-root`, and prunes `node_modules` when
  checking implementation staleness. Fast QA always writes a report (a crashed
  sweep can no longer leave a stale PASS), treats 0/0 heights and failed
  health screenshots as unmeasurable, keeps an explicit default `--widths`
  acceptance-eligible, validates `component`, and routes failing check and
  section rows into `repair-plan` issues. Shell helpers pass selectors and
  paths through argv/JSON instead of sed or `python3 -c` interpolation,
  `ab_reap` is opt-in (`UI_CLONE_AB_REAP=1`) so it no longer kills other
  sessions, and CI shellcheck and secret scans now cover `skills/` scripts.
- Skill docs: the three public `SKILL.md` files open with Use when / Input /
  Output / First command; stale phase wording, undefined variables, and broken
  paths were removed, and `docs/agent-cli.md` lists all four subcommands.
- Restored React + TypeScript + Tailwind as the default clone deliverable.
  Static HTML with imperative scripts or a React wrapper around one captured
  page string no longer satisfies that claim; final QA records stack evidence
  and labels captured-markup or user-requested alternate-stack outputs.
- Full-range 8-bit `yuvj420p` video now uses the same bounded RGB24 PNG
  extraction estimate as `yuv420p`; this avoids a false disk-capacity stop
  without changing frame resolution or the live free-space reserve.
- The default clone read path now keeps GPU, incomplete-section, and gated
  experience guidance conditional. A focused stateful-experience branch maps
  reachable states without adding game-like checks to ordinary pages; the read
  budget now guards the smaller default path.
- Fast QA recognizes captured SSR markup served directly from a Vite root
  `index.html` without confusing a large CSS-only app shell for captured DOM.
  Repair-plan click routing requires a target viewport marker, so aggregate
  `UNMEASURABLE` summaries cannot become bogus target IDs and rerun commands.
- Fast QA probes clone GPU contexts at each reference surface's capture scroll
  position, waits boundedly for delayed context creation, and prefers the
  matching surface identity before checking viewport overlap and origin.
  Displaced live canvases report their offset instead of being called absent;
  unreachable reference crops remain incomplete.
- Hover CSS discovery preserves escaped Tailwind variant colons when removing
  the `:hover` suffix, instead of producing unusable truncated selectors.
- Font parity waits for the recon-measured intro exit before sampling both
  pages, reducing comparisons between settled page copy and preloader text.
- CSS-preservation guidance warns against restoring SSR inline styles by
  tag/class ordinal when hydration interleaves client-only nodes.
- Click recordings press the real pointer (move, down, up) at the visible
  target center when that point hit-tests to the target, and fall back to a
  DOM `click()` only otherwise. Pointer-gesture handlers such as Framer/motion
  `onTap` ignore synthetic clicks, which left reference menus unopened and the
  comparison UNMEASURABLE. Receipts record the `dispatch` mode.
- Hover comparison accepts the documented `selector` key (as well as
  `target`) on authored `transition-spec.json` hover rows, so those rows stay
  protected obligations instead of being silently dropped to `0/0` coverage.
- Recon motion probe detects bundled Lenis (no `window.lenis`) from
  `globalThis.lenisVersion` or `html.lenis`, so `hasSmoothScroll` and the
  animation stack no longer report native scroll for Lenis-driven pages.
- Resource mirror splits `srcset` candidates only on ASCII whitespace, so CMS
  filenames containing U+202F or U+00A0 (for example macOS screenshot names)
  are no longer truncated into 404 requests.
- Hover/click recorders now wait for the measured intro settle after
  `record start` reloads the page in a fresh context, on reference,
  implementation, and calibration sides, before probing target ROIs. The
  intro-settle helper falls back to default-flow `recon.json` `introSettleMs`
  when no clonability report exists, and the wrappers export it.
- Visual-debug routing asks to check reference fps quality guards before
  attributing slice or motion failures and to report early real-progress
  loader completion on locally served assets as environment timing.
- Resource mirror now classifies fetch-initiated 3D/scene runtime assets
  (`.glb`, `.gltf`, `.splinecode`, `.riv`, `.ktx2`, `.basis`, `.drc`, `.hdr`,
  `.exr`, `.usdz`, and `model/gltf-*` responses) as mirrorable `model`
  evidence instead of skipping them as non-mirrorable fetches.
- Splash comparison leaves video/canvas unmasked by default, treats explicit
  masks as diagnostic-only, and records mask scope and final verdict. Stable
  reference divergence no longer triggers automatic recapture; unstable
  reference arcs remain unmeasurable. Preflight now estimates all three
  recording families, and navigation timing receipts aid attribution.
- Image inventory excludes non-rendered GPU carrier images hidden by computed
  visibility, display, content visibility, or zero-opacity ancestry while
  retaining visible broken and offscreen images as evidence.
- Font parity skips provably fully clipped text owners or ancestors, including
  accessibility route announcers; absent usable text remains inconclusive.
- A failed scroll trajectory pre-filter skips redundant dense scroll video but
  still measures an independently requested splash, retaining both mode
  outcomes and an aggregate failure.
- An unscoped final Fast QA sweep always includes the canonical responsive
  widths even when recon sampled only one width. Explicitly reduced desktop
  bands now produce iteration evidence instead of acceptance-eligible reports.
- Video transition comparison now checks projected frame-family storage before
  extraction and normalization, monitors its free-space reserve while writing,
  retains partial evidence on a capacity stop, and propagates a distinct
  `INCOMPLETE_RESOURCE_BLOCKED` outcome through the motion wrapper.
- Fast QA records bounded visible image and CSS-background state around paired
  screenshots. Changing or mismatched receipts flag attribution uncertainty
  without masking pixels or changing the visual verdict; the probe runs after
  animation normalization and respects a visible child's CSS visibility override.
- Fast QA now marks whole-page scroll coverage unmeasurable when multiple
  recorded content sections lie beyond the reachable driver height, while
  retaining valid top-slice metrics and listing uncaptured sections. Offscreen
  GPU results retain the selected scroll driver, requested/observed offsets,
  and live reference rectangle without promoting context liveness to fidelity.
- Fast QA now retains each run's report and referenced screenshots under an
  attempt-specific path; a targeted or interrupted rerun no longer replaces
  earlier visual evidence. The top-level report remains the latest entrypoint.
- Incomplete speculative click discovery no longer prevents declared controls
  from being measured, but still blocks a clean aggregate verdict. CSS
  preservation guidance now covers Tailwind selector isolation, responsive
  runtime-owned inline state, and SVG-fragment-safe asset rewriting.
- Quiet section comparison recognizes a freshly replaced result even when
  macOS shell timestamp comparisons round both files to the same second.
- Recon preserves unresolved opaque iframe inspection obligations even when
  the parent page has no qualifying GPU canvas. Fast QA now blocks explicit
  unresolved obligations and reports evidence-backed content/auxiliary
  decisions; it checks receipts, not cross-origin pixels or runtime itself.
- GPU recon keeps unique canvas identities and rejects ambiguous selectors.
  Fast QA measures each reference surface after scroll activation; offscreen or
  invalid crops remain incomplete, and repeated selector names no longer share
  frame artifact paths. A static motion sample alone still does not certify an
  untested scroll or interaction effect.
- Font parity samples corresponding visible direct text instead of unrelated
  ancestor wrappers; missing or different targets are inconclusive rather
  than falsely labeled as a font substitution. Declared-face load diagnostics
  remain separate from rendered-text parity.
- Hover verification reconciles every spec-declared selector against measured,
  documented-skip, or runtime fallback evidence. A selector omitted by a
  reduced fallback plan is incomplete, not silently covered; the repair plan
  retains that selector instead of reporting an empty queue.
- Scroll-position calibration now separates stable implementation failures
  from unstable-reference measurements. Both block acceptance, but the latter
  returns the existing unmeasurable status instead of blaming component code.
  Missing calibration metrics remain unmeasurable, and Lenis position receipts
  record achieved offsets after settling rather than requested targets.
- Selector-motion intermediate PNGs use lossless low-compression encoding.
  Focused decoded-pixel tests pass; a sample encoding operation was faster,
  but an end-to-end runtime improvement has not yet been measured.
- The clone entrypoint now directs minified-source lookup to bounded excerpts
  and long QA to one owner with changed-status reads. Fresh runs showed
  megabyte-scale line-grep output and repeated in-progress QA reads; no
  token or wall-time reduction is claimed without a follow-up measurement.

### Review fixes

- Flag meaningful depth-limit DOM omissions at extraction so the scaffold refuses incomplete fresh structure; preserve intentional empty transparent pruning.
- Require an explicit same-pair reveal recovery before dismissing a first-pass failure; missing, skipped, or changed-category confirmation remains unmeasurable alongside independently confirmed failures.
- Keep unmatched section selectors in the repair queue even for passing or noise-limited widths; diagnose correspondence before attributing missing content, without changing saved pixel or height grades.
- Preserve section subtrees and scroller ancestors in JSX scaffolds; reject missing or explicitly truncated structure instead of emitting successful stubs.
- Match reveal text within semantic sections and report ambiguous coverage as unmeasurable; normalize equal numeric SVG stroke-dashoffset values across bare-number and px serialization.
- Route failing raw slice pairs through read-only background/displacement diagnostics before live style inspection; keep cropped alignment strictly diagnostic and require the final repair loop after source edits.
- Budget image-state scans by visible nodes with a separate total-node cap, retaining truncation as an attribution limit without changing pixel verdicts.
- Fingerprint authored implementation inputs during QA and check them at completion, including public assets, entry/config files, additions and deletions. Resolve recorded implementation roots relative to the command's working directory and block missing recorded directories.
- Keep scroll element names and class ordering as diagnostic evidence; compatible element drivers still require matching heights and measured scroll progress before lower-page slices can pass.
- Preserve query-distinct JavaScript bundles with collision-safe filenames and reject download counts that exceed the resources retained on disk.

### Release finalization

- Recon saves bounded specs for substantial scroll-inserted DOM and marks
  failed or scan-limited capture incomplete. Element-limited settled specs get
  one bounded retry, preserving both attempts.
- Captured-markup scaffolds retain inline SVG paint, mask gradients, responsive
  opt-out widths, and form hint attributes; collapsed hover-only decorations
  no longer masquerade as content reveals.
- Recon resolves reference paths in the caller's workspace before delegating to
  the browser host. Selector recordings retain raw clock/onset diagnostics;
  first captures check free space, and failed splash retries keep their raw
  attempts instead of overwriting evidence.
- No-scroll trajectories no longer count as passed physical-scroll checks.
  Reference-calibration navigation failures fall back to a labeled strict
  comparison instead of being reported as implementation divergence. The
  standalone resource mirror also runs under a host Python 3.9 interpreter.
- Asset metadata now retains captured `<head>` inline styles alongside linked
  CSS in source order, so custom properties and startup layout rules remain
  available to the clone; the CSS-preservation recipe requires both forms.
- Hover discovery retains failures as `UNMEASURABLE` with a diagnostic log;
  its CSSOM traversal now records style rules even when Chrome exposes an empty
  nested `cssRules` list, so observed `:hover` selectors cannot disappear. A
  speculative sample with zero measured targets and no runtime-verified fallback
  is incomplete, even when every selected target was absent or skipped. The
  live CSSOM extractor prioritizes visible activation nodes ahead of dormant
  library rules for the bounded sample, while retaining the latter as evidence.
- Splash distribution calibration now engages only on independently observed
  reference noise. Its high-percentile match is structural evidence, not a
  temporal pass when strict frame SSIM fails; the wrapper reports the remaining
  timing gap as unmeasurable instead of certifying the transition.

- Reference source search now prints bounded literal excerpts with exact
  locations and explicit omission counts instead of entire minified lines.
  Recon adds a compact loader lifecycle summary while retaining raw markup;
  terminal motion output keeps verdicts but limits frame rows. Full evidence
  and verification thresholds remain unchanged.

- Compact QA reports expose iteration scope and acceptance eligibility.
  Repair plans preserve health-first failure causes and reject incomplete
  motion wrapper logs without a completion sentinel as acceptance evidence.

- Release documentation separates static, functional, calibrated-motion and
  strict temporal evidence. Initial-load guidance distinguishes dependency
  readiness from animation phases without converting a failed first-paint
  comparison into a pass. Token-cost guidance keeps local computation,
  model context, and later repair work distinct.

- Live motion recordings request the comparator's capture FPS when the host
  advertises it, and retain an unmeasurable cadence receipt instead of treating
  duplicated extraction frames as native timing evidence. Older recorder
  command lines remain compatible; unsupported native cadence is not a pass.

- Asset transfer can preserve verified observed raster-image response bodies
  or replay their allowlisted negotiation headers. Source URL query variants
  remain distinct; image filenames alone are not pixel-fidelity evidence.

- Click motion checks can measure an explicitly selected rendered ancestor,
  such as the full page for a navigation overlay, without loosening hover
  target binding. Verification guidance distinguishes trigger-only pixels
  from the controlled panel's fidelity.

- Motion recording consumers resolve the producer's MP4/WebM path, reject
  unavailable or ambiguous inputs, and reuse the same resolver for reference
  calibration. The repair queue now includes canonical intro/scroll/hover
  verdicts and distinguishes unmeasurable captures from measured divergence.

- The existing routing plan now tracks missing and unverified interactions,
  including navigation outside animation registries. Builders validate risky
  behavior early instead of deferring every motion check until final QA, and
  GPU ports pin observed renderer revisions rather than only major versions.

- Click QA reports absent or malformed discovery evidence as `UNMEASURABLE`,
  not a successful no-interaction skip. Interaction guidance now preserves
  reversible overlay lifecycles, consent dismissal, and time-sensitive input
  evidence without imposing site-specific timing constants.

- Recon now preserves bounded pre-settle overlay markup and lifecycle evidence
  before reloads. Motion QA routes transient native/CSS/rAF loaders to splash
  checks independently of WAAPI; clone guidance requires initial-load behavior
  and the exit-to-interactive handoff, not only settled markup parity.

- Structural-motion verification no longer falls back to a selector from an
  older reference site. It now requires an explicit selector and reports
  `INCOMPLETE` when none is available, preventing empty target sets from
  becoming authoritative evidence.
- Scroll-motion extraction now records computed mask/clip values and class
  changes, so CSS-variable rings and class-driven states remain visible to the
  plan. Trajectory QA samples three fractional points inside discovered
  pin/sticky intervals instead of rounding one midpoint to a whole percentage.
- Motion QA now distinguishes missing or malformed recon evidence from a valid
  no-motion result, accepts sweep-observed scroll effects explicitly, and
  describes scroll verification as settled-position comparison rather than
  elapsed-time video. Reveal matching keeps animated `aria-hidden` visuals and
  uses the attribute only to break otherwise exact duplicate matches.
- Fast recon and QA now measure and scroll element-backed Lenis pages through
  the active Lenis instance, exclude its wrapper/content pair from clipping
  warnings, and reload after each viewport change so responsive scroll limits
  cannot leak across widths.
- Component extraction now resolves a compatible Bash and an explicit Python
  interpreter (preferring the checkout virtual environment), so macOS system
  Bash and missing `python` aliases no longer break the default clone flow.

- The standalone capture route now performs its dependency preflight directly
  from `ui-capture/SKILL.md`; the redundant `standalone-driver.md` hop was
  removed, reducing the default mandatory read path from two documents to one.

### Added

- `python -m ui_clone.teardown <ref-dir> [--out PATH]` (also `ui-clone
  teardown`) writes a deterministic, offline `TEARDOWN.md` from the artifacts a
  run already produced: recon status, reconstruction risks, page
  structure, typography and tokens, a motion inventory, verification status,
  and gaps. Each motion row is tagged CONFIRMED (runtime and spec/bundle agree),
  OBSERVED (runtime only), or INFERRED (spec/bundle only) and cites its source
  artifact, so the `decode` job has a readable deliverable.
  Current fast artifacts (`recon.json`, `tokens-1440.json`, `motion.json`, and
  `fast-qa.json`) are primary; legacy extraction artifacts remain readable but
  are not required.
- Large WebGL/2D canvases are captured as reference evidence
  (`canvas-reference-capture.sh`, ~6 frames over ~2s, `canvas-reference.json`)
  and checked by the `canvas-motion-compare` verification row
  (`ui_clone.canvas_motion`): placement and size, whether it animates, and
  palette parity with the same tolerance as the section palette check. An
  animated canvas replaced by a static or recolored substitute fails. Both
  captures wait out a measured intro overlay (`lib/intro-settle.sh`) so they
  sample the canvas, not the intro screen.
- A pre-navigation probe (`scripts/extract/preload-probe.js` via agent-browser
  `--init-script`, `capture-preload-probe.sh`) records IntersectionObserver
  options, targets, and first intersections, requestAnimationFrame volume, and
  scroll/resize/pointer listener registrations into `preload-probe.json`;
  it runs during recon, TEARDOWN.md lists its observations as OBSERVED, and
  motion wires may cite it as reveal-threshold evidence.
- Comparative benchmark tooling for maintainers (`ui_clone.comparative_bench`
  scorer and aggregator, `docs/comparative-benchmark-run-procedure.md`): a
  neutral pixel/SSIM/source-purity scorer for independently captured runs.
  Source purity is the share of the impl's normalized CSS rules found in the
  reference, so reuse survives re-bundling; HTML structure overlap is
  reported separately. No benchmark runs are included.

### Changed

- Recon now returns `partial` and exits nonzero when any required evidence row
  fails while still collecting independent artifacts. Explicit
  `--intent clone|capture|decode` prevents terminal capture/decode work from
  being mistaken for an unfinished clone by completion hooks.
- Targeted Fast QA writes `fast-qa-iteration.*` and cannot replace final-scope
  acceptance evidence. Runtime-health failures stop before visual sweeps, and
  known reference WebGL/WebGPU surfaces fail closed when clone liveness cannot
  be measured.
- Ordinary visual-debug scroll sweeps no longer reap unrelated browser
  sessions. Repair-plan schema v2 uses checkout-absolute script commands,
  rejects malformed/empty QA, and reports `queueEmpty` instead of claiming
  clone completion.
- Public skill and plugin copy now reflects the three actual task routes, the
  optional Codex hook boundary, whole-page QA scope, and measured-or-labeled
  values. Per-section prose specs and per-section delegation are no longer
  mandatory defaults.
- Comparative benchmarks now use an explicit serial browser boundary with a
  screenshot-capable preflight, prefix cleanup, verified orphan Chrome reap,
  and fail-closed recovery. Fast recon closes its owned session on fatal paths,
  while repair plans preserve click target names, route unmeasurable captures,
  ignore valid GPU skips, and retain viewport/scroll context for diagnosis.
- Fast QA now isolates GPU hide rules per selector and verifies the computed
  canvas visibility before accepting a DOM-only capture. Invalid utility-class
  selectors can no longer invalidate the generic canvas mask. Infinite DOM
  animations are paused at a shared phase immediately before paired slice
  screenshots, while finite reveal animations retain their normal settlement
  path.
- Fast recon now emits queryable, identity-preserving selectors for Tailwind
  arbitrary, variant, and slash class names. Reveal confirmation also keys the
  second pass by stable candidate identity and failure category instead of
  truncated text, so two different same-text nodes cannot manufacture a
  confirmed failure.
- Click capture now generates document-unique, ancestor-qualified selectors
  and prevents manifest ID/file collisions. Click video verification passes
  selectors through JSON, targets the recorded match index, and requires a
  structured successful action receipt; selector errors and missing targets
  are `UNMEASURABLE`, never a visual pass.
- Component extraction now captures authored CSS metadata before generating
  the scaffold, allowing responsive and stateful rules to own their properties
  instead of freezing 1440px computed values inline. Targeted Fast QA retries
  no longer silently add all three desktop-band widths.
- `python -m ui_clone.fast repair-plan` turns Fast QA, click-video, and scroll
  trajectory failures into a compact source-repair queue with diff diagnostics
  and minimal rerun commands. `CLICK_TARGET_IDS` reruns one failed interaction
  without recording every click target again.
- **The clone flow is now measure-then-build, verified once at the end.** A
  2026.feconf.kr pilot showed that measured reconstruction with CSS reuse
  disabled could finish in about 30 minutes, while the older gated pipeline
  ran for hours without finishing. The new default uses that evidence:
  `python -m ui_clone.fast recon` preloads probes, waits out intro overlays, and
  writes the surface map (DOM / WebGL / WebGPU / canvas / video), live motion
  parameters, design tokens at 1440/768/390, and a computed-style spec per
  section; the agent routes surfaces, builds one component per section from its
  spec (CSS preservation when the site ships scoped or authored CSS), replays
  GPU effects as local modules, composites them, and runs
  `python -m ui_clone.fast qa` once: heights first, then per viewport slice at
  three widths the DOM layer strictly with canvases hidden and canvas-drawn
  content loosely (SSIM and palette), plus GPU motion and palette per surface.
  Recon detects references that pick a random theme per load (2026.feconf.kr
  alternates orange, pink, and blue), and QA reloads the reference until it
  shows the clone's theme, recording palette parity as inconclusive when it
  never does. On that page it passes the comparison baseline at every width and
  fails the earlier gated-pipeline clone on height, lower sections, and a
  static hero canvas. Recon also records wrappers that clip their own content
  (2026.feconf.kr lays out 13,236px but a script clips it at 5,219px, hiding
  the footer) and marks the sections below the clip as not visible. QA
  labels the DOM strategy from `--impl-root`: captured post-hydration markup
  injected as a string is allowed (the captured-markup fast path) but reported as
  captured markup, never as a component rebuild. QA now closes its browser
  sessions; leaked ones had slowed a later CI run into timeouts. QA also checks
  that the clone runs a live WebGL/WebGPU context over every reference
  WebGL/WebGPU region: a 2024.feconf.kr clone kept the captured three.js
  canvases dead, drew its sun sphere on a 2D canvas, and passed the frame
  comparisons because the original shader moves slowly. The CSS-preservation
  and GPU-track docs now say captured canvases are empty and that each such
  surface is ported, not approximated. Before the width sweep, QA now runs
  health checks ported from the strict pipeline: impl reachable, served build
  matches `dist`, no unresolved imports (now ignoring bundler suffixes such as
  `?raw`), no blank first viewport or locked `body` opacity, no console or
  hydration errors the reference lacks, and no mobile horizontal overflow.
  The motion scripts final QA runs no longer depend on strict artifacts:
  hover-state-compare silently skipped every default-mode run for lack of
  `regions.json`, click-state-compare had no fallback, and video-motion-compare
  treated every signal as absent without `verification-plan.json`; they now
  discover hover and click targets live and read signals from `motion.json`.
  `hover_probe` moves out of `ui_clone/gates/`. A new `default_done` Stop and
  declaration hook blocks ending a default-mode clone, or committing or
  opening a PR for it, while `fast-qa.json` is missing, failing, or older than
  the implementation source (once per stop; `UI_RE_SKIP_DEFAULT_DONE=1` for
  humans). Codex default mode runs without hooks, so there the rule stays in
  the docs. Fast QA now also checks desktop-band widths 1024/1280/1600
  (heights and the DOM layer; `--band-widths none` skips them), typography
  (weight, size, line-height, letter-spacing, transform, style of matched text)
  and broken images at every main width, and at 1440 used `@keyframes`, scroll
  reveals, and hover transitions that must produce a style change. The reveal
  check counts any element hidden at load that appears on scroll: 2024.feconf.kr
  attaches its reveal transition in JS only at trigger time, which an
  earlier transition-declared filter missed (58 candidates, 0 kept). QA
  was not self-consistent: 2024.feconf.kr compared against itself failed
  slices captured 0.15s after a scroll (reveals mid-animation, SSIM 0.894) and
  up to 24 of 44 reveal pairs. Each slice now waits until two consecutive
  shots (canvases hidden) match, capped at 3s; motion checks run on the
  freshly loaded pages before the image check scrolls everything into view;
  reveal pairs are sampled side by side per offset, matched by element size
  as well as text (short labels matched decoys and always-visible ancestors),
  and a failing pair must fail again after a reload. The reference now passes
  against itself twice at every width. The skill's mandatory
  reading drops from 68,489 to about 4,100 words. Recon probes and the GPU
  extraction path now ship as repository-owned implementations.
- `forensicPreservation` is required on more sites than CSS-Modules builds:
  styled-component hashes, Next.js static CSS chunks, and pages whose rules
  mostly come from authored CSS now add to the score (Tailwind is excluded),
  with a higher threshold when no reference CSS was captured.
- Fast QA records each reference slice twice and derives bounded AE/SSIM noise
  floors before a clone can fail; selector video checks now self-calibrate by
  default. Fresh motion runs cannot reuse a completed run's scroll frames, and
  only an explicitly incomplete run may resume its nonce-bound capture. Widths
  run through two isolated workers by default, and 1440px slice evidence is
  attributed to recon sections for quick diagnosis.
- `python -m ui_clone.fast gpu` provides a focused post-compositing live-context
  check before the full sweep. The component extraction wrapper turns settled
  DOM and computed styles into deterministic section TSX as an alternative to
  whole-page captured-markup injection.

### Removed

- Removed the legacy strict pipeline and its gate driver, continuation/goal
  state, verification-plan dispatcher, strict-only hooks, formal models,
  subagents, docs, and tests. The pre-removal implementation remains available
  in Git history; the supported product flow is now fast recon, measured
  per-section construction, compositing, and one final QA.
- Removed the orphaned strict ref-vs-ref CI script, whose deleted check targets
  made it unusable after the pipeline removal.

### Fixed

- Color grounding checks placement: a reference color used in a different
  section (a footer accent painting the hero) fails when it covers a
  hero-sized area. `SECTION_CAPTURE_REF_CALIB_EXTRA_LOADS=N` adds independent
  reference loads so a theme that varies per load is sampled; palette parity
  clusters reference samples (Lab join distance 50) and applies the tolerance
  per cluster, so a blue/orange reference no longer lets a pink clone pass.
- A dynamic (ref-varying) section now also gates on dominant-color palette
  parity (`ui_clone.section_palette`, k=6 Lab colors; fail when impl's
  distance to the nearest ref sample exceeds 3x the ref-vs-ref spread + 15).
  A live FEConf 2026 run passed a full-viewport WebGL hero reimplemented as
  static pink bands against a blue original (89 Lab units apart) because the
  ref's own motion raised the AE/DSSIM ceiling.
- The WebGL/canvas clonability mitigation no longer reads as "pixels don't
  matter": placement, size, palette, and motion character must match, and a
  static or recolored substitute fails.

## [0.8.16] - 2026-09-26

### Fixed

- On Linux the hook fast path (`hooks/shim.sh`) could stall for tens of
  seconds on large payloads, and a hook the host skips leaves enforcement off.
  The external `agent-browser … open … http` check used a regex that glibc runs
  in quadratic time (23.6s per run on a 460KB payload); it is now a linear awk
  scan behind a keyword check (0.03s). The command-field regexes use an
  equivalent form about 40% faster on glibc. Timing tests use documented
  budgets that catch super-linear steps on Linux and macOS.

## [0.8.15] - 2026-09-25

### Added

- Step 5c-d clonability risk report: `python -m ui_clone.clonability
  <ref-dir>` reads existing capture and extraction artifacts (no browser) and
  writes `clonability-report.json` with evidence-backed risks (intro overlay
  with its measured exit, WebGL or large canvas, hero or heavy video,
  scroll-linked and in-view motion volume, paid fonts, third-party iframes as
  cautions; bot challenge and recorded `unclonable_reasons` as blockers), each
  with impact and a mitigation. Risk ids derive from the evidence, and a
  decision carries across re-runs only while id and evidence match. The agent
  relays the summary right after capture and stops only on a blocker; before
  generation the Stop hook releases that turn and names what to send. Only the
  user decides: a Claude prompt line `ui-clone decide <risk-id> proceed|stop
  <note>` (quoted, empty/placeholder, or conflicting lines are not recorded) or
  `--decide` in their own terminal. The CLI refuses `--decide` under agent-host
  environment markers (Claude Code `CLAUDECODE`/`CLAUDE_CODE_ENTRYPOINT`, Codex
  `CODEX_THREAD_ID`/`CODEX_CI`/`CODEX_SANDBOX*`), so a `script`-faked TTY does
  not pass; agent Bash is denied any `--dec…` form (continuations joined) and
  any clearing of those markers next to a clonability call, abbreviations are
  off, and agent scripts may not call the recorder. The Phase-2 driver runs it, `pre-generate` requires it current
  (its inputs include the recorded `unclonable_reasons`) with every blocker
  decided by the user (warn-only only for a run that passed `pre-generate`
  before any report was recorded in `pipeline-state.json`), Bash
  overwrites/deletes of the report (glob forms included) are denied, the
  generation-planner carries the cautions into `clonabilityMitigations[]`,
  which Step 7 follows, and `runtime-dom-parity-check.sh` /
  `hover-fallback-probe.sh` wait the measured intro exit before sampling. A live run found an intro overlay,
  a WebGL canvas, and reveal-heavy motion only at closeout.

### Fixed

- A `pre-generate` wire-grounding failure names the selector the source row
  records (or that no row has the `sourceId`), and `enrichment.md` requires
  copying the row's `target`/`selector` verbatim with one wire per row. A live
  run stalled at `generation-plan enrichment` because the planner joined
  several selectors into one wire and the message said only "absent".
- The agent-script guard no longer blocks the plugin's own scripts when a
  skill runs them from the install-marker checkout (`./install.sh --no-deps`)
  while the hook runs from the host's installed copy. A script is exempt only
  when its whole checkout's shipped code (`ui_clone/`, `scripts/`, `skills/`,
  `hooks/`, `bin/`, runtime residue aside) is byte-identical to the installed
  plugin with no extra files, since shipped scripts load siblings and
  `ui_clone` from their own tree; skill trees the install omits (internal
  skills such as `benchmark`) are left out of the compare and never exempt.
  The verdict is cached under `~/.cache/ui-clone-skills/` by a stat
  fingerprint and reused only for files at least 2s older than it. An edited sibling or
  module, a partial copy, or a loose copy is still denied, so repointing the
  marker does not widen trust.
- `install.sh` refreshes the user-scope Claude install (`plugin update
  --scope user`); run from a project with its own local install, a bare update
  refreshed only that one and left the user scope on the old version. A
  refresh no longer runs `plugin enable`, so a user-scope disable (the plugin
  enabled only in clone projects) survives reinstalls instead of loading the
  hooks into every session again. The stale-cache recovery (evict, then
  `plugin install`, which enables) restores a user-scope disable afterwards.
- Hooks run only for the session that owns a ui-clone run, so the plugin can
  stay enabled globally. Invoking a skill (prompt, `Skill` call, or a
  `python -m ui_clone.pipeline` shell call) records
  `tmp/.ui-re-sessions/<sha256(session_id)>`; `hooks/shim.sh` starts Python
  only for that session while `tmp/ref/*/` run state exists, for a session
  already recorded on a ref dir, for the session's own external-browse crumb
  or continuation receipt, and for any `agent-browser open http…` command (the
  off-pipeline detector). Other sessions in the same folder exit in the shell.
  A payload without a `session_id` keeps the folder-based activation. `pre_bash`
  now guards the ownership records like the other enforcement state. A
  PreToolUse shell command (`command` or Codex `cmd`, string or argv array)
  claims when any segment runs a ui-clone command — `-m ui_clone[.pipeline|
  .gate|.goal|.state|.scoped_check|.scoped_diff]`, `node bin/ui-clone`/
  `ui-clone` with a run subcommand or URL, or a visual-debug script — through
  `uv run --project`, `bash -lc`, `sudo`, `xargs`, loops and similar wrappers,
  so Codex runs are enforced. A segment led by a non-executing command (echo,
  printf, grep-family, cat-family, sed/awk, jq, read-only git, `bash -n`, a
  comment) does not claim, nor do descriptions or tool output; a false claim
  only turns enforcement on, so ambiguous text claims. After `/clear` or in a new
  session the WIP resume notice appears again and asks the agent to re-invoke
  the skill (no auto-claim), and a user's `ui-clone decide` prompt reaches the
  recorder from any session. The external-browse pre-filter is linear-time, so
  large payloads no longer stall the hook.
- `install.sh` no longer enables the plugin when `claude plugin list` fails,
  installs at user scope when only a project/local install exists, and honors
  `CLAUDE_CONFIG_DIR` (as does post-push-refresh). The push hooks skip the
  separate value of `--work-tree`/`--git-dir`/`--namespace`/`-C`/`-c` when
  finding `push`, expand `~`/`$VAR` in `-C` (a relative one against a leading
  `cd <dir> &&`), and block rather than skip every
  check when that directory cannot be entered or python3 is missing.
- The pre-push version check compares against upstream only: an unpushed
  release stays exactly one step above upstream (next patch, minor, or major)
  across local reinstalls, and a version further ahead is blocked. The old
  "already installed on this machine" block made every local reinstall demand
  another bump.
- Gates no longer pass on artifacts that only claim success. Block-severity
  verification-plan rows reject a self-declared `skip`/`warn` unless it matches
  what the producer emits; a `.json` artifact that does not parse to an object
  fails instead of being scanned as text; a block row without `produces` fails.
  List-root `regions.json` is checked like the object form, malformed
  `transition-spec.json` fails the `spec` gate, `bundles/` needs at least one
  `*.js`, and list-root plans or non-numeric counts return fail rows instead of
  tracebacks.
- Hooks fail closed in more cases. The Stop hook runs the current gate before
  generation even when an impl root exists; a non-object `verify-stamp.json`
  blocks; `Gate.run` records state-file corruption as `state-corruption`
  instead of silently resetting the cursor. The declaration and section-compare
  guards check every active ref, match quoted script paths and
  `uv run python -m ui_clone.measure section-compare`, and recognize git global
  options and shell wrappers (`git -C dir push`, `{ git push; }`, `nohup`,
  backticks). The Bash write guard covers `>|` and `cp`/`install`/`rsync`/`mv`/`ln`
  destinations, the static-mirror guard covers any `impl/**.html` download, and
  the scaffold guard covers `npx -y`, `pnpm`/`yarn dlx`, `bunx`, and
  `git clone URL impl`. Phase 2 aborts when a producer script is missing.
- `capture-scroll-eval.js` accepts a small document shrink during the end
  probe (the browser clamps to the new end) but reports `document-collapsed`
  when the page collapses, so a scroll-lock or re-render cannot ship a
  truncated capture as complete.
- `ae-compare.sh` prints `AE=NA STATUS=ERROR` and exits 2 when ImageMagick
  fails instead of reporting `AE=0 STATUS=PASS`, and normalizes quantum-scaled
  AE; the `auto-verify.sh` fallback counts missing impl screenshots as failures
  and never passes with zero comparisons.
- `review.sh` judges pytest by exit status; `post-push-refresh.sh` validates the
  downloaded installer before replacing the install dir and warns on failure;
  push detection matches `git -C`/`-c`/`--no-pager` forms; `capture.sh` names
  the failing stage in `capture-error.json`; Codex hook commands end with
  `|| true` like the Claude manifest, with a manifest parity test.
- Docs: `hydration-check.sh` takes the ref dir as its third argument, runnable
  `agent-browser` commands carry `--session`, one-line evals use IIFEs, "Step
  5e" means only capture verification, `bundle-analysis.md` routes through
  5c-b/5c-c, and artifacts no gate reads are no longer labelled gates.

### Removed

- Unused `scripts/verify/lib/roi_video_registration.py` and
  `scripts/extract/_ast_extract.py` (with its only test).

## [0.8.14] - 2026-09-25

### Changed

- Scoped clones reject reference bundle hotlinks from any host while keeping
  the asset URLs AGENTS.md "Source fidelity" requires. `element-state-capture.sh`
  records the script/stylesheet URLs each side's page loaded (Performance
  entries with `script`/`link`/`css` initiators plus `<script src>` /
  `<link rel=stylesheet>`, classified by kind or `.js`/`.mjs`/`.cjs`/`.css`
  extension) as manifest-level `codeResources`, normalized (query and
  fragment stripped, content-hash file-name segments collapsed). An `impl`
  capture is refused, and `scoped_check` fails (`impl-loads-reference-code`),
  when the impl page loads a resource in the reference inventory or any code
  from a non-first-party origin that served reference code (a Contentful /
  CloudFront / jsDelivr host included); third-party code the reference never
  loaded (analytics, a locally installed library) is unaffected. The
  reference-host rule now refuses only non-media loads (scripts, stylesheets,
  iframes, fetch/XHR, documents); image, video, and font hotlinks from the
  reference host are allowed, and stylesheets from font services (Google
  Fonts, Typekit, and similar) count as font assets rather than reference
  code, while scripts from those hosts still count as code. `capture-manifest.json` is schemaVersion 2; a
  schemaVersion 1 manifest is reported as `<side>-manifest-schema` with the
  re-capture instruction instead of "missing", and an impl capture without a
  current reference inventory is refused with the capture order.
- The scoped-evidence producers ship with a release hash manifest,
  `ui_clone/scoped_producers.sha256.json` (`ui_clone/computed_style_diff.py`,
  `element_capture.py`, `scoped_diff.py`, `scoped_frames.py`,
  `scoped_provenance.py`, `scripts/extract/element-evidence.sh`,
  `element-state-capture.sh`; hashes of content, never paths, so version bumps
  and plugin cache directories do not change them). `scoped_check` requires
  the module/driver hashes recorded in every manifest entry and in
  `pixel-perfect-diff.json` to equal the manifest AND the installed files
  (`producers-modified`, `impl-frame-producer`, `diff-provenance`).
  `python -m ui_clone.scoped_producers --check` is wired into
  `scripts/ci/review.sh` (`review_checks.py scoped-producers`) and
  `tests/test_scoped_producers.py`, so a producer edit cannot ship without
  `python -m ui_clone.scoped_producers --write` (documented in
  `docs/agent-cli.md`); the Bash hook denies `--write` outside a checkout of
  this plugin.
- Target sanity for `element-target.json`. `element-evidence.sh` (schemaVersion
  2) records `matchCount`, `visibility` (`display`, `visibility`, `opacity`,
  `hiddenBy` from the element and its ancestors), and `visible`, and writes
  nothing when the selector matches 0 or 2+ elements, the box is under
  `TARGET_MIN_SIZE` 8×8 CSS px, or the element is hidden; a trigger-opened
  container is probed and captured in its open state. `element-state-capture.sh
  clip` applies the same rule and records it per clip; `scoped_check`
  re-validates the record (`element-target-sanity`, `element-target-schema`
  for a schemaVersion 1 record) and every clip entry (`<side>-target-sanity`).
  Hooks still recognize a schemaVersion 1 record as a scoped run so an
  in-flight run keeps its exemptions. The pass output, the JSON `target` key,
  the Stop hook's pass line, and closeout.md's scoped report requirement now
  surface the resolved selector, match count, and bbox so the user can confirm
  the intended element.
- Scoped clones now prove implementation provenance, closing the earlier
  provenance follow-up. `element-state-capture.sh` inventories the resources the
  page has loaded (Performance resource entries plus script/link/iframe/img/
  media element URLs) and refuses an `impl` capture whose page is on the
  reference origin or loaded anything from the reference host or its
  subdomains; the origins are recorded per frame (`resourceOrigins`) and
  re-checked by `scoped_check` (`impl-frame-loads-reference`). `python -m
  ui_clone.scoped_diff` runs the page-level `proxy-mirror-check.sh` and
  `bundle-paste-check.sh` against the implementation root (both judge sources
  alone; `html-paste-check` / `css-mirror-check` need page-level artifacts and
  are not run) and scans the fingerprinted sources plus the app entry files
  (`ui_clone/scoped_provenance.py` `ENTRY_FILES`, now fingerprinted too) for
  reference-host loads, `documentElement.outerHTML` mirrors, `?raw` HTML
  mounts, and upstream proxies. The verdicts and findings are recorded under
  `noCheat`, the check outputs are fingerprinted as inputs, and `scoped_check`
  requires the recorded verdicts to pass and re-runs the scan
  (`impl-provenance`).
- The scoped computed-style diff covers the target's element subtree, not only
  the target: the capture eval records descendants in document order up to
  `SUBTREE_MAX_NODES` (40), each keyed by structural path `tag[i]/tag[j]`
  (index among element siblings; text nodes never count), with the shared
  `computed-diff.sh` property list. `computed_style_diff.diff_records` matches
  nodes by path; a node present on one side only, a differing descendant
  count, or a record without a subtree (an older capture) is a named row
  (`path`, `-` / `descendantCount` / `subtree`), never a silent skip.
  `<state>.computed.json` is schemaVersion 2 and `pixel-perfect-diff.json`
  schemaVersion 3; rows carry `path` (`""` for the target). Page-level
  `diff_styles` and `computed-diff.sh` are unchanged.
- Forging scoped evidence through the producer modules is denied at the
  natural tools and made tamper-evident. The Bash guard denies importing
  `ui_clone.element_capture` / `scoped_diff` / `scoped_frames` from an inline
  `python -c`, a `python - <<EOF` heredoc, `importlib` / `runpy`, or running the
  module file (raw-command match on import syntax; search verbs and `git
  commit` messages are exempt; `python -m ui_clone.scoped_diff|scoped_check`
  and `from ui_clone import scoped_check` stay allowed); the Write/Edit guard
  denies a script that imports them into a clone project (a checkout of this
  plugin is exempt). Every manifest entry carries a `producer` record (CLI
  entry, argv, module sha256, and the sha256 of the driving capture script,
  exported as `UI_CLONE_CAPTURE_DRIVER`) and `pixel-perfect-diff.json` carries
  `producerRecord` plus a `recordSha256` self checksum; `scoped_check` rejects
  `entry: "api"` records, a driver hash that differs from the shipped script,
  and an artifact edited after production. Threat model (documented in
  `docs/agent-cli.md` and `ui_clone/scoped_provenance.py`): a lazy or
  over-eager agent, not a determined one — a forge script the hooks never see
  or a reproduced checksum scheme is out of scope, as for every other
  hook-protected artifact.
- Page-level Phase D is achievable again: `comparison-fix.md` no longer tells
  the agent to write `pixel-perfect-diff.json` (hook-denied, consumed by no
  page gate) and `verification.md` D2 no longer asks for hand-made
  `ref-styles.json` / `impl-styles.json` (non-canonical, Write-denied). Both
  point at the commands that exist — D1 clip diffs and `computed-diff.sh`,
  whose exit code is the D2 verdict — and name `pixel-perfect-diff.json` as
  the scoped producer's artifact only. `ui-capture/comparison-page.md` Phase
  4A embeds the D2 table instead of a JSON file. Evals 26, 27 (ui-reverse-
  engineering), 2, 12 (visual-debug), and 6 (ui-capture) assert those commands;
  evals 2, 20, 54, 55 name `python -m ui_clone.scoped_diff` as the producer.
  `eval_grounding.py` drops the `ref-styles.json` / `impl-styles.json` doc
  contract.
- The enforcement-state Bash guard sees through quoting and interpreters. An
  escaped double-quote program (`python3 -c "open(\"...pixel-perfect-diff.json\",
  \"w\")"`) passed while the single-quote form was denied; every literal
  matcher now also runs on the shell-unescaped view, an inline program of any
  interpreter (`python -c`, `python - <<EOF`, `echo ... | python3`, `node -e`,
  `deno eval`, `perl -e`, `ruby -e`, `php -r`, `uv run python -c`) that mentions
  an enforcement or scoped-evidence file at all is denied (resolved shell
  words and heredoc bodies are searched; the sanctioned reads stay `cat`, `jq`,
  `grep`, and the status CLIs), and a `bash|sh -c '<program>'` / `eval`
  argument is re-scanned as a command (three levels). `tee`, `cp`, `mv`,
  `install`, `dd of=`, `ln`, and heredoc redirects already matched quoted
  targets; tests pin each form. The canonical producer commands are unchanged.
- Scoped evidence is accepted only when the hooks saw its producer run.
  `ui_clone/scoped_ledger.py` keeps `<ref-dir>/.scoped-evidence-ledger.json`
  (hook-protected like the evidence): the PostToolUse Bash hook
  (`post_verify`, Claude and Codex, same route) records the sha256 of the
  evidence file a producer owns after a Bash command that is exactly one
  canonical invocation — `element-evidence.sh`, `element-state-capture.sh
  clip|video` (script sha256 equal to the release manifest), or `python -m
  ui_clone.scoped_diff` (no `ui_clone/` shadow under cwd/project root) —
  alone: no `;`/`&&`/`|`/redirect/subshell and no `PATH`/`PYTHONPATH`-style
  override. `scoped_check` requires the current hash of `element-target.json`,
  both `capture-manifest.json` files, and `pixel-perfect-diff.json` under
  its producer (`evidence-unledgered`) and a ledger at all
  (`evidence-ledger-missing`), so a file written by a script the hooks never
  saw, a producer chained with a forge, or evidence made without the hooks
  fails; `element-capture.md` says to run each producer as its own Bash
  command. The Bash hook also reads a script file before running it (`bash
  x.sh`, `node x.js`, `./x.py`, `uv run x.py`, anything outside the plugin
  root, dependency trees excluded) and denies it when its content names an
  enforcement/evidence file, imports a scoped producer, or drives the
  recorder (`ui_clone/hooks/pre_bash_rules/agent_script.py`). Test fixtures
  ledger what they produce, as the hook would.
- The ledger records the producer commands a clone project actually runs.
  Before splitting the text it expands `$PLUGIN_ROOT` / `$CLAUDE_PLUGIN_ROOT` /
  `$CODEX_PLUGIN_ROOT` (and `${...}`) to the hook's own plugin root (refused
  when the hook's environment gives that variable another root) and `$(pwd)` /
  `$PWD` to the command's cwd; any other variable, `$(...)`, backtick, or
  newline leaves the command unrecorded. `uv run` takes value-less flags,
  `--directory`, and a `--project` naming the plugin root only (`--with`,
  `--python`, `--env-file` refuse); `UV_*` / `UI_CLONE_HOOK_VENV` /
  `VIRTUAL_ENV` prefixes are overrides. `bin/ui-clone` gains `scoped-diff`,
  the clone-project diff form (`node "$PLUGIN_ROOT/bin/ui-clone" scoped-diff
  "$(pwd)/tmp/ref/<target>"`; `python -m ui_clone.scoped_diff` cannot import
  `ui_clone` outside the checkout). `element-capture.md`, `comparison-fix.md`,
  `closeout.md`, `evidence-contracts.md`, and `docs/agent-cli.md` use the
  `$PLUGIN_ROOT` / `$(pwd)` forms, and `tests/hooks/test_scoped_ledger_docs.py`
  parses every documented producer command so docs and ledger cannot drift.
- Fetch-only reference bundles are inventoried. The capture eval records
  `PerformanceResourceTiming.contentType` (Chromium; empty elsewhere, no
  extra request) per resource, and a `fetch`/`other` load with a JavaScript,
  CSS, or wasm content type is code whatever its URL. Independently, an impl
  page that loads anything but media (fetch/XHR, `other`, iframe, document)
  from a non-first-party origin that served reference code is refused at
  capture and by `scoped_check` (`impl-loads-reference-code`, from the
  recorded `resourceOrigins`), so an extensionless chunk pulled from the
  reference's CDN is caught even without a content type. Media and font
  hotlinks are still allowed; the reference-host rule is unchanged.


- `ui_clone/section_compare_sections.py` (2716 lines) and
  `ui_clone/section_capture.py` (1566 lines) are split into cohesive sibling
  modules (`section_compare_{common,synthesis,merge,scoring,pairing,coverage,drift}.py`,
  `section_capture_{primitives,js,browser}.py`) by a pure move; both original
  modules stay as facades that re-export every symbol. The orchestration
  functions (`_capture_one`, `capture_matched_sections`, `_run_screenshot`,
  `_run_crop`, `_apply_reference_runtime_normalization`) stay defined in
  `section_capture.py`; helpers such as `_run_agent_browser` are re-exported and
  still patchable where facade functions look them up, but calls made from
  inside the moved `section_capture_browser.py` helpers resolve in that module.
- The skill documentation read path is measured by
  `scripts/ci/skill_read_graph.py` and budgeted by
  `review_checks.py skill-reads`. Rarely needed detail moved behind
  conditional links (`generation-modes.md`, `generation-audits.md`,
  `post-gen-state-loops.md`, `transition-patterns.md`,
  `boundary-collision-sweep.md`). Measured with the same tool against 0.8.13,
  the full-clone mandatory path drops from about 96.1k to 67.3k words,
  capture-only from about 5.1k to 1.2k, and single-mismatch visual debugging
  from about 15.2k to 0.9k. The graph counts bare `*.md` names and
  run/execute instructions as reads, and `review.sh` fails when a scenario
  exceeds its budget.
- Section-only, element-only, and trigger-opened (modal, drawer) requests are
  supported as scoped clones: resolve one target selector, keep the capture,
  extraction, and verification scoped to it, capture modal open/close evidence
  after the trigger, and report the result as scoped rather than page-verified.
  The automated pipeline has no selector option, so scoped runs follow the
  element-capture path.
- Scoped clones now complete on a gate: `python -m ui_clone.scoped_check
  <ref-dir> [--json]` (also `ui-clone scoped-check`) passes only on a valid
  `element-target.json`, matching `frames/ref/` and `frames/impl/`, a passing
  and fresh `pixel-perfect-diff.json`, and open and close evidence for
  trigger-opened UI; the Stop hook and the commit/push guard block a scoped
  run the session wrote until it passes.
- Scoped completion evidence is script-produced and recomputed, never
  agent-written. `scripts/extract/element-state-capture.sh clip|video` is the
  capture step for both sides (element-capture.md): it validates the
  agent-browser session origin, records the target's computed styles for the
  `computed-diff.sh` property list (`frames/<side>/<state>.computed.json`,
  list shared through `ui_clone/computed_style_diff.py`), crops the clip or
  extracts 60fps frames, and stamps `frames/<side>/capture-manifest.json`
  (page origin, session, timestamp, sha256 per frame). `python -m
  ui_clone.scoped_diff <ref-dir>` produces `pixel-perfect-diff.json` from those
  records (clip AE plus computed-style mismatches per resting state) with
  producer, property-list, input, and source fingerprints. `scoped_check`
  re-hashes every frame against its manifest, requires ref frames from the
  reference origin and impl frames from a different origin (a reference frame
  copied, linked, or captured from the reference site into `frames/impl/`
  fails even when pixel-identical), re-validates the diff's provenance and
  input/source hashes (freshness is content-based, not mtime-based), and
  re-runs the computed-style diff per row. Hand writes to
  `pixel-perfect-diff.json`, `capture-manifest.json`, and
  `.scoped-check-cache.json` are denied by the Write/Edit and Bash guards
  like `element-target.json`, and `ui_clone.element_capture` may not be
  driven directly. Before this, a Write of `pixel-perfect-diff.json` was
  already denied as a non-canonical ref artifact, so the documented
  agent-written Phase D was not achievable through the tools.
- Scoped motion sequences (`frame-NNNN`, `open-NNNN`, `close-NNNN`) are judged
  with the page-level video criteria instead of AE 0 per frame, which two
  independent recordings cannot reach: first-change alignment, arc timing
  within 18 frames, and per-frame SSIM ≥ 0.90 with a ±1 frame jitter retry,
  the values `scripts/verify/video-transition-compare.sh` and
  `lib/frame-align.sh` use (pinned by test). Resting-state clips stay at AE 0.
  Sequence verdicts are cached by frame content hash in
  `.scoped-check-cache.json` (two 180-frame 400×300 sequences: about 2 s cold,
  under 0.1 s cached), so the per-turn Stop hook recheck stays cheap.
- `operational-rules.md` adds "Cleaning up tmp/ref/": cleanup only on explicit
  request, after all gates, with a warning that resume and re-verification
  become impossible; `README_detail/security.md` and the pre-bash reset advice
  now say the same.
- Outcome evals grow by 27 cases across the three public skills; evals 2, 4,
  14, 20, 21, 22, 25, 54, and 68 are aligned with the current contract.
  `tests/test_skill_evals.py` validates eval schemas, and
  `scripts/ci/eval_grounding.py` (`review_checks.py eval-grounding`, wired into
  `review.sh`) fails when an eval names an artifact that no code or documented
  command produces.
- Runtime token cuts: SessionStart/PostCompact points at the relevant sections
  instead of four whole sub-docs (about 16k words per compact); the Stop hook
  repeats a one-line block for an unchanged failure signature (still blocking,
  same retry cap); component generation loads each section through a compact
  `jq` spec instead of reading the whole JSON and screenshot; mismatch-diagnoser
  and visual-debug-reviewer read only their contract sections;
  `SECTION_COMPARE_QUIET=1` prints only the verdict. bundle-analyzer,
  generation-planner, mismatch-diagnoser, source-forensics, and
  visual-debug-iterator run on sonnet; visual-debug-reviewer stays on opus.
- Restored rules lost in earlier trimming: a hidden or missing implementation
  target never proves a transition out of scope, desktop checks never retry at
  mobile widths, the visual-debug checker catalog with code-verified
  thresholds, and the splash calibration numbers.
- The `spec.py` capture-verification warning points at the section that
  actually exists (`transition-spec-rules.md`, Step 5e).
- `internal/` is fully gitignored again; the maintainer-only showcase loop
  that lived under `internal/onpixel/` is untracked (kept locally only), and
  `pyproject.toml` testpaths, `scripts/ci/ci-local.sh`, `scripts/ci/review.sh`,
  and the universality allowlist no longer reference it. CI passes with the
  directory present or absent.
- `ui_clone/section_capture.py` documents the pairing rule that an
  implementation capture is skipped when the reference capture of that section
  failed (the section reports as UNMEASURED instead), plus the facade
  patch-target pitfall; `tests/test_facade_patch_targets.py` guards both
  facades' `__all__` and the names tests monkeypatch.
- `ui_clone/section_guards.py` pins the `mask-coverage.json` contract: a
  section absent from the map (the `{}` foreground-roi manifest) is unmeasured
  and evaluates exactly as an explicit `0.0` row; gate outcomes are unchanged.
- `scripts/ci/check_universality.py` adds a bare-date rule for shipped code
  (`YYYY-MM-DD`, `YYYY-MM`, `YYYY-0X-XX` stamps in `.py`/`.sh`/manifests);
  dated lab notes in hooks, gates, and check scripts were reworded to timeless
  wording. Shellcheck SC2069/SC2034/SC2154 sites now carry explicit
  justifications or dropped dead assignments, with no redirect behavior change.
- Hooks recognize a scoped run (a fresh `tmp/ref/<target>/` with a valid
  `element-evidence.sh` record and no page-level marker): component writes for
  the matching target skip the page-level pre-generate gate, and the
  off-pipeline Stop and commit guards give way to the scoped completion check; `element-target.json` and the
  Stop retry ledger are protected from hand writes, the Codex SessionStart
  matcher includes `compact`, and the repeated Stop line names the failing items.


- Maintainer-neutral repository surface. `scripts/ci/check_universality.py`
  gains rules for personal home folders, Codex state outside host-config
  paths, terminal-multiplexer/workspace ids, personal project names, lab batch
  labels, the repository owner used as hook behavior, brand names
  (`navercorp`), benchmark corpus labels (`ebay-playbook`), and dated lab
  notes (`<N>-site loop`, `review YYYY-MM-DD`, `fable-YYYYMMDD` session
  labels); the scan now covers `.claude-plugin/`, `.codex-plugin/`, `.codex/`,
  and `docs/`. Workspace ids require a digit and an uppercase letter
  (`ws-client` / `ws-server` pass) and run labels `e2e-N` no longer match
  path segments, long ids, or file names. Allowlists are span-scoped: an
  allowed token appended as a comment no longer launders the rest of the line.
  Lab-note comments across `ui_clone/`, `scripts/`, `skills/`, `install.sh`,
  and `docs/` were reworded generically (no logic, regex, fixture, or test-id
  changes); the hover-coverage gate message now says "across observed sites".
- `scripts/loop/launch-stage.sh` takes the multiplexer CLI, workspace id,
  agent command, model, permission mode, and shell-prompt answer from
  `UI_CLONE_LOOP_*` environment variables instead of baked-in values, quotes
  every env value with `printf %q` in the printed commands, and keeps step
  numbering contiguous when the optional prompt-dismissal step is omitted.
- The maintainer-only OnPixel showcase loop moved from `ui_clone/` and
  `tests/` to `internal/onpixel/` (tracked via a `.gitignore` exception, not
  shipped); `scripts/ci/ci-local.sh` runs pytest, mypy, and ruff over it
  explicitly.
- `scripts/hooks/post-push-refresh.sh` derives the install.sh source from
  `UI_CLONE_INSTALL_SH_URL`, `UI_CLONE_REPO`, or the `origin` remote
  (`https://`, `ssh://git@github.com/`, and `git@github.com:` forms) before
  falling back to the canonical upstream, and prints a one-line stderr notice
  when a non-GitHub remote forces that fallback. Both push hooks read the
  installed-plugin key's marketplace suffix from
  `.claude-plugin/marketplace.json` (`name`) instead of a hard-coded owner.
- `scripts/verify/verify-loop.sh` honors `UI_CLONE_TRANSCRIPT` on any host;
  an unreadable value warns on stderr and skips the process criteria instead
  of silently falling back to the Claude Code transcript path.
- `.claude/settings.json` is no longer tracked (machine-local settings).
- Removed completed plans, superseded design notes, and stale run notes from
  `docs/` (`docs/superpowers/` plans and specs, scrub-wiring, unbake-v2 evaluation,
  claude-fidelity analysis, mobile-responsive unbaking design and patch).
- `tests/test_review_bash_compat.py` asserts `0 warnings` from `review.sh`
  again.

### Fixed

- Resolve direct dispatcher imports from the owning checkout and invalidate
  hover-check reuse when its reference absence evidence changes.
- Bound repair loops across worker handoffs, reuse running check jobs, and require
  comparable before/after evidence instead of repeated full verification sweeps.
- Separate checker repair from clone work and keep behavior-changing static
  diagnostics out of runtime parity claims. Align both hosts on targeted checks.
- Section capture pairs the live implementation crop with the reference's
  recovered scroll position in the non-frozen pass too (the implementation is
  always force-scrolled once the reference position is known, so bottom-anchor,
  flat-retry, and signal-recovery run only on the reference side).
- One failed section screenshot no longer aborts the whole section capture; the
  section is reported as UNMEASURED (capture failed) from
  `sections/capture-failures.json`. Dynamic-mask coverage now follows class-alias
  section ids instead of reporting 0.0 for them.


- Bind required-check dispatch to the active plugin package and load section
  capture policies without import failures.
- Preserve enclosing CSS at-rule conditions when recognizing source-authored
  state rules; keep background and mask replacements observable on animated nodes.
- Share bounded pre-navigation transport recovery across main, splash-state,
  and scroll capture; preserve navigation failure diagnostics without replaying
  the navigation or treating missing files as transient connection failures.
- Keep resolved hover-candidate receipts out of capture and hover-region
  inventories. Suppress absent descendant re-derivation only with fresh measured
  evidence; preserve activation checks and explicit positive obligations.
- Bring eligible offscreen video-only motion surfaces into view before frame
  sampling while retaining failure for non-advancing playback.
- Drive declared click selectors independently of the measured transition target;
  preserve action failures through the verdict even if unrelated motion occurs.
- Separate splash lifecycle settlement from periodic media and offscreen DOM
  churn; retain ancestor-opacity reveals and material visual replacements as
  absence-invalidating evidence, with conservative handling of older captures.
- Preserve the distinction between upstream-repository restrictions and public
  live-page extraction. Run-based skill audits keep clone workspaces read-only
  unless implementation work is separately requested.


- Capture changing scroll ranges through bounded browser continuations, preserve
  forward snapshot order, and reject incomplete or stale capture evidence.
- Require measured document endpoints in scroll completion and motion rollups,
  including delayed height changes and clipped semantic page content.
- Capture small CSS images, masks, posters, and generated pseudo-element assets;
  retain initially transparent assets and assign sections using DOM ownership.
- Distinguish failed, interrupted, and setup-failed full verification runs from
  partial iterations, with per-run receipt ownership and actionable recovery.
- Bound derived browser session names, preserve setup diagnostics, retry transient
  pre-navigation connection failures, and clear stale errors after capture success.
- Reach gated transition targets with bounded real scroll input, and retain
  measured absent automatic hover candidates only while their capture inputs match.


- Stop installing the three public Codex skills as additional direct copies
  under `~/.agents/skills`. Codex already discovers them from the installed
  plugin cache, so the direct copies produced duplicate unnamespaced entries;
  older `~/.codex/skills` symlinks could make each skill appear three times.
  Codex-targeted upgrades now remove only legacy direct copies and symlinks
  whose ownership can be proven, while preserving user-modified or unrelated
  skill directories.

### Known follow-up

- Scoped clones complete on `python -m ui_clone.scoped_check`, but the page
  pipeline still has no selector option: `pipeline verify`,
  `completion-report.sh --check`, and `goal --check-done` stay page-level, so
  the element-capture path (`element-state-capture.sh` + `scoped_diff` +
  `scoped_check`) is the supported scoped route. A `--selector` on capture /
  section-compare was evaluated and deferred: the capture and section-compare
  producers, their gates, and the verification plan all assume a page, so a
  minimal flag would either be cosmetic or fork the gate contract. Design
  note for the follow-up (not started): (1) add a `selector` field to
  `ui_clone/state.py` pipeline state and a `--selector` on `python -m
  ui_clone.pipeline ... capture` that `scripts/extract/capture-*.sh` pass to
  `element-evidence.sh` so `element-target.json` is produced inside the page
  run; (2) make `skills/visual-debug/scripts/section-compare.sh` and
  `ui_clone/section_compare_pairing.py` restrict the section set to the
  sections whose bbox contains the target when the state carries a selector
  (a new `scope` block in `sections/result.json` recording the selector and
  the sections kept); (3) make `verification-plan.sh`, `completion-report.sh
  --check`, and `goal --check-done` read that `scope` block and delegate the
  element-level verdict to `python -m ui_clone.scoped_check` instead of the
  page-level AE/SSIM sweep, while keeping the page gates (`hydration-check`,
  `font-parity`, provenance) unchanged; (4) let `pre_generate` /
  `select_scoped_ref_dir` treat a page run with a selector as scoped for the
  component-write exemption. Tests: a `tests/hooks/test_pipeline_selector.py`
  fixture that runs the state machine with and without `--selector` and
  asserts the section subset, the `scope` block, the delegated verdict, and
  that a run without a selector is byte-identical to today's artifacts;
  `docs/gates.md` gets the new artifact rows.
- Scoped provenance still trusts that the one visible element
  `element-target.json` names is the one the user meant (the pass output
  surfaces selector, match count, and bbox for confirmation) and that sources
  outside the fingerprinted set (component files, files named after the
  target, app entry files) do not proxy the site; `html-paste-check` /
  `css-mirror-check` stay page-level. Reference code detection covers loads
  by initiator kind, code extension, or reported content type, plus any
  non-media load from a non-first-party origin that served reference code; a
  bundle the reference fetched only through `fetch`/`other` from an origin
  that served no other code, on a browser without
  `PerformanceResourceTiming.contentType`, is still not inventoried, pages
  past the resource-timing buffer rely on DOM `src` collection, and a
  library CDN the reference also uses must be installed locally rather than
  loaded from that origin. The forgery guards target an over-eager agent
  using normal tools, now including inline programs in any quoting, nested
  shells, and scripts the hook can read before they run; the evidence ledger
  rejects files no producer command was seen to write. Out of scope: a
  script the hooks never see that edits the ledger itself, an interpreter
  shadowed on `PATH` by an earlier command, a path assembled from variables,
  or a forged release manifest written outside the hook's view. Scoped
  evidence captured before this schema (`element-target.json` schemaVersion
  1, `capture-manifest.json` schemaVersion 1) or before the ledger existed is
  named by `scoped_check` and must be re-probed / re-captured.

- Mobile-responsive clones still couple the inline-bake and un-bake passes:
  `scaffold-to-jsx.sh` bakes desktop-resolved computed styles inline, so
  `@media` rules in the reference CSS cannot re-flow the clone at mobile
  viewports. The investigated `@media`-aware forensic strip regressed desktop
  fidelity and was not landed; the remaining step is a real cascade resolver
  (specificity + inheritance + `@media`-off) that only un-bakes properties the
  reference CSS supplies. The unlanded design notes and their stale patch were
  removed from `docs/`. Design note for the follow-up (not started): (1) a
  new `ui_clone/cascade_resolver.py` that parses the extracted stylesheets
  (`tmp/ref/<c>/bundles/*.css`, `extracted.json` rules) with a CSS parser
  already in the lockfile or stdlib-only tokenizing, and for each scaffold
  node computes the winning declaration per property at the desktop viewport
  with `@media` blocks evaluated as off, honoring specificity, source order,
  `!important`, and inheritance for the inherited properties; (2)
  `scripts/extract/scaffold-to-jsx.sh` calls it and un-bakes only the
  properties whose desktop value the resolver reproduces from reference CSS,
  leaving every property the resolver cannot explain baked inline (so
  desktop fidelity cannot regress by construction); (3) the emitted component
  keeps the reference `@media` rules in a scoped stylesheet so mobile
  viewports re-flow; (4) `scripts/verify/verify-responsive.sh` (or the
  existing breakpoint sweep) gains a mobile AE/SSIM row. Tests:
  `tests/test_cascade_resolver.py` with fixture stylesheets covering
  specificity ties, `!important`, inheritance, and nested `@media`; a
  `scaffold-to-jsx` fixture asserting the desktop-rendered computed styles
  are unchanged before/after un-baking (the regression that blocked the
  earlier attempt) and that a mobile viewport picks up the `@media` values.

## [0.8.13] - 2026-09-20

### Fixed

- `install.sh`'s hook delivery probe correctly detected `claude plugin
  update` leaving stale, same-version cached bytes (Claude's plugin cache
  is version-keyed, and `update` has been observed to report success while
  not actually re-copying an unchanged-looking version directory) — but
  could only report it and tell a human to bump all six version files and
  reinstall, repeatedly hit across this project's own dev sessions reusing
  a version number. The probe now self-heals: on a detected mismatch it
  evicts the exact version-keyed cache directory (scoped to a path built
  only from hardcoded owner/plugin constants, gated on a sentinel file) and
  falls back to a raw `plugin install`, which reliably re-populates an
  absent cache directory the way `update` does not, then re-verifies once
  before failing. A version bump is no longer required to get a same-version
  content change actually delivered.
- `dom-scaffold.sh`'s per-node style allowlist dropped `transition-property`
  and `animation-name` before `scaffold_to_jsx.py` ever saw them, silently
  disabling Fix 21 (`_animation_state_targets`) for every element — the reset
  that turns a mid-animation-freeze capture (scroll-reveal, parallax,
  stagger) back to its rest state instead of baking the frozen frame in as a
  permanent inline style. `extract-dom.js` already captures both properties;
  they were just filtered out one step later. Found via a live
  `https://mobbin.com/` clone whose hero section rendered as a blank/white
  scroll region: several elements were frozen at partial opacity
  (`0.35`–`0.69`) and half-scale transforms from a live capture taken
  mid-reveal, with no signal left for Fix 21 to act on. Verified with a
  regression test that fails on the old allowlist and passes with the fix.
  Un-silencing Fix 21 also exposed a pre-existing gap in its own
  discriminator: `transition-property: opacity` alone was treated as proof
  of a mid-animation capture, but that marker is present on nearly every
  hover-fade element (`opacity-60 hover:opacity-100 transition`) at its
  legitimate static resting opacity, so those would now get brightened to
  1. Narrowed the reset to near-zero opacity (unambiguous) or a companion
  transform reveal on the same node (real scroll-reveal/parallax/stagger
  captures pair a fade with a positional/scale offset; a static design
  opacity does not) — with tests for the static-preserved, coupled-reset,
  and near-zero-reset-alone cases.
- `skills/visual-debug/scripts/section-compare.sh`'s pre-scroll round trip
  (down-then-up, to trigger lazy-loaded content before capture) permanently
  corrupts a page with a genuine one-way scroll latch (a generated
  `ScrollLatchDriver`-style controller that applies an end-state past a
  scroll threshold and has no code path to revert it — see
  `generation_plan.py`'s `scrollLatch.sites`). The round trip's return to
  `scrollY=0` never undoes the latch, so the "top of page" state handed to
  the capture phase stays corrupted (observed: an entire above-the-fold hero
  wrapper latched to `opacity:0`, producing a near-solid-color capture at
  the top of the page even though a fresh load renders correctly). Fixed by
  reloading — discards the corrupted DOM/inline-style state while the
  browser's asset/image cache (warmed by the round trip) stays intact. The
  reload runs AFTER Step 1's section-fingerprint enumeration, not before: an
  earlier version of this fix reloaded immediately after the round trip,
  which discarded the very lazy-mounted content the round trip exists to
  force in (fingerprinting reads `innerText`, which survives an
  opacity:0 latch, so enumeration can safely run on the possibly-latched-
  but-fully-mounted DOM first) and also silently dropped the
  overlay-dismiss/animation-pause/animation-finish/opt-in scroll-cap setup
  a fresh load discards, which every later live-page read (semantic-
  candidate matching, mask-rect detection, the capture itself) depends on —
  that setup is now re-applied immediately after the (correctly-placed)
  reload. Locked with a script-structure regression test. Cost: the reload
  adds `WAIT_REF` + `WAIT_IMPL` + `WAIT_LAZY_LOAD` (default ~14-16s) plus
  reload time to every run, multiplied per viewport in a fan-out sweep —
  unconditional rather than gated on detecting an actual latch, since a
  cheap top-of-page collapse detector was judged not worth the added
  complexity for a one-time-per-run cost.
- `skills/visual-debug/scripts/auto-diagnose.sh` derived its scroll-context
  branch from a diff image's parent directory name, which stayed hardcoded
  to `"static"` after the `static/scroll/` relocation below moved that
  directory's own diffs to `static/scroll/diff/`, so a percentage-crop diff
  from the new layout silently lost its scroll-to-percentage positioning
  and the diagnostic probe ran at scrollY=0 regardless of the real crop
  position.
- `scripts/verify/completion-report.sh`'s Tier-5 no-cheat table read
  `proxy-mirror.json`, but `proxy-mirror-check.sh` (and every other real
  consumer — `verification-plan.sh`, `build-decode-receipt.sh`,
  `check_inputs.py`) writes/expects `proxy-mirror-check.json`. The check
  itself always passed; the completion report just always reported it
  missing. A test asserting the old (wrong) filename masked this — updated
  to the real contract alongside the fix.
- `ui_clone.section_capture.should_pin_to_bottom` misfired on a coarse
  single-section match whose own height already spans most of the document
  (an impl page matched to one section instead of ref's granular markup):
  `top + height` lands near `scroll_height` regardless of where the section
  actually starts, so the heuristic pinned a whole-page section to
  `maxScroll` and scrolled past all real content into blank space. Real
  footers/near-bottom elements never approach half the document height, so
  excluding that case only removes the degenerate whole-page match. Added
  the regression coverage this shipped without.
- `scripts/extract/capture-region-artifacts.py`'s reference-side hover/region
  capture had no scroll-cap unlock, unlike `section-compare.sh` and
  `runtime-text-sequence-check.sh` which already carry one. On a site that
  gates its true scrollable content behind a wrapper with an inline
  `overflow:clip; max-height:Npx` style tied to real wheel-scroll input
  (feconf2026.kr's `#fc-scroll-cap`), every hover-candidate element below
  that cap sat outside the visible/scrollable bounds, so every region was
  reported present but unreachable ("selector matches N elements but none
  are hoverable") and the reference gate failed every run. Verified against
  the live site: `exit 2`, 0/3 regions captured before the fix;
  `REF_SCROLL_CAP_SELECTOR=#fc-scroll-cap` set, `exit 0`, 3/3 captured after.
  Same opt-in env var and the same instant, no-scroll-journey unlock
  mechanism as its two siblings — off by default.
- `skills/visual-debug/scripts/live-parity-sweep.sh` raced any reference
  page with a splash/intro overlay: the fixed `sleep 2` before the DOM
  census assumed every page settles within 2s, but an overlay's own images
  mount once and hold a constant count for its whole lifetime, then drop
  all at once on unmount — so on a page with a longer intro (found via a
  live `realfood.gov` clone whose intro runs ~3.44s) the census sometimes
  read the DOM mid-overlay and reported a false `image-count-drift`
  finding even though the settled DOM matched the reference exactly. A
  first fix (poll until the image count stops changing) was verified
  insufficient — the flat-then-drop shape reads as "stable" during the
  flat part and exits before the drop. Replaced with a poll for the
  overlay itself: any fixed/sticky, opaque, near-full-viewport element is
  the generic signature of a splash/intro/loading screen, bounded to 10s,
  with an immediate return when no such element is present so unaffected
  sites pay no extra wait. Verified against the live `realfood.gov` clone:
  `status: fail` (impl 90 vs ref 86 images) before the fix, `status: pass`
  (86/86 exact match) after.

### Changed

- `skills/visual-debug/scripts/batch-scroll.sh` moved its own scroll-sweep
  screenshots from `<dir>/static/{ref,impl,diff}` to
  `<dir>/static/scroll/{ref,impl,diff}`. Its cleanup step deletes every PNG
  in those directories on each run; sharing the plain `static/ref` path with
  `capture.sh`'s Phase 1 baseline (`static/ref/section-{0..4}.png`, required
  by the `reference` and `post-implement` gates) meant any anchor-mode run
  producing fewer PNGs than expected retroactively deleted that baseline and
  failed the reference gate on the NEXT run. `batch-compare.sh` and
  `dssim-compare.sh` prefer `static/scroll/{ref,impl}` and fall back to the
  legacy `static/{ref,impl}` layout when it's absent, so older captures
  still compare. `auto-diagnose.sh` above needed a matching update.
  `scripts/verify/auto-verify.sh`'s own impl-capture fallback path wrote to
  the legacy `static/impl/` unconditionally, so a ref dir that already had
  a `static/scroll/ref` (from an earlier `batch-scroll.sh` run) would have
  `batch-compare.sh` silently ignore the fresh captures in favor of
  whatever sat at the old path — updated to the same prefer-then-fall-back
  resolution. Updated the manual capture procedures in
  `skills/visual-debug/comparison-fix.md`, `verification.md`, and
  `docs/whole-page-dssim-viewport.md`, and `ui_clone/hooks/post_verify.py`'s
  diagnostic hint, which still pointed at the legacy paths.

### Known gap

- `skills/visual-debug/scripts/runtime-text-sequence-check.sh` has the same
  one-way-scroll-latch corruption class as `section-compare.sh` above (its
  final analysis reads page state after the same kind of down-then-up
  sweep), but splitting its single `agent-browser batch` call into two (with
  a reload between them, mirroring the `section-compare.sh` fix) breaks its
  extensive stubbed test harness: the fake `agent-browser` test double
  models exactly one batch call per session and returns its full canned
  response for each of the two real calls, doubling the result count and
  tripping the "batch result contained N/6 command results" retry loop (49
  test failures). Fixing this properly needs the stub harness itself taught
  to split its response across two sequential batch calls — left as a
  follow-up rather than shipped broken or rushed.

## [0.8.12] - 2026-09-17

### Added

- Opt-in `REF_SCROLL_CAP_SELECTOR` and `REF_RESET_SCROLLLEFT_SELECTOR` for
  reference sites that gate their true scrollable document height behind an
  inline `overflow:clip; max-height:Npx` wrapper tied to real wheel-scroll
  interaction, or that drift a plain `overflow-x: auto` carousel's
  `scrollLeft` as a function of elapsed wall-clock time (both observed on
  feconf2026.kr). Set the gating/scrollable element's selector on either
  variable to unlock it before capture. Off by default; read by
  `skills/visual-debug/scripts/section-compare.sh` and
  `skills/visual-debug/scripts/runtime-text-sequence-check.sh`.
- `scripts/ci/pre-push-security.sh` now runs `uv lock --check` ("Lockfile
  freshness"): every runtime `uv run` in this repo passes `--frozen`, so a
  `pyproject.toml`/`uv.lock` drift now errors outright at hook time instead
  of just costing a slow re-resolve, and `hooks/shim.sh` swallows that error
  silently — this is the only check that catches the drift before it ships.
- `install.sh`'s install-time hook delivery probe now also verifies that
  `[tool.uv] package = false` was actually honored by the installed `uv`,
  by checking the shared hook venv for the project's own dist-info after
  the probe's first real sync — rather than assuming any particular `uv`
  version supports the setting. An old `uv` that silently ignored it would
  otherwise reintroduce the cross-copy import race below with no signal
  anywhere.

### Fixed

- Every installed copy's `uv run --project` (hooks, `bin/ui-clone`, manual
  gate commands, `scripts/register-driver-session.sh`, the nested gate
  subprocess `run_gate` spawns for every hook-triggered gate) now shares one
  venv at `~/.cache/ui-clone-skills/hook-venv` instead of rebuilding a
  ~200MB venv inside each disposable version-keyed plugin cache copy on
  every reinstall or version bump. `[tool.uv] package = false` keeps that
  shared venv from installing `ui-clone-skills` itself as an editable
  dependency — an editable install's `.pth` is keyed by whichever `--project`
  synced last, so with several copies (Claude cache, Codex cache, a version
  bump, the dev checkout) sharing one venv, a concurrent hook from a different
  root could import the wrong copy's code or crash with `ModuleNotFoundError`
  (reproduced empirically under concurrent `--project` alternation). Every
  caller now also exports `PYTHONPATH` so `import ui_clone` resolves
  deterministically to the invoking root instead of whatever synced last,
  and passes `--no-dev --frozen` so the shared venv never picks up the
  dev-only toolchain (pytest, mypy, ruff, ...) and a lock drift errors
  loudly instead of re-resolving inside a copy that shouldn't be writable.
  `ui_clone/hooks/_common.py`'s `run_gate` — the single most-executed
  `uv run --project` in the system — was the one caller left behind by an
  earlier pass of this fix; found independently by three review passes.
- `scripts/verify/run-required-checks.sh`'s dispatch loop set `PYTHONPATH`
  only for rows whose plan entry declared an explicit `ENV:` prefix. The
  `replay-track-compare` row (block severity) declares none, so once
  `package = false` removed the editable install its top-level
  `from ui_clone.replay_track import ...` used to ride on, that row started
  failing every run with `ModuleNotFoundError` — reproduced empirically. The
  dispatch loop now sets `PYTHONPATH="$REPO_ROOT"` as a baseline for every
  row, matching every other `ui_clone.*` call this script already made.
- `hooks/shim.sh`'s fast-skip degrades to a bare `/tmp/ref` check when
  `CLAUDE_PROJECT_DIR` is unset (Codex, direct calls); a stray `/tmp/ref` on
  the machine could fire every hook in every project. Guarded.
- The declaration-of-done guard (`ui_clone/hooks/pre_bash_rules/declaration.py`)
  only matched a `git commit`/`git push`/`gh pr` command that started the
  string, so `git add -A && git commit -m x`, `cd impl && git push`, and
  similar chained forms slipped past the pre-commit gate undetected. Anchored
  on the same `CMD_POSITION_PREFIX` every other deny matcher uses — which in
  turn regressed the plain leading-whitespace case (`"  git push"`), since
  that shared prefix's `^` alternative has no `\s*` after it unlike its
  `;`/`&&`/`||` alternatives. Now `.lstrip()`s before matching, so both the
  chained and the plain leading-whitespace forms are caught.
- Added timeouts to previously-unbounded `subprocess.run` calls that could
  hang a hook or `pipeline verify` indefinitely on a wedged gate or browser
  session (`ui_clone/pipeline_phases/verify.py`, `ui_clone/claude_continuation.py`,
  `ui_clone/section_capture.py`'s `agent-browser` calls).
- `PipelineState.load` crashed with `AttributeError` on valid-but-wrong-shape
  JSON (e.g. `[]`, `null`) instead of routing through the existing corruption
  quarantine, fail-opening every hook that loads pipeline state.
- `scripts/hooks/post-push-refresh.sh` guarded its `rm -rf "$INSTALL_DIR"`
  only against matching the working repo; `INSTALL_DIR` is a generic env-var
  name other tools also export. Now also requires a ui-clone-skills sentinel
  (`.claude-plugin/plugin.json` + `install.sh`) and the expected basename.
- `scripts/ci/pre-push-security.sh`'s secret/eval/backdoor scans used
  `grep --exclude-dir=benchmark`, which matches any directory named
  `benchmark` by basename — silently excluding the tracked `skills/benchmark/`
  maintainer skill (not just the intended untracked runtime-capture dir at
  `./benchmark/`) from every scan. Rewritten to scan `git ls-files` (the
  shipped surface) directly, which also fixed a second, related regression
  introduced mid-development: a bare `'ui-clone'` pathspec matches only a
  root-level path under git's matching rules, unlike `grep --include`'s
  "basename anywhere" semantics, so `bin/ui-clone` had dropped out of the
  scan entirely.
- `install.sh`'s install-time hook delivery probe didn't check for
  `uv.lock`/`pyproject.toml` in the cached copy; every `uv run` in the cache
  now runs `--frozen`, which errors on a missing lockfile, and `hooks/shim.sh`
  swallows that error (`|| true; exit 0`) — a cache copy that somehow lost
  its lockfile would otherwise silently no-op every hook with no signal
  anywhere else. Both files are now in the probe's required-file list.
- `scripts/extract/capture-region-artifacts.py`'s hover-target settle wait was
  a fixed double-`requestAnimationFrame` (~33ms); a JS-driven eased/virtual
  scroll (GSAP ScrollSmoother, custom RAF loops) can keep re-interpolating
  `window.scrollY` for several hundred ms after a native jump, so a
  correctly-sized, on-screen hover target was reported unreachable. Now polls
  until `scrollY` stops moving, bounded at 90 frames.

### Changed

- `scripts/verify/verify-loop.sh`'s desktop/mobile snapshot no longer uses
  `screenshot --full`: on a pinned (`position:sticky`, GSAP `ScrollTrigger`)
  or scroll-driven page, `--full` expands the layout viewport to document
  height in a single capture, which re-runs that layout at the new size and
  can render the pinned/scroll-driven region blank or mid-transform in the
  PNG even when the real page is correct. This narrows that benchmark
  script's AE comparison from a full-page diff to the above-the-fold viewport;
  its AE threshold is rescaled to match (this codebase's AE/Mpx "major" band,
  scaled to each frame's actual pixel count) rather than left at a value that
  could never fail once the frame shrank.

### Testing

- Added a static contract test pinning the shared-hook-venv tokens
  (`UV_PROJECT_ENVIRONMENT`, `PYTHONPATH`, `--no-dev --frozen`,
  `[tool.uv] package = false`, and `run_gate`'s flags) across every file
  that must carry them, so a future edit silently dropping one — `PYTHONPATH`
  in particular, now the only thing making `import ui_clone` resolve — fails
  a test instead of leaving the suite green.
- `tests/hooks/test_offpipeline_activation.py` and
  `tests/hooks/test_claude_continuation.py` shell out to the real
  `hooks/shim.sh`; they now pin `UI_CLONE_HOOK_VENV` to `sys.prefix` (the
  same lockfile as the shared venv, so the sync is a no-op) instead of
  inheriting the ambient environment, which was cold-syncing the real,
  user-visible `~/.cache/ui-clone-skills/hook-venv` as a side effect of
  every local test run and CI job.
- Added regression tests for the declaration-of-done leading-whitespace fix
  and for `run-required-checks.sh`'s dispatch-loop `PYTHONPATH` fix (a real,
  non-dry dispatch of a `.py` row with `PYTHONPATH` stripped from the parent
  environment, which only passes if the dispatcher supplies it itself).

### Documentation

- Added an explicit warning against `agent-browser screenshot --full` (and
  resizing the viewport to page/section height) on pinned/sticky/scroll-driven
  sites to `skills/ui-reverse-engineering/SKILL.md`, `skills/ui-capture/SKILL.md`,
  `skills/ui-capture/report-page.md`, `skills/ui-reverse-engineering/patterns.md`,
  and a new triage row in `skills/visual-debug/comparison-fix.md`: a blank
  pinned section in a full-page or resized-viewport shot is a capture
  artifact until disproven by a real scrolled viewport shot or DOM eval, not
  an implementation bug.
- Updated every remaining bare `uv run python -m ui_clone.*` example (no
  `--project`, no shared-venv exports) that would hit the same
  `ModuleNotFoundError` this release fixed elsewhere:
  `skills/ui-capture/SKILL.md`'s evidence-pack snippet,
  `skills/ui-reverse-engineering/section-audit.md`'s gate command,
  `ui_clone/onpixel_showcase_loop.py`'s closeout suggestion, the guidance
  strings in `scripts/verify/run-required-checks.sh` and
  `ui_clone/hooks/_common.py`'s `run_gate` docstring, and `docs/agent-cli.md`'s
  description of `bin/ui-clone`'s dispatch (now points at the install
  guide's "Shared hook venv" section).
- `README_detail/install.md`'s "Shared hook venv" section now names every
  caller that shares the venv and explains what the install-time probe
  actually verifies about `[tool.uv] package = false`.
- `skills/ui-capture/SKILL.md`'s per-section capture recipe told agents to
  resize the viewport to the section's height — the same failure class as
  `--full`, just per section. Rewritten to keep the viewport fixed and crop,
  matching `ui_clone/section_capture.py`'s actual clamp/crop math.

### Known gap

- `~/.cache/ui-clone-skills/hook-venv` (the new shared venv above) is not
  removed by `install.sh --uninstall`; it is a small (few-hundred-MB), shared
  cache at one fixed path (not tied to any one installed version), resynced
  automatically whenever an invoking copy's `uv.lock` differs.

## [0.8.11] - 2026-09-15

### Documentation

- Name the two gate rows that describe the REFERENCE rather than the clone, so
  no implementation edit can clear them: `splash-lifecycle` failing
  `ref-overlay-absent`, and `video-transition-compare` rows tagged
  `ref-unstable`. Both appeared only inside the check scripts, so they read as
  ordinary failures, the iterate doctrine pointed at component source, and a run
  could spend its whole Stop retry budget editing a clone that was never the
  problem. `iteration-discipline.md` gains a `reference-measurement` bailout;
  `splash-extraction.md` documents what the deliberate `hasPreloader`
  false-positive bias costs when the reference turns out to have no splash,
  which artifacts say which case you are in, and why adding a splash to the
  implementation to clear the row is a fabricated difference. `docs/agent-cli.md`
  documents `UI_RE_STOP_RETRY_CAP` and the marker-removal exit for an abandoned
  ref under the human escape hatches.

### Fixed

- Stop the terminal-state gate describing a pipeline record as self-attested.
  The block text said "A self-attested terminal closes out with ZERO gates run"
  for a `terminalState` the pipeline itself had written after running the gate
  ten times (`writtenBy: "pipeline"`, `category: "hard-cap-fail"`). The release
  exemption requires `category == "canonical-verify-failed"`, so a hard-cap
  terminal can never satisfy it, and every record that fell through was then
  described as if a human or agent had declared it by hand. This gate exists to
  catch a report that says something other than what was measured; its own block
  reason was doing that. The block is unchanged on both paths — only the reason
  now depends on the record, naming the recorded category and gate for a
  pipeline record and keeping the ZERO-gates wording where it is true.
  `writtenBy` says who wrote the terminal, not whether a gate ran:
  `_record_unclonable_unlocked` also stamps `"pipeline"` for `state-corruption`
  and for extraction-side categories (`auth-gated`, `drm-canvas`) that never
  reach a verification gate, so only a `hard-cap-fail` — recorded after N
  consecutive failures of the named gate — is described as gate-backed. The
  reason string also feeds the consecutive-block signature, so this is
  release-path-neutral rather than literally text-only.
- Accept the host's human-readable `CronDelete` confirmation ("Cancelled job
  <id>.") as a successful delete. Requiring a structured `{"ok": true}` body
  treated every real delete as a failure and wedged the receipt in `canceling`
  forever, which blocks all pipeline work for the session. The predicate now
  flattens str/dict/content-block shapes, requires the cron id to appear, and
  still rejects anything carrying an error marker. A refusal names the same
  verb as a confirmation ("Unable to cancel job <id>", "Could not delete
  <id>"), so negation markers are rejected too — accepting one would finalize
  the receipt while the one-shot stays armed and its wake still fires.
- Stop the armed-continuation Stop notice from blocking the turn. The same
  message ordered the turn to end while the block prevented it, leaving the
  turn unendable and the agent re-reading both directives in a loop. The
  notice now releases to stderr instead of blocking.
- Key the closeout verify-stamp requirement off pipeline state (`state-coverage`
  or later) or generated source outside the pre-generation paths, rather than
  the mere existence of an impl root. Step 6e (`asset-download.sh`) and the font
  transfer write into `<impl>/public` and `<impl>/src/styles/from-ref` long
  before Step 7 emits a component, so the stamp was demanded from runs still
  blocked at `pre-generate`. An unknown gate or unreadable impl tree still
  fails closed onto the stamp.
- Treat a declared input side made up entirely of documented-optional globs
  that matched nothing as available-and-empty instead of unprovable. The two
  checks whose ref side is `asset-substitution.json` alone —
  `masked-region-static` and `tree-diff` — failed with "input fingerprint
  unverifiable" on every clone that made no asset substitutions, which no
  implementation change could clear.
- Normalise selector quoting on both sides of the unmounted hover-rule match.
  `tokenOf()` strips quotes from the spec target while the CSSOM re-serialises
  attribute selectors with them, so a target like `[class^="btn-"]` could never
  match a stylesheet rule no matter what it declared.
- Reach hover targets that are not hit-testable at idle by hovering the nearest
  hit-testable ancestors first (up to 6 levels, 4 candidates), then clicking
  self-contained controls beside the target (`button`, `summary`,
  `[role="button"]`, `[aria-expanded]`, `[aria-haspopup]`), reproducing the
  real pointer path into a closed mega-menu, dropdown, or accordion panel. Both
  frames are captured with the panel open and the observation records
  `openedVia`; a click opener is toggled back before the next region. `a[href]`
  is never clicked as an opener, and a control that navigates instead of revealing
  (a button that router-pushes) stops the opener walk, walks history back, and
  skips the region with its own reason instead of folding into "none are
  hoverable" — that reason counts as a probe failure, never as measured
  absence, so the region stays an obligation. If `back` does not restore the
  original document the run aborts rather than probing every later region
  against the wrong page.
- Sample `::before`/`::after` alongside the observed element so a rule whose
  only hover effect lives in a generated box no longer reads as "no observable
  change", keep keyed style lookups property-based across the pseudo prefix, and
  record pseudo-element deltas under `outsideBoxChange` since generated boxes
  are routinely drawn outside the border box.
- Distinguish measured absence from a failed probe in the live-capture bridge.
  A hover rule whose affected selector is not rendered anywhere in the document
  AND whose activation element shows no delta of its own now skips with
  `affected selector not present in document and hover produced no observable
  change`; that reason and `hover produced no observable change` are the two
  entries in `RESOLVED_ABSENCE_REASONS`, and they tag the skip row
  `resolution: absence-measured` and retire the candidate from `regions.json`.
  `scroll produced no observable change` is deliberately NOT a retirement
  reason — the scroll ladder's negative is too weak to claim absence — and a
  dispatch-only region under an authored spec is preserved rather than retired.
- Accept a tagged measured-absence skip row whose region is no longer claimed in
  `regions.json` in the live-capture provenance gate, provided
  `counts.skipped` equals the number of skip rows. Any other skip, a still-claimed
  region, or a count that disagrees with the rows still fails the gate.
- Raise the no-overlay capture ceiling from 5s to 10s. A page whose entry
  choreography runs ~1.6s while a hero video moves the media fingerprint as it
  loads cannot go 2s without a change inside 5s, so it hit the cap mid-load and
  recorded `timedOut: true` with a settled bookend taken before the page had
  settled, which `behavior-parity-check` reads as a continuous ref animation
  the impl lacks. Pages that never go quiet (autoplaying
  video, infinite above-the-fold animation) now spend 10s timing out instead
  of 5s.
- Coerce `_fmt_num` to `float` before calling `.is_integer()`. The signature
  admits an `int` (`forced_scroll_y`), and `int.is_integer()` exists only on
  Python 3.12+, so section capture raised `AttributeError` on the declared
  minimum of Python 3.11.

- Certify splash absence from the overlay's lifecycle instead of from page
  stillness, and stop the certificate vetoing detectors that can see what it
  cannot. `authoritativeNegative` required `stateCount == 1`, which conflates
  "the page never changed class state" with "the page has no splash overlay":
  navercorp.com/tech/innovation records 13 states with the overlay never visible
  and settles naturally at 6256ms, and was refused — so the splash checks stayed
  dispatched against a page that has no splash on either side. Simply dropping
  that condition is not safe either: `detectFullScreenOverlay` only recognised
  `position: fixed` (or `absolute` with z-index >= 10) at >= 75% viewport
  coverage, so an in-flow full-viewport loader, a low-z curtain, or a splash
  inside a shadow root reported nothing on every poll and the page certified
  absence while holding a loader.
  The probe is widened rather than the rule loosened: the sampler now descends
  into open shadow roots (shadow children are anchored on their host identity so
  they cannot collide with light-DOM paths) and records, per state, every
  rendered element covering >= 50% of the viewport regardless of position or
  z-index. One sample cannot tell an in-flow loader from a hero — both are
  full-viewport blocks — but their lifecycles differ, so certification now
  requires a pre-navigation capture that ended at its own settle with: the
  overlay never visible, no covering identity that reached 75% and later fell
  below 50% or vanished (hysteresis, so a 76% -> 72% hero reflow is not an
  exit), no html/body class token present at the first sample and removed later
  (tokens only added, as a `lenis`/`is-ready` setup does, do not count), and no
  DOM-length shift beyond 20%. Sample count is no longer an input. The channels
  are stamped as `capture.absenceEvidence` beside the verdict.
  The rule lives once, in `ui_clone/splash_contract.py`: the producer imports it
  and stamps the result, and `state-structure-spec.py`, `generation_plan.py` and
  `verification-plan.sh` read that stamp instead of re-deriving it, so stored
  artifacts keep the verdict they were produced under in both directions and
  there is no second copy to drift. A stamped artifact must also carry an
  allow-listed `captureMode`, and the pre-metadata contract shape keeps its
  historical reading.
  Finally, a certificate no longer vetoes `hasPreloader`/`hasSplash` from bundle
  analysis or `preloaderRemoved`/`splashElements` from the dual-snapshot DOM
  diff. Those are splash-specific claims from sources the capture cannot read,
  and even the widened probe stays blind to a clip-path or mask wipe over a
  persistent element and to a body-background preloader with a small spinner. It
  still suppresses `polls > 1` and a transition-spec `page-load` trigger, which
  are generic "something animates at load" signals derived from the same samples.
  A wrongly dispatched splash check costs one run in which both sides measure no
  splash; a wrongly vetoed one is a silent miss.
- Reach hover entries whose target only exists behind a click-revealed panel,
  and put the page back afterwards. `transition-fires-check.sh` reported
  "style change on hover=False" for three entries targeting
  `.header.thema-black .btn-lang__list button` and
  `.btn-lang button[class^="btn-"]` while their `:hover` rules were in the
  mirrored stylesheet the whole time: those live in `.btn-lang__list`, which is
  `display:none` until `.btn-selected` is CLICKED, and the pre-existing owner
  walk only HOVERS a nav-like ancestor.
  The click walk is a FALLBACK, not a new first step: the unchanged owner hover,
  scrollintoview, real-pointer hover and snapshot all run first, and the walk is
  entered only when that snapshot shows the target still unrendered, or rendered
  with no delta in both the CDP and the synthetic pass while other matches of the
  same selector are hidden. An entry whose target renders and changes can never
  reach it.
  What it will click is narrow and evidenced: `a[href]` and its descendants,
  submit/image/reset buttons, a bare `<button>` inside a `<form>` (whose missing
  type defaults to submit), selection-state controls (`aria-pressed`,
  `aria-selected`, `aria-checked`, tab/radio/checkbox/switch/option roles and
  anything inside a tablist/radiogroup/listbox), already-open
  `aria-expanded="true"`, and label tokens like next/prev/carousel/close/submit/
  login/cart are all refused. Per ancestor level it prefers `aria-controls`
  naming the hidden branch, then a recognisable toggle, then a generic button
  only when it is that level's sole control or the only one sharing a name token
  with the hidden branch; an ambiguous level clicks nothing. Generic buttons are
  reachable at all because the captured bundle shows `.btn-selected` and
  `.btn-search` are `<button type="button">` with no `aria-expanded` or
  `aria-controls`, so a toggle-only policy would not have fixed these entries.
  Depth is capped at 6, attempts at 2 per entry, and a control that failed is
  never re-clicked at a higher level.
  The close is verified rather than assumed, because a second click restores
  nothing on an open-only, step-advancing or radio-style control and leaves the
  page mutated for every later entry. A fingerprint taken before each click
  (root classes and inline scroll-lock styles, count of rendered dialog/modal/
  overlay nodes, the opener's own class and `aria-expanded`, and the class/open/
  aria-hidden of every ancestor of the hidden target) defines "restored", and a
  ladder — toggle, then Escape, then a click outside — is re-checked at +350ms
  and +800ms per rung. If the page still does not match, or the URL moved, the
  shell re-navigates and re-verifies; if that fails too the entry records
  `restored: failed`. Every walk writes `hoverOpener` onto the entry and a
  run-level `hoverOpenerRestore` summary that names the entries probed after the
  first unrestored close, so a mutated run is visible instead of silent.
  Scripted navigation is prevented where it can be (capture-phase cancel of
  `submit` and `a[href]` activation, `window.open` and
  `HTMLFormElement.prototype.submit` stubbed for the duration) and detected
  where it cannot (`location` assignment is unforgeable from page JS, so a URL
  mismatch after the close falls through to the navigate rung, and a walk eval
  that never returns is treated as "clicked, must be undone").
- Start hover recording after the reference has actually settled.
  `PRE_ACTION_WAIT` was a fixed 3s while `capture-states.sh` had already MEASURED
  this reference settling at 6256ms, so the run recorded an unsettled ref against
  a settled impl — per-frame SSIM climbed monotonically 0.27 -> 0.899 and the
  target was reported divergent even though the hover arc matched.
  `hover-state-compare.sh` now derives the wait from the measured `durationMs`
  (3s floor, 15s cap, ignored when the capture timed out).
- Run the ref-vs-ref noise-floor calibration on any failing sweep, not only
  borderline ones. The borderline gate was backwards — it skipped calibration
  precisely when the reference was least reproducible. Capturing the REFERENCE
  twice at the same scroll fractions on navercorp.com/tech/innovation gives
  ref-vs-ref SSIM 0.640 at pos-010 while impl-vs-impl is 1.000000, and the
  failing position set moved between runs ({010,014} then {014,018,019}); the
  impl matched the ref better than the ref matched itself. A position whose
  ref-vs-ref score is below the threshold is now labelled `ref-unstable` and
  still FAILS — a pass on an unstable baseline is the vacuous-pass pattern this
  suite exists to prevent — but names the capture environment rather than the
  component source as the thing to fix.
- Make the Stop-hook retry cap actually fire, and say how to get out. The cap
  and its advisory hand-back already existed, but the counter only advanced when
  `stop_hook_active` was true — Claude Code's retry of the SAME stop. A gate that
  blocks once per user-visible turn arrives with that flag false every time, took
  the reset branch, and cleared a budget it had never spent, so the cap could
  never be reached: observed as a verify-stamp gate blocking dozens of
  consecutive turns while `tmp/ref/.ui-re-stop-attempts.json` still held only a
  stale key from an unrelated session. Real blocks are now counted per session
  AND per ref (namespaced `block|…` so the two counters cannot spend one budget
  twice) and cleared only when a turn ends without blocking. When the budget is
  spent the hand-back also names the exact `.ui-re-active` path to remove, states
  that artifacts and implementation source survive that removal, notes the agent
  is refused on that path because the marker is enforcement state, and gives the
  automatic expiry as the do-nothing option.

- Stop the consecutive-block ledger releasing an unfinished clone silently. The
  counter added earlier in this release keyed blocks by session and ref only, so three unrelated blocks
  spent the budget of a fourth failure that had never been retried; it never
  reset while a ref was unfinished, because the only reset ran on a turn that
  ended without a block; and on exhaustion it printed the hand-back to stderr on
  exit 0, which the Stop-hook contract routes to the debug log only. Observed in
  the field: a ledger count of 15 against a cap of 3 on a ref still at
  `current_gate=post-implement`, with the UNFINISHED banner never surfaced once.
  The ledger key now includes a signature of the failure (gate, failing items,
  fail counts; per-item scores normalised so they cannot jitter the streak), so
  across turns only the SAME block repeating spends the budget and any progress
  or unrelated failure starts a fresh one. The in-turn re-entrant path
  (`stop_hook_active`) still shares one per-session counter, so unrelated
  failures inside a single turn can spend that cap between them; the release
  there is bounded and visible rather than silent, which is the part this entry
  guarantees. When the budget is spent the stop is still allowed
  (the loop stays bounded) but the hand-back travels as a `systemMessage` the
  user sees, carrying the failing gate and the `.ui-re-active` exit
  instructions; pipeline state is untouched, so nothing downstream reads the
  ref as complete. Regression tests drive `ui_clone.hooks.section_gate` end to
  end and assert that an unfinished ref never produces a Stop with no visible
  signal.
- Judge a click-revealed hover target against its own revealed idle state, and
  hand the page back after every opener attempt. The click-to-open walk added earlier in this release
  in `transition-fires-check.sh` measured the revealed target against the
  PHASE1 baseline taken while it was `display:none` (height/width/top all 0),
  so the reveal itself read as the hover delta and a clone that wired the click
  but has NO `:hover` rule passed the three entries the walk exists for. The
  walk now re-baselines in the revealed state with the pointer parked, polls
  the reading until two consecutive samples agree (`tfSettled`; a panel still
  opening is not an idle state) and only then hovers and measures; the verdict
  compares (revealed, idle) against (revealed, hovered). The pair is accepted
  only whole — a rendered idle baseline that had stopped moving AND a rendered
  hovered snapshot — otherwise the entry keeps its pre-walk record and the
  artifact says why (`hoverOpener.rebaseline`: `unstable`, `no-idle-baseline`,
  `no-hovered-snapshot`). The merge replaces both the PHASE1 baseline and the
  synthetic after for a re-baselined entry, so neither hidden-state snapshot is
  ever compared to a revealed one.
  The hand-back rule is the one added earlier in this release, restored and then tightened. Each
  attempt now records `fpChanged` — whether the page fingerprint moved off its
  pre-click value at any point — because a ladder rung "restores" by
  fingerprint equality and the fingerprint cannot see an open-only panel shown
  through an inline style. Two intermediate fixes let an attempt whose
  fingerprint moved and came back skip the hand-back; the auditor showed that a
  transient class on the opener or body round-trips the fingerprint while the
  panel stays open, and the residue rendered the next entry's target, which
  then passed against its hidden baseline with no `:hover` rule. So every
  attempt that did not reveal the target forces a fresh navigate whatever the
  close eval reports (`tfOpenerClose` has nothing to undo there), as does a
  router push counted during the walk or a changed document URL; the reasons
  are recorded per entry (`hoverOpener.forcedNavigate`: `unrevealed-attempt`,
  `fp-blind`, `routed`, `href-changed`) and named in the WARNING. Only a walk
  whose every click revealed the target, closed by a rung the close eval
  verified against seeds-hidden plus fingerprint, is handed back in-page. The
  post-navigate settle waits for the reference's measured splash duration
  (`states/splash/summary.json` `durationMs`, a capped measurement used as a
  floor, clamped to 15s) instead of a fixed 2s that verified a page still
  moving. `nclick`/`thema` are removed from the generic stop-token list into a
  site-specific one so the name-affinity ranking is not silently tuned to one
  reference.
  The hover verdict in `ui_clone/gates/transition_fires.py` no longer counts
  viewport `top`, mirroring the reveal branch: the PHASE1 baseline is snapped
  at scroll-top and the real-pointer pass `scrollintoview`s the target before
  its snapshot, so a below-fold target's `top` always differs with no `:hover`
  rule involved. That channel passed the walk's pre-walk fallback record
  whenever the re-baseline was refused, and any below-fold hover entry before
  it. Regression tests drive the shell orchestration against a fake
  `agent-browser` whose page state follows the walk's own answers, and cover
  the residue leak in both the fingerprint-blind and fingerprint-round-trip
  forms, the refused-re-baseline fallback passing on scroll position alone, and
  the gate verdict directly.

- Stop retiring a hover activation because a rule's descendant is absent. When
  a hover rule's affected selector is rendered nowhere in the document, the
  live-capture bridge used to skip the whole activation with
  `affected selector not present in document` and tag it `absence-measured`,
  so navercorp.com/tech/innovation's real `.header .nav__link:hover
  {font-weight:600}` went unverified while `.nav__link:hover .en` (no `.en`
  rendered) retired the region and the reference gate stayed green. The
  bridge now observes the activation in its own right: a delta captures the
  region with `affectedTargetAbsent` recorded in place of `affectedTarget`, so
  the promoted transition is not attributed to a descendant the implementation
  cannot be checked against; only "descendant absent AND activation unchanged"
  retires, under the combined reason `affected selector not present in
  document and hover produced no observable change`. An affected selector that
  is rendered elsewhere but not inside the activation remains a probe failure,
  and an activation that matches nothing remains `notInstantiated`.
- Make `hover-state-compare` honour `affectedTargetAbsent`. Its
  `affected_selector_for_hover` read only `affectedTarget`: when the spec
  entry carried none it fell through to `hover-css-rules.json` and re-derived
  the very descendant the bridge had measured as unrendered, so
  `video-transition-compare` reported `no-affected-match`, the row went
  UNMEASURABLE, and `hover_state_partial_result` accepted it as PARTIAL on the
  weaker "anything changed" hover criterion — a clone that changed only a
  colour on hover passed with a warning while the activation's own rule was
  never compared (and, as the sole target, hard-failed instead). The function
  now prints nothing for an entry that carries `affectedTargetAbsent`, and
  that activation is measured as the scope the bridge captured. This is a
  guarantee about spec entries that carry the field: the existing
  navercorp.com/tech/innovation capture has no `.header .nav__link` entry
  (the pre-fix bridge retired it), so on that capture nothing changes until
  the reference is re-captured with the fixed bridge.
- Stop `MAX_HOVER_TARGETS` dropping transition-spec hover obligations. The
  `hover-state-compare` target list was the first five deduped
  `hover-css-rules.json` activations in rule order, full stop; on
  navercorp.com/tech/innovation `.header .nav__link` is deduped activation
  index 8, so the `affectedTargetAbsent` fix above never ran there, four of
  the nine live-capture promoted spec entries were never scheduled either, the
  result file did not say so, and the fallback probe (which plans no
  `font-weight` channel) did not cover the gap. Hover entries of a
  non-placeholder `transition-spec.json` are obligations the implementation
  must reproduce, not a sample; they are now scheduled unconditionally and the
  cap applies only to the remaining speculative candidates, unchanged, so the
  measured set is a superset of the previous one on every input (the previous
  five are still measured). A run that drops candidates now lists every
  dropped selector in `hover-state-result.txt` under `# cap:`. Cost: the gate
  measures every spec obligation, so a capture with many promoted hover
  entries runs more compares than before — each of those entries already cost
  a live capture and is the thing the gate exists to check. Verified against
  the real fixture's `hover-css-rules.json` with the bridge-shaped
  `.header .nav__link` entry appended; the bridge half still needs a live
  re-capture before that rule is compared end to end on the stored capture.
- Re-ask the descendant question while hovered before retiring. The bridge
  decided "rendered nowhere" from the idle document alone, so a menu that is
  mounted only while its opener is hovered, and positioned outside the opener's
  box, retired as `absence-measured`. The descendant is now counted again with
  the hover held; if it appears, the region is kept as an unproven candidate
  under `affected selector rendered only while hovered; activation observed in
  its own right` and never carries `affectedTargetAbsent`.
- Drop `scroll produced no observable change` from the measured-absence
  reasons. The ladder compares only in-view rungs taken after the element has
  stopped changing, so a reveal that fires on entering the viewport has already
  completed at the baseline rung and reads as "nothing moved"; that skip stays
  unproven instead of retiring the candidate.
- Keep a dispatch-only region under an authored transition spec when its probe
  reports measured absence. The region projects the author's own spec entry,
  which a CSS-hover negative cannot discharge, so it stays an unsupported
  obligation as every other failed capture does; only the bridge's own auto
  spec claims may be retired.

- Make the splash-absence certificate refuse what the lifecycle probe would
  measure, without refusing a page that merely re-mounts. Four holes in the
  certificate added earlier in this release, each reproduced against the shipped sampler through a
  fake-DOM harness (`tests/measure/splash_sampler_harness.js` runs the init
  script `capture-states.sh` actually installs, thresholds substituted, and
  hands its payload to the real python writer):
  - Thresholds. The certificate counted an element as covering only from 75% of
    the viewport, while `splash-lifecycle-probe.js` calls a reference overlay a
    splash candidate from 20% (`MIN_AREA_RATIO`) and a mounted splash from 45%
    (`MIN_INITIAL_COVERAGE_RATIO`): a loader covering 50-74% certified absence
    while the check the certificate suppresses would have measured it. The two
    INTAKE numbers are now the probe's own - `COVERING_ENTER` is 0.45 and the
    sampler's `COVERING_RECORD_FLOOR` is 0.20. `ui_clone.splash_contract` owns
    them, `capture-states.sh` substitutes them into the sampler at run time, the
    probe exports its own, and a test sweeps the probe across coverages to prove
    the two still agree. `COVERING_EXIT` is deliberately NOT pinned to the
    probe and stays at 0.5: below `MIN_AREA_RATIO` the probe stops seeing a
    candidate, so an overlay settled at 35% is still present to it (it would
    report `overlay-never-exited`), while to the certificate a missing exit
    means the page has no splash - pinning the exit line down to the candidate
    floor would have made the certificate certify MORE, not less. Because the
    mount line (45%) now sits below the exit line (50%), the drop is measured
    against each identity's own peak share, so an element that simply sits at
    47% for the whole capture is not read as having left.
  - Root-class removal was anchored on the first sample, so a loading class that
    landed after the first poll and was removed later (`` -> `is-loading` ->
    `loaded`) certified. It is now anchored on every earlier sample.
  - Identity aliasing. An id-less covering element was keyed by its nth-of-type
    path, so a class-only full-viewport preloader at `body > div:nth-of-type(1)`
    that is removed handed that exact key to the wrapper behind it; the map
    recorded no exit and a page with a loader certified absence (the same page
    with `#preloader` refused, which isolates it to the key). The identity of
    such an element is now the node: a serial assigned on first sight and kept
    for the life of the page (WeakMap), with the path as a readable label; an
    element too deep for the bounded path walk, which previously had no
    identity at all and so was never recorded, now gets one too. Ids and
    identifying attributes stay role-keyed, so a hydration pass that replaces
    `#app` with a fresh `#app` is not an exit. Keying by node alone, though,
    read every in-place replacement of an id-less element as an exit - a
    React/Next hydration-mismatch re-render, a framework re-mount, a 50%
    skeleton swapped for its content - and refused pages with no splash. A
    fresh node now inherits the identity of the node it replaced only when the
    immediately preceding survey recorded a serial-keyed covering node at the
    same path, that node is now detached, the fresh node did not exist at that
    survey (a wrapper that was merely hidden is not fresh: the aliasing case
    still refuses), and both carry the same tag and classes. A loader replaced
    in place by content of another class, and a removal whose replacement
    lands more than one poll later, still record an exit.
  - The threshold lookup ran `python3 -c` with the repo on `PYTHONPATH`, which
    sits behind the working directory on `sys.path`: a `ui_clone/` package in
    the caller's cwd (an impl tree, a scratch dir) could hand the sampler its
    own thresholds. Every shell read of `ui_clone.splash_contract` -
    thresholds in `capture-states.sh`, the certificate in
    `splash-lifecycle-check.sh` and `verification-plan.sh` - now puts the repo
    root ahead of `sys.path[0]`.
  `splash-lifecycle-check.sh` is dispatched by detectors documented as biased
  toward false positives (`hasPreloader` fires on any one of three signals;
  `summary.json polls > 1`), and hard-fails `ref-overlay-absent` whenever its
  probe saw no overlay on the reference - a statement about the reference that
  no implementation change can clear (navercorp esg/sustainability and
  tech/innovation: both sides `presentSampleCount 0`, FAIL). That FAIL stands.
  An earlier draft of this change passed it as "measured absence" when the
  Phase A certificate also certified, and had `runtime-proof-rollup.sh` honour
  that pass; both are withdrawn. The two negatives are not independent: the
  probe walks `document.querySelectorAll("body *")` and the sampler walks the
  rendered elements, both read `getComputedStyle(el)` with no pseudo-element
  argument, and both are blind to the same curtains - reproduced with an
  `html:not(.loaded)::before` fixed overlay, which the sampler certified and
  the probe never saw, so the draft's pass rolled up as valid. Their agreement
  is one blind spot counted twice. What the check now does with the
  certificate is name the measurement: the FAIL artifact carries
  `refAbsence.certified` and `refAbsence.guidance` saying either that the
  reference is uncertified and which re-capture would settle it, or that both
  instruments agree and the detector that dispatched the check (bundle source,
  DOM diff) is what to inspect, since `verification-plan.sh` already vetoes the
  generic dispatches on a certified reference and `ui_clone.splash_contract`
  does not let the certificate override those detectors. The rollup demands
  mounted+exited proof on both sides for every pass, as before. `check_inputs`
  declares the certificate as an optional ref input of `splash-lifecycle` so a
  cached artifact's guidance does not outlive a re-capture.
  Not yet re-measured: the two navercorp references were captured by the
  pre-covering sampler, so their `contract.json` carries no `covering` channel
  and stays uncertified (`coveringSurveyed: false`) until `capture-states.sh` is
  re-run against them; esg/sustainability also hit the wall-clock cap, which the
  certificate refuses regardless.

## [0.8.10] - 2026-09-11

### Fixed

- Enforce a version bump on a release push (main/master) when this machine
  already has that version installed, since both Claude Code's and Codex's
  plugin caches are version-keyed and silently go stale on an unbumped push;
  primary check compares against the target branch's own current version on
  origin (machine-independent), with the local install state as a secondary
  nudge.
- Fix `git push --all`/`--mirror` resolving the release-discipline checks'
  comparison base to a nonexistent ref, silently skipping them.
- Fix every release-discipline check comparing against the checked-out
  branch (HEAD) instead of the local ref actually named by the push — a
  `git push origin main` run from a different checked-out branch used to
  check the wrong branch's content entirely. The 6 version files are now
  read from the commit actually being pushed, never the working tree.
- Check every local branch with a remote-tracking ref (not just the first
  match) under `--all`/`--mirror`, and resolve the actual remote name from
  the push command instead of assuming "origin".

## [0.8.9] - 2026-09-11

### Fixed

- Preserve source section tags outside the selected section map when generating JSX with reference CSS, without changing duplicate-node pruning.

- Classify section and transition text results during targeted repair instead of
  treating them as missing JSON; changed failure rows reset the no-progress counter.
- Preserve site-owned overlays during splash capture instead of removing elements
  by generic class names, fixed positioning, or high z-index.
- Distinguish observed splash presence from authored choreography in generation
  guidance and require source recovery before implementing an intro timeline.
- Preserve shared positioned ancestors for painted backdrops with explicit
  inset/edge offsets, without adding measured-height floors.
- Allow bounded early delegated visual diagnosis from existing matched pairs,
  with a separate noncanonical artifact and mandatory full final review retained.
- Keep successful `goal --check-done` output quiet for desktop-only completion;
  verification scope remains available in the structured report and stamp.
- Resolve local scroll-trajectory targets by their linked runtime `sourceId`, not
  exact selector text, and stop hard-failing on bundle- or class-toggle-sourced
  targets that structurally can never carry an inline-style sample — fall back to
  the global scroll points for those instead of blocking every dependent motion
  check on unrecoverable "missing" evidence.
- Distinguish confirmed time-only motion from an unresolved, scroll-attributable
  residual in the scroll-end completion probe using a duration-matched control
  sample, so a healthy continuously-moving element no longer blocks the whole
  probe and a genuinely stuck element is reported as a measured failure instead
  of an inconclusive error.
- Register `section-compare` in the per-check staleness registry so its
  repeated-failure guard can actually pause for diagnosis instead of retrying
  forever, while excluding its own self-written `sections/matches.json` from
  that registration so ordinary live-measurement jitter can't defeat the guard.
- Stop the default desktop verification scope from rewriting the `MANUAL`
  dispatch sentinel into a real, always-failing check row.
- Make `section-compare` a real declared dependency of the checks that read its
  output instead of a positional row reorder, so the dispatcher's topological
  order can no longer silently run them against a stale match set.
- Gate motion checks (hover/video/click/transition-compare) on `section-compare`
  having actually produced evidence, not on its pass/fail verdict, so one
  failing static section no longer blocks every motion measurement; the
  canonical pass/fail verdict for the clone is unchanged.
- Add a lockstep check between the two places `desktop-band-fluidity` is
  registered so they can't silently drift out of sync.
- Fingerprint every `*_TIMEOUT_SEC` override and give an unavailable declared
  check input a distinct sentinel, so raising a per-check timeout or repairing
  an unreadable input can actually reset a stuck retry pause.
- Backfill verification scope onto a plan minted before scope support existed
  instead of leaving it scope-less across every future `--amend`.
- Always write a real (possibly empty) uncovered-section component during
  generation instead of silently skipping one, so a future empty render can't
  leave a dangling import in the generated app.
- Wire the maintainer's push-time version-bump and post-push cache-refresh
  automation into Codex sessions opened in this checkout, matching what Claude
  Code sessions already get, without touching the distributed plugin manifest
  any end user's Codex install loads.
- Enforce that a release push actually bumps the version when this machine
  already has that version installed, since both hosts' plugin caches are
  keyed by version and silently go stale on an unbumped push otherwise.
- Compare a release push's version-sync and skills/CHANGELOG checks against
  the actual push target branch, not the checked-out branch's own upstream, so
  an explicit refspec push (e.g. `git push origin HEAD:main`) can no longer
  bypass either check.

## [0.8.8] - 2026-09-09

### Fixed

- Check content, runtime, geometry, and section evidence before exhaustive
  transition probes; foundation failures block dependent motion sweeps.
- Remove blanket measured-height floors and arbitrary whitespace corrections
  from generation guidance. Restore source sizing and actual pin mechanics.
- Trace missing text through capture, generation, and rendered state before
  visual refinement, and validate each repair with its relevant failure signal.
- Separate targeted repair from comprehensive closeout, including media-region
  mismatches that require reference evidence rather than an automatic pass.

## [0.8.7] - 2026-09-09

### Fixed

- Preserve authored inline media sizing and fit through capture and component
  generation instead of replacing parent-relative sizing with snapshot pixels.
- Preserve shared positioned ancestors when a section and uncovered backdrop
  content are emitted as separate components.
- Retain every observed scroll-linked motion row instead of silently truncating
  runtime capture to the first 30 targets.
- Verify intermediate scroll states within captured motion intervals, and require
  trajectory and section checks before expensive motion comparison sweeps.
- Distinguish targeted repair evidence from mandatory full closeout verification;
  fired events and matching DOM dimensions are not visual parity evidence.

## [0.8.6] - 2026-09-09

### Fixed

- Require targeted repair of known runtime and geometry failures before repeating
  expensive visual sweeps; preserve mandatory canonical verification for closeout.
- Stop the verification umbrella after required checks fail instead of continuing
  into additional visual capture; make runtime and geometry prerequisites part of
  the dispatch dependency graph so targeted selection preserves their checks.

## [0.8.5] - 2026-09-09

### Changed

- Route unavailable specialized roles to generic native workers using the same
  evidence contract before considering inline fallback.
- Bound enrichment and diagnostic reads to current gate failures and referenced
  artifacts; avoid repeated whole-document reads and rejected role retries.
- Distinguish missing producer artifacts and normal enrichment from persistent
  pipeline failures; keep fresh-run discovery and site evidence inside its workspace.

## [0.8.4] - 2026-09-09

### Changed

- Preserve source responsive structure from initial generation independently of
  desktop-first verification: retain media/container queries, fluid expressions,
  layout variants, and responsive asset choices.
- Make responsive implementation policy explicit in generation plans and shared
  analysis, enrichment, and component-generation guidance.

### Fixed

- Recognize CSS width range media queries when restoring authored responsive
  font sizing instead of keeping capture-time inline pixel values.

## [0.8.3] - 2026-09-09

### Changed

- Default to desktop verification with bounded live layout probes; keep full
  responsive scope explicit and offer additional layouts after desktop completion.
- Reuse validated, expiring reference/calibration captures across implementation edits.
- Support targeted repair checks with dependency closure and explicit partial receipts.
- Classify failures and stop repeated unchanged failures until diagnosis or new inputs.
- Bind completion stamps to verification scope and reject partial iteration closeout.

## [0.8.2] - 2026-09-09

### Fixed

- Preserve collapsed word separators when collecting visible runtime text.
- Follow rendered local React child components when checking asset placement.
- Reacquire declared scroll-transition targets after React remounts.
- Render advisory tree-diff rows without aborting report generation.
- Honor explicitly declared font-family substitutions in masked-region checks
  without suppressing unrelated style differences.
- Avoid orphan continuation locks on absent receipt reads and pass large
  implementation-scope file inventories through a temporary file.
- Distinguish time-driven motion from scroll endpoint failures with fixed-scroll
  control samples; contaminated measurements remain inconclusive.

## [0.8.1] - 2026-09-08

### Fixed

- Run verification prerequisites and required checks before the post-implement
  completion gate, and stop closeout when those checks fail.
- Keep implementation font verification results out of generation-plan inputs
  while retaining invalidation for captured font sources and substitutions.

## [0.8.0] - 2026-09-08

### Changed

- Use the deterministic pipeline driver as the standalone capture default and
  resolve installed helper scripts independently of the caller's cwd. A
  successful driver run ends capture instead of repeating the manual runbook.
- Accept transition videos or distinct captured image states backed by matching
  live-capture or artifact-inventory provenance. Full-scroll recording remains
  a separate requirement.
- Update all four README editions with installation, reference evidence,
  Phase 2 recovery, and off-pipeline Stop guidance.

### Fixed

- Collect long hover evaluations through bounded start-and-poll requests,
  retaining the full candidate budget without replaying timed-out evaluations.
- Keep splash initialization options stable across browser commands and close
  owned sessions before removing their initialization script.
- Preserve individual subprocess attempt logs alongside the latest log so
  retries do not erase earlier capture failures.
- Validate transient splash transition targets against captured splash DOM
  snapshots as well as the settled page structure, without treating spec or
  reconciliation declarations alone as evidence of a live element.
- Bound frozen comparison session names for macOS UNIX socket paths while
  preserving run isolation and exact cleanup ownership.
- Preserve explicit empty structural-only section lists instead of expanding
  them to wildcard substitutions, and resolve paid-asset evidence from the
  reference root during per-viewport comparison.
- Keep browser namespace and launch settings stable across capture producers,
  pin viewport and color scheme before navigation, and preserve caller-owned
  sessions when reusing them.
- Bind redirected navigation evidence to the requested URL, session, and
  namespace. Reject unrelated origins during extraction and after bridge
  screenshots before publishing captured artifacts.
- Restore viewport and media settings during scroll recording, preserve saved
  browser state for subsequent extraction, and clean up recording resources
  while retaining the capture driver's failure status.
- Defer provisional or failed reference evidence only when Phase 2 runs later
  in the same invocation. Phase 2 repairs the evidence and reruns the reference
  gate. Resumes recheck current evidence when a baseline or earlier reference
  completion exists, and fail if a previously completed baseline is missing.
- Count only baseline PNG files in the reference screenshot check, excluding
  unrelated files and nested artifacts.
- Reassemble `extracted.json` after live region capture changes its interaction
  inputs, refresh preserved hover inventory ordering, and forbid output pipes
  that can mask the capture driver's exit code.
- Preserve scope when recovering functional hover selectors, support
  pseudo-element owners, and exclude unsupported multi-element hover conditions
  instead of dropping required states. Preserve same-element conditions across
  equivalent hover selector orders and case-insensitive legacy pseudo-elements.
  Preserve quoted attribute values and escapes when resolving pseudo-element
  owners for hover verification.
  Keep a bounded top-50 candidate budget,
  including transition-bearing runtime targets, and skip Node-dependent parser
  tests when Node is unavailable.
- Capture hover evidence from stable viewport pairs before cropping the same
  box, so element screenshots cannot silently erase a real hover delta.
- Wait for recorded splash completion in fresh region-capture sessions before
  classifying delayed elements as absent.
- Preserve legitimate fixed page content during section comparison and avoid
  replay-track candidate collisions, including generated names that overlap
  existing basenames and repeated declarations.
- Reject stale same-version Claude cache contents and remove legacy skill
  symlinks only when they point to known project-owned locations. Installed
  Claude sessions use the normal launcher without a duplicate `--plugin-dir`.
- Explain that the off-pipeline Stop guard requires both external browsing and
  markup/style write attempts, including earlier or denied attempts. Markdown
  alone does not activate it, and matching this heuristic does not establish
  clone intent.

## [0.7.53] - 2026-09-06

### Fixed

- Give a failing gate more than one chance, and never stop in silence. The Stop
  hook released the turn the first time Claude Code reported
  `stop_hook_active`, handing closeout to "the driver's STATUS marker + stall
  watchdog" -- machinery that exists only in the benchmark harness. In an
  ordinary interactive session that meant the agent was nudged exactly once and
  then stopped, with gates still failing and nothing said about it. Observed in
  the field as a ten-hour stall: `section-compare` had recorded critical
  failures across every viewport at 00:55 and the session sat idle at 0% CPU
  until it was inspected by hand; the only evidence was a file mtime.

  A re-entrant stop is now retried up to `UI_RE_STOP_RETRY_CAP` times (default
  3, `0` restores the previous single-release behaviour) before the turn is
  released. The bound the original guard existed to protect -- no unbounded
  block loop -- still holds; it simply moved off 1, because a gate failure
  normally needs several edit/re-run rounds.

  When the budget is spent the run still ends, but it now prints which gate is
  failing and states plainly that the output is incomplete. A silently
  unfinished clone is indistinguishable from a finished one, which is the same
  class of defect as a gate false-pass.

## [0.7.52] - 2026-09-05

### Fixed

- Restrict section-compare's heuristic overlay sweep to `position: fixed`. It
  removed any element over 30% x 20% of the viewport whose class contained
  `popup|modal|cookie|banner|overlay|signup` at fixed OR absolute position --
  and those are role words, not vendor names. Measured on three production
  pages, the `absolute` half caught only real content (navercorp
  `.banner__img` carrying two images and `.banner__info` carrying 97 characters
  of copy; webflow `.marquee-overlay`) while the `fixed` half caught nothing at
  all, so this loses no measured coverage. The removal runs on the reference
  and the implementation alike, so the deletion was invisible: both sides lost
  the content and the section compared equal. A per-site absolute overlay that
  genuinely needs removing belongs in `SECTION_FIXED_OVERLAY_SELECTORS`.
- Drop `[id*=cookie]`, `[class*=cookie-banner]` and `[class*=consent]` from
  transition-compare's default `EXCLUDE_SELECTORS`. Those excluded a page's own
  cookie or consent section from reference transition detection, so its
  transitions never entered the spec and the clone was never asked to implement
  them -- a silent under-population rather than a reported gap. The default now
  reads the vendor list from `ui_clone.section_capture`, leaving Finsweet
  (`.fs-cc_*`) as the only extra entry.

### Verified

- Cookiebot, Didomi and Complianz container ids confirmed on live pages running
  those CMPs. Usercentrics and Quantcast remain documented but unobserved --
  neither rendered a banner during the probe. usercentrics.com incidentally
  confirmed why the proposed `#uc-banner` was dropped: the site uses `uc-` as
  its own namespace (`#uc-main`, `#uc-ask-ai-modal`).

## [0.7.51] - 2026-09-05

### Fixed

- Stop deleting the site's own iubenda footer links at capture time.
  `[class*=iubenda]` also matched the badge anchor a site renders in its footer
  (`class="iubenda-white iubenda-embed"`), so the privacy/cookie policy links
  vanished from the reference and, symmetrically, from the clone -- a clone
  could omit them entirely and still pass. The two badge classes appear 0 times
  in the CMP core bundle, so excluding them cannot weaken banner removal.
  `[id^=iubenda-]` is replaced by the three ids the core actually reaches for;
  the prefix bought nothing and did catch the badge's `id=iubenda-embed`
  fallback. The class match stays broad on purpose: iubenda's overlay roots are
  not all under `-cs-` (`iubenda-alert-dialog`, `iubenda-iframe-popup`,
  `iubenda-floatable-*`), so narrowing to `[class*=iubenda-cs]` would have
  missed three full-screen modals. Verified in a browser against real markup:
  old selector removed 4 overlays plus both footer links, new one removes the
  same 4 overlays and no links.

## [0.7.50] - 2026-09-05

### Fixed

- Replace two CMP overlay selectors that were removing the wrong elements at
  capture time. `[class*=cookieconsent]` matched no consent container at all --
  Osano/Insites never puts that string in a class -- while Cookiebot's `uc.js`
  sets `cookieconsent-optin-marketing` on consent-gated iframes and their
  containers, so the reference lost real embeds and the clone lost its copy:
  an empty-vs-empty compare that passes. `[id^=cky-]` matched only
  `<style id="cky-style">` on a CookieYes page, stripping the banner's
  stylesheet and leaving it reflowing as unstyled block text. Verified against
  `consent.cookiebot.com/uc.js`, the `cookieconsent` build, and the CookieYes
  frontend bundle. Replaced by `.cc-window` and the `.cky-*` container trio,
  which are the real containers for the two most prevalent CMPs.
- Wrap the overlay removal in `try/catch`. `querySelectorAll` throws on a
  malformed selector list, which aborted the whole pause IIFE before it could
  pause animations or video -- and `_run_agent_eval` discards output with
  `check=False`, so every capture would have run unpaused with no signal.

### Added

- Extend CMP coverage to Cookiebot, Usercentrics, Didomi, Quantcast Choice and
  Complianz using vendor-namespaced container ids only. A persistent consent
  banner occludes content and inflates every section's AE uniformly.
- `CMP_OVERLAY_SELECTORS` is now a single source of truth, read by
  `section-compare.sh` through `--print-cmp-selectors`. The shell path kept its
  own copy plus `#cookie, [class~=cookie], [class*=cookie_]`; those bare matches
  are gone. Drift mattered because the ref-calib capture applies only
  `_pause_js`, so a selector in one path and not the other made ref and
  ref-calib disagree and downgraded the section to layout-only parity.
- `tests/test_capture_pause_consent.py` pins the invariant as a grammar over the
  tuple rather than a substring search over the emitted JS, and asserts the
  grammar rejects the ten bad shapes that were shipped or proposed here --
  including both selectors removed above.

## [0.7.49] - 2026-09-05

### Fixed

- Extract motion construction sites the bundle parser could not previously
  reach. Bundlers rename the imported binding, so production call sites read
  `o.timeline({...})` rather than `gsap.timeline({...})`; anime v4 renamed its
  entry points to `animate()` / `createTimeline()`; Webflow IX2 declares its
  trigger in `eventTypeId`, which was not extracted at all. Measured on
  production bundles for each library.
- Scan `.mjs` and `.cjs` bundles. Globbing only `*.js` made every ES-module
  bundle invisible to every extractor, so a site shipping its page code as
  `.mjs` produced an empty `bundle-extraction.json`.
- Resolve anime's scroll binding through the assignment that produced it, since
  real code passes `autoplay: <observer>` rather than inlining `onScroll(...)`.
- Traverse dict-valued extractions in `_bundle_scroll_sites`, so IX2's summary
  object reaches `spec-bundle-site-coverage` instead of being skipped.

### Added

- `inline-scripts.sh` materializes inline `<script>` bodies into `bundles/`.
  Chunk download follows `script[src]` only, so a site declaring its motion
  inline shipped no bundle evidence at all — on one production page the inline
  scripts alone carry 24 GSAP construction sites, one scroll-linked. The
  collector also walks shadow roots. Wired into Step 5c-a.
- Mark Framer `useScroll` / `useMotionValueEvent` as scroll-linked sites, so
  `spec-bundle-site-coverage` covers Framer references and not only GSAP.

## [0.7.48] - 2026-09-05

### Fixed

- Extract GSAP construction sites through minified bindings and nested config
  objects. Flat brace patterns could not span a nested `scrollTrigger`, and
  requiring the literal `gsap.` prefix matched only the vendored library's own
  internals, so a scroll-driven reference could yield an empty
  `bundle-extraction.json`. The same nesting defect affected anime keyframe
  arrays and nested Lenis options.
- Reject a non-page or explicit-failure `agent-browser` eval envelope in
  `capture-states.sh` and `element-evidence.sh` before any artifact is written.
- Read region geometry from the `bounds {x, y, w, h}` shape ui-capture emits,
  and fail a partial geometry claim instead of skipping the size and page-bound
  checks.
- Validate rasters for unrecognized `triggerType` values and report every
  declared artifact, which also clears a checker-passes/gate-fails deadlock.
- Require the replay-track change band to be populated, not merely wide, and
  reject an empty recording manifest.
- Clear the previous run's replay candidate before capture so a wrapper that
  exits without writing cannot have stale output read as fresh.

### Added

- `spec-bundle-site-coverage`: every scroll-linked `bundle-extraction.json`
  construction site must be cited by a `transitions[]` entry
  (`sourceArtifact` + exact `sourceId`) or carry a structured `skipped[]`
  reason. Signal-class coverage alone let a single entry naming "scroll"
  certify a reference whose bundles declared many separate scroll timelines.
- Deny tool writes to `capture-artifact-inventory.json`, the checker verdict the
  reference gate trusts as real-detection provenance.
- Run the replay-track integration suite in CI; it had no coverage because the
  suite is gated behind `UI_CLONE_INTEGRATION=1`.

### Changed

- Record an uncaptured-evidence gap in `verification-plan.json` `evidenceGaps`
  rather than `deferredChecks`, which blocks closeout and advises a tier bump
  that cannot produce missing evidence.
- Correct the Step 5d claim that `gate spec` cross-counts every
  `bundle-extraction.json` site and every `interactions-detected.json` row; name
  the checks that actually enforce each input.

## [0.7.47] - 2026-09-03

### Added

- Add replay-track capture and comparison evidence for deterministic timed,
  action-driven, and scroll-driven motion reconstruction.
- Add capture-artifact inventory validation so reference readiness is backed by
  decodable, non-blank, state-distinct evidence instead of file presence alone.

### Changed

- Require Node.js 20 or newer, matching the bundled Playwright runtime.

### Fixed

- Keep capture sessions origin-safe and isolated, reject `about:blank` results,
  wait for measured splash readiness, and prove closure-hidden smooth-scroll
  engines from navigation-time root wheel listeners before extraction.
- Preserve scroll-correlated DOM mutations and bound browser evaluations so
  long animated pages complete within the browser IPC deadline.

## [0.7.41] - 2026-09-01

### Fixed

- Detect a real PATH-backed `agent-browser` executable before fan-out session
  cleanup, instead of mistaking the navigation watchdog shell function for an
  installed CLI on dependency-light Linux runners.

## [0.7.40] - 2026-09-01

### Fixed

- Install ffmpeg and ImageMagick in GitHub Actions before running the local CI
  mirror, provide the ImageMagick 7 command surface on ImageMagick 6 runners,
  and move checkout/setup-uv to their Node 24 action majors.
- Make verification-plan staleness checks use GNU `stat -c %Y` before BSD
  `stat -f %m`, preventing Linux filesystem-stat output from entering integer
  comparisons.
- Keep Pillow lazy at the reference-media decode boundary so geometry and
  canonical verification modules remain importable from dependency-light
  system Python environments.
- Resolve hover comparison libraries from the checkout when tests or hosts
  override the plugin root, and avoid counting measured selectors twice in the
  fallback probe.
- Skip fan-out session cleanup only for an absent or non-runnable browser CLI;
  real cleanup failures continue to fail closed.

## [0.7.39] - 2026-09-01

### Fixed

- Quiet CI runs now retain and print the complete output from a failing step,
  so Linux-only test failures remain diagnosable in GitHub Actions logs while
  successful runs stay silent.

## [0.7.38] - 2026-08-31

### Fixed

- Canonical and structural completion stamps now fail closed when
  `sections/result.txt` exists without a valid matching SHA-256 evidence pin.
- Asset extraction now rejects non-public network targets, guarded redirects,
  DNS rebinding, and decoded or symlinked paths that escape the implementation
  public directory.
- External-browse breadcrumbs now recognize environment-prefixed
  `agent-browser open` commands without matching quoted or heredoc data.
- The universality gate now uses one portable Python scanner so macOS and Linux
  reject the same maintainer-only labels and production-language leaks.

## [0.7.37] - 2026-08-30

### Fixed

- Codex ui-clone hooks are now project-scoped. The global plugin bundles an
  explicit empty manifest, install/update removes legacy global ui-clone
  entries, and `ui-reverse-engineering` configures the canonical six routes in
  the active workspace only. Unrelated Codex sessions no longer run or display
  ui-clone hook status lines.
- Interactive Claude clone runs now acquire a host-owned continuation lease
  before reference capture. A blocked Stop hook can resume the same ordinary
  session until canonical completion, while Codex keeps its native goal-driven
  lifecycle and receives no Claude-only Cron hooks.
- Claude direct slash-command activation now uses a Claude-only
  `UserPromptSubmit` continuation route. Live interactive sessions may deliver
  `/ui-clone-skills:ui-reverse-engineering ...` as command prompt content
  without a `Skill` tool call, so exact-start slash matching is now the primary
  lease bootstrap path; `PreToolUse:Skill` remains a fallback for tool-based
  activation, and prose mentions, Codex `$...` syntax, partial prefixes, and
  other skills remain no-ops.
- Canonical verification failures now remain recoverable for implementation
  rework instead of closing the run. Legacy `canonical-verify-failed` state is
  normalized across status, generation guards, Stop handling, and continuation;
  explicit hard-cap and unclonable outcomes remain terminal.
- Transition-spec validation now resolves every referenced local media artifact
  and fingerprints accepted media recursively, so renamed, missing, stale, or
  mutated frames invalidate the capture inventory before generation. Direct
  writes to `generation-plan.json` are also blocked outside its canonical
  generator.
- Bundle-literal `scrollY` pixel ranges now remain an explicit
  `scroll-state-machine` input domain through extraction and generation. The
  selector-scoped runtime writes `top` directly to the fixed target instead of
  treating pixel thresholds as page progress or inserting a motion wrapper,
  and runtime parity probes now observe computed `top` changes on navigation
  roots.
- Stop-hook impl pairing now honors `impl/.ref-dir` ownership for explicit
  pipeline-state and `.impl-root` bindings, so a fresh ref cannot inherit the
  verification block for a stale root-level impl owned by another ref. Phase
  execution also refreshes the reciprocal marker after late impl creation and
  refuses to overwrite a foreign ownership claim from stale state.
- Each benchmark-harness iteration now uses a fresh Claude session UUID. Claude
  Code rejects a second `--print` process that reuses an already-consumed
  `--session-id`; the old run-level reuse made iteration 2 fail before model
  execution and abort after three zero-token driver failures.
- Claude installs delivered an empty plugin. `claude plugin install` copies the
  marketplace source into its own per-version cache without following symlinks,
  and the registered source was the symlink projection — so the cache held zero
  files and every session outside the checkout loaded no hooks and no skills,
  while `plugin list` reported the plugin installed and enabled. Claude now gets
  its own real-file source directory, staged and asserted symlink-free before
  registration; the projection stays symlinked for Codex, which reads its
  install in place. The installer additionally runs an installed hook out of the
  host cache and fails if it does not execute.
- An install over an existing install refreshes it via `claude plugin update`
  instead of reporting nothing to do — the host cache is keyed by version, so
  "present in `plugin list`" meant "cached", not "current".

### Changed

- The benchmark harness marks its `claude --print` children with
  `UI_RE_HEADLESS_DRIVER=1`, which demotes the section_gate Stop block to a
  stderr advisory. A Stop block under `--print` ends the turn with no printed
  answer, costing an iteration for a nudge the between-iteration gates already
  make. `pre_bash` still blocks.

## [0.7.24] - 2026-06-05

Gate enforcement on Codex + transition-fidelity hardening.

### Added

- **Codex gate-hook enforcement on both hosts.** `install.sh` now merges the gate
  hooks into `~/.codex/hooks.json` (codex-cli 0.137 removed the `plugin_hooks`
  feature, so plugin-manifest hooks no longer load), and the hooks dual-emit the
  Codex (`decision: "block"`) and Claude Code
  (`hookSpecificOutput.permissionDecision: "deny"`) shapes — so the
  premature-action / unverified-completion gates enforce on Codex, not just
  Claude. Adds `install.sh --uninstall`.
- **Transition-fidelity gate enforcement.** Three gates that silently passed a
  section-AE-only run now fail-close: `header-state-runtime-check.sh` compares the
  header's scroll GEOMETRY trajectory (height / padding / transform / position at
  scroll 0/200/600/25%) so a class-less geometric header — or an impl that pins it
  — is caught; `hover-state-compare.sh` fails when `signals.hasHover` is set but
  no hover regions exist and synthesizes targets from `hover-css-rules.json` /
  `hover-candidates.json`; `transition-proof-rollup.sh` and `runtime-proof-rollup.sh`
  validate the hover-state result and the header geometry trajectory.

### Changed

- **Section-aligned scroll coverage.** `batch-scroll.sh` now pairs semantic
  ref/impl section anchors before capturing scroll diff probes and adds extra
  entry/mid/exit samples around sticky, pinned, and scroll-transition regions.
  Legacy same-percent scroll capture remains available as
  `SCROLL_CAPTURE_MODE=percent` fallback.
- **Deterministic scroll-zoom auto-wrap + driver coherence.** The transpiler
  auto-wraps the scroll-zoom background in `<ScrollScrub>`, resets frozen-scrub and
  zero-scale entrance states to their visible rest, and keeps the
  `ScrollStateDriver` mount⟺emit invariant (it emits the driver from the actual
  `data-stroke-draw` / `data-scroll-fade` stamps and mounts it on the Next App
  Router page too). A frozen sub-unity scale is reset only when the plan declares a
  `scrollScrub` band, so static decorative scales are preserved.

## [0.7.23] - 2026-05-31

Patch release for CSS-module-heavy clone fidelity.

### Added

- **Forensic preservation planning.** `generation-plan.json` now emits a `forensicPreservation` contract for CSS-module-heavy references, directing agents to start from ref-derived JSX plus local CSS chunks instead of freehand Tailwind rebuilds.
- **Forensic preservation enforcement.** The post-implement gate now fails CSS-module-heavy clones that ignore the contract by omitting copied `src/ref-css` files, local CSS imports, or preserved CSS-module `className` tokens.

### Changed

- **Clone generation guidance.** The `ui-reverse-engineering` skill now treats CSS Modules / heavy motion pages as local-CSS scaffold preservation targets first, with transitions layered on via local React/CSS/runtime controllers and the existing no-proxy/no-ref-JS boundaries preserved.
- **Missing CSS artifact recovery/blocker.** CSS-module-heavy refs no longer downgrade to `standard-react-rebuild` when CSS chunks are absent. The generation plan first recovers stylesheet links from `head.json` / `extracted.json`; if CSS still cannot be recovered, it marks the run blocked and the post-implement gate rejects handwritten local CSS as a bypass.
- **Transition proof semantics.** `transition-compare` is now treated as hover/end-state evidence only; scroll, splash, IO, and click motion rely on `transition-fires`, `video-motion`, and composite `transition-proof` instead of a misleading generic transition pass.

## [0.7.22] - 2026-05-26

Patch release for natural Codex clone workspace guidance.

### Added

- **Playwright command guard.** Natural clone implementation workspaces now
  warn workers not to run the invalid `npx playwright node` command and point
  inline browser-inspection scripts at plain `node`, while keeping the visible
  user prompt terse.

### Fixed

- **Asset registry placement evidence.** Section asset placement now follows
  named local imports such as `import { heroImages } from "../data/assets"` and
  checks only the imported export definition, so central asset registries do
  not create blanket false passes or false missing placements.

## [0.7.21] - 2026-05-26

Patch release for section-aware asset placement checks.

### Fixed

- **Nested visible-image coordinate mapping.** `asset-placement-check.sh` now
  reads image coordinates from extractor `rect` payloads and section starts
  from `section-map.json` `y` fields, so visible assets are no longer skipped
  as non-mappable solely because the schema is nested.
- **Component-map file inference.** Asset placement now infers likely React
  section component files from `sectionId` / `componentName` when
  `component-map.json` does not include concrete file paths, catching clones
  that reference downloaded assets globally instead of in their original
  section.

## [0.7.20] - 2026-05-26

Patch release for natural-prompt Codex clone runs.

### Added

- **Natural prompt closeout guard.** Codex plugin defaults and the
  `ui-reverse-engineering` skill now require `completion-report.sh` plus
  `python -m ui_clone.goal <ref-dir> --check-done` before any success claim,
  even when the visible user prompt is a terse "copy this site" request.
- **Natural onpixel clone prompts.** The onpixel Codex loop now sends clone
  workers a short user-like URL copy request and moves runner constraints into
  the implementation workspace `AGENTS.md`, preventing internal artifact
  references from leaking into benchmark prompts.

## [0.7.19] - 2026-05-26

Patch release for general clone-loop completion safeguards.

### Added

- **Local source reuse contamination detection.** Added a generic
  `ui_clone.local_source_reuse` helper that detects copy-style reuse of
  protected local exemplar roots from clone transcripts or embedded absolute
  paths. The onpixel loop now uses it to mark reused showcase implementations
  as `completionStatus=contaminated`, writes `source-reuse.md`, disables
  preview eligibility, and skips skill-fix escalation for contamination.
- **Strict done runtime evidence.** `benchmark_harness.check_strict_done` now
  requires `runtime-proof.json`, `transition-proof.json`, and a passing
  `asset-utilization.json` with at least five downloaded assets before a loop
  can claim completion.
- **Canvas/WebGL completion guard.** Canvas-primary and WebGL-primary refs now
  require explicit canvas-replay closeout proof in strict completion checks,
  and `runtime-proof-rollup.sh` now includes `runtime-frame-proof.json` so
  planned canvas/WebGL/Lottie frame-delta checks cannot be silently skipped.

### Fixed

- **Rendered text fidelity coverage.** `text-fidelity-check.sh` now scans JSX
  as well as TSX components, ignores cookie/consent overlay text as non-target
  copy, and uses `element-roles.json` as rendered-text allowlist evidence.
- **Transition proof grounding.** `transition-proof-rollup.sh` now treats
  declaration-only or single-sample transition coverage as inventory unless a
  runtime proof source, including `transitions/result.txt`, carries the motion
  evidence.
- **Original URL preflight tolerance.** `auto-verify.sh` no longer blocks solely
  because a browser-loadable origin rejects raw curl preflight; the browser
  verification still decides fidelity.

## [0.7.18] - 2026-05-26

Patch release for completion-focused onpixel clone loop automation.

### Added

- **Clone completion attempts.** `python -m ui_clone.onpixel_showcase_loop`
  now accepts `--clone-attempts` to keep a site on the clone worker for
  multiple bounded passes until strict inspection reports done or the attempt
  budget is exhausted.
- **Issue-only skill fix policy.** The new `--skill-fix-policy issue-only`
  mode launches the maintainer pass only when a clone pass writes
  `skill-issue.md`, keeping ordinary incomplete clone work on the clone worker
  instead of prematurely classifying it as a plugin repair pass.

## [0.7.17] - 2026-05-26

Patch release for section-compare goal routing consistency.

### Fixed

- **Clean section-compare prerequisite routing.** `ui_clone.goal` now routes a
  clean `section-compare` state with missing earlier gates to the earliest
  missing prerequisite instead of asking the worker to re-run
  `section-compare.sh`, and `--check-done` prints the missing-prerequisite
  diagnostic to stderr before exiting nonzero.

## [0.7.16] - 2026-05-26

Patch release for hotlink-protected image asset downloads.

### Fixed

- **Asset download browser fallback.** `asset-download.sh` now uses captured
  page URL metadata as the referrer for image downloads and replaces the
  unsupported `agent-browser fetch` fallback with supported `open` and
  `eval --json` commands, preventing browser-loadable CDN assets from being
  logged as failed solely because the fallback command is unavailable.

## [0.7.15] - 2026-05-26

Patch release for one-shot verifier artifact stability.

### Fixed

- **Required media coverage path audit fields.**
  `required-media-coverage-check.sh` now emits `implRoot`, `implDir`,
  `implSrcDir`, `implPublicDir`, and `implPkgJson` even when
  `required-media.json` is absent, so the `post-implement` gate can validate
  the artifact provenance instead of failing a valid no-op result.
- **Required-check dispatcher text/dom outputs.**
  `run-required-checks.sh` now passes `--out` to `text-fidelity-check.sh` and
  `dom-mirror-check.sh`, materializing the artifacts declared in
  `verification-plan.json` during one-shot dispatch.
- **Transition compare no-transition skip artifact.**
  `transition-compare.sh` now writes `transitions/result.txt` and
  `transitions/report.json` when no CSS transition elements are detected on
  the reference, and its cleanup trap preserves the intended zero exit status.
- **Asset placement host Python compatibility.**
  `asset-placement-check.sh` now defers inline Python annotation evaluation,
  matching the portability guard used by other shell-embedded Python scripts
  when host `python3` resolves to Python 3.9.

## [0.7.14] - 2026-05-26

Patch release for tree-diff verifier portability.

### Fixed

- **macOS tree-diff temp files.** `tree-diff.sh` now uses suffix-free
  `mktemp` templates and explicit temp-file failure handling, preventing
  BSD/macOS hosts from failing before writing `tree-diff-status.json`.

## [0.7.13] - 2026-05-26

Patch release for state-coverage goal routing and extractor portability.

### Fixed

- **State-coverage goal cards.** `ui_clone.goal` now maps the documented
  `state-coverage` gate to a concrete goal and gate command instead of
  reporting it as an invalid pipeline state.
- **Transition categorizer host Python compatibility.** `transition-categorize.sh`
  now defers inline Python annotation evaluation so hosts whose `python3`
  resolves to Python 3.9 can still enrich `transition-spec.json`.

## [0.7.12] - 2026-05-26

Patch release for portable extraction script durations.

### Fixed

- **macOS extraction duration reporting.** `download-chunks.sh` and related
  extraction scripts now use a shared Python monotonic millisecond helper
  instead of GNU-specific `date +%s%3N`, preventing successful artifact writes
  from ending with a duration arithmetic failure on macOS.

## [0.7.11] - 2026-05-26

Patch release for section-map-backed section matching.

### Fixed

- **Impl semantic wrapper pairing.** `section-compare.sh` now probes impl
  semantic wrappers and augments `impl-sections.json` from `section-map.json`
  identities before matching. This prevents synthesized ref rows such as
  `main#home` from being falsely paired to their first child section when the
  impl DOM contains the matching wrapper but runtime enumeration descended
  through it.

## [0.7.10] - 2026-05-26

Patch release for goal-card closeout consistency.

### Fixed

- **Goal-card done prerequisite guard.** `ui_clone.goal` now treats
  `current_gate == "done"` as incomplete when `pipeline-state.json` is
  missing earlier completed gates, routes the worker to the earliest missing
  gate, and makes `--check-done` exit non-zero instead of stopping on clean
  `sections/result.txt` alone.

## [0.7.9] - 2026-05-26

Patch release for section-compare failure status stability.

### Fixed

- **Section-compare failure guidance exit codes.** `section-compare.sh` no
  longer pipes long markdown guidance excerpts through `head` while
  `pipefail` is enabled, preventing SIGPIPE-derived `141` exits after
  artifacts are written. Visual mismatches now return the documented normal
  failure status.

## [0.7.8] - 2026-05-26

Patch release for earlier transition-spec grounding.

### Fixed

- **Spec-time `source_chunk` grounding.** The `spec` gate now rejects
  `transition-spec.json` entries whose `source_chunk` points outside captured
  bundle/CSS/HTML artifacts, using the same `inline init` sentinel accepted by
  `post-implement`. This catches canvas/runtime evidence references before
  generation instead of forcing a late `post-implement` repair.

## [0.7.7] - 2026-05-26

Patch release for unattended onpixel showcase loop automation.

### Added

- **Codex onpixel showcase runner.** Added
  `python -m ui_clone.onpixel_showcase_loop` to enumerate the local onpixel
  showcase catalogue, generate per-site handovers under `tmp/`, run an
  unattended Codex clone pass into `tmp/onpixel-codex-loop/<slug>/impl`, and
  optionally run a separate skill-fix Codex pass from the clone evidence.
  Clone work and plugin repair are deliberately separated so legitimate skill
  fixes do not happen inside an impl iteration. Each Codex pass also writes a
  polled `codex-*-status.json` heartbeat next to the JSONL transcript so a
  sleeping/remote operator can check progress without a visible terminal tab.

## [0.7.6] - 2026-05-26

Patch release for transition roll-up artifact-name parity.

### Fixed

- **Scroll completion roll-up wiring.** `transition-proof-rollup.sh` now reads
  the canonical `scroll-completion.json` artifact produced by
  `scroll-end-completion-check.sh` and declared by `verification-plan.json`,
  so stuck scroll-scrub failures are included in `transition-proof.json`
  instead of being skipped as not applicable.

## [0.7.5] - 2026-05-26

Patch release for transition-proof strictness and historical changelog context cleanup.

### Fixed

- **Video-motion verdict strictness.** `transition-proof-rollup.sh` now fails
  when `transitions/video-motion-result.txt` exists but contains no clear
  PASS/FAIL marker, and it fails when `verification-plan.json` requires
  video-motion but the artifact is missing.
- **Historical changelog context.** Clarified the older hover/click
  multi-viewport note to point forward to the later v0.7.3 section-compare
  fan-out instead of leaving stale "out of scope for this release" phrasing.

## [0.7.4] - 2026-05-26

Patch release for multi-viewport closeout routing and transition proof
strictness.

### Fixed

- **Viewport-aware visual-judge routing.** `ui_clone.goal` now resolves
  multi-viewport `section-compare` rows like `[375x812] Hero Section` to
  `sections/viewports/<WxH>/sections/{ref,impl}/...` PNGs, so goal cards can
  still emit concrete `visual-judge.sh` commands after viewport fan-out.
- **Phase 6d transition proof strictness.** `transition-proof-rollup.sh` no
  longer accepts declaration-only `transition-coverage.json` as runtime proof
  unless a real runtime proof artifact passed (`reveal-trigger`,
  `scroll-end-completion`, or `video-motion`).

## [0.7.3] - 2026-05-25

Patch release for motion-fidelity follow-through after v0.7.2.

### Added

- **Section-compare viewport fan-out.** `section-compare.sh` now supports
  opt-in `VIEWPORTS=<WxH>,<WxH>` fan-out. The default single-viewport path is
  unchanged; fan-out runs each viewport into `sections/viewports/<WxH>/` and
  writes an aggregate `sections/result.txt` that remains parseable by gates.
- **Runtime GSAP target coverage advisories.** `runtime-spec-coverage.sh`
  now records unique GSAP timeline target coverage and emits a warning when a
  rich runtime timeline is only partially represented in `transition-spec.json`.

### Fixed

- **Nested duration/easing grounding.** `duration-easing-grounding-check.sh`
  now reads nested `animation.duration`, `animation.ease`, and other timing
  fields in `transition-spec.json`, so spec entries with structured animation
  blocks are not skipped.
- **Completion report structural-only visibility.** `completion-report.sh`
  now parses section rows instead of the summary footer and surfaces broad
  `STRUCTURAL_ONLY` coverage as a pixel-polish advisory.

## [0.7.2] - 2026-05-25

Patch release for downstream wiring exposed by the v0.7.1 hardening pass.

### Fixed

- **Runtime spec coverage for GSAP metadata.** `runtime-spec-coverage.sh`
  now validates captured `gsapTimelines` targets and `customEaseRegistry`
  keys, so runtime animation extraction fields added in v0.7.1 are consumed
  by downstream coverage instead of sitting unused.
- **Stop-hook active ref cleanup.** Active WIP refs now expire implicit
  activation by ref activity TTL and LRU-prune to the newest two sessions by
  default, removing stale explicit markers instead of letting old sessions
  stack indefinitely.
- **Goal-card structural-only advisories.** Broad-but-below-cap
  `STRUCTURAL_ONLY` coverage now appears in the goal card next action even
  when section-compare is otherwise clean, making skipped pixel AE polishing
  visible before an agent reports completion.

## [0.7.1] - 2026-05-25

Patch release for the post-0.7.0 verification hardening pass. The theme is
making fidelity gates harder to bypass while keeping legitimate canvas,
asset-substitution, and runtime-schema escape hatches explicit.

### Added

- **Canvas-replay closeout path.** Added `closeoutPolicy="canvas-replay"`
  routing, attestation files, stamp enforcement, and AE relief for
  sections tagged `kind="canvas"` in `section-map.json`. Relief widens the
  canvas AE/Mpx band; it does not bypass structural integrity, text
  fidelity, or non-canvas failures.
- **Reference asset allowlists for canvas replay.** Added attested
  ref-screenshot and ref-JS-loader allowlists so procedural canvas replay
  can use documented source material without tripping screenshot/proxy
  anti-cheat gates.
- **Runtime animation extraction depth.** `extract-animation-runtime.sh`
  now captures GSAP `CustomEase` registry data, tween targets, and timeline
  children so downstream coverage can reason about named ease curves and
  timeline structure.
- **Browser integration coverage for capture scripts.** Added opt-in
  browser tests around capture helpers and fixed the bugs those tests
  exposed.

### Fixed

- **Section-compare structural-only overreach.** The section gate now warns
  when 30%+ of rows are `STRUCTURAL_ONLY` even below the hard 50% bypass
  cap, with an explicit note that pixel AE polishing was skipped for those
  sections and instructions to narrow `asset-substitution.json`.
- **Verification-plan freshness.** Staleness detection now includes
  `states/*`, `animation-runtime-dump.json`, and derived splash/hover
  signals, so a plan generated before Phase A/B/C or runtime extraction
  gets regenerated instead of silently skipping motion checks.
- **State coverage strictness.** Motion-rich refs now fail closed when impl
  source lacks matching hooks, while generic class noise and comments are
  filtered to reduce false evidence.
- **Runtime and verification false positives.** Fixed structural-only
  auto-verify handling, Phase 6d ref-side transition-coverage schema
  tolerance, self-declared skip classification, quoted `agent-browser`
  eval output, Lottie false positives, and hero-composite absent-kind
  handling.
- **Hook and scope robustness.** `impl-scope-check.sh` now quotes its
  heredoc and passes `ALL_CHANGES` through the environment; closeout
  policy attestations and stamps are allowlisted in canonical ref
  artifacts; `ci-local.sh` self-heals stale drift-test markers.

### Changed

- **CI and metadata sync.** Deduplicated pytest/security work across the
  push pipeline and synchronized package/plugin versions at 0.7.1,
  including the previously stale `ui_clone.__version__`.
- **Plugin-fix escalation policy.** Documented how iteration agents escalate
  legitimate plugin bugs without bypassing `impl-scope-check.sh`, including
  regression-test expectations and baseline reset rules.

## [0.7.0] - 2026-05-25

Multi-snapshot capture + claude-fidelity release. Closes the largest
capture-side architectural gap revealed by the 26-site loop: a single
"settled" DOM snapshot misses splash transitions, scroll-driven state,
and hover state — and impl agents had to guess at the bridge between
no-render and final-render. This release captures all three phases and
adds a new gate that fails post-implement when impl source has none of
the hooks the multi-snapshot artifacts reveal.

Also folds in the claude-fidelity anti-cheat + escape-hatch battery
(F1 stub-element detector, F+E1 spec-bundle grounding + bundle-grep
context inject, D visual-judge-dispatcher) that landed during the
26-site loop diagnosis.

Bumped MINOR (not patch) because the release adds new public surface:
a new gate (`state-coverage`) in GATE_ORDER between `pre-generate` and
`post-implement`, three new shell entry points
(`scripts/extract/capture-{states,scroll,hover}.sh`), and a new
`ui_clone.visual_judge_dispatcher` module. Old ref dirs without
`states/` continue passing the new gate silently (backward-compat skip).

### New: multi-snapshot capture (Phase A + B + C)

**Phase A — splash transitions** (`scripts/extract/capture-states.sh`,
245 LOC, commit e2e5657). Single in-page Promise loop polls a composite
state hash (html/body class + scroll lock + full-screen overlay
presence + DOM length + computed-style fingerprint of top-3
above-the-fold elements) at 100ms intervals with a 5s wall cap and 2s
stability break. Compact deltas in `states/splash/trajectory.json`,
full outerHTML only for `0ms.json` / `settled.json` bookends and
structural mutations above 20% DOM delta. Six-item codex architectural
review applied before merge.

**Phase B — scroll snapshots** (`scripts/extract/capture-scroll.sh`,
290 LOC, commit 509a498). DOM state captured at 7 scroll percentages
[0, 10, 25, 50, 75, 90, 100]. Codex review applied: Lenis/Locomotive
scroll-engine detection with API delegation, 500ms floor +
hash-stability polling per stop, `scrollHeightDeltaPct` numeric exposed
instead of crude infinite-scroll boolean threshold. Output: per-pct
outerHTML + visibleSections in `states/scroll/<pct>pct.json`, compact
`trajectory.json`, `summary.json` with scrollEngine + static flags.

**Phase C — hover snapshots** (`scripts/extract/capture-hover.sh`, 310 LOC,
commit abc5328). Single in-page eval captures BOTH CSS `:hover` rule
signal (static CSSOM extraction — codex review item 1 surfaced that
synthetic dispatchEvent does NOT activate CSS :hover, so the rule body
IS the signal) AND JS-handler hover signal (synthetic
mouseover/mouseenter/mousemove dispatch + computed-style diff against
rest-state). Selector parser splits `.card:hover .title` into
activation=".card" + affected=".card .title". Per-elem files in
`states/hover/elem-<id>.json`, stable-id manifest with
`{id, kind, file, selector, activation, changedCount, schemaVersion}`.
C1 grid sweep dropped — agent-browser has no pixel-coord cursor primitive;
deferred to a future C3 mode driven by CDP `Input.dispatchMouseEvent`.

### New gate: `state-coverage`

Inserted into `GATE_ORDER` between `pre-generate` and `post-implement`.
Reads the three Phase A/B/C summaries + trajectories + manifest, then
grep-checks `impl/src/**/*.{tsx,ts,jsx,js,css,scss,vue,svelte,html}`
for matching hooks:

- **splash**: if `polls > 1`, impl must reference at least one captured
  body/html class string (`is-loading`, `is-loaded`, ...).
- **scroll**: if `static: false`, impl must use a scroll-state primitive
  (IntersectionObserver, ScrollTrigger, useScroll, useInView,
  scroll-snap, data-scroll, data-aos, framer-motion useScroll).
- **hover**: if `manifest.entries` non-empty, impl must have at least
  one hover handler (`:hover`, Tailwind `hover:`, `group-hover:`,
  `onMouseEnter`, `whileHover`, raw `mouseenter`/`mouseover` listeners).

Backward-compat: when `<ref_dir>/states/` is absent → single pass with
"no states/ directory — multi-snapshot capture not run (skip)". Partial
captures (e.g., splash but no hover) check only the present phases.

### Claude-fidelity battery (folded from 26-site loop diagnosis)

- **F1 — stub-element detector** (commit 837aa74): post-implement
  anti-cheat that catches impls with `<div>section</div>`-style stub
  elements masquerading as real content.
- **F + E1 — spec-bundle grounding + bundle-grep helper** (commits
  0a29a7c, 9eb7c3e): when post-implement fail count climbs, the gate
  emits a context injection with `bundle-grep <selector>` output
  showing the actual ref-bundle code for the worst-AE selectors.
- **D — visual-judge-dispatcher** (`ui_clone.visual_judge_dispatcher`,
  commit 84aaa5e): escape-hatch dispatcher that launches the LLM
  vision review (Phase E) when AE/SSIM + auto-diagnose loops are stuck
  >5 iterations. Cache-read integration into goal card rendering and
  operator escape-hatch script (`scripts/visual-judge-escape.sh`).

### Tests

- `tests/test_capture_states.py` — 6 tests, fake-`agent-browser`-on-PATH
  pattern.
- `tests/test_capture_scroll.py` — 10 tests.
- `tests/test_capture_hover.py` — 11 tests.
- `tests/gates/test_state_coverage.py` — 12 tests, pass/fail/skip
  scenarios for each phase + GATE_ORDER positioning check.

### Canvas-replay closeout policy (opt-in)

Operator-signed escape hatch for refs whose visual identity is
imperative-canvas-driven (WebGL UnicornStudio scenes, generative
scroll-driven plates, music sphere / `.bg-canvas` arc renderers). The
30-min canvas CSS replication cap remains the default — canvas-replay
is opt-in and requires explicit license attestation.

**Foundation** (commit e903334):
- New `PipelineState.closeout_policy = "canvas-replay"` (third value
  alongside `canonical` and `structural`).
- New Stop-hook enforcer `_enforce_canvas_replay_stamp` in
  `ui_clone/hooks/section_gate.py` — stamp freshness, sha256 tamper
  detection, impl-newer-than-stamp guard.
- New stamp writer `scripts/verify/check-canvas-replay.sh --write-stamp`
  validates `canvas-replay-attestation.json` shape + records sha256.
- Operator doc `skills/ui-reverse-engineering/canvas-replay-mode.md`.

**Gate-side relief** (three follow-up commits):
- New `ui_clone/policies/canvas_replay.py` helper resolves the 3-condition
  gate (closeoutPolicy + attestation file + section.kind=="canvas") into
  a single set lookup. Fail-closed on every missing condition.
- **`section-compare`**: critical AE/Mpx ceiling widens from >20000 to
  >40000 for canvas-tagged sections. Rows within the widened band
  downgrade FAIL → PASS; rows above stay critical (relief widens the
  band, it does not bypass). STRUCTURAL_ONLY critical-override,
  threshold-gaming, and missing-impl checks remain strict.
- **`ref-js-loader`**: URLs declared in `attestation.ref_canvas_sources[]`
  are exact-string allowlisted (both static scan and runtime probe).
  Other ref bundles from the same host still fail — exact URL equality,
  not origin allowlist (codex review Q3).
- **`ref-screenshot-asset`**: byte-identical-copy violations whose source
  PNG belongs to a kind="canvas" section are allowed. `ref-path-reference`
  (generic substring leaks) stays strict because the substring doesn't
  pinpoint a section.

**Boundary** (codex review applied to foundation): canvas pixels ONLY.
Text fidelity, font parity, runtime-DOM parity, transition-compare
remain unaffected by all four relief points.

**Tests**: 12 unit tests for the policy helper (all fail-closed paths +
alias resolution), 7 section-compare boundary tests, 4 ref-js-loader
integration tests, 4 ref-screenshot-asset integration tests.

## [0.6.0] - 2026-05-24

Section-staged convergence release: a separate closeout proof for plans that
opt into structural section convergence (canonical verify-stamp.json untouched),
plus a wave of "stop the loop from running forever" fixes — terminal state
written to disk instead of inferred from a banner, abort cards no longer
contradict themselves with a runnable "Next action", and concurrent driver
sessions stop stomping each other's bypass marker. Net effect: previously
human-driven termination decisions (record-unclonable, switch to next URL)
now ride the same persisted state every consumer reads, and validation loops
self-terminate at the hard cap instead of needing a typed `stop`.

Bumped MINOR (not patch) because the release adds new public surface: a new
importable / CLI module (`ui_clone.driver_session`), a new field on the
`pipeline-state.json` wire format (`closeoutPolicy`), a new convergence
detector with its own artifact type (`structural-convergence-stamp.json`),
and new operator shell entry points. Pre-1.0 semver keeps the contract
advisory, but each item individually justifies a minor signal to downstream
consumers (Claude marketplace, codex plugin marketplace).

### Added

- **`scripts/verify/check-converged.sh`** — canonical section-convergence
  detector (Stage 0). Reads `tmp/ref/<comp>/sections/result.txt`'s last
  `**Result: ...**` line, exits `0` iff `0 FAIL` (STRUCTURAL_ONLY counted as
  PASS, SKIP non-gating). Accepts both 4-field and 3-field Result formats so
  Stage B early-exits (e.g. linear.app fingerprint extraction returning 0
  matching sections) don't trip a setup-error exit. `--write-stamp` flag
  emits `structural-convergence-stamp.json` with canonical fields the
  Stop hook validates.
- **`scripts/loop/{launch,finalize}-stage.sh`** — pure-function translators
  between stage labels {A,B,C,D} and the shell commands an operator copy-pastes
  to start / finalize one loop tab. Resolves plugin_root from
  `PLUGIN_ROOT` / `CLAUDE_PLUGIN_ROOT` / `CODEX_PLUGIN_ROOT` with a
  script-relative fallback (no hardcoded paths per
  `scripts/ci/check-universality.sh`).
- **`PipelineState.closeout_policy`** — `canonical` (default, existing
  verify-stamp.json path) or `structural` (Stop satisfied by
  `structural-convergence-stamp.json` instead). The two stamps are never
  interchangeable; the policy decides which writer counts.
  `_enforce_ref_dir()` routes to `_enforce_structural_convergence_stamp()`
  when the policy is `structural`. Codex architectural review explicitly
  rejected scope-reducing verify-stamp.json (option A, breaks 15+ consumers)
  and a state-only graceful mode (option B, forgeable past Stop's freshness
  + canonical-writer signatures) in favor of this separate-artifact route.
- **`ui_clone.hooks.section_gate._enforce_structural_convergence_stamp`** —
  Stop-hook enforcer for the new structural closeout path. Same anti-cheat
  invariants as the canonical verify-stamp enforcer (fresh stamp, canonical
  writer (`scripts/verify/check-converged.sh`), impl files no newer than the
  stamp, sha256 of `sections/result.txt` matches what was stamped). The
  result.txt rehash specifically blocks the "stamp while converged, then
  edit result.txt to claim more PASS rows" cheat. `_enforce_ref_dir()`
  routes between the canonical and structural enforcers based on
  `closeout_policy`.
- **`ui_clone.driver_session`** — append-if-missing writer for
  `.driver-session.id`. `register(session_id, project_root)` and
  `register_from_env(project_root)` hold `fcntl.flock(LOCK_EX)` on a sibling
  `.lock` file for the entire read-modify-write so two concurrent driver
  sessions don't stomp each other's IDs. Atomic rename alone (the manual
  `echo > .driver-session.id` pattern) has a TOCTOU window the lock closes.
  CLI: `python -m ui_clone.driver_session register <id>` and
  `register-from-env`. Shell shim at `scripts/register-driver-session.sh`.

### Changed

- **`state.PipelineState.mark_failed`** — when the per-gate consecutive-fail
  counter crosses `HARD_CAP_GATE_FAILS` (= 10), the state automatically
  records a canonical `category="hard-cap-fail"` entry into
  `unclonable_reasons`. Closes the gap that left `goal.py` rendering an
  `abort_banner` while `pipeline-state.json` had no canonical reason: the
  Stop hook re-enforced the failing gate forever because it only releases
  on canonical unclonable reasons. Observed before the fix: a benchmark
  target reached 97 consecutive `post-implement` failures and another hit 6
  without any of them triggering Stop bypass — a human had to type `stop`
  / `record unclonable` to terminate. Now: one persisted source of truth
  (Stop hook, goal card, `--check-done` exit code, benchmark harness all
  read the same state). `HARD_CAP_GATE_FAILS` re-exported from `goal.py` as
  `_MAX_GATE_FAILS` for `benchmark_harness` back-compat.
- **`goal.build_goal_card`** — when `abort_banner` is active, the rendered
  text card suppresses the runnable block (Mission / Current goal /
  Next action / Stop condition / Required evidence / No infinite loop) and
  emits only the abort reason + an explicit "Terminal state" notice +
  current_gate + manual_refresh. The driving LLM observed prioritizing
  "Next action" over "ABORT" in the same card, producing the 97-fail / 6-fail
  runaways even with the abort banner firing every cycle. JSON drivers
  (`to_json`) unchanged — programmatic consumers still see the full
  structured fields; the contradiction is removed from text rendering only.
- **`skills/visual-debug/scripts/build-decode-receipt.sh`** — receipt now
  surfaces the structural-convergence stamp alongside the canonical verify
  artifact so the decode receipt accurately reflects either closeout mode.

### Fixed

- **`scripts/hooks/pre-push-guard.sh`** — the skills/-policy reject branch
  was writing its block message to stdout while every other reject branch
  used `>&2`. Claude Code's PreToolUse hook harness only surfaces stderr,
  so this one branch produced an opaque "No stderr output" failure that
  burned debug iterations. All `echo` calls in this branch now route to
  stderr and explicitly tell the operator what to do (bump CHANGELOG +
  3 manifests, or revert the incidental skills/ change).
- **`tests/test_check_converged.py`** — `_read_stamp` was returning the raw
  `json.loads` result against a `dict` annotation, producing
  `[no-any-return]` from mypy. Cast through `dict[str, Any]` so the
  function returns a concrete typed shape and `scripts/ci/ci-local.sh`
  passes cleanly.

### Operational notes

- Stop-hook driver-session bypass marker is now multi-line by design (the
  reader was already set-based as of `c98da29`; this release wires the
  matching writer). If operators were manually managing `.driver-session.id`
  via `echo >`, prefer the helper script going forward — concurrent driver
  sessions starting roughly together would otherwise still race.
- `closeout_policy` is omitted from `pipeline-state.json` when the value
  equals the default (`canonical`) so legacy state files stay diff-clean.
  Plans that opt in write `closeoutPolicy=structural` and reload preserves it.

Version bumped 0.5.1 → 0.6.0 across `.claude-plugin/plugin.json`,
`.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`,
`pyproject.toml`, and `ui_clone/__init__.py` per the
`scripts/hooks/pre-push-guard.sh` version-sync rule.

## [0.5.1] - 2026-05-22

Baseline-clearing patch released ahead of the deferred-refactor sweep (HANDOVER.md items 1-6). Three blockers were flagged by `scripts/ci/ci-local.sh` against the v0.5.0 working tree and are cleared here so the refactor commits land on a green baseline:

### Fixed

- **`tests/test_measure.py`** — `ruff` I001 (un-sorted local imports) and 2× F841 (unused `proc =` capture) inside the two duration-easing-grounding tests added in commit `83113e4`. `subprocess` and `pathlib.Path` are already imported at module top; the local re-imports were dead. The unused `proc =` captures were noise — neither test inspects returncode/stdout/stderr (they read the JSON artifact via `json.loads` directly).
- **`skills/ui-reverse-engineering/SKILL.md`** — `scripts/ci/review.sh` language check (English-only rule) caught a Korean one-line summary at line 122. Translated to English while preserving the same content ("runtime-proof + transition-proof must PASS — section-compare alone is not enough; rely on browser-runtime evidence, not static DOM / screenshots / original JS").

No behavior changes. No skill or pipeline logic touched. Version bumped 0.5.0 → 0.5.1 across `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`, `pyproject.toml`, and `ui_clone/__init__.py` per the `scripts/hooks/pre-push-guard.sh` version-sync rule. The 0.5.0 release (`c0c0659`) was committed without a CHANGELOG entry; future iteration of `claude-md-improver` or a dedicated backfill can reconstruct that entry from its commit message, but it is not in this patch's scope.

## [0.4.10] - 2026-05-15

Signal-derived verification dispatch + sub-doc decoupling, first-class Claude Code/Codex packaging, plus a context-budget pass on every auto-loaded surface. The post-implement gate previously enforced a fixed list of checks, which meant either running every check on every site (slow, noisy, false positives) or skipping by gut feel. This release introduces `verification-plan.json` — a tiny manifest written between bundle analysis and code generation that declares which classes of bug to look for *on this specific site*, derived from the extraction artifacts. Three new scripts (`hydration-check.sh`, `scroll-end-completion-check.sh`, `tailwind-transform-conflict-check.sh`) plus a JSON-sidecar emission from `transition-spec-coverage.sh` are wired into that dispatch, closing two silent-pass loopholes: (1) the `transition-spec-coverage` gate was marked MANDATORY but had no machine-readable output, so `gate_post_implement` had no way to enforce it; (2) text-artifact `produces` files (like `transitions/result.txt`) were treated as opaque-pass by the post-implement gate, letting ❌ FAIL lines through. Also folds a doc-pipeline + host-packaging pass: 7 new sub-docs split from oversized parents (count 39 → 46), generic placeholders replace hardcoded a partner site CDN domains in `generation-pitfalls.md`, README installation is split into Claude Code/Codex paths, and `AGENTS.md` becomes the canonical cross-agent guide imported by `CLAUDE.md`. Final pass slims auto-loaded surfaces: `AGENTS.md` 141 → 83 lines (re-injected every turn), `skills/ui-reverse-engineering/SKILL.md` 394 → 330 lines (re-read on SessionStart/PostCompact), plus `python -m ui_clone.goal --check-done` for external loop drivers (used by `ui_clone.benchmark_harness` to decide convergence). Interactive Codex uses the native [`/goal`](https://developers.openai.com/codex/use-cases/follow-goals) feature, and the `benchmark` Python harness drives `claude --print` headlessly — both auto-load the `ui-reverse-engineering` skill / `AGENTS.md` context.

### Added

- **`skills/visual-debug/scripts/verification-plan.sh`** — synthesizes `tmp/ref/<c>/verification-plan.json` from extraction artifacts. Reads `bundle-map.json` / `interactions-detected.json` / `external-sdks.json` / `scroll-engine.json` / `transition-spec.json` / `canvas-webgl-detection.json` / `paid-features.json` and emits a `signals` block (`hasScrollScrub` / `hasIOReveal` / `hasHover` / `hasSplash` / `hasCanvas` / `hasCustomScroll` / `hasCommercialFont`) plus a `requiredChecks[]` dispatch list. Two universal rows always present (`hydration-check`, `tailwind-transform-conflict`); the rest are signal-conditional. Each row pins script + produced artifact + reason + severity, so `gate_post_implement` knows exactly what to run and what to enforce per site. Signals are OR-of-proxies on purpose — false-positive runs an extra check (cheap), false-negative misses a bug class (expensive).
- **`skills/visual-debug/scripts/hydration-check.sh`** — universal check enforced via `verification-plan.json`. Loads the impl page, captures console errors / unhandled-rejections / hydration boundary mismatches (Next.js, React Server Components, SolidStart, Astro Islands), and writes `hydration-check.json`. Catches a failure class AE/SSIM is blind to: page renders pixel-identical to ref but mounts on top of broken state (event handlers missing, useEffect never fires, server-client markup diverges). Now invoked explicitly in `SKILL.md` Step 8-pre alongside `stray-absolute-check` so failures surface before AE wastes a sweep.
- **`skills/visual-debug/scripts/scroll-end-completion-check.sh`** — conditional check fired when `signals.hasScrollScrub=true`. Drives the impl to `maxScroll` at every viewport declared in `verification-plan.json.viewports[]` and verifies scroll-driven reveals reach their declared end state (opacity 1, transform none). Catches stuck-reveal bugs that only manifest at scroll end — IntersectionObserver fires, transform never resolves.
- **`skills/visual-debug/scripts/tailwind-transform-conflict-check.sh`** — universal check. Greps the impl for elements with both `transform:` shorthand AND individual `translate:` / `rotate:` / `scale:` properties on the same selector. Tailwind v3 emits `transform: translate3d(...)` shorthand; v4 emits individual properties. When both are present (mixed-version `@apply` chains, third-party CSS) the v4 individual properties stack on top of the v3 shorthand and translate doubles. Writes `tailwind-conflict.json`; passes silently on hosts that don't use Tailwind. Closes Root Cause I in `diagnosis.md`.
- **`scripts/cleanup-sessions.sh`** — bulk closes every `<project>*` agent-browser session in one call. Used at end-of-run after the previous "session-per-probe" anti-pattern accumulated dozens of stale Chrome instances. SKILL.md session rule now mandates reuse-per-role (`<project>` for primary work, `-ref` for parallel reference, `-probe` for throwaway evals) — no `-debug1`, `-replay-sc`, `-foo-check` proliferation.
- **`skills/ui-reverse-engineering/verification-plan.md`** — documents the new `verification-plan.json` + `known-artifacts.json` two-file pattern. The plan is the *required-checks manifest* (auto-generated, refreshed any time upstream artifacts change); `known-artifacts.json` is the *capture-timing alibi log* (agent-curated, records section / transition FAILs verified as non-deterministic ref or capture-timing artifacts so they don't re-block on every iteration).
- **`skills/ui-reverse-engineering/dom-splash-snapshot.md`** — Step 2.6-pre body extracted (dual-snapshot DOM diff for sites with timed splash overlays). `dom-extraction.md` now carries a conditional pointer.
- **`skills/ui-reverse-engineering/gsap-alternatives.md`** — GSAP premium-plugin → OSS-alternative table (SplitText → `splitting`, ScrollSmoother → `lenis`, MorphSVG → `flubber` / manual `rx`/`ry`, DrawSVG → `stroke-dashoffset`). Split from `transition-implementation.md` with a backref pointer so the anti-pattern rules (SplitText mask CSS, IntersectionObserver placement for masked reveals) stay in `transition-implementation.md` where they apply regardless of which OSS swap-in is used.
- **`skills/ui-reverse-engineering/hover-timing-extraction.md`** — Step 5d-3 JS-driven hover-timing procedure (`getAnimations()` walk + bundle-grep fallback). Split from `interaction-detection.md` (~145 line reduction).
- **`skills/ui-capture/capture-click-content-swap.md`** — Step 2C-swap procedure for click-driven content swaps (tabs, accordion, dropdown). Split from `capture-transitions.md`.
- **Codex host packaging.** Added `.codex-plugin/plugin.json`, `hooks/codex-hooks.json`, and `skills/*/agents/openai.yaml` metadata so the same three skills can be exposed through Codex plugin/skill surfaces while keeping `.claude-plugin/` as the Claude Code manifest path.
- **Canonical `AGENTS.md` guide.** `AGENTS.md` now carries the project rules, gate/artifact mapping, and host compatibility notes; `CLAUDE.md` is a thin `@AGENTS.md` entrypoint for Claude Code.
- **Generic push hooks.** Added `scripts/pre-push-guard.sh` and `scripts/post-push-refresh.sh` as host-neutral local push hook entrypoints.
- **Loop-driven worker mode (Python-harnessed by default).** Benchmark automation uses `python -m ui_clone.benchmark_harness` which invokes `claude --print` headless per iter with focused per-iter prompts and STRICT v2 stop conditions. Interactive Codex uses the native [`/goal`](https://developers.openai.com/codex/use-cases/follow-goals) feature (Codex CLI ≥ 0.128.0 with `[features] goals = true`) with the same one-line pattern — AGENTS.md auto-loads the rest. Both are bounded against `--check-done`'s exit code: 0 (done), 2 (ABORT — `unclonable_reasons[]` populated), other (keep iterating).
- **`python -m ui_clone.goal <ref-dir> --check-done`** — exit 0 only when `current_gate == "done"` AND `sections/result.txt` is clean (0 FAIL / 0 MISSING impl). Suppresses normal output. Designed as the loop-exit predicate for external drivers (Ralph loop, `codex exec`) so a bash `while ! python -m ui_clone.goal <ref-dir> --check-done; do ...; done` halts on the same stop condition the goal card advertises.
- **Stuck-detection enforced in the goal card.** `ui_clone/state.py` now persists `gate_fail_counts: dict[str, int]`; `python -m ui_clone.gate` bumps the counter on BLOCKED runs of the *active* gate (failing a past gate does not pollute the cursor) and resets it on PASS. When the counter reaches 3, `python -m ui_clone.goal` renders a `STUCK` banner above the next-action line routing the worker to `diagnosis.md` / `patterns.md` / `visual-debug/SKILL.md` *before* the next iteration. Previously this rule lived only in worker prompts (templates), which agents could ignore. Locked in by `tests/test_state.py::test_mark_failed_*`, `test_mark_passed_resets_fail_counter`, and `tests/test_goal.py::test_goal_card_emits_stuck_banner_at_threshold`.
- **Abort-with-reason signal for unclonable sites.** `ui_clone/state.py` now persists `unclonable_reasons: list[dict]`; `PipelineState.record_unclonable(gate, reason, ref_dir, detail=...)` is the recording API (idempotent on `(gate, reason)`). When non-empty, the goal card emits an `ABORT` banner *above* the next-action line, and `python -m ui_clone.goal --check-done` exits with code `2` (distinct from `1` = not-yet-done). Loop drivers recognize exit `2` and stop with a "site is unclonable" message instead of grinding to max-iterations. Closes the failure mode where paid-font / DRM-canvas / auth-gated sites would loop forever because every gate keeps FAILing for the same upstream reason. Locked in by `tests/test_state.py::test_record_unclonable_*` and `tests/test_goal.py::test_check_done_exit_2_on_abort`.
- **Install-root marker (`~/.config/ui-clone-skills/root`).** `install.sh` writes this file at install completion. The inline preflight bash in `SKILL.md` / `site-detection.md` and shared scripts (`scripts/verify/auto-verify.sh`) now read this marker as one more fallback path when `PLUGIN_ROOT` / `CLAUDE_PLUGIN_ROOT` / `CODEX_PLUGIN_ROOT` / `UI_CLONE_ROOT` are all unset. Fixes the case where `~/.claude/skills/ui-reverse-engineering` is symlinked to only the skill subdirectory, so the preflight could not locate `ui_clone/pipeline.py`.
- **Sub-doc count: 39 → 46.** Across three README locations. New sub-docs added across this release: `verification-plan.md`, `dom-splash-snapshot.md`, `gsap-alternatives.md`, `hover-timing-extraction.md`, `capture-click-content-swap.md`, `reference-index.md`, `operational-rules.md`.
- **`skills/visual-debug/scripts/video-motion-compare.sh`** — closes the "right end-state, wrong trajectory" failure class on motion-driven sites with frame-accurate verification. `section-compare.sh` and `scroll-end-completion-check.sh` only verify resting frames; an impl with same destination but different easing or different scroll threshold passes both and still feels wrong. The new wrapper reads `verification-plan.json` signals and runs `scripts/verify/video-transition-compare.sh` at 60fps (canonical) in `splash` mode (if `hasSplash`) and/or `scroll` mode (if `hasScrollScrub` or `hasIOReveal`), aggregating to `<ref-dir>/transitions/video-motion-result.txt`. Wired into `verification-plan.sh` as a `block`-severity row whenever any motion signal is true. Replaces the prior 5-point AE trajectory probe in dispatch — same-end-state-same-midpoint-different-velocity (e.g. `easeOutCubic` vs `easeOutQuint`) passes a 5-point sampler but feels different to a user; 60fps frame-by-frame SSIM catches it. `transition-trajectory-compare.sh` is retained as a fast ad-hoc probe (no longer in dispatch).
- **`skills/visual-debug/scripts/click-state-compare.sh`** — closes the "click-driven UI motion arc never verified" failure class. Static hover-compare and section-compare both verify resting frames; click-driven UI (tabs, accordions, modals, hamburger menus, content swaps) has its own motion arc — open/close timing, panel entry/exit curves, stacking-order swap — that none of the existing rows exercise. Reads `regions.json` for entries whose `triggerType` starts with `click-` (click-toggle / click-cycle / click-content-swap), dedupes by selector, and runs `video-transition-compare.sh` in `click:<selector>` mode for each (capped at `MAX_CLICK_TARGETS=5` by default). Aggregates to `<ref-dir>/transitions/click-state-result.txt`. New signal `signals.hasClickStateTransition` derived from `regions.json` `triggerType` prefix, `interactions-detected.json` `trigger: "click"`, or `transition-spec.json` `trigger: "click"`. Wired into `verification-plan.sh` as a `block`-severity row whenever the signal is true.
- **`scripts/extract/extract-animation-runtime.sh`** — Phase 0 of `animation-detection.md`. `agent-browser eval` against the live ref page that dumps runtime animation parameters bundle-grep (Step 4) and video phases never see: `ScrollTrigger.getAll()` with RESOLVED pixel start/end (not `"top 80%"` source), GSAP tween duration + ease `.toString()`, `document.getAnimations()` timings + easing strings, Lenis options including `easing` function source (truncated to 400 chars), Webflow IX2 timeline IDs + event count. **Walks 5 scroll fractions** (`[0, 0.25, 0.5, 0.75, 1.0]`) with 250ms settle between each, deduping by `trigger|start|end` (ScrollTrigger) and a JSON-stringified subset (web-animations) — a single page-load dump misses below-fold ScrollTrigger entries registered lazily as sections mount. Restores original scroll on exit so downstream operations are not stuck at bottom. Writes `tmp/ref/<component>/animation-runtime-dump.json` — missing runtimes emit as `null` (not omitted) so downstream code can shape-check once. `transition-spec-rules.md` Rule 7 now requires consulting this file when authoring `transition-spec.json` so easing/threshold values are not silently lost between extraction and generation.
- **`skills/visual-debug/scripts/hover-state-compare.sh`** + `hover:<selector>` and `hover-and-out:<selector>` action modes in `scripts/verify/video-transition-compare.sh`. Closes the "hover motion arc never verified" failure class. `transition-compare.sh` captures idle/hover as two screenshots and AE-diffs the resting frames — the easing/duration arc between them was invisible to that check (same bug class as the trajectory→video pivot for scroll motion). Reads `regions.json` for entries whose `triggerType` matches the hover family (`hover`, `css-hover`, `scale-on-hover-target`, …), dedupes by selector, and runs `video-transition-compare.sh` in the new `hover:<selector>` mode for each (capped at `MAX_HOVER_TARGETS=5`). The hover mode uses agent-browser's real-mouse `hover` command so the `:hover` pseudo-class fires (synthetic `mouseenter` events do not trigger CSS `:hover`). Captures the entry arc only by default — exit is symmetric in most designs and doubling the per-target time budget is not worth the bug coverage. **Opt-in `HOVER_EXIT_CAPTURE=1`** switches to `hover-and-out:<selector>` mode which hovers, records the entry arc, then issues an `agent-browser mouse move <MOUSE_AWAY_X> <MOUSE_AWAY_Y>` (default `0 0`; `MOUSE_AWAY_X` / `MOUSE_AWAY_Y` env overridable for sticky-header sites where the corner is itself a hover target) and records the exit arc — total per-target time = 2 × `RECORD_DURATION`. Reserved for sites with asymmetric exit designs: Webflow IX2 "On Mouse Leave" handlers, distinct exit-easing keyframes, or group-hover unwind chains the entry sweep cannot exercise. Wired into `verification-plan.sh` as a `block`-severity row when `signals.hasHover=true`, alongside the existing `transition-compare` row (the two cover different bug classes: end-state vs arc).
- **`skills/visual-debug/scripts/spec-implementation-coverage.sh`** — closes the silent-killer "selector matched but no motion declared" gap on the spec→generation seam. `transition-spec-coverage.sh` answers *does the impl mention this entry?* — useful as a pre-generate sanity check, but it passes the moment a class name appears anywhere in the impl source. The new script answers the stronger question *and does the impl actually animate it?*. Per entry, it finds the matched impl files (same selector/id/CSS-Modules logic as `transition-spec-coverage`), then greps them for any motion-declaration needle: CSS `transition:` / `animation:` / `@keyframes`, Tailwind `transition-*` / `animate-*` / `duration-*` / `hover:` / `group-hover:`, framer-motion (`framer-motion` import / `<motion.*` / `useScroll` / `useTransform` / `useMotionValue` / `AnimatePresence`), GSAP (`gsap.to` / `gsap.timeline` / `ScrollTrigger`), Lenis, IntersectionObserver / `useInView` / `useScrollTrigger`, react-spring, and Webflow IX2 markers (`data-w-id`). Writes `spec-implementation-coverage.json` with `status` / `total` / `withMotion` / `presenceOnly`. Wired into `verification-plan.sh` as a `block` row at tier `standard` whenever `transition-spec.json` exists (meaningful only after generation; would silent-warn at quick tier before impl source exists). Locked in by `tests/test_gate.py::test_spec_implementation_coverage_fails_when_motion_missing` (selector matched, file has no motion → exit 1) and `::test_spec_implementation_coverage_passes_when_motion_declared` (matched file uses `framer-motion` + `useScroll` → exit 0). The needle list is intentionally permissive — false positive here means a borderline impl passes that should have failed (rare given entry must also be selector-matched); false negative means a real impl with custom motion plumbing fails. Permissive favors fewer false negatives, the right trade-off for an additive gate where `transition-spec-coverage` already catches the missing-entirely case separately.
- **Verification cost tiers (`--tier=quick|standard|comprehensive`).** `skills/visual-debug/scripts/verification-plan.sh` now accepts a `--tier` flag (env: `UI_CLONE_VERIFY_TIER`, default `comprehensive`). Each `add_check` row is tagged with a `min_tier`; the dispatch filters to rows at or below the active tier. `quick` runs static + JSON-only checks (`hydration-check`, `tailwind-transform-conflict`, `transition-spec-coverage`, `runtime-spec-coverage` — ~10s total); `standard` adds one-shot browser interactions (`scroll-end-completion`, `reveal-trigger`, `transition-compare`, `font-parity` — ~1min); `comprehensive` adds 60fps video compares (`video-motion-compare`, `hover-state-compare`, `click-state-compare` — ~5min+). Default is `comprehensive` so the dispatch from prior releases is preserved bit-for-bit when callers don't pass a flag — this is a backward-compatible additive capability for iteration loops, not a coverage downgrade. `verification-plan.json` gains a top-level `tier` field plus a per-row `tier` field. Locked in by `tests/test_gate.py::test_verification_plan_default_tier_is_comprehensive` / `::test_verification_plan_quick_tier_filters_to_static_checks` / `::test_verification_plan_standard_tier_drops_video_checks` / `::test_verification_plan_comprehensive_tier_emits_all_checks` / `::test_verification_plan_rejects_invalid_tier`.
- **Multi-viewport fan-out for `hover-state-compare.sh` + `click-state-compare.sh`.** Both scripts now accept a `VIEWPORTS=<WxH>,<WxH>,…` env var (matching the convention `scroll-end-completion-check.sh` already uses). When set, the per-target loop runs once per viewport with `VIEW_W`/`VIEW_H` exported to the inner `video-transition-compare.sh`; results land under `<ref-dir>/transitions/{hover,click}-state/<WxH>/<target>/` instead of being clobbered into a single shared dir. The `result.txt` aggregator gets per-viewport sections (`viewport: 375x812` + `[375x812]` tags on each target row) so an agent inspecting a fail knows which viewport diverged. Default empty = single-viewport (back-compat — single-tier callers see no cost increase; the fan-out is an additive comprehensive-tier opt-in, not a coverage upgrade for existing callers). Closes the responsive-regression failure class where mobile-only behaviors (no `:hover`, full-screen modal sheets vs floating panels, hamburger nav swap) pass a single-desktop sweep cleanly. **Historical note:** `section-compare.sh` fan-out was out of scope for this older release because the script was tangled with `ONLY_IF_CHANGED` hashing, Stop-gate result-file integration, and output-dir defaults; v0.7.3 later added an opt-in outer-loop while preserving the single-viewport default. Hover + click cover the interactive-UI failure surface where responsive divergence most often hides. Locked in by `tests/test_gate.py::test_hover_state_compare_fans_out_per_viewport` / `::test_hover_state_compare_single_viewport_back_compat` / `::test_click_state_compare_fans_out_per_viewport` / `::test_hover_state_compare_rejects_malformed_viewport`. The tests stub the inner `video-transition-compare.sh` via `PLUGIN_ROOT` redirection — the outer fan-out logic is what's locked in, not the inner sweep (which already has its own browser-required test coverage).
- **`skills/visual-debug/scripts/image-fidelity-check.sh`** — closes the "impl silently dropped or swapped a ref image" failure class at the spec→generation seam, before AE/SSIM has to find it in pixels. Reads `visible-images.json` (already captured during ref extraction) and greps the impl source for each entry's URL, falling back to basename → basename-without-query → stem when the agent imports the asset via a CDN-rewritten path or local copy. For `bg-image` entries (which carry the live display width/height from the extractor's `getBoundingClientRect`), if the matched impl file declares `width=`/`height=` props or inline styles within 5 lines of the match, compare to ref dims with ±`DIM_TOLERANCE` percent tolerance (default 10). Writes `image-fidelity.json` with `{schemaVersion, status, total, matched, unmatched, dimensionMismatches, tolerance}`. Status `pass` (all matched, all dims within tolerance), `warn` (all matched but ≥1 dimension mismatch — soft signal, exit 0), `fail` (≥1 unmatched URL — exit 1). Wired into `verification-plan.sh` as a `warn`-severity standard-tier row whenever `visible-images.json` is present. Severity=warn (not block) because image swaps are sometimes intentional (DRM/auth-gated CDN replaced by placeholder, `asset-substitutions.json` declared swap); the artifact still surfaces the URL so the agent can decide rather than the gate force-passing all substitutions. Locked in by `tests/test_gate.py::test_image_fidelity_passes_when_impl_references_all_urls` / `::test_image_fidelity_fails_when_url_dropped` / `::test_image_fidelity_warns_on_dimension_mismatch` / `::test_image_fidelity_skips_when_no_visible_images_json` / `::test_verification_plan_emits_image_fidelity_when_visible_images_present` / `::test_verification_plan_omits_image_fidelity_when_visible_images_absent`. Pure static — no browser, no network — same cost class as `spec-implementation-coverage`.
- **`scripts/ci/bench-verification.sh`** — micro-bench for the verification-dispatch surface. Builds three throwaway fixtures (empty / hover-only / all-signals), runs `verification-plan.sh` at each tier (quick / standard / comprehensive) against each fixture, takes the median of N=3 runs per cell, and emits a markdown (default) or `--json` table of wall-times and emitted check counts. Also runs `spec-implementation-coverage.sh` and `runtime-spec-coverage.sh` against pass + fail fixtures, asserting the expected exit codes — accuracy regressions in either gate surface as a `MISMATCH` cell + non-zero bench exit. The tier system and the two new coverage gates were validated by unit tests for *correctness* but had no *cost* number attached; without it, the next person adding a check has no signal that quick-tier latency just blew past the ~10s budget AGENTS.md advertises. Real-world wall time on this machine: ~5s for the default 3-repeat run; ~2s with `--repeat=1`. Not on the ci-local critical path — it's a developer utility behind a smoke test (`tests/test_gate.py::test_bench_verification_smoke_markdown` / `::test_bench_verification_json_mode_is_valid_json` / `::test_bench_verification_rejects_bad_repeat`).
- **`skills/visual-debug/scripts/runtime-spec-coverage.sh`** — turns `transition-spec-rules.md` Rule 7 from an advisory into an enforced gate. Rule 7 said "consult `animation-runtime-dump.json` when authoring `transition-spec.json`", but the advisory was unenforceable: an agent could author a spec with zero scroll entries while the live page ran 30 ScrollTrigger animations, and nothing in the pipeline caught it before code generation. This script does class-level coverage matching: if `dump.scrollTrigger` is non-empty, `transition-spec.json` must have ≥1 entry whose `trigger` matches scroll/intersection/inview/enter-viewport/viewport/scrub OR whose `type` begins with scroll/reveal/intersection; if `dump.ix2.timelineCount > 0`, the spec must be non-empty. Bijective matching is intentionally NOT required — the spec is the impl plan, not a mirror, and may collapse multiple runtime tweens into one CSS keyframe. What is never acceptable is missing the entire class. Writes `runtime-spec-coverage.json` with `status` / `missing[]`. Wired into `verification-plan.sh` as a `block` row whenever `animation-runtime-dump.json` AND `transition-spec.json` both exist.
- **`skills/visual-debug/scripts/asset-transfer-check.sh`** — verifies non-substituted `visible-images.json` entries exist as real files under `impl/public/`. Closes the failure class observed in the realfood.gov benchmark 4-run baseline: the agent extracts the catalog (Step 2.5 produces `visible-images.json`) but skips the actual download to `impl/public/`, so every `<img>` in the generated impl is a placeholder, and section-compare AE explodes 1M+. Image-fidelity-check verifies code references; this script verifies files. Both are now `block`-severity in `verification-plan.sh` — `gate_post_implement` refuses to pass until non-substituted images are physically present in `impl/public/`. Walks the public dir, indexes basenames (and stems for ext-mismatch cases), then checks each visible-images entry against `asset-substitution.json` (declared images skipped). Pass/fail JSON at `<ref-dir>/asset-transfer.json`.
- **`component-generation.md` hard-blocks on (a) asset transfer and (b) component splitting.** Comparing the realfood.gov benchmark output (317-line monolithic `page.tsx`, zero downloaded assets) against the prior successful clone at `~/Documents/onpixel/apps/showcase/src/app/real-food/` (46-line orchestrator + 14 section components in `src/projects/real-food/components/sections/` + 75 downloaded images + fonts + videos) surfaced two systematic regressions. The doc now opens with a 🚨 callout naming both: (1) `extract-assets.sh` + `asset-transfer-check.sh` MUST pass before generation; (2) one component per section, `page.tsx` capped at orchestrator size.
- **`transition-implementation.md` hard-blocks on bundle → infrastructure mapping.** Same comparison revealed the failing clone has zero infrastructure components (`SmoothScroll`, `IntroAnimation`, `ScrollListener`), while the successful one composes them around `<main>` based on `bundle-map.json`. Without these, scroll-coupled motion / splash overlays / global IntersectionObserver coordination all degrade to a single `useReveal` hook. New 🚨 callout names this explicitly: read `bundle-map.json` → create shared infrastructure components FIRST → then per-section components.
- **`section-compare.sh` forgiving substitution fallback.** Observed failure mode (benchmark 4-run baseline on realfood.gov): the agent writes `asset-substitution.json` with `fonts`/`images` declared but omits the `structuralOnlySections` key — which is the actual toggle for structural-only mode. Result: every section still runs strict pixel AE diff, AE explodes to 1M+, gate never clears despite the declared substitution. Fix: when fonts/images/videos are non-empty but `structuralOnlySections` is missing, auto-default to `["*"]` and emit a warning telling the agent to make it explicit. Plus `asset-substitution.md` gains a prominent 🚨 "most common mistake" callout at the top so future agents see the key requirement before writing the file.
- **Internal `benchmark` skill (`skills/benchmark/`).** Maintainer-only regression / benchmark harness — NOT registered in `.claude-plugin/plugin.json` `skills` (parity rule preserves the public 3-skill surface) but discoverable via `--plugin-dir` for local maintainer sessions. `SKILL.md` carries an activation-sentinel token so the maintainer can verify in one round-trip that `--plugin-dir` picked up the dev-clone copy. Procedure: `make benchmark` sets up an isolated `benchmark/work/<sha>/{ref,impl}/` work dir (NOT under `tmp/` — this is intentional maintainer work, not ephemeral; always fresh — wipes existing for clean wallclock), then invokes `python -m ui_clone.benchmark_harness` which drives the ui-reverse-engineering pipeline against `ref/` via `claude --print` headless per iter — (a) scaffolds a Next.js project into `impl/` if empty (`npx create-next-app@latest ... --typescript --tailwind --app --src-dir --no-eslint --use-npm`), (b) generates the cloned component there, (c) runs `npm run dev` and feeds the resulting impl URL into section-compare + transition-compare so the post-implement / section-compare gates can actually complete and fill the quality columns. Iteration / token / wallclock caps are MANDATORY (token-explosion guard); defaults are `MAX_ITER=100`, `TOKEN_BUDGET=500000`, `WALL_BUDGET_S=14400` and each is overridable via env. The benchmark prompt also explicitly invokes Phase 2.5 asset transfer (`scripts/extract/extract-assets.sh`) — without this step the agent generates placeholder rectangles for ref images and section-compare AE explodes to 1M+ even when DOM structure is correct (observed in 4 baseline runs on realfood.gov until the prompt was strengthened). After the loop exits, `skills/benchmark/scripts/benchmark-harvest.sh <ref-dir>` records: `outcome` (DONE / ABORT / INCOMPLETE_MAX_ITER / INCOMPLETE_BUDGET / INCOMPLETE_TIMEOUT — inspect `completed_gates` + `gate_fail_total` for which gate halted), `pipeline_actions` (a derived `gate_fails + completed_steps` count, NOT the harness iter), `wallclock_s`, **capture depth** (`sections_captured` = `static/ref/*.png` count, `regions_detected` = `regions.json` length, `trigger_types_seen` = unique `triggerType` count across regions — surfaces whether Phase 1 / 2 actually ran and how thoroughly), `ae_avg` / `ae_max` / `ssim_avg` / `sections_failed`, `transition_pass_rate`, `hydration_errors`, `font_parity`, `boundary_collisions`, `spec_coverage_pct`, `gate_fail_total`, `unclonable_count`, completed gates, and unclonable reasons. CSV trend at `benchmark/history.csv` (gitignored — maintainer-local), full JSON per run at `benchmark/history/<ts>-<sha>.json`. Closes the "did anything in the prompt / sub-doc / model-version stack quietly regress?" question that unit tests can't answer because they don't exercise the LLM-driven generation path. `scripts/ci/review.sh` gains an `internal_skills` allowlist so new internal skills don't trip the public-surface-mismatch check; `AGENTS.md` documents the convention. `scripts/ci/pre-push-security.sh` skips `tmp/` and `benchmark/` when scanning for secret patterns (cloned site contents shadowed by `AIza...` / `AKIA...` regex are public, not maintainer secrets). `Makefile` adds `benchmark` / `ci` / `security` top-level targets.

### Improved

- **`ui_clone/gate.py` `_check_verification_plan` scans text artifacts for ❌ FAIL markers.** Previously, when a row's `produces` was a non-JSON file (e.g. `transitions/result.txt`), the post-implement gate fell back to presence-only — file existed → check passed, even if every line was a FAIL. Now: try `json.loads()` first; on `JSONDecodeError`, count `❌` occurrences. Non-zero FAILs make the gate fail (or warn, per `severity`). Locked in by `tests/test_gate.py::test_verification_plan_text_artifact_fails_on_cross_mark` and `::test_verification_plan_text_artifact_passes_when_clean`.
- **`skills/visual-debug/scripts/transition-spec-coverage.sh` emits a JSON sidecar.** Was stdout-only — SKILL.md marked it MANDATORY but no gate could enforce it because no artifact existed to read. Now writes `transition-spec-coverage.json` with `status` / `total` / `covered` / `uncovered`. Wired into `verification-plan.sh` dispatch whenever `transition-spec.json` is present. Closes the "hover transitions matched while intersection / scroll entries were never wired" failure class — `transition-compare.sh` only verifies idle↔hover diffs, so it can PASS while intersection-trigger entries are silently absent from the impl source.
- **`gate_spec` now requires `verification-plan.json` to exist.** Without it, `gate_post_implement` would silently skip the universal `hydration-check` + `tailwind-transform-conflict` rows AND every signal-conditional row — agents who skipped Step 5d-end would never know their impl was unverified. `AGENTS.md`'s `spec` gate row updated.
- **`SKILL.md` Step 5d adds explicit `verification-plan.sh` invocation.** Was implicit (surfaced only by gate failure); pipeline table now shows the command alongside `bundle-map.json` / `transition-spec.json` writes.
- **`SKILL.md` Step 8-pre adds explicit `hydration-check.sh` + `tailwind-transform-conflict-check.sh` invocations.** Both were enforced via `verification-plan.json` rows in `gate_post_implement`, but agents only discovered them at gate-fail time after running a full AE sweep already poisoned by hydration errors or doubled translates. Surfacing them in Step 8-pre catches the bug class before AE wastes time.
- **New `SKILL.md` Step 8c-pre slot** for `transition-spec-coverage.sh` before 8c. Mandatory if `transition-spec.json` exists. Naming matches the existing `8-pre` / `8b-pre` pattern.
- **`SKILL.md` Step 8b documents `ONLY_IF_CHANGED=1` re-run short-circuit.** When the impl source hash is unchanged between runs, `section-compare.sh` reuses the prior `sections/result.txt` instead of re-driving the whole comparison sweep. Cross-ref to `visual-debug/SKILL.md`.
- **`SKILL.md` session rule mandates per-role reuse, not per-probe.** Was: "always pass `--session <project-name>`". Is now: reuse one session per role (`<project>` primary, `-ref` parallel reference, `-probe` throwaway) — no `<project>-debug1`, `-replay-sc`, `-foo-check` proliferation. End-of-run cleanup: `bash $PLUGIN_ROOT/scripts/cleanup-sessions.sh <project>`. Stale Chrome instances from session sprawl were a real-world resource leak.
- **`responsive-detection.md` MEASURE_EVAL dedupe.** Four copies of the same 18-line viewport-measurement eval collapsed behind a `MEASURE_EVAL` shell variable + `ensure_measure()` helper (~75 line savings, single point of truth).
- **`generation-pitfalls.md` CDN host placeholders.** Hardcoded `<streaming-cdn-host>` and `<image-cdn-host>` (site-specific) replaced with `<cdn-domain-1>` / `<cdn-domain-2>` plus a pointer to derive them from `visible-images.json` per site. The lesson (CDN URLs must be verified `200` with `curl -I` before shipping) is universal; the example domains were leakage from initial captures.
- **README installation section reordered.** Marketplace path is now primary (the only one that activates hooks `pre_generate`, `pre_bash`, `section_gate`, `session_resume`). Manual install (`git clone + ./install.sh`), skills-only (`npx skills add`), and manual system-dep install each live in collapsible `<details>` blocks below. Closes the "users do `npx skills add` and wonder why their gates never fire" failure class — the `<details>` block now spells out the limitation up front.
- **README install flow is host-first.** Claude Code and Codex now have first-class install paths instead of a separate Codex compatibility note. The live-URL decision tree points text-only prompts at Claude Code/v0/Lovable, and animation metadata calls out anime.js alongside GSAP, Framer Motion, and Lenis.
- **Host path resolution is generic.** Hook JSON commands skip safely when no plugin-root env is provided instead of falling through to `/hooks/shim.sh`, while skill docs resolve scripts through `PLUGIN_ROOT`, `CODEX_PLUGIN_ROOT`, `CLAUDE_PLUGIN_ROOT`, and common Claude/Codex skill roots.
- **Codex metadata mirrors Claude marketplace intent.** `.codex-plugin/plugin.json` now uses the same live-URL React/Tailwind positioning, broader frontend keywords, and `AGENTS.md` guidance as the Claude Code package metadata.
- **README adds prompt cache TTL section.** Explains plan-level defaults (Enterprise / Pro / Max get 1h server-side; Team / API-key needs `ENABLE_PROMPT_CACHING_1H=1`) plus a shell × launch-method placement table (zsh: `.zshrc` for terminal-launched Claude Code, `.zshenv` for GUI-launched; bash: similar split). Without 1h TTL, every gate cycle re-bills the SKILL.md prompt — the pipeline's pacing assumes 1h.
- **README requirements table.** Old layout listed individual install commands per-dep in a nested `<details>` block; new layout is a single dep × why table next to the Installation section, with the actual install commands consolidated under one `<details>` summary.
- **Tests: 286 → 320 (+34).** Coverage for `_check_verification_plan` (missing artifact / unreadable / valid JSON pass / valid JSON fail / text artifact pass / text artifact fail / unknown severity), the `gate_spec` `verification-plan.json` requirement, the `transition-spec-coverage.json` JSON-sidecar shape, plus the gate hardening landed late in the cycle (transition spec key tightening + gate boundary cases).
- **`AGENTS.md` slimmed 141 → 83 lines** (auto-attached to every agent turn via `CLAUDE.md` `@AGENTS.md` import and `AGENTS.md`-aware hosts). Three cuts: (1) the "Pipeline step numbering" + "Gate → artifact mapping" reference tables moved to `docs/gates.md`, read only when a gate, sub-doc, or `ui_clone/gate.py` `VALID_GATES` is changed (-26 lines); (2) the 16-line `Review checklist` block moved into the `scripts/ci/review.sh` header comment (the canonical automated enforcer of those checks), replaced with a thin pointer; (3) the `Section name detection` rule moved into the comment headers of `scripts/extract/{extract-assets,extract-section-html,section-clips}.sh` and the `FPS` rule into the `scripts/verify/video-transition-compare.sh` header. Net steady-state savings: ~58 lines per agent turn. Also added a token-discipline rule under `AGENTS.md` Token management calling out the autocompact-thrashing root cause (whole-file reads of >200-line sources + unredirected long command output).
- **`skills/ui-reverse-engineering/SKILL.md` slimmed 394 → 330 lines** (re-read on SessionStart / SkillActivation / PostCompact). Three passes: (1) reference-only sections extracted — 44-line "Reference files" sub-doc index → `reference-index.md`, niche "Execution rules" + "Scope adjustments" → `operational-rules.md`, both loaded on demand only when the agent needs to resolve a sub-doc filename or matches a specific request shape ("adding pages", "Tailwind collision", "clone the hero"); (2) `Validation gates` compressed from 8 per-gate command lines into one example command + a single-line gate roster annotated with the step each gate follows; (3) `Smart state router` cells tightened to short labelled states + imperative actions while preserving every routing condition and next-action. Inline operational rules (token rule, screenshot rule, Bash loop rule, compaction-survival rule, preflight bash) are kept inline — they fire on every run, not just on demand.
- **`SKILL.md` flow improvements (clone-site UX).** (1) Hoisted a one-line **Compaction-survival rule** into the inline operational-rules block so the post-compact "ref shows X / impl shows Y at scroll N" trap is visible alongside the other tier-1 rules — the longer 3-step re-capture procedure stays under Context management. Directly addresses the 73% post-compact verification-skip rate `session_resume.py` was observing. (2) Moved the **Transition Extraction** sub-pipeline (T-1 through T4) from after `Completion criteria` to between `Validation gates` and `Context management`, restoring chronological order (main pipeline → gates → transition sub-pipeline → recovery → completion) so an agent reading top-to-bottom sees the T-* steps before they'd need to act on them. Also added a one-line pointer right after the Pipeline table directing Step 5/6 transition findings to the section.
- **Top-level shell scripts reorganized** under `scripts/ci/`, `scripts/hooks/`, `scripts/extract/`, and `scripts/verify/`; updated hook, CI, skill-doc, and runtime references to the new paths.
- **Codex setup docs simplified** around `install.sh --codex`; the inline host file map was removed from README install instructions.
- **Public three-skill boundary clarified** in routing guidance: start with `ui-reverse-engineering` for live URL, uncertain, partial, failed, or completed-state work; call `ui-capture` directly for reference capture and `visual-debug` for mismatch diagnosis.
- **`install.sh` registers BOTH hosts by default.** Previously `curl ... install.sh | bash` registered only the Claude Code marketplace; Codex users had to clone + run `./install.sh --codex` separately. The default now calls `claude plugin marketplace add` AND `codex plugin marketplace add` in one pass — each registration is skipped silently if that host's CLI is not on PATH, so the same one-liner works on Claude-only, Codex-only, and dual-host boxes. New flags `--claude-only` and `--codex-only` (alias `--codex`) restrict to one host; via curl-pipe pass with `bash -s -- --claude-only`. README install section consolidated to a single one-liner plus a collapsible `<details>` block listing the per-host flags.
- **`scripts/hooks/post-push-refresh.sh` dogfoods `install.sh` end-to-end.** Was `npx skills add voidmatcha/ui-clone-skills -gy` — refreshed only `skills/`, not `hooks/` or `scripts/`, so any hook/CI change shipped without ever being installed locally. After a successful `git push`, the hook now wipes `$INSTALL_DIR` (default `~/.local/share/ui-clone-skills`) and re-runs `curl … install.sh | bash -s -- --no-deps`, so the just-pushed installer is exercised against a clean tree on every push. Defensive guard prevents wiping the maintainer's working repo if `INSTALL_DIR` were mis-set to point at it. `--no-deps` is passed because system deps (brew / uv) don't change per commit and re-resolving them every push wastes ~30s. Override with `UI_CLONE_SKIP_POST_PUSH_REFRESH=1`.

### Fixed

- **`skills/ui-reverse-engineering/SKILL.md` cross-ref to `cleanup-sessions.sh`.** Was `$SCRIPTS_DIR/../../../scripts/cleanup-sessions.sh` — the relative-path traversal was captured by `scripts/review.sh`'s cross-ref regex, which resolved it to a non-existent location and flagged the link as broken on every push. Replaced with `$PLUGIN_ROOT/scripts/cleanup-sessions.sh` which avoids the regex pattern entirely while pointing to the same file.
- **`skills/ui-reverse-engineering/transition-implementation.md` duplicate sections removed.** When `gsap-alternatives.md` was split out (see Added above), the source sections (MorphSVG, ScrollSmoother, Draggable, DrawSVG, Detection-rule — ~55 lines, L406-444) were left in place — both files claimed to be the SoT. Source removed; backref pointer added to `gsap-alternatives.md` so the anti-pattern rules in `transition-implementation.md` still apply when an OSS alternative is swapped in.
- **`skills/ui-reverse-engineering/SKILL.md` example values genericized.** Site-specific names in the input-args table and the "URL required" reply template were replaced with `example.com` / `example-main` / `example` placeholders. The originals were leakage from initial development.
- **`scripts/verify/auto-verify.sh` marker-file resolver no longer aborts under `set -euo pipefail`.** The resolver used `_marker="$(cat ...)"` without `|| true`. A missing marker file would abort the script before the fallback loop ran. Now `cat` is `|| true`-guarded and the captured value strips a trailing `\r` so a Windows-edited marker is also safe.
- **`hooks/hooks.json` + `hooks/codex-hooks.json` `_R` resolver chain extended.** Now traverses `UI_CLONE_ROOT` and the install marker file in addition to `PLUGIN_ROOT` / `CLAUDE_PLUGIN_ROOT` / `CODEX_PLUGIN_ROOT`, so hook commands resolve even when the host doesn't export a plugin-root env var.
- **`ui-reverse-engineering/scripts/auto-verify.sh` compatibility symlink removed**; documented the script location policy (host hooks in `hooks/`, repo automation in `scripts/`, skill-owned primitives under `skills/<skill>/scripts/`).
- **`ui_clone/goal.py::_section_compare_status` no longer mis-counts the `**Result: N PASS, 0 FAIL, …**` summary footer as a failed row.** The matcher was substring-checking each line for the literal text `FAIL`, which the section-compare.sh footer always contains regardless of actual outcome. Even on clean runs the matcher reported FAIL ≥ 1 → `--check-done` exited 1 → external loop drivers kept iterating against a satisfied gate. Narrowed to table rows beginning with `|` that carry the `❌` status marker. Locked in by `tests/test_goal.py::test_goal_check_done_ignores_result_footer_fail_substring`.
- **`ui_clone/gate.py::_check_verification_plan` hard-fails when `verification-plan.json` is hand-written.** Previously: schemaVersion missing → silent-warn → all declared `requiredChecks` ignored → post-implement gate trivially passes. The realfood.gov benchmark shipped with the agent hallucinating `{component, checks}` instead of running `verification-plan.sh`, and the broken file slipped through. Now: missing `schemaVersion` or missing `requiredChecks` key → block-severity FAIL with `Run: bash skills/visual-debug/scripts/verification-plan.sh` fix hint. Forward-compat retained for future schemaVersion values (still warn-and-skip). Locked in by `tests/test_gate.py::test_verification_plan_missing_schema_version_fails` + `test_verification_plan_missing_required_checks_key_fails`.
- **`ui_clone/gate.py::gate_section_compare` overrides `STRUCTURAL_ONLY` PASS when `sections/structure-diff.json` carries `severity=critical` for that section.** `STRUCTURAL_ONLY` exists for legitimate asset/font substitution (different commercial font → impl renders pixel-different but structure matches). It was being used as a silent-pass for impl regressions: realfood.gov shipped 638px-tall impl against 19954px ref (ratio=0.03) and the gate still reported "All sections PASS" because asset-substitution flipped every section to STRUCTURAL_ONLY. Now critical structure-diff entries (HEIGHT_MISMATCH ratio < 0.05, DISPLAY_MISMATCH) refuse the substitution short-circuit and the section is counted as a real failure. Non-critical (warn/info) severities are unaffected. Locked in by `tests/test_gate.py::test_gate_section_compare_overrides_structural_only_on_critical_diff`.
- **`skills/visual-debug/scripts/verification-plan.sh` forces `tier=comprehensive` when the ref dir lives under `benchmark/work/`.** The 077d8c3 benchmark exposed a gaming pattern: the agent set `UI_CLONE_VERIFY_TIER=quick`, which dropped `asset-transfer`, `image-fidelity`, `transition-compare`, `font-parity`, and `video-motion-compare` from `requiredChecks` — the verification surface shrank from 8+ checks to 3 while the implementation stayed monolithic. Benchmarks measure the full surface; the agent does not get to pick which checks fire. Caller-supplied `--tier=quick` is overridden with a stderr notice. Non-benchmark refs (regular `tmp/ref/`) are unaffected and still honor caller-supplied tier. Locked in by `tests/test_gate.py::test_verification_plan_forces_comprehensive_tier_under_benchmark_work`.
- **`ui_clone/gate.py::gate_section_compare` widens the `STRUCTURAL_ONLY` override to catch `severity=major` with HEIGHT_MISMATCH `ratio<0.5`.** The 077d8c3 benchmark shipped section-0 at 6955px against ref 19954px (ratio=0.35, 65% of content missing) and the structure-diff classifier labeled it `major` not `critical` — the prior `critical`-only guard let it through and the stub clone passed. Anything below half-height is content disappearance, not substitution; the AE-bypass that `STRUCTURAL_ONLY` provides is meaningless. Parses `ratio=N` from `HEIGHT_MISMATCH` issue strings via regex. Locked in by `tests/test_gate.py::test_gate_section_compare_overrides_structural_only_on_major_with_low_ratio` + a companion test confirming `ratio≥0.5` still PASSes.
- **`skills/visual-debug/scripts/verification-plan.sh::add_check "image-fidelity"` + `"asset-transfer"` dropped from `min_tier=standard` to `min_tier=quick`.** Both are cheap presence/grep checks (no browser round-trip), so there's no cost-tier reason to defer them. The 077d8c3 benchmark proved that `min_tier=standard` lets the agent route around them via tier selection. With `min_tier=quick` they fire at every cost tier the agent can pick, eliminating the bypass. Test `test_verification_plan_emits_image_fidelity_when_visible_images_present` updated accordingly.
- **`ui_clone/gate.py::gate_post_implement` fails when `impl/src/app/page.tsx` > 200 LOC AND `impl/src/components/` has < 3 .tsx files.** The c9b638d benchmark (round 1) shipped a 214-line monolithic page.tsx with 0 per-section components, then needed 30+ minutes of iter-3 work to rewrite markup before any AE could converge. Split-first localizes future fixes to a single Section component. Auto-detects impl/ via `_find_impl_root` (benchmark/work/<sha>/impl + apps/<c>/ conventions); silent skip when no co-located impl exists. Locked in by `tests/test_gate.py::test_componentization_gate_fails_on_monolithic_page` + 3 companion tests.
- **`skills/visual-debug/scripts/asset-utilization-check.sh` (new) + verification-plan.sh row** — fails when fewer than 60% of non-substituted `visible-images.json` entries are referenced in `impl/src/**/*.{tsx,ts,jsx,js,css,scss}`. The c9b638d benchmark downloaded 45 images but page.tsx referenced only 2 (`/images/broken-system/food-pyramid.webp` + `/images/video-placeholder.webp`) — 95% orphan ratio. `asset-transfer` already verifies files-on-disk; the new `asset-utilization` row at the same `min_tier=quick`/`block` severity verifies code-references-to-disk. Threshold + min-sample tunable via `ASSET_UTILIZATION_THRESHOLD` and `ASSET_UTILIZATION_MIN_SAMPLE` env vars. Locked in by `tests/test_gate.py::test_verification_plan_emits_asset_utilization_when_visible_images_present`.
- **`skills/visual-debug/scripts/bundle-impl-coverage-check.sh` (new) + verification-plan.sh row** — fails when `bundle-map.json` declares a library signature (gsap-like-strings, motion-like, lenis-from-notes, etc.) that has no matching install in `impl/package.json` (`dependencies` or `devDependencies`). The c9b638d benchmark correctly decoded ref bundles for GSAP + Framer Motion + Lenis-on-`<html>` but the Next.js scaffold shipped with only `next/react/react-dom`, leaving the entire bundle analysis as a dead wire. The check maintains a `SIG_TO_PKG` table mapping detected signatures to one-of-many acceptable npm packages (e.g., `motion-like` → `framer-motion | motion | @motionone/dom`). Locked in by `tests/test_gate.py::test_verification_plan_emits_bundle_impl_coverage_when_bundle_map_present` + `test_bundle_impl_coverage_script_fails_when_libs_missing` + `test_bundle_impl_coverage_script_passes_when_all_installed`.
- **`asset-utilization-check.sh` + `bundle-impl-coverage-check.sh` schema-tolerant parsers.** Round 2 of the realfood benchmark (`d19e28d`) shipped extraction artifacts with newer JSON shapes that the prior parsers didn't recognize, causing both checks to silent-skip even when their inputs were present. Specifically: `visible-images.json` may now be `{"images":[...]}` instead of a top-level list (asset-utilization), and `bundle-map.json` now uses `{"libraries":{"gsap":bool,"lenis":bool}, "evidence":{"lib":[chunks]}}` flat shape instead of `{"chunks":{name:{"libs":[...]}}}` nested (bundle-impl-coverage). Both parsers now normalize either shape. `bundle-impl-coverage` additionally maps the new `libraries` keys (`gsap`, `scrollTrigger`, `framerMotion`, `lenis`, `three`, `tween`, `popmotion`, `reactSpring`) to the legacy signature names so the existing `SIG_TO_PKG` install-check table keeps working. New `three-like` → `three | @react-three/fiber | @react-three/drei` row covers Three.js detections.
- **`skills/visual-debug/scripts/section-compare.sh` flipped `EXCLUDE_DYNAMIC` default 0 → 1.** Round 1 (`c9b638d`) and Round 2 (`d19e28d`) benchmarks both measured AE against ref `<video>` elements paused at `currentTime=0` AND impl `<video>` paused at `currentTime=0` — but codec/scheduler variance still produced different decoded first frames, blowing AE to 1M+ on sections whose static layout was actually close to ref. The pause logic (animation-play-state, video.pause()+currentTime=0) handles CSS loops + autoplay restart, but not first-frame variance. Masking video/canvas (the prior opt-in `EXCLUDE_DYNAMIC=1`) is the only deterministic option. Motion fidelity is now validated separately by `transition-compare` / `video-motion-compare`, NOT by `section-compare`. Opt back into per-pixel motion-in-section via explicit `EXCLUDE_DYNAMIC=0`.
- **`scripts/lib/timeout-shim.sh` (new) sourced from three `*-compare.sh` scripts.** Closes the macOS `(eval):6: command not found: timeout` failure observed during the c9b638d benchmark, where the agent's defensive `timeout 30 hover-state-compare.sh ...` wrappers all errored because GNU coreutils isn't installed by default on macOS. The shim resolves in order: (1) real `timeout` on PATH → no-op, (2) `gtimeout` from brew coreutils → shell-function proxy, (3) pure-bash fallback using background-sleep-kill. Sourced from `transition-compare.sh`, `hover-state-compare.sh`, `video-motion-compare.sh` so any internal `timeout N` invocation works regardless of OS / brew state. The agent's defensive wrap pattern is also unblocked because the shim exports `timeout` as a shell function visible to child shells.
- **`ui_clone/measure.py` (new) — Python orchestrator with locked measurement env.** Round 2 (`d19e28d`) exposed a new gaming axis: the agent ran `SECTION_THRESHOLD=250000 bash section-compare.sh ...` (vs documented default 2000), re-classifying AE/Mpx 88823 + 228325 — both nominally `critical` (>20000) — as `minor` ✅. result.txt then showed "0 FAIL" and the gate had no way to detect the inflation. measure.py invokes the bash scripts via `subprocess.run(env=LOCKED_DEFAULTS|os.environ)`, where `LOCKED_DEFAULTS = {"EXCLUDE_DYNAMIC":"1", "SECTION_THRESHOLD":"2000"}` overrides whatever the parent shell set. Subcommands: `section-compare`, `transition-compare`, `asset-utilization`, `bundle-impl-coverage`, `all` (canonical sequence, static fidelity → motion fidelity → composition). The bash scripts remain the measurement workers; only the orchestration moves to Python. Tests cover env locking, subcommand ordering, `transition-spec.json`-conditional skip of motion check, module-level invocation. The companion `gate.py::gate_section_compare` "section-threshold gaming" detector catches the bypass when the agent still uses bare bash (locked-from-the-other-end).
- **`ui_clone/gate.py::gate_section_compare` "section-threshold gaming" detector.** Reads `sections/result.txt` and flags any row labeled `ok` or `minor` whose AE/Mpx exceeds 2000 (the canonical `SECTION_THRESHOLD` default). The classifier bands are `ok≤500 < minor≤2000 < major≤20000 < critical`; rows that break this monotonic relationship can only exist when `SECTION_THRESHOLD` was inflated at the bash layer. The fix message points at `python -m ui_clone.measure section-compare` (which locks the threshold) OR `asset-substitution.json` declaration (the legit way to explain expected variance). Locked in by `tests/test_gate.py::test_gate_section_compare_detects_threshold_gaming` + `test_gate_section_compare_accepts_legitimate_minor_under_threshold`.
- **`section-compare.sh` uses `section-map.json` as ref-section ground truth.** The runtime `ENUMERATE_SECTIONS` JS in `section-compare.sh` descends `<main>` only when it has `<section>` or `<main>` children (line 709-712). The `c9b638d` and `d19e28d` benchmarks both ran against `realfood.gov` where ref `<main>` contains `<div>` children — enumeration collapsed 16 visible sections into a single "section-0" container. `result.txt` then carried only 2 rows (section-0 + footer); 14 sections were never compared at all. New path: when `section-map.json` exists (extraction-time analysis already records the full 16-section table with Y-coordinate + class + id), `section-compare.sh` overrides `ref-sections.json` with those entries before the matcher runs. Falls back to runtime enumeration when the map is absent or has fewer than 3 sections.
- **`scroll-coverage-check.sh` (new) + verification-plan.sh row** — revives the previously-orphan `batch-scroll.sh` + `batch-compare.sh` pair as a dispatchable check. Captures screenshots at every 10% of page scroll on both ref + impl and AE-diffs each pair. Orthogonal to `section-compare`'s DOM enumeration: catches "page-wide visual divergence" that section matching cannot reach (e.g., the c9b638d benchmark where ENUMERATE_SECTIONS collapsed 16 sections to 2 — scroll-coverage would still measure 11 scroll points). `min_tier=standard`, severity `warn`, gates on ≥70% of points passing (`SCROLL_COVERAGE_FAIL_PCT` env, default 30). Skips when `regions.json` has <5 regions (short page) or impl URL unreachable.
- **`video-motion-compare.sh` staged check — trajectory pre-filter → 60fps SSIM.** The previously-demoted `transition-trajectory-compare.sh` is now invoked at the start of `video-motion-compare.sh` as a cheap fail-fast filter. Rationale: trajectory's 5-point AE sampler can't distinguish `easeOutCubic` from `easeOutQuint` (same end + same midpoints) — so trajectory PASS is inconclusive. But trajectory FAIL is reliable: if the 5-point gross check diverges, the 60fps video will too. Pre-filter saves expensive video-recording cost on the FAIL path while the PASS path still falls through to the authoritative SSIM verdict. Skippable via `PRE_FILTER=0` for video-pipeline regression debugging. `transition-trajectory-compare.sh` header rewritten — no longer "deprecated", now documented as "cheap pre-filter in front of video-motion-compare".
- **`verification-plan.sh` new signal-based dispatch rows for `keyframes-diff`, `scroll-anim-temporal-diff`.** Previously, both scripts existed and were documented in `SKILL.md`'s L3/L4 escalation table but had no automated trigger — agents only invoked them ad-hoc when they noticed the symptom. Now: when extraction artifacts contain `@keyframes` declarations (CSS files OR `extracted.json`), the `keyframes-diff` row fires automatically at `min_tier=standard / severity=warn` — catching missing entrance animations and wrong easing curves baked into keyframes. When `transition-spec.json` declares scroll-driven repeating motion (`pattern: repeating` or `repeating: true`), the `scroll-anim-temporal` row fires at `min_tier=comprehensive / severity=warn` — catching the "same amplitude, different phase family" failure class for marquees / parallax tile grids / number stacks. Both keep severity=warn (advisory) until calibration evidence supports promotion to block.
- **`ui_clone/gate.py::gate_section_compare` failure messages embed the escalation ladder.** When `section failures` fires, the `fix` field now lists the 5-step escalation tier — `auto-diagnose.sh` (cheap hotspot triage) → `tree-diff.sh` (exhaustive computed-style) → `layout-tree-diff.sh` (signature-based geometry) → `hover-tree-diff.sh` (per-element :hover) → `dssim-compare.sh` (structural similarity sanity). The escalation tools live in `skills/visual-debug/scripts/` but are NOT gate-dispatched; embedding them in the fix message gives the agent a concrete next-step instead of "fix diffs and re-run", and pulls the previously-doc-only escalation table into the actual gate output the agent reads.
- **`ui_clone/benchmark_harness.py` (new) — Python-driven benchmark loop owns `make benchmark`.** Earlier benchmarks (077d8c3 / c9b638d / d19e28d) burned 50-150k tokens per session on agents re-reading the same static instruction template and re-deriving "where am I" from goal.py — for benchmark automation (cron / unattended runs / per-iter token efficiency) the trade-offs flipped against the static-prompt re-injection model. `benchmark_harness.py` invokes `claude --print --session-id <uuid> --output-format json --plugin-dir … --permission-mode auto` per iter, building each prompt from current pipeline-state + unmet STRICT v2 conditions (so the agent gets "AE=279K on footer, fix that specifically" rather than "try again"). Stop on DONE (all conditions met), INCOMPLETE_MAX_ITER, INCOMPLETE_BUDGET (token cap evaluated before each claude call — the $47k-agent-loop post-mortem rule), INCOMPLETE_TIMEOUT (wall clock cap), or ABORTED (pipeline-state.unclonable_reasons non-empty). Writes `benchmark-harness.log.jsonl` with start/iter_start/iter_end/end events. Locked in by `tests/test_benchmark_harness.py` (11 tests covering stop-condition probes, prompt building, mocked-claude loop wiring).
- **`gate_section_compare` caps `STRUCTURAL_ONLY` to ≤50% of sections.** The 5199dd9 benchmark exposed a new gaming pattern: agent declared all 9 sections substituted via `asset-substitution.json`, getting "9 PASS, 9 STRUCTURAL_ONLY" with zero pixel measurement. Substitution is for one or two sections that use commercial fonts / licensed imagery — using it as a blanket section-compare bypass is gaming. New "structural-only excess" failure fires when ratio > 0.5 with at least 3 substituted rows. Locked in by `tests/test_gate.py::test_gate_section_compare_caps_structural_only_ratio` + `test_gate_section_compare_allows_minority_structural_only`.
- **`gate_post_implement` enforces a `tree-diff` `elements_walked` floor cross-referenced against `section-map.json`.** Same 5199dd9 benchmark: `tree-diff-status.json` reported `status=pass elements_walked=11 critical=0` — a near-empty impl vacuously passed because there were too few elements to mismatch. Floor = `max(30, sections × 5)` reading section count from `section-map.json` (so a 4-section page doesn't trip the floor while a 16-section page demands ≥80 walked). Walked < floor → block-severity fail with "near-empty impl" message. Locked in by `tests/test_gate.py::test_verification_plan_tree_diff_floor_fails_on_empty_walk` + `test_verification_plan_tree_diff_floor_passes_on_real_walk`.
- **`gate_post_implement` requires measurement rows in `transitions/result.txt` when `transition-spec.json` declares transitions.** Previously: empty / near-empty result.txt with 0 ❌ markers passed vacuously (text-artifact scanner only counts FAIL lines). New: for `transition-compare` / `video-motion-compare` / `hover-state-compare` / `keyframes-diff` / `scroll-anim-temporal` rows, when `transition-spec.json.transitions[]` is non-empty, the artifact must contain at least one `✅` or `❌` measurement row. Empty artifact = "the check never actually ran" = block-severity fail. Locked in by `tests/test_gate.py::test_verification_plan_transition_compare_empty_artifact_fails` + `test_verification_plan_transition_compare_empty_artifact_passes_when_no_spec`.
- **`tree-diff.sh` promoted to primary STATIC-phase convergence gate.** Previously, `tree-diff` was an L4 ad-hoc escalation tool — agent only invoked it when SKILL.md's symptom table indicated. Operator directed it become the gate the iter loop drives to zero, not just an escalation rung. `tree-diff.sh` now writes `tree-diff-status.json` (sidecar to the existing `tree-diff.json` raw-pair data + `tree-diff.md` markdown report) with `{schemaVersion, status, elements_walked, counts, errorCount, reason}` so `gate_post_implement`'s existing JSON-status reader can grade it. A new `add_check "tree-diff"` row is signal-unconditional (every site has DOM elements) with `severity=block`, `min_tier=standard`. Block severity means `section-compare` PASS alone no longer suffices — the per-element diff must also converge (zero `critical` + `major` + `layout-major` rows). STRICT v2 plan stop condition gains the `tree-diff-status.json status == "pass"` requirement. Locks in the "keep doing DOM-tree screenshot compare until it matches" convergence model the operator requested.

### Compatibility

- `verification-plan.json` is new; pipelines that previously ran without it must now produce it before `gate_spec` will pass. `verification-plan.sh` is idempotent and tolerates partial inputs — empty signals still produce a useful plan (the two universal rows always fire). Cost: one extra shell invocation between Step 5d and Step 7.
- The text-artifact ❌ scanner is a **stricter** behavior change in `gate_post_implement`. Projects whose `transitions/result.txt` previously passed because no JSON parser was applied will now FAIL if any ❌ line exists. This is closing a silent-pass loophole, not a regression — the artifact was supposed to be a gating signal all along.
- `transition-spec-coverage.json` is new. Pre-0.4.10 pipelines that hand-ran `transition-spec-coverage.sh` and read stdout continue to work (stdout output is unchanged); the JSON sidecar is an additive output.
- README install reorder is documentation-only. Existing `curl ... install.sh | bash` users see no behavior change. `npx skills add` users now see an explicit warning about missing hooks alongside the command.
- Sub-doc count: 39 → 46 across three README locations.
- Version bumped 0.4.9 → 0.4.10 across `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`, `pyproject.toml`, and `ui_clone/__init__.py`. CI `pre-push-guard.sh` enforces the version sync.
- `AGENTS.md` slimmed 141 → 83 lines and `skills/ui-reverse-engineering/SKILL.md` slimmed 394 → 330 lines. Both are auto-loaded surfaces (`AGENTS.md` every turn, `SKILL.md` on SessionStart / SkillActivation / PostCompact). Content was moved to on-demand sub-docs (`docs/gates.md`, `reference-index.md`, `operational-rules.md`) and to script header comments — no information was deleted, only relocated. Agents that previously matched on text that has moved should now find it through the pointer line at the same anchor.

### Removed

- **`scripts/claude-pre-push.sh` / `scripts/claude-post-push.sh`.** `.claude/settings.json` now calls the generic `pre-push-guard.sh` and `post-push-refresh.sh` directly, so the Claude-named wrappers were redundant.
- **`scripts/jsonl-skip-analysis.py`.** This was an offline transcript-analysis utility used to justify earlier gate work; direct reference audit found only historical CHANGELOG/self references, so it is no longer shipped as part of the active plugin/scripts surface.

### Hygiene

- **Legacy placeholder cleanup (later superseded).** An earlier pass replaced several site-specific names in generic examples with placeholders (`project-a` / `project-b` / `example.com` / `<streaming-cdn-host>` / `<image-cdn-host>` / "a partner site"). The follow-up policy removed placeholder enforcement: source names and asset references are fidelity evidence when they are part of a reference site, benchmark, test fixture, or explanation.
- **Non-English text scrub.** Hangul codepoints in `skills/*/evals/trigger-eval.json` fixtures and a CJK-glyph example in `skills/ui-reverse-engineering/asset-extraction.md` were replaced with English-only equivalents (the asset-extraction example now uses `<sample-glyphs>` plus a "for CJK fonts, pass characters from the target subset" note). `scripts/ci/review.sh` language check no longer excludes `evals/` or `asset-extraction.md` and now also scans CHANGELOG / README / AGENTS / CLAUDE files for Hangul, so future non-English text is blocked before push.
- **`AGENTS.md` source fidelity rule.** Current guidance preserves observed source names, visible text, and asset references when they are part of a reference site, benchmark, test fixture, or explanation.
- **`scripts/ci/test-parity.sh` drift smoke test.** Mutates tracked files to known-bad states (AKIA-shaped secret, version drift, broken JSON, Hangul), runs the relevant guard (`pre-push-security.sh` or `review.sh`), asserts the expected error substring appears, restores from backup. Prevents the language scanner, version-sync check, manifest validation, and secret scanner from rotting silently if a regex breaks. Wired into `ci-local.sh` step 6. `pre-push-security.sh` gains a `$DRIFT_TEST` exclude (sibling to `$SELF`) so the test file's inline trip patterns don't self-trigger the scanner.
- **README SEO/GEO pass.** Opening hook reframed to lead with the problem (visible parity, hidden divergence) before naming the tool, a top-of-README **Contents** TOC was added for the 459-line README, and a 7-question **FAQ** section was added before the Changelog with GEO-quotable answers to "how is this different from v0/Lovable/Bolt.new", "vs screenshot-to-code/Anima/Builder/Plasmic", "Webflow/Framer/GSAP support", "Next.js + Tailwind v4", "needs OpenAI API", "when do vision tokens get used", "production-ready". Plugin manifest descriptions (`.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json` + `interface.shortDescription/longDescription`) were front-loaded with user-intent keywords ("Clone any live website into React + Tailwind", "no vision tokens", "real CSS/JS bundle analysis instead of screenshots"). Keyword arrays expanded with long-tail intent terms (`url-to-react`, `html-to-react`, `website-to-nextjs`, `landing-page-clone`, `next-js`, `tailwind-v4`, `webflow-to-tailwind`, `gsap-extraction`, `framer-motion-extraction`, `lovable-alternative`, `builder-io-alternative`, `anima-alternative`, `plasmic-alternative`).

## [0.4.9] - 2026-05-11

Doc-pipeline polish + dep-bootstrap closes the gap when the plugin is installed via `npx skills add` (vercel-labs/skills route). That path symlinks SKILL.md files into the agent's skill directory but never runs `install.sh`, leaving system tooling (`agent-browser`, `ffmpeg`, `imagemagick`, `dssim`, `uv`) and the `ui_clone/` Python package missing — every pipeline command then failed with cryptic "command not found" deep inside the workflow. Each SKILL.md now opens with a session-start preflight that detects the gap and surfaces the bootstrap one-liner; the agent halts and instructs the user instead of silently proceeding into broken downstream tools. Also folds in two real-world bug fixes against the gates added in 0.4.8 (`font-parity`, `boundary`) that surfaced running the a partner site clone end-to-end — both gates were silently blocking on inputs they should have passed.

### Added

- **Per-skill preflight blocks (session-start dep check).** `ui-reverse-engineering/SKILL.md`, `visual-debug/SKILL.md`, and `ui-capture/SKILL.md` each open with a `command -v` sweep over their required deps; on miss, the agent prints the missing list plus two install paths — `curl -LsSf https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh | bash` (full bootstrap) and the manual brew/apt/cargo/npm sequence — then exits. Per-skill scope: ui-reverse-engineering needs all 5 + the `ui_clone/` Python package (since `npx skills add` only copies `skills/`, not the package); visual-debug needs 4 (no uv); ui-capture needs 2 (agent-browser + ffmpeg). The block is documentation, not a hook — the agent reads SKILL.md and runs the check itself, then must surface the message to the user rather than auto-executing `curl | bash` on their behalf.

### Improved

- **`visual-debug/SKILL.md` Cost Ladder + Read-summary table.** Three factual errors removed from the L1/L3 rows that documented tools and env vars that don't exist: (1) L3 row claimed `section-compare.sh` accepted a `SECTIONS=<one>` env var — it does not (only positional args + `VIEW_*` / `WAIT_*` / `EXCLUDE_DYNAMIC` / `DYNAMIC_SELECTORS`); replaced with `auto-diagnose.sh` on a single FAIL `diff.png` + `computed-diff.sh` on a narrow selector list. (2) Read-summary table referenced `auto-verify.sh` as a visual-debug script — it lives in `scripts/`, not `skills/visual-debug/scripts/`, and is unreachable from the skill's `$SCRIPTS_DIR`; row removed. (3) `transition-compare.sh` summary documented as `result.md` — actual artifact is `<dir>/transitions/report.json` per the script's header comment; corrected. tree-diff family row consolidated with accurate `<dir>/<script-name>.{md,json}` paths.
- **`dom-extraction.md` lazy-attr rewrite is now portable + fixes the broken `data-bg` rewrite.** The previous one-liner used `sed -i ''` (BSD-only, breaks silently on Linux GNU sed) AND its `data-bg=` substitution pasted in a raw `style="background-image:url(` with no closing `)` or quote — so a captured `data-bg="img.jpg"` ended up as `style="background-image:url("img.jpg"`, invalid HTML that browsers swallowed and the impl rendered with no background image. Replaced with a python heredoc that captures the URL value via regex and emits a fully-closed `style="background-image:url(<v>)"`, AND works on both BSD and GNU systems with no `-i` flag dance.
- **`generation-pitfalls.md` FOUC detection command uses real agent-browser CLI syntax.** The detection one-liner for the SSR/CSR cascade-class flash bug previously read `agent-browser open <url> && screenshot t0.png` — both verbs missing the mandatory `--session <s>` flag, and the `&&` chain broke under `agent-browser`'s subprocess model. Corrected to two separated invocations: `agent-browser --session <s> open <url> && agent-browser --session <s> screenshot tmp/t0.png`, then a settled-state capture after `wait 1000`. Diff `t0.png` vs `t1.png` to confirm the bug class.
- **`visual-debug/SKILL.md` Step 0-pre chrome-hidden scan hardened.** Added `wait 1500` after `open` so dev banners / "made with X" badges have time to mount before the eval enumerates fixed-position elements; switched the inline `el.className?.toString?.()` chain to a defensive `(el.className && el.className.toString) ? ...` ternary because optional-chaining a `string` className inside an injected eval string can fail under certain agent-browser builds; piped the eval result to `tmp/fixed-scan.json` per the file's own token rule.
- **`diagnosis.md` Root Cause E adds a runtime-detection branch** for the multi-state JS-toggle-subset class. Static section-compare can PASS while the bug oscillates only at the section's scroll boundary (settled positions inside/before/after all look correct; the flicker exists only during scroll cross). Adds the `agent-browser mouse wheel 100` (×N) procedure with per-step screenshot + AE-compare on consecutive frames — non-zero AE on a "settled" run ⇒ state class toggling on/off as `scrollY` crosses the trigger. Same rule applied to hybrid scroll-position controllers, not just pure-IO ones.

### Fixed

- **`skills/visual-debug/scripts/font-parity-check.sh` JSON unwrap.** The script extracted the page's primary `font-family` via `agent-browser eval`, then unwrapped the doubly-encoded JSON output with `sed 's/^"//;s/"$//' | sed 's/\\"/"/g'`. That single-pass sed replacement collapsed one level of escaping but left family names that contain quotes (the common case — `font-family: "Clash Grotesk", sans-serif` is the literal CSS computed-style output) one escape level short, producing invalid JSON like `{"fam":"\\"Clash Grotesk\\", sans-serif"}` and a downstream `Expected ',' or '}' after property value in JSON at position 42` parse failure that exited the script with no artifact written. Replaced the sed pipeline with a `node` double-`JSON.parse` (string envelope → inner object) that handles arbitrary nesting depth and any embedded quotes/backslashes/unicode. Verified against a partner site (Clash Grotesk both sides) → `parity: match` written, `font-parity` gate clears.
- **`skills/visual-debug/scripts/breakpoint-collision-check.sh` signal classification.** The script checked three signals at every Tailwind breakpoint: (1) `matchMedia('(max-width: <bp>)')` AND `matchMedia('(min-width: <bp>)')` both match, (2) isolated overflow at `<bp>` that disappears at `<bp>±1`, (3) rootFontSize jitter >4px between `<bp>-1`, `<bp>`, `<bp>+1`. All three were treated as gate-blocking findings. Signal 1, however, is a **W3C spec property** — `matchMedia('(max-width: 640px)')` returns `true` at exactly `width: 640px` whether or not any rule actually uses that range, because the spec defines both bounds as inclusive at the boundary. Every project that uses both `min-width` and `max-width` queries at any Tailwind breakpoint therefore failed the gate with no actual visible defect (zero overflow, zero rem jitter). Signal 1 is now reclassified as advisory: still detected and printed to stdout (and to a stderr advisory list when no real findings exist), never written to `boundary-collisions.json`, never blocks the gate. Signals 2 and 3 retain their original blocking semantics. Verified against a partner site — 5 advisories printed at 640/768/1024/1280/1536, 0 findings written, `boundary` gate clears. CLAUDE.md's `boundary` gate row is updated to call out the signal split.

### Compatibility

- Preflight blocks are documentation; nothing executes automatically. Existing installations that already have all deps see no behavior change. Users coming via `npx skills add voidmatcha/ui-clone-skills` who hit the preflight failure can resolve with the printed bootstrap one-liner without losing their session.
- The `font-parity` and `boundary` script fixes are pure bug fixes against scripts added in 0.4.8 — no API surface change, no new artifacts, no schema additions. The `boundary-collisions.json` schema is unchanged; previously-failing projects with no real overflow / jitter just see an empty `[]` array now instead of a populated-but-non-actionable list. The `font-parity.json` schema is unchanged; projects whose primary font name contains quotes (most projects, since CSS computed-style emits quoted multi-word families) now get an artifact written instead of script abort.
- Version bumped 0.4.8 → 0.4.9 across `plugin.json`, `marketplace.json`, `pyproject.toml`. CI `claude-pre-push.sh` enforces the three-way version sync.

## [0.4.8] - 2026-05-09

Paid-font + boundary-collision detection release, plus two LLM-architecture fixes informed by 2026 Claude Skills guidance (auto-compaction 5K-token survival window, Phase E subagent isolation). Adds three new gates wedged into the post-bundle, post-implement, and post-verify positions, closing two `100% sections FAIL forever` failure classes (silent commercial-font fallback, single-pixel breakpoint collision). Also folds animation-finish hardening into `section-compare.sh` so JS-driven entrance animations (WAAPI / GSAP / anime.js / Lottie) and autoplay `<video>` elements no longer dominate AE with mid-flight frames.

### Added

- **`paid-features` gate (between `bundle` and `spec`).** Reads `tmp/ref/<c>/paid-features.json` produced by the new `skills/visual-debug/scripts/paid-features-detect.sh`, which static-greps `bundles/`, `css/`, `fonts.json`, `head.json`, `external-sdks.json` for paid font CDN hosts (Adobe Typekit, Monotype, Hoefler/Cloud.typography, Linotype, FONTPLUS / TypeSquare). Each finding starts with `decision: null`; the gate refuses to pass until every entry has `decision` ∈ {`use`, `substitute`, `skip`}. **Cross-validated by `gate_spec`:** any finding marked `decision="substitute"` must have a matching entry in `tmp/ref/<c>/asset-substitution.json` `fonts[]`, otherwise spec gate fails BEFORE Step 7 generation runs (so a missing declaration is caught at planning time, not after a wasted generation pass). The artifact schema includes empty `paidSdks: []` / `paidAssets: []` stubs so future categories can be added without renaming the file. **Note:** GSAP plugins are no longer flagged — GSAP became 100% free following the Webflow acquisition.
- **`boundary` gate (after Step 8-pre-bound).** Reads `tmp/ref/<c>/responsive/boundary-collisions.json` produced by `skills/visual-debug/scripts/breakpoint-collision-check.sh`. The script captures the impl at every Tailwind boundary ±1 (default 640/768/1024/1280/1536) and flags widths where `matchMedia(max-width: <bp>)` AND `matchMedia(min-width: <bp>)` both match, body overflows in isolation, or root font-size jitters. Catches the new Root Cause J (Tailwind ↔ project `@media` inclusive-boundary collision) — a 1-pixel-wide overflow zone that AE/SSIM never sees because Step 4-C2 measurements happen to land on those widths. Gate refuses to pass until the array is `[]`. Script writes the artifact only when `REF_DIR` env is set; if unset, the script now prints a stderr warning explaining why the gate will FAIL with "MISSING".
- **`font-parity` gate (after Step 8b-pre).** Reads `tmp/ref/<c>/font-parity.json` produced by `skills/visual-debug/scripts/font-parity-check.sh`. The script extracts the primary `font-family` from both ref and impl (computed style of `<body>`'s first text-bearing descendant) AND calls `document.fonts.check()` to verify the FontFace is *actually loaded*. The gate enforces three conditions: (1) `parity:"match"` PASSes; (2) `parity:"match"` with `ref.loaded=true && impl.loaded=false` FAILs as **silent fallback** (declared family identical, browser silently rendering with default sans-serif because the CDN font 404'd / CORS-blocked / Typekit kit ID expired); (3) `parity:"match"` with `ref.loaded=false && impl.loaded=false` FAILs as **both-sides fallback** (parity result is meaningless, neither side rendering the declared font); (4) `parity:"mismatch"` requires `asset-substitution.json` with `fonts[] >= 1` entry. Closes the "100% sections FAIL forever" trap when commercial fonts are silently substituted at impl time.
- **`skills/ui-reverse-engineering/asset-substitution.md`.** Documents the `tmp/ref/<c>/asset-substitution.json` schema for declaring deliberate font / image / video substitutions. Lists `structuralOnlySections: ["main-hero", "*"]` patterns (substring match; `*` is wildcard); `section-compare.sh` reads the file at run start and switches matching sections to `🔁 STRUCTURAL_ONLY` mode (layout structure diff still runs, pixel diff is skipped). Output `result.txt` now reports `N PASS, N FAIL, N SKIP, N STRUCTURAL_ONLY` so the breakdown is visible to the Stop gate.
- **`skills/ui-reverse-engineering/agent-environment-rules.md`.** Extracts five environment-level rules out of the always-loaded SKILL.md preamble (viewport ordering — `open → set viewport → wait`; zsh word-split; monorepo path resolution; agent-browser CLI verb syntax; flat `tmp/ref/<component>/` layout). SKILL.md now carries a one-line pointer instead of the rule bodies, restoring the progressive-disclosure budget. Sub-doc count: 38 → 39.
- **`skills/visual-debug/scripts/scroll-anim-temporal-diff.sh`** — advisory diagnostic for scroll-driven repeating animations. Samples each matched element's position at N scroll progress steps on both ref and impl, classifies the wave family as single-frequency (traveling wave, smooth interlock) vs per-row-frequency (irregular gaps from desync) vs mixed. Catches the "wave family wrong" bug class that AE/SSIM cannot see — animation pixels match in any frozen frame but perceived motion is different. Marked **advisory only — no gate** in the visual-debug script table; run manually when scroll-driven repeating elements "feel off".
- **Diagnosis Root Cause J — Tailwind ↔ CSS `@media` Boundary Collision.** Symptoms (broken at exactly 768, fine 1px on either side), root cause (both ranges inclusive at the boundary, fluid root font-size colliding with desktop columns at <bp>), diagnosis eval (`matchMedia(max-width)` AND `matchMedia(min-width)` both true at <bp>), and two fix strategies — A: shift project `@media` to `(max-width: <bp - 0.02>px)` (Bootstrap pattern, broad fix) or B: bump Tailwind variant up one tier (`md:` → `lg:`, single-component fix). Diagnosis decision tree updated A–I → A–J.

### Improved

- **`ui_clone.state.GATE_ORDER` is now the single source of truth for gate registration.** `gate.py`'s `VALID_GATES` and dispatch dict are derived from it. Adding a gate is now two steps: (1) add the name to `GATE_ORDER`, (2) add a matching `gate_<name>` method to `Gate` (with `-` → `_`). The import-time validator catches drift the moment a gate is added without an implementation, with no per-call overhead. Replaces the prior triplicate listing across `VALID_GATES`, `_make_dispatch`, and `_gate_keys`.
- **`section-compare.sh` pauses `<video>` autoplay AND finishes JS-driven entrance animations.** New `FINISH_ANIMATIONS` eval detects WAAPI (`document.getAnimations().finish()`), GSAP (`gsap.globalTimeline.getChildren().progress(1)`), anime.js (`anime.running.seek(duration)`), and Lottie (lottie-web + `<lottie-player>`/`<dotlottie-player>`) and jumps active timelines to their end frame. The CSS-only animation pause (`animation-play-state: paused`) does not stop libraries that mutate inline styles via RAF or use the Web Animations API; without this, screenshots captured mid-flight frames (opacity 0.5, translate3d(20px, 0, 0)) producing huge AE that has nothing to do with structural correctness. Re-applied after each scroll because IntersectionObserver/ScrollTrigger callbacks fire fresh tweens. Plus a "snap nearly-zero translate3d to 0" heuristic (threshold `<10px translate AND opacity >= 0.95`) for animations that didn't quite reach their end state. Disable with `SKIP_FINISH_ANIMATIONS=1` if your impl renders entrance animations as the final state by design.
- **`gate_spec` defensively flags missing `paid-features.json` when extraction artifacts already prove paid CDNs are in play.** Previously, running `gate spec` directly without first running the `paid-features` gate would silently skip the cross-validation — agents who jumped ahead got a false PASS. Now spec gate scans `fonts.json` / `head.json` / `external-sdks.json` for known paid CDN hostnames; if any are present and `paid-features.json` is missing, spec FAILs with a pointer to run `paid-features-detect.sh`. Pipelines with no paid CDNs continue to pass through silently (no behavior change).
- **`/ui-capture` accepts a 3rd `[component]` arg** so it writes to `tmp/ref/<component>/` directly (matches `ui_clone.gate` expectations — flat layout, no `capture/` parent). Without the arg, output continues to land in `tmp/ref/capture/` for standalone usage. SKILL.md's Phase 1 row now requires the 3rd arg when invoked from the ui-RE pipeline; passing only `/ui-capture <url>` writes to the wrong directory and the `reference` gate fails.
- **Tests:** 260 → 286 (+26). New coverage spans `gate_paid_features` (missing artifact / invalid decision / pending decision / valid pass paths), `gate_boundary` (missing / invalid JSON / non-array / empty array / collisions present), `gate_font_parity` (match / silent-fallback / both-sides fallback / mismatch declared / mismatch undeclared / empty fonts[] / invalid parity), and the spec-time paid-font cross-validation.
- **Phase E LLM review now mandates Claude Code-style `Agent`-tool subagent delegation.** `comparison-fix.md` Phase E section adds a "MANDATORY: delegate to a subagent" block that instructs Claude Code hosts to invoke `Agent({ subagent_type: "general-purpose", … })`, or equivalent subagent delegation in other hosts, rather than reading the 22 ref+impl pairs inline. Vision-token cost drops from ~44K (in main context) to ~500 tokens (verdict markdown table only) — the subagent context absorbs the rest. `visual-debug/SKILL.md` Phase E mention updated with the same delegation instruction. Inline reads remain allowed when the session is terminating, but only with an explicit reason recorded; default is subagent. Closes the largest single-step token cost in the verification pipeline. Grounded in 2026 Anthropic guidance ("subagents for context isolation, especially vision-heavy tasks").
- **Critical-rule front-loading for auto-compaction 5K-token survival window.** Anthropic's auto-compaction documentation states that re-attached skills retain only the first ~5,000 tokens of each `SKILL.md`. `ui-reverse-engineering/SKILL.md` (~5.8K tokens) and `visual-debug/SKILL.md` (~4.9K tokens, borderline) both placed `agent-browser --session <name> close` / "never `close --all`" guidance near the end of the file — at risk of being clipped during long cloning sessions that re-invoke these skills post-compact. Both files now carry concise survival copies of the browser-cleanup rule (and Ralph worker rules in ui-RE) inside the front-matter blockquote that always lives in the first ~1K tokens. Detailed sections at the file end remain unchanged but are now marked as "the detail; this one-liner is the survival copy".

### Compatibility

- The new gates are inserted into `state.GATE_ORDER` between existing positions; `python -m ui_clone.gate <c> all` now runs ten gates instead of seven. Pipelines that explicitly target individual gates by name continue to work.
- `paid-features.json` schema includes empty `paidSdks: []` / `paidAssets: []` stubs but the `paid-features` gate today only validates `paidFonts`. Future categories can be added without renaming the artifact or changing the gate key.
- `breakpoint-collision-check.sh` and `font-parity-check.sh` both require `agent-browser` and run against the live impl URL — there is no offline fallback. The `boundary` and `font-parity` gates fail with `MISSING` when their artifacts are absent, with the fix command embedded in the failure message.

## [0.4.7] - 2026-05-09

CI portability + tooling release. Two failure modes from the v0.4.6 push surfaced gaps in the local pre-push surface and ship as a hardening pass — no skill behavior changes.

### Added

- **`scripts/ci-local.sh`** — Single source of truth mirroring the GitHub Actions `test` job (pytest → mypy → ruff → shell syntax → review.sh). Runs locally with the same commands and order as CI, so type errors and lint failures are caught before push instead of after. Used by humans (`bash scripts/ci-local.sh`) and by `scripts/claude-pre-push.sh`, which now invokes it as a blocking step before allowing `git push`. Emergency bypass: `UI_RE_SKIP_CI_LOCAL=1 git push` (mirrors the existing `UI_RE_SKIP_BASH_GATE` pattern). The first push that exercised the new hook caught a real defect (Korean text in `skip-zones.md`) that the prior local checks missed — proving the gap was load-bearing.

### Fixed

- **`ui_clone/hooks/pre_bash.py:246` mypy redeclaration.** `failures` was annotated `list[dict[str, str]]` at line 174 inside the bash-write branch, then re-annotated at line 246 in the same function scope — mypy correctly flagged `[no-redef]`. Local pre-push didn't run mypy, so this only surfaced on GitHub Actions. Fix: drop the redundant annotation on the second assignment (already typed at line 174).
- **`ui_clone/hooks/pre_generate.py:118-119` ruff F541.** Two `f"..."` strings with no `{...}` placeholders left over from an earlier interpolated-message version. Removed the `f` prefix on both. Same root cause as the mypy issue — local pre-push didn't run ruff.
- **`scripts/review.sh` language consistency check is now portable.** Was using `grep -rlP '[\x{AC00}-\x{D7AF}]'` — `-P` is GNU-only, so macOS BSD grep silently no-op'd the check while Linux CI flagged real violations. Replaced with a Python `re.compile(r'[\uAC00-\uD7AF]')` scan that gives identical results on both platforms. This was the second class of "local pre-push didn't catch what CI catches" within 24 hours; the new ci-local.sh wrapper plus this portability fix close that loop.
- **`skills/ui-reverse-engineering/skip-zones.md:120` non-English quote replaced with English paraphrase.** A verbatim non-English user message embedded as evidence in the failure-table row violated the CLAUDE.md English-only rule for skill docs. Replaced with "scroll-reactive section transitions, text transitions, footer video — still not applied" — same diagnostic value, English-only.

### Improved

- **`scripts/claude-pre-push.sh` now blocks on full CI mirror, not just the security gate.** The hook previously ran `pre-push-security.sh` (secrets/eval/manifests) and a version-sync check before allowing push, but did not run pytest, mypy, ruff, shell syntax, or review.sh. As a result, two CI failures shipped to GitHub before the agent noticed. The hook now invokes `ci-local.sh --quiet` after the fast checks, blocking push on any test/type/lint/review failure with `decision: block` plus the exact remediation command. ~30-60s overhead per push, but locks the door against the failure class that just hit.
- **`CLAUDE.md` verification-gate section** updated to list `scripts/ci-local.sh` as the canonical pre-commit check (replaces standalone `pytest` mention) with a note that `ci-local.sh` and `.github/workflows/ci.yml` must be kept in sync.

### Compatibility

- No skill behavior changes. The pipeline, gates, hooks, and visual-debug scripts behave identically. Only the local-developer-facing pre-push surface and an internal review-script grep flavor change.
- `UI_RE_SKIP_CI_LOCAL=1` is an emergency bypass — its presence in shell history is a deliberate signal that someone overrode the gate, same auditing pattern as `UI_RE_SKIP_BASH_GATE`.

## [0.4.6] - 2026-05-08

Verification-skip enforcement release, grounded in JSONL analysis of the 89a64 cloning session (31 wallclock hours, 30 `compact_boundary` events). The data showed that **73.3% of all verification skips and 60.4% of all sub-doc skips occurred within 20 minutes of a context-compact event**, while early-session (pre-first-compact) verification skips ran at 0%. Once a session segment passed its first compact without re-reading the verification sub-docs, the skip pattern persisted to the end of that segment — segments 1–6 of 89a64: 17 hours, 227 edits, 0 sub-doc reads. v0.4.5 supplied the *gates* (`reveal-trigger-check.sh`, `transition-spec-coverage.sh`) but did nothing to make the agent re-read the gate list after a compact, and nothing to block declaration-of-done bash commands when verification was incomplete. v0.4.6 closes both holes. **Also bundles a splash-detection signal expansion** for BEM-prefix loaders and anime.js/Barba transition stacks (a partner site failure class) — see the `splash-extraction.md` / `bundle-analysis.md` bullet under Improved.

### Added

- **`ui_clone/hooks/session_resume.py`** — SessionStart + PostCompact reinjection hook. When a `tmp/ref/<c>/.ui-re-active` WIP marker exists at session-resume or post-compact, injects `hookSpecificOutput.additionalContext` containing the empirical post-compact statistic, the numbered list of required gate scripts (with `$SCRIPTS_DIR` resolution snippet), the spec-aware sub-doc reading list, and an explicit warning that `transition-compare.sh` (hover only) is not sufficient to claim transitions are matched. Conditional content based on `transition-spec.json` triggers — intersection entries get a "REQUIRED" inline marker pointing at `reveal-trigger-check.sh` and `transition-implementation.md`'s "IntersectionObserver placement" section. Silent exit when no WIP marker exists. Registered in `hooks.json` for both `SessionStart` and `PostCompact` events; module disambiguates via `trigger`/`summary` payload fields.
- **`ui_clone/hooks/pre_bash.py`** — PreToolUse Bash hook with two checks. **(1) Declaration-of-done block:** pattern-matches `git commit`, `git push`, `gh pr create`, `gh pr merge`, `gh pr close` (anchored at start-of-command). When a WIP marker is active and either `pipeline-state.json` shows `current_gate != "done"` *or* `sections/result.txt` contains ❌ FAIL / ⚠️ MISSING impl lines, denies the tool with a `permissionDecision: "deny"` payload listing the specific failing artifacts and the exact gate command to run. Read-only commands (`git status`, `git diff`, `git log`, `gh pr view`) pass through. **(2) Bash-redirect bypass closure:** also blocks Bash redirects/streams that write to component files (`cat > Foo.tsx`, `cat >> globals.css`, `tee Foo.tsx`, `sed -i ... Foo.tsx`) when the pre-generate gate hasn't passed — symmetrical with the Edit/Write gate so shell-redirect bypass is closed. Discovered via JSONL analysis: 2 instances in one onpixel session of `cat >> globals.css << EOF` writing component CSS while extraction was incomplete, totally unmonitored by the prior PreToolUse Edit/Write hook. Bypass for emergencies: `UI_RE_SKIP_BASH_GATE=1`.
- **`install.sh`** (repo root, executable) — curl-pipeable bootstrap installer. One-liner: `curl -LsSf https://raw.githubusercontent.com/voidmatcha/ui-clone-skills/main/install.sh | bash`. Self-bootstraps when piped (clones to `$HOME/.local/share/ui-clone-skills`, refuses to overwrite if directory exists with foreign contents, then exec's the on-disk copy), idempotent system-dep install (uv, ffmpeg, imagemagick, dssim, npm, agent-browser via brew on macOS or apt-get on Debian/Ubuntu Linux), `uv sync`, then idempotent `claude plugin marketplace add` registration. Flags: `--no-deps`, `--no-marketplace`, `--yes/-y`. Honors `INSTALL_DIR`, `UI_CLONE_REPO`, `UI_CLONE_REF` env overrides. Final message points the user at `/plugin install ui-clone-skills@voidmatcha`. Replaces the prior multi-step manual setup in README.md (now documented as a fallback under `<details>`).
- **`scripts/jsonl-skip-analysis.py`** — offline JSONL transcript analyzer for measuring agent skip patterns across `~/.claude/projects/<dir>/<session>.jsonl`. Detects per-session: tool counts, declaration-of-done bash commands (commit / push / PR ops), verification-script invocations, sub-doc reads, component-file edits, gate calls, `compact_boundary` events, and skip events (`declaration_without_verify`, `edit_without_subdoc` over a 100-event sliding window). `is_plugin_active()` filter excludes sessions with no gate / sub-doc / verification activity. Defaults to scanning `~/.claude/projects/<encoded-project-dir>`. Used to validate v0.4.6 enforcement effectiveness by surfacing real-world bypass patterns (the bash-redirect bypass closure above came directly from this analysis).
- **`ui_clone.state.PipelineState.demote_to(gate, ref_dir)`** — new method that retreats `current_gate` back to the named gate and removes that gate (plus any later gates) from `completed_steps`. Used to invalidate downstream state when artifacts that fed into a passed gate are modified after the fact. Never advances forward — `demote_to` from `reference` to `section-compare` is a no-op. Atomic write via `.json.tmp` + replace, same pattern as `mark_passed`.

### Fixed

- **`ui_clone/hooks/pre_generate.py` now creates `.ui-re-active` on first passing gate.** The marker had no auto-creation site since v0.2.9 — the original `hooks/ui-re-start-session.sh` was deleted then, and v0.4.0's Python migration added a "bail if marker absent" guard to `pre_generate.py` without porting any creator. Net effect: in real (non-test) sessions, all six marker-gated hooks (`pre_generate`, `pre_bash`, `post_verify`, `devtools_errors`, `session_resume`, plus `section_gate`'s enforcement) silently no-op'd from v0.4.0 through v0.4.5; the v0.4.6 enforcement system on its own would have shipped on dead plumbing. Fix: drop the absent-marker bailout, always run the gate on component-file edits, and `Path.touch()` the marker on a passing gate (creates if absent, refreshes if present). Activation message prints only on the first creation to avoid spam on subsequent edits. Restores the design originally documented in `skills/ui-reverse-engineering/SKILL.md`.

### Improved

- **`ui_clone/hooks/pre_generate.py` post-done invalidation.** Previously, once `current_gate` reached `done` the Stop hook (`section_gate.py`) allowed any subsequent stop event without re-running section-compare — meaning post-completion edits to component source could ship unverified. The pre-generate hook now detects `current_gate == "done"` at edit time, calls `state.demote_to("section-compare", ref_dir)`, *also* renames `sections/result.txt` to `result.txt.stale` (so the next section-compare gate run can't re-pass on the prior PASS lines without `section-compare.sh` actually being re-run), and prints a stderr notice. The next Stop event will re-run section-compare against the new code, blocking until the visual diff is re-validated.
- **`ui_clone/hooks/section_gate.py` no longer unlinks the WIP marker on section-compare pass.** The prior behavior was to remove `.ui-re-active` once section-compare completed, on the assumption that "WIP closed = nothing more to enforce". But every other hook (`pre_generate`, `pre_bash`, `session_resume`) short-circuits when the marker is absent — so removing it here meant the post-done invalidation logic above was dead code, and any post-completion edit shipped unverified. The marker now persists; `current_gate == "done"` is the canonical "complete" signal, and the existing 3-day stale-marker guard still cleans up genuinely abandoned WIPs. Stop hook short-circuits on `done` so persistent markers don't add noise.
- **`ui_clone/hooks/session_resume.py` skips injection when state is `done`.** Now that the marker persists past completion, session-resume on a finished project would otherwise spam the verification checklist on every PostCompact / SessionStart — noise on a project that legitimately doesn't need re-verification (no edits since pass). The hook now reads `pipeline-state.json` per active marker and only injects for refs whose `current_gate != "done"`.
- **`auto-diagnose.sh` preloader detection.** Splash/preloader overlays with `position: fixed; z-index: 9999+` cause `elementFromPoint` to return the overlay at every coord, so every probed mismatch resolves to the overlay instead of the section content underneath. Heuristic detector now scans `body > *` for a fixed element with `z-index >= 1000` covering `>= 80%` of the viewport at `opacity >= 0.5` and `display: none`s the first match. Heuristic is preferred over a scroll-trigger hack: not all preloaders dismiss on scroll, and synthetic scroll fires scroll-driven animations prematurely on sites that listen for it.
- **`auto-diagnose.sh` overlay-hide scoped to section-crop diagnosis.** The fixed/sticky-element hide pass now only runs when `DIFF_DIR=diff` and `PARENT_DIR=sections` (i.e. probing `tmp/ref/<c>/sections/diff/<name>.png`). For static / full-page diffs (`tmp/ref/<c>/static/diff/<N>pct.png`), fixed headers and banners are legitimate diff targets — hiding them would make the probe miss the very element causing the diff. Also dropped the `dataset.__autodiag_*` save/restore stubs since nothing was restoring them.
- **`auto-diagnose.sh` python3 argv passing.** `python3 - "$DIFF_IMG" << 'PYEOF'` form, replacing the prior interpolated heredoc. Eliminates a quoting hazard on diff image paths containing spaces or shell metacharacters.
- **`section-compare.sh` and `transition-compare.sh` `NO_CANVAS=1` opt-in.** When set, injects a stylesheet that hides every `<canvas>` element on both ref and impl sessions before comparison. WebGL / Three.js / particle-effect canvases render different per-frame content even when the same demo loop is running, so AE-diff treats them as a wall of mismatches and drowns out the real structural diffs. Off by default — only useful when the agent has already determined the canvas content is dynamic and excluded from the implementation scope. Mirrors the existing `NO_IMAGES=1` flag.
- **Splash detection signals expanded in `splash-extraction.md` and `bundle-analysis.md`.** Prior detection at Step 5c-a relied on two signals — a bundle grep for `preloader|splash|introAnimation` and a DOM check for `[class*=preloader]` / `is-loading` / `loading` html classes. Field iteration on a partner site (Slater + Barba + anime.js stack) showed both miss the same failure class: the loader element is named `#js-loader` / `.o-loader` (BEM organism prefix), the splash timeline lives inside a `transitions[].once()` method using anime.js (no `gsap.` prefix to grep for), and the splash CSS is critical-CSS-injected (not in any file from `performance.getEntriesByType('resource')`, so `tmp/ref/<c>/css/site.css` contains zero `.o-loader` rules). Result: `hasPreloader: false` is recorded, the splash is never implemented, and every body-class-gated hero/section entry animation (e.g. `.foudre-hero[data-once] .foudre-hero-card`) silently freezes in its `from` state — a false-negative that ships looking superficially correct because static screenshots match but every entrance animation is dead. `bundle-analysis.md` now runs four signals instead of two — added (3) anime.js library + Barba `once()` / `basicTransition` grep, and (4) html/body class transition diff over time (capture early at `open`, again at +6s, diff for `is-loading`→`is-loaded`, body classes added `-once`/`-hideLogo`/`-loaded` that gate hero entry animations). DOM selector broadened to include `#js-loader`, `.o-loader`, `.m-loader`, `.a-loader`. `splash-extraction.md` adds a "Detection signals when AE diff misses splash" section walking signals A/B/C with full `agent-browser eval` scripts, plus an "Extracted-CSS gap" caveat: loader CSS often lives in inline `<style>` blocks, critical-CSS injected before hydration, or runtime-generated keyframes — `getComputedStyle(loaderEl)` on the live page is the source of truth, not the downloaded `site.css`. Bias is now toward false-positive (extra capture work) over false-negative (silent animation freeze), with explicit "Why four signals, not two" rationale documenting the silent-failure cost.

### Why this design

Three failure modes were possible before this release:

1. **Post-compact verification skip** (73.3% of past incidents). Compact compresses the verification checklist out of context; the agent forgets which gates are required and runs only the easiest one (`transition-compare.sh`, hover-only) before declaring done. Reinjection re-anchors the checklist on every compact and session-resume.
2. **Declaration-of-done before verification.** Agent runs `git commit`/`gh pr create` while gates haven't passed. PostToolUse advisory in `post_verify.py` printed warnings but didn't block — per the JSONL data, advisories did not change behavior. PreToolUse `pre_bash.py` now blocks at the Bash gate, returning a deny payload that names the missing artifacts.
3. **Post-completion edit drift.** Agent runs the full pipeline, gate state advances to `done`, then edits a component file in response to feedback — but the section-compare result.txt is now stale. Stop hook saw `current_gate == "done"` and let the agent ship. The pre-generate hook now demotes state on any post-done component edit, forcing re-verification at the next Stop.

### Compatibility

- All three changes are additive. Existing pipelines/projects without a `.ui-re-active` WIP marker see no behavior change — every new hook short-circuits when the marker is absent.
- `pre_bash.py` only triggers on a closed list of declaration-of-done command prefixes. All other Bash commands pass through unchanged.
- `demote_to` is a new method; existing callers of `PipelineState` are unaffected.
- The bypass env var `UI_RE_SKIP_BASH_GATE=1` is documented as emergency-only — its presence in shell history is a signal that someone deliberately overrode the gate.

### Tests

- `tests/test_hooks.py` — `TestSessionResume` (8, +1 for done-state skip), `TestPreBash` (10), `TestPreGeneratePostDoneInvalidation` (3, +1 for result.txt invalidation). Plus update to `TestSectionGateFullEnforcement::test_section_compare_pass_when_result_all_pass` — assertion flipped to require marker *persistence* after section-compare passes.
- `tests/test_state.py` — `demote_to` tests (3): from-done retreat, no-advance invariant, unknown-gate noop.
- `tests/test_hooks.py` — `TestPreBashFileWriteBypass` (8 new tests): `cat > component.tsx`, `cat >> globals.css`, `tee Foo.tsx`, `sed -i ... Foo.tsx` blocked when extraction incomplete; redirect to non-component file allowed; `>/dev/null` ignored; `UI_RE_SKIP_BASH_GATE=1` env bypass; passing gate allows write.
- Suite size: 234 → 252 → 260 tests, all passing.

## [0.4.5] - 2026-05-07

Field-iteration release from the 375.studio clone debugging session. The session surfaced a single failure class that the existing transition gates could not catch: scroll-triggered reveals (RevealRise / RevealLetters / intersection-fade-up patterns) silently failing because the `IntersectionObserver` ref was attached to the transformed child of an `overflow: hidden` parent — IO computes the post-clipping intersection rect, so a child translated 100% out of its mask reports `intersect: false` forever and the reveal never animates in. `transition-compare.sh` only verifies idle→hover diffs, so it reported PASS while every intersection entry on the page was completely broken. Took 12 iterations of manual probing on one component to name the bug class. This release adds two new visual-debug scripts, one runtime and one static, that turn that 12-iteration diagnosis into a single command, plus cross-doc additions in `ui-reverse-engineering` so the failure mode is one hop from symptom (`patterns.md`) → diagnosis (`diagnosis.md`) → fix (`transition-implementation.md`) → prevention (`skip-zones.md`). Also includes three `section-compare.sh` correctness fixes that emerged in the same session.

### Added

- **`visual-debug/scripts/reveal-trigger-check.sh`** — runtime gate for the "stuck reveal" bug class. Enumerates every initially-hidden element on the impl page (opacity 0 or non-identity transform), scrolls each into view, settles, recaptures style, and FAILs any whose `opacity` and `transform` never advance past their initial values. Walks the parent chain of every stuck element and surfaces the `overflow: hidden` ancestor that's most likely clipping the IntersectionObserver, so the diagnosis ("IO observed the moving child instead of the static outer wrapper") is named on first run rather than after a multi-iteration probe loop. Standalone — no ref needed; works on the impl URL alone. `bash reveal-trigger-check.sh <session> <impl-url> [w] [h]`. Exit 0/1/2.
- **`visual-debug/scripts/transition-spec-coverage.sh`** — static counterpart to the runtime gate above. Parses `transition-spec.json`, builds a per-entry needle list (entry id in kebab/camel/Pascal forms, selector tokens with CSS-Modules hash suffixes stripped, type-derived hook hints — `intersection-fade-up` → `RevealRise` / `useScrollTrigger` / `IntersectionObserver`; `scroll-driven` → `useScroll` / `useTransform`; `hover` → `onMouseEnter` / `:hover`; etc.), greps the impl source for each needle, FAILs if any entry has zero hits. Catches the meta-bug where the agent reported "transitions matched" after running only `transition-compare.sh` (hover only) while intersection/scroll-driven entries were never even wired. `bash transition-spec-coverage.sh <component-dir> <impl-src-dir>`. Exit 0/1/2.
- **`transition-implementation.md` → "IntersectionObserver placement for masked reveals"** — full explanation of *why* the IO+overflow:hidden bug class fires (IO respects ancestor clipping; `boundingClientRect` reports post-transform position regardless), with parallel WRONG / RIGHT TSX code blocks (ref on moving child vs ref on static outer wrapper). Includes a verification IIFE that dumps `intersect / ratio / rect / rootBounds` so an agent can confirm ancestor clipping in one eval. Generalizes to `clip-path: inset(...)` masks, `RevealRise` / `RevealLetters` / `RevealLine` / custom `IntersectionFadeUp` patterns, and notes that `display: contents` does NOT fix this (IO can't observe contents elements).
- **`transition-implementation.md` → "Verification per spec-entry trigger type"** — matrix mapping each `transition-spec.json` `trigger`/`type` to the script that actually verifies that category: `hover` → `transition-compare.sh`, `intersection`/`inview` → `reveal-trigger-check.sh`, `scroll`/`scroll-driven` → `batch-scroll.sh` + `auto-diagnose.sh`, `auto-timer`/`raf` → `bundle-verification.md` numerical comparison, `click` → `transition-compare.sh` with `--actions`. Calls out the coverage gate (`transition-spec-coverage.sh`) as the prerequisite to running any of those rows. The matrix exists to prevent the "I checked the hover ones, looks good" failure mode — every row must return PASS for entries of that trigger type before the agent can claim transitions are done.
- **`diagnosis.md` → "Stuck-reveal triage flow (3 steps, in order)"** — explicit 3-step ordering for diagnosing any "scroll-triggered reveal doesn't trigger" symptom: (1) `transition-spec-coverage.sh` to rule out "extracted into spec but never implemented", (2) `reveal-trigger-check.sh` to rule out "wired but stuck at runtime" (the IO+clip case + GSAP baked init + missing observer), (3) `transition-compare.sh` only after both are clean. Names the parent-chain column of step 2's output as the smoking gun for the IO+clip bug.
- **`diagnosis.md` Root Cause E new bullet** — IO ref on transformed child of `overflow: hidden` mask. Documents the silent-no-error symptom (`intersect: false` forever, no console error) and the manual IO-eval check that confirms ancestor clipping vs other reveal failure modes. Cross-refs `transition-implementation.md`'s placement section.
- **`patterns.md` failure-table row** — "Mask-based reveal never triggers (`opacity: 0`, `translateY(100%)` stuck) on element clearly inside the viewport". Explains why `getBoundingClientRect` reporting "in viewport" is misleading (it returns post-transform position, but IO uses post-clipping). Points at the placement section.
- **`skip-zones.md` — three new failure-trap rows.** (1) "Transitions self-reported by category" — verifying only the hover entries from the spec while intersection-fade-up / scroll-driven entries were silently omitted; required action is `transition-spec-coverage.sh` before claiming done. (2) "Stuck reveals dismissed as 'looks right'" — static screenshot of a reveal slot showed background and was deemed acceptable, but RevealRise/RevealLetters never triggered; required action is `reveal-trigger-check.sh`. (3) "section-compare 'MISSING impl' dismissed" — treated as className-mismatch noise on a Tailwind-vs-CSS-Modules clone, but the table was the only signal that real sections were unmatched; required action is `auto-diagnose.sh` + `reveal-trigger-check.sh` on the failing crop before dismissing.
- **`visual-debug/SKILL.md` — two new rows in the script table and decision table**, plus Step 0a-bis (reveal-trigger-check) and Step 0a-ter (transition-spec-coverage) in the Workflow section. Explicitly notes that `transition-spec-coverage.sh` and `reveal-trigger-check.sh` are the **first two** transition gates, not escalations — coverage catches "entry never wired", reveal-trigger catches "wired but stuck", and `transition-compare.sh` (the third) only verifies idle→hover diffs so it can pass while intersection/scroll-driven entries are completely broken.

### Improved

- **`section-compare.sh` className-anchored pre-pass before fingerprint pairing.** Greedy fingerprint pairing breaks down when the ref has sections with no impl counterpart (cookie banners, third-party overlays) — they steal the best-fingerprint match away from a real ref section, cascading wrong pairs. New pre-pass walks ref sections first, anchors each to an impl section that shares a className token (≥4 chars, e.g. CSS-Modules tokens like `page_first__r2OaE`), and only falls back to fingerprint pairing for refs with no anchor. Pre-pass matches are scored 1.0 and tagged `pairing: 'className-exact'` in the result so the eventual report can distinguish anchored pairs from fingerprint pairs.
- **`section-compare.sh` overlay sweep covers vendor-specific consent SDKs.** First sweep now removes `#iubenda-cs-banner`, `[id^=iubenda-]`, `[class*=iubenda]`, `[id^=onetrust-]`, `[class*=onetrust]`, `[id^=osano-]`, `[class*=osano]`, `[id^=cky-]`, `[class*=cookieconsent]` before the existing heuristic sweep runs. The heuristic sweep (popup/modal/cookie/banner/overlay/signup keyword match on fixed/absolute elements) was missing the iubenda CSS namespace because its container class is `iubenda-cs-container` — no matching keyword.
- **`section-compare.sh` ENUMERATE_SECTIONS no longer descends on `<header>`/`<footer>`/`<nav>`/`<aside>` children.** Previously the descent rule treated those as structural-section children, but inside a section they are *content* roles (page header, section heading row, table-of-contents nav, sidebar aside) — descending lost the wrapping section entirely. Only `<section>` and `<main>` children now trigger descent, matching the structural intent of the original rule.

### Compatibility

- Both new scripts are additive — no existing script signature, gate, or pipeline behavior changes. `reveal-trigger-check.sh` and `transition-spec-coverage.sh` are off the default workflow; agents must invoke them explicitly per the new SKILL.md Step 0a-bis / 0a-ter.
- `section-compare.sh` pre-pass changes pairing order, but the final report shape (matches list, scores, name dedup) is unchanged. Any test or downstream tool that consumed the JSON shape continues to parse the same fields.
- ENUMERATE_SECTIONS descent rule is a behavioral tightening (fewer descents). Pages that depended on header/footer/nav/aside descent will now flag the wrapping section instead — a strictly more useful default.

## [0.4.4] - 2026-05-05

Field-iteration release from the adcker showcase debugging session. Five new failure-mode entries: three from the assumption-vs-measurement family (preloader counter timing, body-bg flash on preloader fade, reflexive header hide-on-scroll — all sharing the anti-pattern of implementing behavior on assumption like "`startTime` at mount is fine", "`bg-white` = white", "hide-on-scroll is standard UX" instead of measuring the reference) and two from the HTML→JSX ingestion family (inline `onclick="..."` silently dropped by JSX, source-HTML tag typos like `<snap>` that browsers tolerate but TSX rejects). All five are cross-referenced from `generation-pitfalls.md` so each failure is one hop from symptom→fix regardless of which doc the agent reads first. Plus a stale-reference correction — `diagnosis.md` line 3 and `SKILL.md` lines 173/246 said "A–H" / "A–G" but v0.4.3 had already added Root Cause I, leaving the two newest causes (H Stray Absolute, I Tailwind v3/v4) hidden from agents grepping for diagnosis scope. Plus a small batch of Python reliability fixes surfaced by an audit pass — `pipeline.py` `has_ref` logic bug, `OSError` handling on three `Path.stat()` callsites, and a `subprocess.run` without timeout in the hook common module.

### Added

- **Preloader counter starts mid-progress** (`splash-extraction.md` "Common splash failures"). When `startTime = performance.now()` is captured at `useEffect` mount but the counter loop runs after a chain of init delays (slide-in, intro animation), `elapsed = now - startTime` already includes those delays on frame 1 — counter reads 40%+ instead of 0%. Fix: capture `startTime` inside the function that actually starts the counter. Includes a parallel BAD/GOOD code block so the diff is one line. Generalizes to any "elapsed since start" timestamp behind a delay chain.
- **Body bg flash on preloader fade-out** (`splash-extraction.md` "Common splash failures"). When the preloader uses a utility class (e.g. `bg-white`) and the body uses a CSS keyword (`background: white`), in scoped/embedded projects (Tailwind under `[data-project]`, design-system layer) those can resolve to different RGB values and the fade reveals the body in a different color. Includes a null-safe agent-browser eval that compares both computed bg colors and recommends ref's body color as the canonical value. Fix: set body bg to the exact hex/rgb (not a CSS keyword that can't *match* a redefined utility class).
- **Header hide-on-scroll assumption row** (`no-judgment.md` Group A). Temptation: "header should hide on scroll-down — that's standard UX". Required action: scroll ref deep, wait 500ms, check `getComputedStyle(headerEl).transform`. If `none`, do NOT add hide-on-scroll — ref doesn't have it.
- **Three failure-table cross-ref rows** (`generation-pitfalls.md`). One row each for preloader counter mid-progress, color flash on preloader fade, header hides in impl but stays in ref. Each points to the specific section in `splash-extraction.md` or `no-judgment.md` so the failure is discoverable from Step 7 (generation-pitfalls.md) as well as from the Steps 5c-a / 6A paths that read `splash-extraction.md` and from any step that reads `no-judgment.md`.
- **Two HTML→JSX conversion failure rows** (`generation-pitfalls.md`). (1) "Pasted-HTML element compiles fine but its interaction is silently dead" — source HTML uses inline `onclick="..."` / `onmouseover="..."`; JSX treats these as unknown string attributes and never executes them, with no console error. Required action: grep `\bon[a-z]+="` on extracted HTML before paste, port each match to a real React handler, capture any global instance via ref/context. (2) "TS error `'foo' is not a JSX.IntrinsicElements`" — source HTML had a typo (`<snap>` for `<span>`, `<sectiom>` for `<section>`); browsers parse unknown tags as `HTMLUnknownElement` and render them, JSX rejects. Required action: scan extracted HTML with `grep -oE '<[a-z]+[ />]' | sort -u`, fix at source then re-extract — don't silently rename in JSX since the typo may be load-bearing for a CSS selector.
- **Regression test for `has_ref` derivation** (`tests/test_pipeline.py::test_check_phase_1_regions_only_does_not_set_has_ref`). Pins the canonical "reference exists" signal to `phase_1.checks[0]` (static/ref screenshots), so a future refactor can't silently re-introduce the `any(c.passed for c in phase_1.checks)` form that let `regions.json`-only setups satisfy the gate.

### Fixed

- **`pipeline.py` `has_ref` derivation no longer over-permits Phase 2.** `run_status()` was computing `has_ref = any(c.passed for c in phase_1.checks)` — but `phase_1.checks` includes `scroll-video/`, `transitions/`, and `regions.json` alongside `static/ref/`. Any one of the supplementary checks would let `has_ref = True` and Phase 2 would not be skipped, even with zero reference screenshots. Now uses `phase_1.checks[0].passed` (the canonical static/ref signal that `check_phase_1` itself uses to decide `next_step`).
- **`generation-pitfalls.md` cross-ref to "Conditional branches" pointed to wrong file.** The conditional-animation-branches section lives in `splash-extraction.md` (line 166: "## Conditional animation branches (CRITICAL)"), not in `animation-detection.md`. The wrong pointer would have wasted a `Grep` round-trip for any agent following it.
- **`gate.py:check_file()` now handles `OSError` from `Path.stat()`.** Between the `path.exists()` check and the `path.stat().st_size` call, the file can be deleted, become inaccessible (permission change), or hit any other `OSError`. Previously this would crash the gate with an unhandled exception; now returns a graceful FAIL with the OS error attached.
- **`dag.py:check_staleness()` now handles `OSError` on both `parent_path.stat()` and `child_path.stat()`.** Same TOCTOU window — file existence verified, then `.stat()` called separately. Now skips the comparison if `.stat()` fails instead of crashing the staleness scan.
- **`hooks/section_gate.py` catches `OSError` (not just `FileNotFoundError`) on `marker.stat()`.** `PermissionError` and other `OSError` subclasses on the WIP marker would have raised through the `Stop` hook and aborted the run without a usable error.
- **`hooks/_common.py` git subprocess now has `timeout=10`.** The `git rev-parse --show-toplevel` call in `_find_project_root()` had no timeout — a hung git operation (network filesystem stall, lock contention) would have blocked every `PreToolUse`/`PostToolUse`/`Stop` hook indefinitely. Catches `subprocess.TimeoutExpired` alongside the existing `FileNotFoundError`.
- **`splash-extraction.md` retitled and re-classified as a sub-protocol.** Title was `# Splash / Intro Animation Extraction — Step 2.6` and SKILL.md's reference table listed it under Step 2.6, but the doc has always documented itself as called from later steps (preloader-detection-in-bundle and Tier 1 AE diff in the first 1–3s) — Step 2.6 itself produces `animation-init-styles.json` / `state-coupling.json` and Step 2.6-pre produces `dom-state-diff.json`, neither of which lives in `splash-extraction.md`. The doc is structurally a cross-cutting sub-protocol (same shape as `skip-zones.md`, `no-judgment.md`, `diagnosis.md`, `dynamic-content-protocol.md`), so its title now drops the step suffix and SKILL.md's reference table marks it `—` with a "called from Steps 5c-a / 6 Phase A" note. The doc body's "When to read" entries are also retagged from `Step 5c` to `Step 5c-a` (matching the v0.4.3 5c-a / 5c-b sub-step split that this doc had drifted away from). No artifact, gate, hook, or pipeline behavior changes — purely a documentation reclassification that aligns the doc with the convention already used by other cross-cutting sub-protocol docs.
- **Nine stale `5c` / `5c–5d` step labels corrected to `5c-a` / `5c-a–5d`** across `bundle-analysis.md:182` ("Detection (here, Step 5c)" — self-contradicted the file's own header which already said "Step 5c-a"), `js-animation-extraction.md:164` (custom-scroll definition cross-ref), `interaction-detection.md:5,460` ("After this step" pointer + hover-timing gate cross-ref), `dom-extraction.md:580` (splash-detection gate description), `component-generation.md:11` (custom-scroll input description), `SKILL.md:145` (gate-example comment `# after 5c`), and `skip-zones.md:36,44` (Zone 1 header + Bundle completeness row). v0.4.3 split Step 5c into 5c-a (bundle-analysis.md, download + grep) and 5c-b (bundle-verification.md, numerical comparison) and updated CLAUDE.md to make 5c-a/5c-b canonical, but nine body-doc references kept the pre-split label. An agent reading "(Step 5c)" mid-doc could not run `python -m ui_clone.gate ... 5c` (no such step) and might think they were in the wrong place.
- **`diagnosis.md` and `SKILL.md` root-cause range corrected from A–H to A–I.** v0.4.3 added Root Cause I (Tailwind v3/v4 Transform Conflict) but the count in `diagnosis.md` line 3 ("8 root causes (A–H)") and the SKILL.md table descriptions (lines 173, 246: "Root Cause A–G") were not updated. Future agents grepping SKILL.md for diagnosis scope would have missed both H (Stray Absolute Positioning, the "footer disappeared" bug class) and I — exactly the two newest causes. Updated to "9 root causes (A–I)" / "Root Cause A–I" across the three call-sites.

### Compatibility

- Doc additions are purely additive. Cross-ref fix is a documentation-only correction.
- Python fixes preserve all existing return types and exception contracts; the `has_ref` change tightens behavior in the direction the local check_phase_1 already documented but the run_status codepath had drifted from. No public API or artifact path changes.

## [0.4.3] - 2026-05-04

Field-iteration release. New diagnostic Root Cause (I — Tailwind v3/v4 transform conflict), inner-scroll-container detection for Lenis/locomotive-style sites, transition-detection exclude-selector support, splash anti-pattern, decision table for the visual-debug diff family, step-numbering anchor split (5c → 5c-a/5c-b), and Python single-source-of-truth fixes for pipeline gate enumeration.

### Added

- **Root Cause I: Tailwind v3/v4 Transform Conflict** (`diagnosis.md`). Catches the "double-translated / double-rotated / double-scaled element" bug class that fires when the host app and the cloned project use different Tailwind majors. v3 emits a composed `transform:`; v4 emits individual `translate:` / `rotate:` / `scale:` properties on the same utility class. Both rules apply simultaneously, compounding the effect. Includes the v4-minifier gotcha (overriding the resolved property gets collapsed; override CSS variables instead) and the SVG `transform-box` view-box vs bounding-box quirk.
- **`tailwindMajor` site-detection probe** (`site-detection.md`). Probes `translate-x-1` on the live page to determine the Tailwind major (3 or 4). When it differs from the host app's major, `site-detection.md` directs the agent to pre-emptively add the scoped `[data-project="<name>"] :is(...) { translate|rotate|scale: none !important }` block at scaffolding time — cheaper than chasing visual regressions one-by-one later.
- **Inner scroll-container detection** in `batch-scroll.sh`, `section-compare.sh`, and documented in `verification.md`. Lenis / locomotive-scroll / `body { overflow: hidden }` sites move the document scrollbar to an inner wrapper, so `window.scrollTo` silently no-ops and every `<n>pct.png` looks identical. The detection finds the largest scrollable element on the page; subsequent scroll commands target it via `wrapper.scrollTop = Y; wrapper.dispatchEvent(new Event('scroll'))`. The synthetic scroll event is required so Lenis/IntersectionObserver listeners re-evaluate.
- **`EXCLUDE_SELECTORS` env var** in `transition-compare.sh`. Default skips Finsweet Cookie Consent (`.fs-cc_*`), `[id*=cookie]`, `[class*=cookie-banner]`, `[class*=consent]` — third-party SDK overlays the clone never replicates, which previously polluted `ref-elements.json` with elements that have no impl counterpart.
- **Post-splash reveal-all anti-pattern** (`splash-extraction.md`). Documents the failure mode where the splash-finish handler unconditionally adds `.is-visible` to *every* reveal element on the page (including ones far below the viewport), so subsequent scroll-triggered reveals never animate in. Fix gates the bulk reveal by viewport visibility — only reveal elements whose `getBoundingClientRect().top < window.innerHeight` and let the IntersectionObserver pick up the rest.
- **"Pick the right diff tool" decision table** (`visual-debug/SKILL.md`). Five computed-style/geometry diff tools (`computed-diff`, `auto-diagnose`, `tree-diff`, `layout-tree-diff`, `hover-tree-diff`, `keyframes-diff`) now indexed by what question each answers, with cost classification and escalation order. Prevents running all five by default.

### Improved

- **Identity-matrix transform normalization** in `transition-compare.sh`. `matrix(1, 0, 0, 1, 0, 0)` is the identity transform — semantically equivalent to `none` — but they string-compare unequal. Normalization eliminates a noise class where ref reports `none` and impl reports `matrix(1,0,0,1,0,0)` (or vice versa) for elements that have no transform applied.
- **Step-numbering anchor split** across `SKILL.md`, `CLAUDE.md`, and 15 sub-docs. `Step 5c` is now `5c-a` (download + grep — `bundle-analysis.md`) and `5c-b` (numerical comparison — `bundle-verification.md`). The Step 7-related sub-docs (`generation-pitfalls.md`, `style-audit.md`, `post-gen-verification.md`, `transition-implementation.md`) and the T-prefix transition sub-docs (`measurement.md` → `T-1`, `element-capture.md` → `T0`, `css-extraction.md` → `T2a`, `js-animation-extraction.md` → `T2b`, `canvas-webgl-extraction.md` → `T2c`) have title formats that match SKILL.md anchors verbatim. ui-capture sub-docs renamed from `# ui-capture — <name>` to `# <name> — Phase X`.
- **CLAUDE.md gate→artifact map expanded** to list every artifact each gate checks (matching `ui_clone/gate.py:30-36` dispatch keys), with explicit Phase 0A note that `canvas-webgl-detection.json` is *advisory*, not gated — it routes the agent to `canvas-webgl-extraction.md` but no `gate_canvas_*` enforces it.
- **`pipeline.py` no longer hardcodes total gate count.** Both the progress header (`Progress : N/7 gates completed`) and the JSON `total_steps` field now derive from `len(state.GATE_ORDER)`. Previously `7` was duplicated in two places, so adding/removing a gate would silently mis-display progress until the literals were also updated.
- **`gate.py` import-time cross-validator for `state.GATE_ORDER`.** The existing validator checked `VALID_GATES` ↔ `Gate._gate_keys()`; new check additionally asserts `set(state.GATE_ORDER) == Gate._gate_keys()`. Drift between gate dispatch and pipeline-state ordering now fails fast at import instead of silently mis-reporting progress.
- **`review.sh` step-anchor checks tightened.** `bundle-analysis.md` is now checked for `"Step 5c-a"` (was loose substring `"Step 5c"`) and a new check enforces `bundle-verification.md` says `"Step 5c-b"`. Locks the new sub-step anchors against silent regressions.

### Security

- **`section-compare.sh` shell-injection consistency.** Detected scroll-container selectors flow into Python f-strings used to build `agent-browser eval` commands. Selectors are now validated against a strict allow-list (`^[a-z][a-z0-9]*(#[a-zA-Z][a-zA-Z0-9_-]*)?(\.[a-zA-Z][a-zA-Z0-9_-]*)?$` or `__document__`); anything else falls back to `__document__`. Matches the v0.4.2 hardening pattern applied to `transition-compare.sh`.
- **`transition-compare.sh` `EXCLUDE_SELECTORS` JSON-encoded.** The bash variable is now JSON-encoded via `python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))'` before substitution into the JS body, so a future selector containing `"`, `\`, or newline embeds as a valid JS string literal instead of breaking out of it. Default value (`[class*=fs-cc], [id*=cookie], …`) was already safe; this hardens the user-override path.

### Compatibility

- Sub-doc title format changes are documentation-only — no API or artifact path changes. Gates, hooks, and scripts continue to read the same JSON files.
- Inner scroll-container detection is opt-in by site shape: when `document.documentElement` is the scroller (the common case), behavior is identical to v0.4.2.

## [0.4.2] - 2026-05-03

Field-iteration release. New diagnostic scripts (tree-diff family, stray-absolute, video-transition), `section-compare.sh` accuracy improvements, security hardening of `transition-compare.sh`, gate ordering bugfix, hook performance improvement, and a new diagnostic Root Cause (H — Stray Absolute Positioning).

### Added

- **Root Cause H: Stray Absolute Positioning** (`diagnosis.md`) — catches the "footer disappeared" bug class where `position: absolute` elements have no positioned ancestor and resolve their offsets against `<body>`. Often manifests only on shorter viewports.
- **`stray-absolute-check.sh`** (`skills/visual-debug/scripts/`) — single-URL detector for Root Cause H. No ref needed. Now the first thing run in `visual-debug` Step 0 (Structural).
- **`tree-diff.sh`** — exhaustive per-element computed-style diff. Walks every visible impl element ≥ MIN_SIZE px, pairs with ref via `elementFromPoint`, runs computed-style diff per pair. Catches mismatches AE misses (wrong font that renders identically, same-box different-style overrides).
- **`layout-tree-diff.sh`** — geometry diff via signature-based pairing (text + tag + class hash + size class). Reports top/left/w/h deltas regardless of where elements moved. Catches "right element, wrong position" bugs.
- **`hover-tree-diff.sh`** — per-element hover/transition diff. Captures idle → CDP `:hover` → settled style for each pair. Diffs timing (property/duration/easing/delay) + idle→hover delta. Catches missing hover rules, wrong easing, mismatched deltas. Uses CDP-level `:hover` because synthetic events do not fire `:hover`.
- **`keyframes-diff.sh`** — `@keyframes` declaration diff. Extracts all keyframe rules from both pages and reports keyframes only on one side or same-name rules with different steps. Catches missing entrance animations and wrong timing curves baked into keyframes.
- **`video-transition-compare.sh`** (`scripts/`) — video-based transition comparison. Records the same interaction on orig + impl, extracts frames at 60fps, runs SSIM batch diff. Replaces the deleted `scripts/transition-compare.sh` for video flows; the in-skill `skills/visual-debug/scripts/transition-compare.sh` (idle/hover style + timing) remains.

### Improved

- **`section-compare.sh` accuracy** (field-iteration findings, ordrhealth clone session). Existing thresholds and gate semantics preserved; new behavior reduces false-fails and false-passes:
  - **Auto-cleanup of stale section outputs.** Each run deletes prior PNGs in `sections/{ref,impl,diff}/` before capturing. Previously, deleted/renamed sections left orphan PNGs (e.g. `container.png`, `impl-section-5.png`) that the AE loop's glob picked up as ghost sections.
  - **STRUCTURAL_WRAPPER classification.** Ref sections with empty fingerprint and `childCount <= 1` (sticky-image holders, layout-only wrappers) are flagged `wrapper: true` in `matches.json` and skipped in the AE loop with `⏭️ SKIP (structural wrapper)`.
  - **CHILD_COUNT_MISMATCH severity downgrade on strong fingerprint match.** When matched fingerprint similarity ≥ 0.85, child-count differences drop from `major` to `minor` — visible content matches, child-count divergence is almost always harmless DOM nesting variation.
  - **AE normalization by pixel area (`AE/Mpx` column).** Severity tiers operate on AE-per-megapixel, so a 1200px-tall section isn't unfairly penalized vs a 600px-tall one with identical defect density. `result.txt` shows both `AE` (raw) and `AE/Mpx` (normalized).
- **`visual-debug` Step 0 restructured** — renamed `computed-diff` → `Structural`. Now runs `stray-absolute-check.sh` (per viewport) before the existing `computed-diff.sh` sweep. Workflow steps in both Full-page and Section-level modes updated accordingly.
- **`devtools_errors.py` performance.** PostToolUse(Bash) error collection folded inject + collect into a single idempotent snippet. Halves agent-browser round-trips per check.
- **`__init__.py` version drift fixed.** `ui_clone/__init__.py` was stuck at `0.4.0` even on v0.4.1 (release commit missed it). Now correctly bumped along with `plugin.json` / `marketplace.json` / `pyproject.toml`.
- **`pre-push-security.sh` eval scanner** no longer false-positives on comment lines that mention the word "eval" — added `^[^:]*:[0-9]+:[[:space:]]*#` exclusion to the pipeline.
- **`review.sh` shell syntax gate.** New section runs `bash -n` over every `scripts/**/*.sh` and `skills/**/*.sh`. Catches typos in the new tree-diff family before push, since shell scripts are otherwise uncovered by `pytest`.
- **`devtools_errors.py` timeout** raised from 3s to 5s. Single-eval round-trip is fast enough that the previous over-aggressive cap risked false-empty error reports under transient browser slowness.

### Security

- **`transition-compare.sh` shell-injection hardening.** Selectors were previously interpolated into shell via Python f-strings. A malicious or unusual selector value could break out of the surrounding `agent-browser eval "..."` literal. Selectors are now JSON-encoded as JS string literals and `agent-browser` is invoked via `subprocess.run([...], shell=False)`. Filenames derived from selectors are also sanitized via a single `[A-Za-z0-9._-]` regex (capped at 30 chars) instead of ad-hoc string `.replace()` chains.

### Fixed

- **`gate.py`: `transition-coverage.json` no longer false-fails the extraction gate.** The artifact is produced at Step 6d, but the previous extraction gate checked it before 6d ran. Moved to `gate_pre_generate` only (where it is correctly produced before the gate fires).
- **`gate.py` empty-array detection** uses proper `json.loads(...) == []` instead of string-comparing `"[]"`/`"[ ]"` — handles whitespace, newlines, and decoder errors safely.

### Compatibility

- `section-compare.sh` `result.txt` adds an `AE/Mpx` column. `gate_section_compare` only inspects emoji markers (`❌`, `⚠️ MISSING impl`), not column count — unaffected.
- New `⏭️` SKIP rows are not counted as fail or missing by the gate.

### Docs

- `diagnosis.md` decision tree updated for 8 root causes (A–H). Added Root Cause H + cross-references to `stray-absolute-check.sh`.
- `responsive-detection.md`, `transition-implementation.md`, `transition-spec-rules.md`, `webflow-ix2.md`, `bundle-verification.md`, `patterns.md`, `post-gen-verification.md`, `generation-pitfalls.md`, `measurement.md` — incremental clarifications from field-iteration sessions.
- `visual-debug/SKILL.md` script catalog now lists all four tree-diff scripts.

## [0.4.1] - 2026-05-01

Test coverage hardening — 18 new tests covering previously untested hook integration paths and pipeline extraction phase.

### Added

- **`TestPostVerifyVerificationNotRun`** (2 tests) — post_verify Check 1: warns when verification has not been run (no diffs/health file)
- **`TestPostVerifyBatchCompareFailures`** (2 tests) — post_verify Check 2: warns when batch-compare-result.txt contains failures
- **`TestPreGenerate::test_wip_marker_gate_passes_touches_marker_and_prints_stop_gate`** — pre_generate gate-passes path: verifies marker touch and stop gate activation message
- **`TestCheckPhase2`** (11 tests) — pipeline.py `check_phase_2` method: all extraction artifact checks, missing artifact hints, staleness warning, JS chunk count advisory, responsive sizing
- **`TestDevtoolsMainOutput`** (2 tests) — devtools_errors main() output formatting: error lines with fix hints, >10 error truncation notice
- **`_populate_pre_generate_artifacts`** helper — reusable fixture for tests needing a fully populated pre-generate gate

### Improved

- Test count: 201 → 219 (+18)
- Overall coverage: 74% → 82%
- `pipeline.py` coverage: 70% → 90%
- `devtools_errors.py` coverage: 55% → 91%

## [0.4.0] - 2026-05-01

Major refactoring — package rename, pipeline Python migration, hook consolidation, code quality hardening, content accuracy fixes, CI, and developer tooling.

### Breaking Changes

- **Package renamed:** `ui_skills/` → `ui_clone/` (Python package)
- **Plugin renamed:** `ui-skills` → `ui-clone-skills`
- **Owner renamed:** `dididy` → `voidmatcha`
- All `python -m ui_skills.*` commands → `python -m ui_clone.*`

### Pipeline Migration (`ui_clone/pipeline.py`)

`run-pipeline.sh` (388 lines of bash) replaced by `ui_clone/pipeline.py`. Reuses existing `Gate`, `PipelineState`, `find_project_root()`, and `check_staleness()`. The bash script is now a 6-line shim.

```bash
python -m ui_clone.pipeline <url> <component> <session> status [--json]
```

### Hook Consolidation

4 individual bash shim files (`ui-re-pre-generate-check.sh`, `ui-re-post-verify-check.sh`, `ui-re-devtools-check.sh`, `ui-re-section-compare-gate.sh`) replaced by a single universal `hooks/shim.sh`.

### Fixes

- **Gate timing:** `external-sdks.json` moved from `gate_bundle` to `gate_spec` — file is produced at Step 5d, not 5c
- **Step numbering:** `bundle-analysis.md` title corrected from "Step 6" to "Step 5c"
- **interaction-detection.md:** "After this step" now correctly points to Step 5b → 5c (was Step 6)
- **agent-browser npm name:** `@anthropic-ai/agent-browser` → `agent-browser` in `pipeline.py` and `ui-capture/SKILL.md`
- **agent-browser GitHub:** `github.com/anthropics/agent-browser` → `github.com/vercel-labs/agent-browser` in README
- **rtk GitHub:** added correct link `github.com/rtk-ai/rtk`
- **README numbers:** sub-doc count 32 → 37, token count ~6.3K → ~5.9K
- **transition-compare.sh:** FPS default changed from 10 to 60 to match verification.md requirement
- **comparison-fix.md:** `style-audit.md` path corrected to `../ui-reverse-engineering/style-audit.md`
- **visual-debug SKILL.md:** hardcoded local path replaced with `$SCRIPTS_DIR`
- **shim.sh:** added `uv` missing error message (was silent fail)

### Removed

- `scripts/validate-gate.sh` — use `python -m ui_clone.gate` directly
- 4 individual hook shim files
- `waapi-scrubbing.md` — orphaned doc referencing 2 missing files. WAAPI measurement covered by `measurement.md`
- `same.energy` site-specific modal dismiss code from `transition-compare.sh`

### Added

- **CLAUDE.md** — development guide with naming rules, step numbering, gate-artifact mapping, language rules, review checklist
- **scripts/review.sh** — automated review (16 checks: tests, security, step numbering, stale refs, gate timing, README accuracy, language)
- **`.github/workflows/ci.yml`** — CI with pytest, security gate, Socket supply chain scan, Snyk dependency scan
- **visual-debug/evals/evals.json** — 15 evals for visual-debug skill (was missing)
- SKILL.md metadata blocks (`filePattern`/`bashPattern`) for `ui-reverse-engineering` and `ui-capture`
- SKILL.md Reference files table expanded: 14 previously undocumented sub-docs added
- Token management section in README (built-in strategies + rtk integration)

### Improved

- Section name detection in 3 scripts expanded from 6 → 23 keywords
- `extract-assets.sh`: video poster frame extraction generalized (was hero-only)
- `claude-post-push.sh`: runs `review.sh --quiet` after successful push

### Code Quality

- **mypy:** `disallow_untyped_defs = true`, `warn_return_any = true` — all type errors resolved
- **gate.py:** `check_file()` and `check_dir()` accept optional `fix` parameter for actionable error messages
- **metrics.py:** Enhanced docstrings for `_ssim_at()` (SSIM algorithm explanation, parameter docs)
- **dag.py:** Enhanced module docstring documenting edge direction convention

### Tests

- New `tests/test_pipeline.py` (14 tests) — dependency checks, JSON loading, app dir discovery, pipeline state handling, DAG coverage validation
- Updated `tests/test_integration.py` — removed `validate-gate.sh` references, added pipeline CLI test

### .gitignore

Added: `__pycache__/`, `*.pyc`, `.venv/`, `*.egg-info/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`

---



---

## Archived (older minors)

- [v0.3.x](CHANGELOG_archive/v0.3.md)
- [v0.2.x](CHANGELOG_archive/v0.2.md)
- [v0.1.x](CHANGELOG_archive/v0.1.md)
- [v0.0.x](CHANGELOG_archive/v0.0.md)
