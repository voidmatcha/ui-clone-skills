<a id="faq"></a>

# UI Clone Skills FAQ

`ui-clone-skills` provides three Agent Skills for inspecting a live website,
rebuilding it in React + Tailwind, and comparing its appearance and motion.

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

Outside a checkout run the same commands with `npx ui-clone-cli`. See the
[CLI contract](../docs/agent-cli.md#pick-the-smallest-useful-measurement)
for arguments, output paths, and completion requirements.

### Can I install it with skills.sh?

Yes. `npx skills add voidmatcha/ui-clone-skills` copies the skills. They fetch
the matching measuring tool with `npx` when a task needs it. It needs Chrome
and system programs such as `uv`, `ffmpeg` and ImageMagick.
`npx ui-clone-cli doctor` names the missing programs. The
[full installer](install.md) sets up everything at once and also registers the
completion hooks, which a skills-only copy does not have.

### Can I use a video without access to the original page?

For one-axis motion, [track a patch in a local recording](../docs/compare-website-animations.md#can-i-estimate-easing-from-a-screen-recording-alone).
The report gives displacement over time, tracking gaps and an approximate
CSS curve when the evidence supports one. With a matching browser trace,
you can also compare the measured paths. Video alone cannot recover a site's
CSS, JavaScript, DOM or off-screen interaction states.

### How is this different from v0, Lovable or screenshot-to-code?

Those start from a prompt, a screenshot or a design. This starts from a page that
is already live, so the agent can read its real styles, structure and animations,
then compare the rebuild with it.

Pick by what you have:

| Starting point | Project to explore |
| --- | --- |
| Live URL and an implementation to rebuild or verify | [UI Clone Skills](../README.md) |
| Screenshot, mockup or screen recording | [Screenshot to Code](https://github.com/abi/screenshot-to-code) |
| A Next.js cloning template | [AI Website Cloner Template](https://github.com/JCodesMore/ai-website-cloner-template) |
| Reusable design tokens | [designlang](https://github.com/Manavarya09/design-extract) |
| A chat interface for generating a React app | [Open Lovable](https://github.com/firecrawl/open-lovable) |
| An offline copy of website files | [GoClone](https://github.com/goclone-dev/goclone) |

### Does it work with Webflow / Framer / GSAP-built sites?

Yes. It reads Webflow IX2, GSAP and ScrollTrigger, Framer Motion, Lenis, CSS
keyframes and Web Animations from the running page and its scripts.

Heavily minified code, custom animation engines and WebGL can hide some values.
The report lists what it could not read. See the [motion guide](../docs/motion.md).

### Does it support Next.js and Tailwind v4?

Yes. Ask for Next.js, or move the generated React components into your project.
In Next.js, components that animate must be client components.

Check which Tailwind version the generated project declares before you merge it
into yours. See the [build workflow](../skills/ui-reverse-engineering/SKILL.md#3-build-the-tracks).

### Does it need OpenAI API or anything besides Claude / Codex?

It requires a supported coding agent and local dependencies. The default
workflow requires no separate OpenAI API key or additional model service.
Your agent's account, subscription, and usage charges remain applicable.
Node, Chrome, `agent-browser`, ImageMagick, `dssim`, `ffmpeg`, `uv`, and Python
provide local recording and verification. See [requirements](install.md#requirements).

### Does SSIM 1 mean the whole website is identical?

It means the compared screenshots look the same. Movement between them, and
hover or click states, are checked separately when you ask for them. See the
[motion guide](../docs/motion.md).

### When does it use vision tokens?

Only when the agent needs to look at an image to find a cause. Routine checks
compare pixels, styles and motion on your computer and give the agent a short
result to read.

### Is the output production-ready?

Treat it as a strong starting point. Before you ship, review the code and check
accessibility, performance and the licenses of fonts and images. See
[responsible use](responsible-use.md).

### What happens when extraction fails or the site uses paid fonts / DRM canvas?

The report names what could not be captured, such as a page behind a login, a
bot check, a paid font or protected media, and the rest of the work continues.
Get the access or license you need before you use protected assets. See
[security](security.md) and [responsible use](responsible-use.md).
