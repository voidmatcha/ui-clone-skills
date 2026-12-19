from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

from ui_clone.shell import _bash_major, bash_bin

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "extract" / "extract-asset-metadata.sh"

# extract-asset-metadata.sh (like every script the pipeline dispatches) is run
# through ui_clone.shell.bash_bin() — a bash >= 4 binary — in production. macOS
# ships bash 3.2 as the bare `bash`, whose parser chokes on the script's nested
# command-substitution + quoted heredoc. Invoke the SAME bash production uses so
# this local test mirrors GitHub Actions (ubuntu bash 5) instead of diverging on
# a stale interpreter.
_BASH = bash_bin()


class _CssHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        body = b":root { --brand-green: #00c73c; }\n.hero { color: var(--brand-green); }\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/css")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def _server_base_url(
    handler: type[BaseHTTPRequestHandler] = _CssHandler,
) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    return server, f"http://{str(host)}:{port}"


def _write_fake_agent_browser(
    bin_dir: Path, base_url: str = "https://example.com", *,
    browser_capture: dict[str, object] | None = None,
    additional_css_sources: list[dict[str, object]] | None = None,
) -> None:
    payload = {
        "schemaVersion": 1,
        "head": {
            "schemaVersion": 1,
            "url": f"{base_url}/",
            "title": "Example",
            "viewport": "width=device-width, initial-scale=1",
            "favicon": f"{base_url}/favicon.ico",
            "stylesheets": [f"{base_url}/assets/app.css?v=1"],
            "cssSources": [
                {
                    "type": "inline",
                    "text": ":root { --primary-2: #f1e500; --brand-green: red; }",
                },
                {
                    "type": "link", "url": f"{base_url}/assets/app.css?v=1",
                    "location": "body", "media": "screen", "rel": "stylesheet",
                    "browserCapture": browser_capture,
                },
                *(additional_css_sources or []),
            ],
        },
        "visibleImages": [
            {
                "type": "image",
                "src": f"{base_url}/hero.png",
                "element": "img.hero",
                "top": 12,
                "left": 34,
                "width": 640,
                "height": 320,
            }
        ],
        "fonts": {
            "schemaVersion": 1,
            "faces": [
                {
                    "family": "Example Sans",
                    "weight": "400",
                    "style": "normal",
                    "urls": [f"{base_url}/font.woff2"],
                }
            ],
            "loadedFonts": [{"family": "Example Sans", "status": "loaded"}],
            "resourceUrls": [f"{base_url}/font.woff2"],
        },
    }
    fake = bin_dir / "agent-browser"
    fake.write_text(
        "#!/usr/bin/env python3\n"
        "import json\n"
        f"print(json.dumps({payload!r}))\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)


def _write_fake_agent_browser_private_css(bin_dir: Path) -> None:
    payload = {
        "schemaVersion": 1,
        "head": {
            "schemaVersion": 1,
            "url": "https://example.com/",
            "title": "Example",
            "viewport": "width=device-width, initial-scale=1",
            "favicon": "",
            "stylesheets": ["https://169.254.169.254/latest/meta-data.css"],
        },
        "visibleImages": [],
        "fonts": {"schemaVersion": 1, "faces": [], "loadedFonts": [], "resourceUrls": []},
    }
    fake = bin_dir / "agent-browser"
    fake.write_text(
        "#!/usr/bin/env python3\n"
        "import json\n"
        f"print(json.dumps({payload!r}))\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)


def _write_fake_curl(bin_dir: Path) -> None:
    fake = bin_dir / "curl"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "out=''\n"
        "while [ $# -gt 0 ]; do\n"
        "  if [ \"$1\" = '-o' ]; then out=\"$2\"; shift 2; continue; fi\n"
        "  shift\n"
        "done\n"
        "mkdir -p \"$(dirname \"$out\")\"\n"
        "printf ':root { --brand-green: #00c73c; }\\n.hero { color: var(--brand-green); }\\n' > \"$out\"\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)


def test_extract_asset_metadata_writes_canonical_step_2_5_artifacts(tmp_path: Path) -> None:
    """Step 2.5 script writes the asset artifacts required by extraction gate."""
    ref = tmp_path / "ref"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    server, base_url = _server_base_url()
    _write_fake_agent_browser(bin_dir, base_url)

    if _bash_major(_BASH) < 4:
        pytest.skip("requires bash >= 4 (none found); production dispatches via bash_bin()")

    env = os.environ.copy()
    env["PYTHON_BIN"] = sys.executable
    env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"

    try:
        proc = subprocess.run(
            [_BASH, str(SCRIPT), "asset-meta", str(ref), f"{base_url}/"],
            capture_output=True,
            text=True,
            env=env,
            cwd=ROOT,
            timeout=10,
        )
    finally:
        server.shutdown()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    summary = json.loads(proc.stdout[proc.stdout.rfind("{\n  \"status\""):])
    assert summary["phase"] == "asset-metadata"

    head = json.loads((ref / "head.json").read_text(encoding="utf-8"))
    assert head["title"] == "Example"
    assert head["cssDownloads"][0]["status"] == "downloaded"
    assert [source["type"] for source in head["cssSources"]] == ["inline", "link"]
    assert head["cssSources"][1]["path"] == head["cssDownloads"][0]["path"]
    assert head["cssSources"][1]["location"] == "body"
    assert head["cssCoverage"]["unavailableAdopted"] == []
    assert head["cssSources"][1]["media"] == "screen"
    assert head["cssSources"][1]["rel"] == "stylesheet"
    assert "--primary-2: #f1e500" in (
        ref / head["cssSources"][0]["path"]
    ).read_text(encoding="utf-8")
    fonts = json.loads((ref / "fonts.json").read_text(encoding="utf-8"))
    assert fonts["faces"][0]["family"] == "Example Sans"
    visible = json.loads((ref / "visible-images.json").read_text(encoding="utf-8"))
    assert visible["images"][0]["src"] == f"{base_url}/hero.png"
    assert "--brand-green: #00c73c" in (ref / "css" / "variables.txt").read_text(
        encoding="utf-8"
    )
    variables = json.loads((ref / "css" / "variables.json").read_text(encoding="utf-8"))
    assert variables["derivedFrom"][:2] == [
        head["cssSources"][0]["path"],
        head["cssSources"][1]["path"],
    ]
    assert "--primary-2: #f1e500" in (ref / "css" / "variables.txt").read_text(
        encoding="utf-8"
    )
    assert "--brand-green: #00c73c" in (ref / "css" / "variables.txt").read_text(
        encoding="utf-8"
    )


def test_extract_asset_metadata_captures_dom_section_owner() -> None:
    script = SCRIPT.read_text(encoding="utf-8")

    assert "ownerSectionId" in script
    assert "ownerSectionClass" in script
    assert "...sectionOwner(img)" in script
    assert "...sectionOwner(el)" in script


def test_extract_asset_metadata_captures_dom_bound_css_and_poster_sources() -> None:
    script = SCRIPT.read_text(encoding="utf-8")

    for asset_type in (
        "bg-image",
        "css-mask-image",
        "video-poster",
        "pseudo-${pseudo.slice(2)}-content",
    ):
        assert asset_type in script
    assert "style.backgroundImage" in script
    assert "style.maskImage" in script
    assert "style.webkitMaskImage" in script
    assert "pseudoStyle.content" in script
    assert "addComputedImages(el, pseudoStyle, rect, pseudo)" in script
    assert "pseudoContent === 'none'" in script
    assert "pseudoContent === 'normal'" in script
    assert "entry.pseudo || ''" in script
    assert "video.poster" in script
    assert "cssProperty" in script
    assert "computedValue" in script
    assert "rect.width < 50" not in script


def test_extract_asset_metadata_keeps_transparent_reveal_assets() -> None:
    """Opacity-zero DOM assets remain candidates, with visibility recorded as evidence."""
    script = SCRIPT.read_text(encoding="utf-8")

    assert "hasLayoutBox(rect)" in script
    assert "currentlyPainted" in script
    assert "visibilityEvidence(img, style)" in script
    assert "checkVisibility({checkOpacity: true, checkVisibilityCSS: true})" in script
    assert "parseFloat(style.opacity || '1') > 0" not in script
    assert "parseFloat(pseudoStyle.opacity || '1') <= 0" not in script


def test_extract_asset_metadata_blocks_private_stylesheet_before_curl(
    tmp_path: Path,
) -> None:
    ref = tmp_path / "ref"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_agent_browser_private_css(bin_dir)
    marker = tmp_path / "curl-called"
    fake_curl = bin_dir / "curl"
    fake_curl.write_text(
        "#!/usr/bin/env bash\n"
        f"touch '{marker}'\n"
        "exit 91\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    if _bash_major(_BASH) < 4:
        pytest.skip("requires bash >= 4 (none found); production dispatches via bash_bin()")

    env = os.environ.copy()
    env["PYTHON_BIN"] = sys.executable
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"

    proc = subprocess.run(
        [_BASH, str(SCRIPT), "asset-meta", str(ref), "https://example.com/"],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        timeout=10,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not marker.exists()
    head = json.loads((ref / "head.json").read_text(encoding="utf-8"))
    assert head["cssDownloads"][0]["status"] == "blocked"
    assert head["cssDownloads"][0]["reason"] == "ssrf-blocked"


@pytest.mark.parametrize("import_source", ["cssom", "download", "unreadable-cssom", "comment-only"])
def test_successful_download_keeps_import_dependencies_incomplete(
    tmp_path: Path, import_source: str,
) -> None:
    css = ".hero { color: green; }"
    if import_source in {"download", "unreadable-cssom"}:
        css = '@import "theme";\n' + css
    elif import_source == "comment-only":
        css = '/* @import "unused"; */\n' + css

    class ImportHandler(_CssHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = css.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/css")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server, base_url = _server_base_url(ImportHandler)
    url = f"{base_url}/assets/app.css?v=1"
    capture: dict[str, object] | None = None
    if import_source == "cssom":
        capture = {"text": '@import "theme";', "baseUrl": url, "hasImports": True}
    elif import_source == "unreadable-cssom":
        capture = {"error": "cssom-unreadable"}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_agent_browser(bin_dir, base_url, browser_capture=capture)
    ref = tmp_path / "ref"
    env = {**os.environ, "PYTHON_BIN": sys.executable, "UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE": "1"}
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    try:
        proc = subprocess.run(
            [_BASH, str(SCRIPT), "metadata", str(ref), base_url],
            capture_output=True, text=True, env=env, cwd=ROOT, timeout=10,
        )
    finally:
        server.shutdown()
        server.server_close()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    summary = json.loads(proc.stdout)
    head = json.loads((ref / "head.json").read_text())
    record = head["cssDownloads"][0]
    assert record["status"] == "downloaded"
    assert (ref / record["path"]).read_text() == css
    assert summary["data"]["cssDownloaded"] == 1
    assert head["cssCoverage"]["normalizedCssom"] == []
    expected_imports = [] if import_source == "comment-only" else [url]
    assert head["cssCoverage"]["unresolvedImportDependencies"] == expected_imports
    assert head["cssCoverage"]["complete"] is (not expected_imports)
    assert summary["data"]["cssCoverage"] == head["cssCoverage"]
    assert bool(summary["defects"]) is bool(expected_imports)


@pytest.mark.parametrize("capture_mode", ["readable", "imports", "unreadable", "oversize", "wrong-base"])
def test_failed_download_uses_bounded_cssom_with_provenance(
    tmp_path: Path, capture_mode: str,
) -> None:
    class ForbiddenHandler(_CssHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_error(403)

    server, base_url = _server_base_url(ForbiddenHandler)
    ref = tmp_path / "ref"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    url = f"{base_url}/assets/app.css?v=1"
    css = '@media (max-width: 600px) { .hero { background: url("../hero.png"); width: 100%; } }\n'
    capture: dict[str, object] = {
        "text": css, "baseUrl": url, "hasImports": capture_mode == "imports",
    }
    if capture_mode == "imports":
        capture["text"] = '@import "theme.css";\n' + css
    elif capture_mode == "unreadable":
        capture = {"error": "cssom-unreadable"}
    elif capture_mode == "oversize":
        capture["text"] = "x" * (2 * 1024 * 1024 + 1)
    elif capture_mode == "wrong-base":
        capture["baseUrl"] = "https://other.test/app.css"
    _write_fake_agent_browser(bin_dir, base_url, browser_capture=capture)
    env = {**os.environ, "PYTHON_BIN": sys.executable, "UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE": "1"}
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    try:
        proc = subprocess.run(
            [_BASH, str(SCRIPT), "metadata", str(ref), base_url],
            capture_output=True, text=True, env=env, cwd=ROOT, timeout=10,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    summary = json.loads(proc.stdout)
    head = json.loads((ref / "head.json").read_text())
    record = head["cssDownloads"][0]
    coverage = head["cssCoverage"]
    assert summary["data"]["cssDownloaded"] == 0
    assert coverage["complete"] is (capture_mode == "readable")
    assert bool(summary["defects"]) is (capture_mode != "readable")
    assert [row["type"] for row in head["cssSources"]] == ["inline", "link"]
    assert "browserCapture" not in head["cssSources"][1]
    if capture_mode in {"readable", "imports"}:
        assert record["status"] == "captured"
        assert record["provenance"] == "browser-cssom"
        assert record["exactSourceBytes"] is False
        assert "403" in record["error"]
        assert (ref / record["path"]).read_text() == capture["text"]
        assert head["cssSources"][1]["baseUrl"] == url
        assert head["cssSources"][1]["status"] == "captured"
        assert coverage["normalizedCssom"] == [url]
        assert coverage["unresolvedImportDependencies"] == ([url] if capture_mode == "imports" else [])
    else:
        assert record["status"] == "failed"
        assert not (ref / record["path"]).exists()
        assert coverage["unavailable"] == [url]


@pytest.mark.parametrize("mode", ["readable", "cross-origin", "unreadable", "oversize"])
def test_browser_cssom_capture_reads_only_accessible_same_origin_rules(mode: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node required to execute browser metadata JavaScript")
    script = SCRIPT.read_text().split("<<'JS'", 1)[1].split("\n", 1)[1].split("\nJS\n", 1)[0]
    # Execute the actual producer without launching a browser or making requests.
    harness = r'''
const mode = process.argv[1];
globalThis.location = new URL('https://example.test/page');
globalThis.performance = {getEntriesByType: () => []};
globalThis.CSSRule = {IMPORT_RULE: 3};
const href = mode === 'cross-origin' ? 'https://other.test/a.css' : 'https://example.test/css/a.css';
const sheet = {href, get cssRules() {
  if (mode === 'unreadable') throw new Error('SecurityError');
  return [{type: 4, cssText: mode === 'oversize' ? 'x'.repeat(2097153) : '@media (width < 600px) { .hero { width: 100%; } }'}];
}};
const link = {tagName: 'LINK', href, sheet, media: 'screen', disabled: false};
const late = {...link, href: 'https://example.test/legal.css', rel: 'stylesheet', sheet: null};
const inline = {tagName: 'STYLE', media: 'print', textContent: '.banner { display: none }'};
const embedded = {...inline, namespaceURI: 'http://www.w3.org/2000/svg'};
globalThis.document = {
  head: {querySelectorAll: () => [link]}, querySelector: () => null,
  body: {contains: node => node !== link},
  querySelectorAll: (selector) => selector.startsWith('link[')
    ? (selector.endsWith(', style') ? [link, inline, embedded, late] : [link, late]) : [],
  styleSheets: [], documentElement: {lang: 'en'}, baseURI: location.href
};
process.stdout.write(eval(process.argv[2]));
'''
    proc = subprocess.run([node, "-e", harness, mode, script], text=True, capture_output=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    sources = json.loads(proc.stdout)["head"]["cssSources"]
    assert [(s["type"], s["location"]) for s in sources] == [
        ("link", "head"), ("inline", "body"), ("link", "body"),
    ]
    assert sources[1]["media"] == "print"
    assert sources[2]["url"].endswith("/legal.css")
    source = sources[0]
    capture = source["browserCapture"]
    if mode == "readable":
        assert "@media" in capture["text"]
        assert capture["baseUrl"] == "https://example.test/css/a.css"
        assert source["media"] == "screen"
    elif mode == "cross-origin":
        assert capture is None
    else:
        assert "text" not in capture
        assert capture["error"] == ("cssom-size-limit" if mode == "oversize" else "cssom-unreadable")


@pytest.mark.parametrize("mode", ["readable", "unreadable", "oversize", "absent"])
def test_browser_adopted_stylesheets_follow_document_sources(mode: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node required to execute browser metadata JavaScript")
    script = SCRIPT.read_text().split("<<'JS'", 1)[1].split("\n", 1)[1].split("\nJS\n", 1)[0]
    # The same CSSOM producer runs against an isolated document, without requests.
    harness = r'''
const mode = process.argv[1];
globalThis.location = new URL('https://example.test/page');
globalThis.performance = {getEntriesByType: () => []};
globalThis.CSSRule = {IMPORT_RULE: 3};
const inline = {tagName: 'STYLE', textContent: '.head { color: red; }', media: ''};
const link = {tagName: 'LINK', href: 'https://example.test/body.css', rel: 'stylesheet',
  media: 'screen', disabled: false, sheet: null};
const first = {href: null, media: {mediaText: 'print'}, disabled: true,
  cssRules: [{type: 1, cssText: '.first { content: "한글"; }'}]};
const second = {href: null, media: {mediaText: 'screen'}, disabled: false,
  get cssRules() {
    if (mode === 'unreadable') throw new Error('SecurityError');
    return [{type: 1, cssText: mode === 'oversize' ? 'é'.repeat(1048576) : '.second { color: blue; }'}];
  }};
globalThis.window = {scrollX: 0, scrollY: 0};
const host = {
  tagName: 'DIV', className: 'desktop',
  shadowRoot: {childElementCount: 4, styleSheets: [{}], adoptedStyleSheets: [first, second],
    querySelectorAll: () => {
      if (mode === 'unreadable') throw Error('missing');
      const box = (tagName, position, width) => ({
        tagName, position, textContent: 'private content', shadowRoot: tagName === 'SECTION' ? {} : null,
        matches: () => tagName === 'BUTTON',
        getBoundingClientRect: () => ({left: 24, top: 635.625, width, height: 240.375})
      });
      const nodes = [box('SECTION', 'fixed', 526), box('BUTTON', 'static', 120),
                     box('BUTTON', 'static', 0), box('DIV', 'relative', 11)];
      if (mode === 'oversize') nodes.push(...Array(2050).fill(nodes[3]));
      if (mode === 'absent') nodes.push(...Array(70).fill(nodes[1]));
      return nodes;
    }},

  getBoundingClientRect: () => ({width: 0, height: 0, left: 0, top: 0})
};
globalThis.document = {
  head: {querySelectorAll: () => [inline]}, querySelector: () => null,
  body: {contains: node => node === link},
  querySelectorAll: selector => selector === '*' ? [host] : selector.startsWith('link[')
    ? (selector.endsWith(', style') ? [inline, link] : [link]) : [],
  styleSheets: [], documentElement: {lang: 'en'},
  baseURI: 'https://example.test/nested/base/'
};
globalThis.getComputedStyle = el => ({position: el.position, opacity: '1', visibility: 'visible'});
if (mode !== 'absent') document.adoptedStyleSheets = [first, second];
process.stdout.write(eval(process.argv[2]));
'''
    proc = subprocess.run([node, "-e", harness, mode, script], text=True, capture_output=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    head = json.loads(proc.stdout)["head"]
    shadow = head["shadowCoverage"]
    assert shadow["count"] == 1 and not shadow["truncated"]
    assert shadow["hosts"] == [{
        "index": 0, "host": "div.desktop", "top": 0, "left": 0, "width": 0, "height": 0,
        "childElements": 4, "sheets": 1, "adopted": 2,
    }]
    hints = shadow["layout"]
    assert "private content" not in json.dumps(hints)
    assert hints["truncated"] is (mode in ("oversize", "absent"))
    assert hints["unavailable"] == int(mode == "unreadable")
    if mode != "unreadable":
        assert hints["scanned"] == {"oversize": 2048, "absent": 66, "readable": 4}[mode]
        assert hints["nestedHosts"] == 1
        assert len(hints["boxes"]) == (64 if mode == "absent" else 2)
        panel, button = hints["boxes"][:2]
        assert panel["viewportRect"] == dict(x=24, y=635.625, width=526, height=240.375)
        assert panel["hostIndex"] == 0 and panel["position"] == "fixed"
        assert button["control"] and button["tag"] == "button"
    else:
        assert not hints["boxes"]
    sources = head["cssSources"]
    assert [(s["type"], s["location"]) for s in sources[:2]] == [
        ("inline", "head"), ("link", "body"),
    ]
    assert head["stylesheets"] == ["https://example.test/body.css"]
    assert sources[0]["text"] == ".head { color: red; }"
    if mode == "absent":
        assert len(sources) == 2
        return
    assert len(sources) == 4
    first, second = sources[2:]
    expected_first = {
        "type": "inline", "location": "adopted",
        "baseUrl": "https://example.test/nested/base/", "media": "print",
        "disabled": True, "provenance": "browser-cssom", "exactSourceBytes": False,
        "text": '.first { content: "한글"; }\n',
    }
    assert {key: first[key] for key in expected_first} == expected_first
    assert second["type"] == "inline"
    assert second["location"] == "adopted"
    assert second["baseUrl"] == "https://example.test/nested/base/"
    assert second["media"] == "screen"
    assert second["disabled"] is False
    assert second["provenance"] == "browser-cssom"
    assert second["exactSourceBytes"] is False
    if mode == "readable":
        assert second["text"] == ".second { color: blue; }\n"
        assert "error" not in second
    else:
        assert "text" not in second
        assert second["error"] == (
            "cssom-size-limit" if mode == "oversize" else "cssom-unreadable"
        )


@pytest.mark.parametrize("error", [None, "cssom-unreadable", "cssom-size-limit"])
def test_adopted_css_artifacts_preserve_cascade_metadata_and_fail_closed(
    tmp_path: Path, error: str | None,
) -> None:
    ref = tmp_path / "ref"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    css = '.banner { content: "한글"; background: url("../banner.png"); }\n'
    metadata: dict[str, object] = {
        "type": "inline", "location": "adopted",
        "baseUrl": "https://example.com/nested/base/", "media": "print",
        "disabled": True, "provenance": "browser-cssom", "exactSourceBytes": False,
    }
    last = {**metadata, "media": "screen", "disabled": False}
    if error:
        last["error"] = error
        (ref / "css").mkdir(parents=True)
        (ref / "css" / "older.css").write_text(":root { --obsolete: red; }")
    else:
        last["text"] = ".last { color: green; }\n"
    server, base_url = _server_base_url()
    _write_fake_agent_browser(
        bin_dir, base_url, additional_css_sources=[
            {"type": "inline", "location": "body", "text": ""},
            {**metadata, "text": css}, last,
        ],
    )
    env = {**os.environ, "PYTHON_BIN": sys.executable, "UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE": "1"}
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    try:
        proc = subprocess.run(
            [_BASH, str(SCRIPT), "metadata", str(ref), base_url],
            capture_output=True, text=True, env=env, cwd=ROOT, timeout=10,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    summary = json.loads(proc.stdout)
    head = json.loads((ref / "head.json").read_text())
    sources = head["cssSources"]
    assert [(s["type"], s.get("location", "head")) for s in sources[:3]] == [
        ("inline", "head"), ("link", "body"), ("inline", "adopted"),
    ]
    first = sources[2]
    assert "text" not in first
    assert {key: first[key] for key in metadata} == metadata
    assert (ref / first["path"]).read_text() == css
    coverage = head["cssCoverage"]
    assert coverage["complete"] is (error is None)
    # The skipped empty DOM style still counts in the original source index.
    assert coverage["unavailableAdopted"] == ([{"index": 5, "error": error}] if error else [])
    assert summary["data"]["cssCoverage"] == coverage
    assert bool(summary["defects"]) is bool(error)
    if error:
        assert summary["defects"][0]["unavailableAdopted"] == coverage["unavailableAdopted"]
        assert (ref / "css" / "older.css").exists()
        assert "--obsolete" not in (ref / "css" / "variables.txt").read_text()
    if not error:
        assert len(sources) == 4
        final = sources[3]
        assert "text" not in final
        assert {key: final[key] for key in metadata} == {
            **metadata, "media": "screen", "disabled": False,
        }
        assert (ref / final["path"]).read_text() == last["text"]
    # An unavailable adopted sheet must not acquire a fabricated CSS artifact.
    assert len(list((ref / "css").glob("inline-*.css"))) == (2 if error else 3)
