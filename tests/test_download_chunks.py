import hashlib
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any, cast

import pytest

from scripts.extract.parse_chunk_urls import parse_urls


def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _json_tail(stdout: str) -> dict[str, Any]:
    marker = '{\n  "status"'
    start = stdout.rfind(marker)
    assert start != -1, stdout
    return cast(dict[str, Any], json.loads(stdout[start:]))


class _ChunkHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        if self.path.startswith("/missing"):
            self.send_error(404)
            return
        body = (
            f"// resource: {self.path}\n"
            + 'gsap.to(".hero", { duration: 1, ease: "power2.out" });\n' * 20
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/javascript")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


def _server_base_url() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ChunkHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{str(host)}:{port}"


def test_download_chunks_uses_numeric_duration_when_date_has_no_milliseconds(
    tmp_path: Path,
) -> None:
    """macOS date prints a literal N for %3N; duration JSON must still work."""
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_date = fake_bin / "date"
    fake_date.write_text(
        "#!/usr/bin/env bash\n"
        "if [ \"${1:-}\" = '+%s%3N' ]; then\n"
        "  printf '17797345763N\\n'\n"
        "  exit 0\n"
        "fi\n"
        "exec /bin/date \"$@\"\n",
        encoding="utf-8",
    )
    fake_date.chmod(0o755)

    root = _project_root()
    ref = tmp_path / "ref"
    server, base_url = _server_base_url()
    env = os.environ.copy()
    env["PYTHON_BIN"] = sys.executable
    env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
    try:
        proc = subprocess.run(
            [
                "bash",
                str(root / "scripts" / "extract" / "download-chunks.sh"),
                str(ref),
                "-",
            ],
            input=f'["{base_url}/static/app.js"]',
            capture_output=True,
            text=True,
            timeout=20,
            cwd=root,
            env=env,
        )
    finally:
        server.shutdown()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = _json_tail(proc.stdout)
    assert payload["status"] == "pass"
    assert isinstance(payload["duration_ms"], int)
    assert payload["duration_ms"] >= 0
    assert (ref / "bundle-analysis.json").is_file()
    assert (ref / "bundle-map.json").is_file()


def test_download_chunks_blocks_link_local_url_before_curl(tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    marker = tmp_path / "curl-called"
    fake_curl = fake_bin / "curl"
    fake_curl.write_text(
        "#!/usr/bin/env bash\n"
        f"touch '{marker}'\n"
        "exit 91\n",
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    root = _project_root()
    ref = tmp_path / "ref"
    env = os.environ.copy()
    env["PYTHON_BIN"] = sys.executable
    env["PATH"] = f"{fake_bin}{os.pathsep}{env['PATH']}"
    proc = subprocess.run(
        [
            "bash",
            str(root / "scripts" / "extract" / "download-chunks.sh"),
            str(ref),
            "-",
        ],
        input='["https://169.254.169.254/static/app.js"]',
        capture_output=True,
        text=True,
        timeout=20,
        cwd=root,
        env=env,
    )

    assert proc.returncode == 2, proc.stdout + proc.stderr
    payload = _json_tail(proc.stdout)
    assert payload["status"] == "error"
    assert payload["errors"] == ["download-failed"]
    assert payload["data"]["requested"] == 1
    assert payload["data"]["succeeded"] == 0
    assert payload["data"]["failed"] == 1
    assert payload["data"]["failedUrls"] == ["https://169.254.169.254/static/app.js"]
    assert not marker.exists()
    assert "ssrf-blocked" in proc.stderr
    assert not (ref / "bundles" / "app.js").exists()


@pytest.mark.parametrize("raw,expected", [
    ('["https://example.test/a.js"]', ["https://example.test/a.js"]),
    (json.dumps('["https://example.test/a.js"]'), ["https://example.test/a.js"]),
    ("https://example.test/a.js\nhttps://example.test/b.js\n", [
        "https://example.test/a.js", "https://example.test/b.js",
    ]),
    ('["https://example.test/a.js","https://example.test/a.js"]', [
        "https://example.test/a.js",
    ]),
])
def test_chunk_url_parser_accepts_supported_inputs(raw: str, expected: list[str]) -> None:
    assert parse_urls(raw) == expected


@pytest.mark.parametrize("raw,error", [
    ("", "empty-url-list"),
    ("[]", "empty-url-list"),
    ('["https://analytics.example.test/a.js"]', "all-urls-filtered"),
    ('["https://example.test/a.js"', "invalid-url-list"),
    ('[42]', "invalid-url-list"),
    ('{"urls":["https://example.test/a.js"]}', "invalid-url-list"),
    (json.dumps(["https://example.test/a.js\nhttps://example.test/b.js"]), "invalid-url-list"),
    (json.dumps(json.dumps(["https://example.test/a.js\rhttps://example.test/b.js"])), "invalid-url-list"),
    (json.dumps(["https://example.test/a.js\u0000" ]), "invalid-url-list"),
])
def test_chunk_list_empty_or_invalid_cannot_reuse_old_bundles(
    tmp_path: Path, raw: str, error: str,
) -> None:
    root = _project_root()
    ref = tmp_path / "ref"
    bundles = ref / "bundles"
    bundles.mkdir(parents=True)
    (bundles / "old.js").write_text("gsap.to('.old', {duration: 1});" * 30)
    proc = subprocess.run(
        ["/bin/bash", str(root / "scripts/extract/download-chunks.sh"), str(ref), "-"],
        input=raw, capture_output=True, text=True, timeout=15, cwd=root,
        env={**os.environ, "PYTHON_BIN": sys.executable},
    )
    assert proc.returncode == 2
    payload = _json_tail(proc.stdout)
    assert payload["status"] == "error"
    assert payload["errors"] == [error]
    assert not (ref / "bundle-analysis.json").exists()
    assert (bundles / "old.js").exists()


def test_download_chunks_accepts_encoded_browser_result_from_file(tmp_path: Path) -> None:
    root = _project_root()
    ref = tmp_path / "ref"
    source = tmp_path / "urls.json"
    server, base_url = _server_base_url()
    source.write_text(json.dumps(json.dumps([f"{base_url}/static/app.js"])))
    try:
        proc = subprocess.run(
            ["/bin/bash", str(root / "scripts/extract/download-chunks.sh"), str(ref), str(source)],
            capture_output=True, text=True, timeout=20, cwd=root,
            env={**os.environ, "PYTHON_BIN": sys.executable,
                 "UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE": "1"},
        )
    finally:
        server.shutdown()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _json_tail(proc.stdout)["status"] == "pass"
    assert (ref / "bundles/app.js").is_file()


def _run_chunks(
    ref: Path, urls: list[str], *, python_bin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    root = _project_root()
    return subprocess.run(
        ["/bin/bash", str(root / "scripts/extract/download-chunks.sh"), str(ref), "-"],
        input=json.dumps(urls), capture_output=True, text=True, timeout=30, cwd=root,
        env={**os.environ, "PYTHON_BIN": python_bin or sys.executable,
             "UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE": "1"},
    )


@pytest.mark.parametrize("force_hash_collision", [False, True])
def test_query_variants_and_hashed_names_keep_every_resource(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_hash_collision: bool,
) -> None:
    ref = tmp_path / "ref"
    server, base_url = _server_base_url()
    urls = [f"{base_url}/chunk.js?module={variant}" for variant in "abc"]
    digest = hashlib.sha1(urls[1].encode()).hexdigest()[:8]
    if force_hash_collision:
        digest = "deadbeef"
        fake_bin = tmp_path / "bin"
        fake_bin.mkdir()
        fake_hash = fake_bin / "shasum"
        fake_hash.write_text("#!/bin/sh\ncat >/dev/null\nprintf 'deadbeef  -\\n'\n")
        fake_hash.chmod(0o755)
        monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ['PATH']}")
    # A real source basename can occupy the name chosen for a later collision.
    urls.insert(0, f"{base_url}/{digest}-chunk.js")
    try:
        proc = _run_chunks(ref, urls)
    finally:
        server.shutdown()
        server.server_close()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = _json_tail(proc.stdout)
    assert payload["status"] == "pass"
    assert payload["data"]["succeeded"] == len(urls)
    files = [Path(path) for path in payload["data"]["files"]]
    assert len(set(files)) == len(urls)
    assert len(list((ref / "bundles").glob("*.js"))) == len(urls)
    assert {path.read_text().splitlines()[0] for path in files} == {
        f"// resource: {url.removeprefix(base_url)}" for url in urls
    }
    assert (ref / "bundles/chunk.js").is_file()
    assert (ref / f"bundles/{digest}-2-chunk.js").is_file()


def test_missing_saved_bundle_blocks_promotion(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    bundles = ref / "bundles"
    bundles.mkdir(parents=True)
    stale = bundles / "old.js"
    stale.write_text("previous canonical evidence")
    fake_python = tmp_path / "python-with-lost-download"
    fake_python.write_text(
        "#!/bin/sh\n"
        f'"{sys.executable}" "$@"\n'
        'result=$?\n'
        'if [ "$1" = "-" ] && [ "$result" -eq 0 ]; then\n'
        '  case "$3" in */second.js) rm -f -- "${3%/*}/app.js";; esac\n'
        'fi\n'
        'exit "$result"\n',
    )
    fake_python.chmod(0o755)
    server, base_url = _server_base_url()
    try:
        proc = _run_chunks(
            ref, [f"{base_url}/app.js", f"{base_url}/second.js"],
            python_bin=str(fake_python),
        )
    finally:
        server.shutdown()
        server.server_close()
    assert proc.returncode == 2, proc.stdout + proc.stderr
    payload = _json_tail(proc.stdout)
    assert payload["status"] == "error"
    assert payload["errors"] == ["bundle-count-mismatch"]
    assert payload["data"]["succeeded"] == 2
    assert payload["data"]["saved"] == 1
    assert stale.read_text() == "previous canonical evidence"
    assert not (ref / "bundle-analysis.json").exists()


def test_failed_download_cannot_credit_stale_bundle(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    bundles = ref / "bundles"
    bundles.mkdir(parents=True)
    stale = bundles / "old.js"
    stale.write_text('gsap.to(".stale", {duration: 1});' * 30)
    server, base_url = _server_base_url()
    try:
        proc = _run_chunks(ref, [f"{base_url}/missing/old.js"])
    finally:
        server.shutdown()
    assert proc.returncode == 2, proc.stdout + proc.stderr
    payload = _json_tail(proc.stdout)
    assert payload["status"] == "error"
    assert payload["data"]["files"] == []
    assert payload["data"]["libraries"] == []
    assert payload["data"]["failed"] == 1
    assert stale.is_file()
    assert not (ref / "bundle-analysis.json").exists()
    assert not (Path(payload["data"]["attemptDir"]) / "bundle-extraction.json").exists()


def test_partial_download_retains_only_current_success_and_reports_failure(
    tmp_path: Path,
) -> None:
    ref = tmp_path / "ref"
    server, base_url = _server_base_url()
    try:
        proc = _run_chunks(ref, [f"{base_url}/app.js", f"{base_url}/missing.js"])
    finally:
        server.shutdown()
    assert proc.returncode == 2, proc.stdout + proc.stderr
    payload = _json_tail(proc.stdout)
    data = payload["data"]
    assert data["requested"] == 2
    assert data["succeeded"] == 1
    assert data["failed"] == 1
    assert data["failedUrls"] == [f"{base_url}/missing.js"]
    attempt = Path(data["attemptDir"])
    assert (attempt / "bundles/app.js").is_file()
    assert (attempt / "bundle-analysis.json").is_file()
    assert not (ref / "bundle-analysis.json").exists()


def test_successful_rerun_excludes_unrelated_old_chunks(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    bundles = ref / "bundles"
    bundles.mkdir(parents=True)
    (bundles / "old.js").write_text('ScrollTrigger.create({ trigger: ".stale" });' * 30)
    (ref / "signature-effects-candidates.json").write_text('{"stale":true}')
    server, base_url = _server_base_url()
    try:
        proc = _run_chunks(ref, [f"{base_url}/new.js"])
    finally:
        server.shutdown()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = _json_tail(proc.stdout)
    assert payload["status"] == "pass"
    assert payload["data"]["requested"] == payload["data"]["succeeded"] == 1
    assert payload["data"]["failed"] == 0
    assert [Path(p).name for p in payload["data"]["files"]] == ["new.js"]
    analysis = json.loads((ref / "bundle-analysis.json").read_text())
    assert [entry["file"] for entry in analysis] == ["new.js"]
    assert not (bundles / "old.js").exists()
    archived = list((ref / "bundle-attempts").glob("previous-*/bundles/old.js"))
    assert len(archived) == 1
    assert not any("stale" in path.read_text() for path in bundles.glob("*.js"))


def test_failed_optional_analyzer_cannot_leave_old_canonical_json(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "signature-effects-candidates.json").write_text('{"stale":true}')
    fake_python = tmp_path / "python-with-failed-signature"
    fake_python.write_text(
        "#!/bin/sh\n"
        'case "$1" in */_signature_effects.py) printf "{invalid" > "$3"; exit 1;; esac\n'
        f'exec "{sys.executable}" "$@"\n',
    )
    fake_python.chmod(0o755)
    server, base_url = _server_base_url()
    try:
        proc = _run_chunks(ref, [f"{base_url}/new.js"], python_bin=str(fake_python))
    finally:
        server.shutdown()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _json_tail(proc.stdout)["status"] == "pass"
    payload = _json_tail(proc.stdout)
    assert "signature-effects-candidates.json" in payload["data"]["unavailableArtifacts"]
    assert not (ref / "signature-effects-candidates.json").exists()
    assert (Path(payload["data"]["attemptDir"]) / "signature-effects-candidates.json").read_text() == "{invalid"
    assert len(list((ref / "bundle-attempts").glob(
        "previous-*/signature-effects-candidates.json",
    ))) == 1
