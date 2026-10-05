from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "extract" / "asset-download.sh"


@pytest.fixture
def negotiated_image_server() -> Iterator[tuple[str, list[dict[str, str]]]]:
    requests: list[dict[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            requests.append(dict(self.headers))
            observed = (
                self.headers.get("Accept") == "image/avif"
                and self.headers.get("User-Agent") == "ObservedBrowser/1"
            )
            body = b"observed-avif" if observed else b"legacy-jpeg"
            self.send_response(200)
            self.send_header("Content-Type", "image/avif" if observed else "image/jpeg")
            self.send_header("Vary", "Accept, User-Agent")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()


def _image_evidence(url: str) -> dict[str, Any]:
    return {
        "url": url,
        "resourceType": "image",
        "request": {
            "accept": "image/avif",
            "userAgent": "ObservedBrowser/1",
            "Cookie": "must-not-forward",
            "Authorization": "must-not-forward",
        },
        "response": {"contentType": "image/avif", "vary": "Accept, User-Agent"},
    }


def _run_image_evidence(
    tmp_path: Path,
    url: str,
    evidence: object | None,
    *,
    allow_private: bool = True,
    expected_exit: int = 0,
    extra_urls: tuple[str, ...] = (),
) -> tuple[Path, dict[str, Any]]:
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir(exist_ok=True)
    (ref / "visible-images.json").write_text(
        json.dumps([{"src": candidate} for candidate in (url, *extra_urls)]), encoding="utf-8"
    )
    if evidence is not None:
        (ref / "image-response-evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    env = {**os.environ, "PYTHON_BIN": sys.executable}
    env.pop("UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE", None)
    if allow_private:
        env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
    proc = subprocess.run(
        ["bash", str(SCRIPT), str(ref), str(public)],
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
        cwd=ROOT,
    )
    assert proc.returncode == expected_exit, proc.stdout + proc.stderr
    return public, json.loads((ref / "download-log.json").read_text(encoding="utf-8"))


def test_image_evidence_replays_only_observed_headers(
    tmp_path: Path, negotiated_image_server: tuple[str, list[dict[str, str]]]
) -> None:
    base, requests = negotiated_image_server
    url = base + "/label.jpg?auto=format,compress"
    public, log = _run_image_evidence(tmp_path, url, {"images": [_image_evidence(url)]})
    assert (public / "label.jpg").read_bytes() == b"observed-avif"
    assert requests[0]["Accept"] == "image/avif"
    assert requests[0]["User-Agent"] == "ObservedBrowser/1"
    assert "Cookie" not in requests[0] and "Authorization" not in requests[0]
    row = log["attempts"][0]
    assert row["contentType"] == "image/avif"
    assert row["vary"] == "Accept, User-Agent"
    assert row["sha256"] == hashlib.sha256(b"observed-avif").hexdigest()
    assert row["provenance"] == "observed-image-header-replay"
    assert "must-not-forward" not in json.dumps(log)


@pytest.fixture
def query_image_server() -> Iterator[tuple[str, list[str]]]:
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            requests.append(self.path)
            body = self.path.encode()
            self.send_response(200)
            self.send_header("Content-Type", "image/webp")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", requests
    finally:
        server.shutdown()
        server.server_close()


def test_query_image_variants_keep_distinct_bodies_and_rewrite_mappings(
    tmp_path: Path, query_image_server: tuple[str, list[str]]
) -> None:
    base, requests = query_image_server
    paths = (
        "/_next/image?url=%2Fhero.jpg&w=640&q=75",
        "/_next/image?url=%2Fhero.jpg&w=1920&q=75",
        "/_next/image?url=%2Fother.jpg&w=640&q=75",
    )
    urls = tuple(base + path for path in paths)
    public, log = _run_image_evidence(tmp_path, urls[0], None, extra_urls=urls[1:])
    assert log["succeeded"] == 3 and log["skippedExisting"] == 0
    assert len(requests) == 3
    mapping = {row["url"]: row["localPath"] for row in log["assetMappings"]}
    assert len(set(mapping.values())) == 3
    for url, path in zip(urls, paths, strict=True):
        assert (public / mapping[url].lstrip("/")).read_bytes() == path.encode()
    assert not (public / "_next/image").exists()
    _, repeat = _run_image_evidence(tmp_path, urls[0], None, extra_urls=urls[1:])
    assert repeat["skippedExisting"] == 3 and len(requests) == 3
    assert repeat["assetMappings"] == log["assetMappings"]


def test_extensionless_optimizer_image_has_served_extension(tmp_path: Path) -> None:
    body = b"RIFF" + (4).to_bytes(4, "little") + b"WEBPVP8 "

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "image/webp")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/_next/image?url=%2Fphoto.webp&w=640"
        public, log = _run_image_evidence(tmp_path, url, None)
        mapping = log["assetMappings"][0]["localPath"]
        assert mapping.endswith(".webp")
        assert (public / mapping.lstrip("/")).read_bytes() == body
    finally:
        server.shutdown()
        server.server_close()


def test_incremental_query_variant_does_not_alias_previous_body(
    tmp_path: Path, query_image_server: tuple[str, list[str]]
) -> None:
    base, _ = query_image_server
    first = "/_next/image?url=%2Fhero.jpg&w=640&q=75"
    second = "/_next/image?url=%2Fhero.jpg&w=1920&q=75"
    public, original = _run_image_evidence(tmp_path, base + first, None)
    assert (public / "_next/image").read_bytes() == first.encode()
    assert original["assetMappings"] == [{"url": base + first, "localPath": "/_next/image"}]
    _, log = _run_image_evidence(tmp_path, base + second, None)
    assert log["succeeded"] == 1 and log["skippedExisting"] == 0
    mapped_path = log["assetMappings"][0]["localPath"]
    assert mapped_path != "/_next/image"
    assert (public / mapped_path.lstrip("/")).read_bytes() == second.encode()
    assert (public / "_next/image").read_bytes() == first.encode()
    assert {row["url"]: row["localPath"] for row in log["assetMappings"]}[base + first] == "/_next/image"
    _, repeat = _run_image_evidence(tmp_path, base + second, None)
    assert repeat["skippedExisting"] == 1
    assert repeat["assetMappings"] == log["assetMappings"]
    _, revisit = _run_image_evidence(tmp_path, base + first, None)
    assert revisit["succeeded"] == 1
    assert revisit["assetMappings"][0]["localPath"] != "/_next/image"


@pytest.mark.parametrize("stale", ["deleted", "changed", "escape"])
def test_incremental_asset_mappings_drop_unverified_previous_files(
    tmp_path: Path, query_image_server: tuple[str, list[str]], stale: str
) -> None:
    base, _ = query_image_server
    first = base + "/_next/image?url=%2Fhero.jpg&w=640"
    public, _ = _run_image_evidence(tmp_path, first, None)
    if stale == "deleted":
        (public / "_next/image").unlink()
    elif stale == "changed":
        original = (public / "_next/image").read_bytes()
        (public / "_next/image").write_bytes(b"x" * len(original))
    else:
        log_path = tmp_path / "ref/download-log.json"
        log = json.loads(log_path.read_text())
        log["assetMappingReceipts"][0]["localPath"] = "/../escape"
        log_path.write_text(json.dumps(log))
    second = base + "/_next/image?url=%2Fother.jpg&w=640"
    _, log = _run_image_evidence(tmp_path, second, None)
    assert [row["url"] for row in log["assetMappings"]] == [second]
    assert log["succeeded"] == 1 and log["totalAttempted"] == 1


def test_incremental_asset_mappings_upgrade_verified_legacy_download_log(
    tmp_path: Path, query_image_server: tuple[str, list[str]]
) -> None:
    base, _ = query_image_server
    first = base + "/_next/image?url=%2Fhero.jpg&w=640"
    _, original = _run_image_evidence(tmp_path, first, None)
    del original["assetMappingReceipts"]
    del original["defaultAssetUrls"]
    (tmp_path / "ref/download-log.json").write_text(json.dumps(original))
    second = base + "/_next/image?url=%2Fother.jpg&w=640"
    _, log = _run_image_evidence(tmp_path, second, None)
    mappings = {row["url"]: row["localPath"] for row in log["assetMappings"]}
    assert mappings[first] == "/_next/image"
    assert mappings[second] != "/_next/image"
    assert log["totalAttempted"] == 1 and log["succeeded"] == 1


def test_query_variant_does_not_replace_unqueried_asset_path(
    tmp_path: Path, query_image_server: tuple[str, list[str]]
) -> None:
    base, _ = query_image_server
    plain = base + "/hero.webp"
    variant = plain + "?w=640"
    public, log = _run_image_evidence(tmp_path, plain, None, extra_urls=(variant,))
    mapping = {row["url"]: row["localPath"] for row in log["assetMappings"]}
    assert mapping[plain] == "/hero.webp"
    assert mapping[variant].endswith(".webp") and mapping[variant] != "/hero.webp"
    assert (public / "hero.webp").read_bytes() == b"/hero.webp"
    assert (public / mapping[variant].lstrip("/")).read_bytes() == b"/hero.webp?w=640"


def test_incremental_plain_asset_migrates_prior_query_body(
    tmp_path: Path, query_image_server: tuple[str, list[str]]
) -> None:
    base, requests = query_image_server
    variant = base + "/hero.webp?w=640"
    plain = base + "/hero.webp"
    public, _ = _run_image_evidence(tmp_path, variant, None)
    assert (public / "hero.webp").read_bytes() == b"/hero.webp?w=640"
    _, log = _run_image_evidence(tmp_path, plain, None)
    mapping = {row["url"]: row["localPath"] for row in log["assetMappings"]}
    assert log["succeeded"] == 1 and log["skippedExisting"] == 0
    assert mapping[plain] == "/hero.webp"
    assert mapping[variant] != mapping[plain]
    assert (public / "hero.webp").read_bytes() == b"/hero.webp"
    assert (public / mapping[variant].lstrip("/")).read_bytes() == b"/hero.webp?w=640"
    _, repeat = _run_image_evidence(tmp_path, plain, None)
    assert repeat["skippedExisting"] == 1 and len(requests) == 2
    assert repeat["assetMappings"] == log["assetMappings"]


@pytest.mark.parametrize("suffix", [".svg", ".woff2", ".css", ".js", ".json", ".mp4"])
@pytest.mark.parametrize("malformed", [False, True])
def test_image_evidence_does_not_change_non_raster_requests(
    tmp_path: Path,
    negotiated_image_server: tuple[str, list[dict[str, str]]],
    suffix: str,
    malformed: bool,
) -> None:
    base, requests = negotiated_image_server
    url = base + "/asset" + suffix
    evidence: dict[str, Any] = {"images": "invalid"} if malformed else {"images": [_image_evidence(url)]}
    public, log = _run_image_evidence(tmp_path, url, evidence)
    assert (public / ("asset" + suffix)).read_bytes() == b"legacy-jpeg"
    assert requests[0]["User-Agent"] != "ObservedBrowser/1"
    assert log["attempts"][0]["provenance"] == "legacy-http-download"


@pytest.mark.parametrize(
    "evidence",
    [None, {"images": []}, {"images": [_image_evidence("https://unrelated.invalid/label.jpg")]}],
)
def test_absent_or_unrelated_image_evidence_keeps_legacy_fallback(
    tmp_path: Path, negotiated_image_server: tuple[str, list[dict[str, str]]], evidence: object
) -> None:
    base, requests = negotiated_image_server
    public, log = _run_image_evidence(tmp_path, base + "/label.jpg", evidence)
    assert (public / "label.jpg").read_bytes() == b"legacy-jpeg"
    assert requests[0]["Accept"] == "image/jpeg,image/*;q=0.9,*/*;q=0.8"
    assert log["attempts"][0]["provenance"] == "legacy-http-download"


def test_image_evidence_prefers_verified_body_and_detects_stale_destination(
    tmp_path: Path, negotiated_image_server: tuple[str, list[dict[str, str]]]
) -> None:
    base, requests = negotiated_image_server
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "label.bin").write_bytes(b"observed-avif")
    entry = _image_evidence(base + "/label.webp")
    entry.update(bodyFile="label.bin", sha256=hashlib.sha256(b"observed-avif").hexdigest())
    public, log = _run_image_evidence(tmp_path, entry["url"], {"images": [entry]})
    assert (public / "label.webp").read_bytes() == b"observed-avif"
    assert not requests
    assert log["attempts"][0]["provenance"] == "observed-image-body"
    _, log = _run_image_evidence(tmp_path, entry["url"], {"images": [entry]})
    assert log["attempts"][0]["status"] == "skipped-exists"
    (public / "label.webp").write_bytes(b"stale-jpeg")
    _, log = _run_image_evidence(tmp_path, entry["url"], {"images": [entry]}, expected_exit=2)
    assert log["attempts"][0]["reason"] == "stale-image-destination"
    assert (public / "label.webp").read_bytes() == b"stale-jpeg"
    assert not requests


@pytest.mark.parametrize(
    "defect",
    [
        "bad-hash",
        "escape",
        "symlink",
        "missing-hash",
        "missing-request",
        "header-injection",
        "response-type",
        "duplicate",
        "malformed",
    ],
)
def test_matching_image_evidence_fails_closed(
    tmp_path: Path, negotiated_image_server: tuple[str, list[dict[str, str]]], defect: str
) -> None:
    base, requests = negotiated_image_server
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "label.bin").write_bytes(b"observed-avif")
    entry = _image_evidence(base + "/label.webp")
    entry.update(bodyFile="label.bin", sha256=hashlib.sha256(b"observed-avif").hexdigest())
    if defect == "bad-hash":
        entry["sha256"] = "0" * 64
    elif defect == "escape":
        entry["bodyFile"] = "../outside.bin"
    elif defect == "symlink":
        outside = tmp_path / "outside.bin"
        outside.write_bytes(b"observed-avif")
        (ref / "linked.bin").symlink_to(outside)
        entry["bodyFile"] = "linked.bin"
    elif defect == "missing-hash":
        del entry["sha256"]
    elif defect == "missing-request":
        del entry["request"]
    elif defect == "header-injection":
        entry["request"]["accept"] = "image/avif\r\nCookie: unwanted"
    elif defect == "response-type":
        entry["response"]["contentType"] = "text/html"
    evidence: dict[str, Any] = {"images": [entry, entry]} if defect == "duplicate" else {"images": [entry]}
    if defect == "malformed":
        evidence = {"images": "invalid"}
    public, log = _run_image_evidence(tmp_path, entry["url"], evidence, expected_exit=2)
    assert log["attempts"][0]["status"] == "blocked"
    assert not (public / "label.webp").exists()
    assert not requests


def test_captured_image_evidence_cannot_bypass_ssrf(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    ref.mkdir()
    (ref / "label.bin").write_bytes(b"observed-avif")
    entry = _image_evidence("http://169.254.169.254/label.webp")
    entry.update(bodyFile="label.bin", sha256=hashlib.sha256(b"observed-avif").hexdigest())
    public, log = _run_image_evidence(
        tmp_path, entry["url"], {"images": [entry]}, allow_private=False, expected_exit=2
    )
    assert log["attempts"][0]["reason"] == "ssrf-blocked"
    assert not (public / "label.webp").exists()


@pytest.mark.parametrize("mismatch", ["hash", "content-type"])
def test_image_header_replay_checks_the_observed_response(
    tmp_path: Path, negotiated_image_server: tuple[str, list[dict[str, str]]], mismatch: str
) -> None:
    base, requests = negotiated_image_server
    entry = _image_evidence(base + "/label.webp")
    if mismatch == "hash":
        entry["sha256"] = "0" * 64
    else:
        entry["response"]["contentType"] = "image/jpeg"
    public, log = _run_image_evidence(tmp_path, entry["url"], {"images": [entry]}, expected_exit=2)
    assert requests
    assert log["failed"] == 1
    assert (
        f"image-response-{'hash' if mismatch == 'hash' else 'type'}-mismatch"
        in log["attempts"][0]["error"]
    )
    assert not (public / "label.webp").exists()


def test_captured_image_body_keeps_the_download_size_limit(
    tmp_path: Path, negotiated_image_server: tuple[str, list[dict[str, str]]]
) -> None:
    base, requests = negotiated_image_server
    ref = tmp_path / "ref"
    ref.mkdir()
    with (ref / "large.bin").open("wb") as handle:
        handle.truncate(25 * 1024 * 1024 + 1)
    entry = _image_evidence(base + "/label.webp")
    entry.update(bodyFile="large.bin", sha256="0" * 64)
    public, log = _run_image_evidence(tmp_path, entry["url"], {"images": [entry]}, expected_exit=2)
    assert log["attempts"][0]["error"] == "invalid-image-body-size"
    assert not (public / "label.webp").exists()
    assert not requests


def test_observed_image_failure_exits_after_logging_all_candidates(
    tmp_path: Path, negotiated_image_server: tuple[str, list[dict[str, str]]]
) -> None:
    base, requests = negotiated_image_server
    entry = _image_evidence(base + "/label.webp")
    entry["sha256"] = "0" * 64
    public, log = _run_image_evidence(
        tmp_path,
        entry["url"],
        {"images": [entry]},
        expected_exit=2,
        extra_urls=(base + "/legacy.jpg",),
    )
    assert log["totalAttempted"] == 2
    assert log["failed"] == 1 and log["succeeded"] == 1
    assert [row["status"] for row in log["attempts"]] == ["failed", "ok"]
    assert (public / "legacy.jpg").read_bytes() == b"legacy-jpeg"
    assert len(requests) == 2


def test_observed_image_unsafe_destination_exits_with_complete_log(
    tmp_path: Path, negotiated_image_server: tuple[str, list[dict[str, str]]]
) -> None:
    base, requests = negotiated_image_server
    url = base + "/%2e%2e/escaped.webp"
    public, log = _run_image_evidence(
        tmp_path, url, {"images": [_image_evidence(url)]}, expected_exit=2
    )
    assert log["failed"] == 1
    assert log["attempts"][0]["reason"] == "unsafe-destination"
    assert not (public.parent / "escaped.webp").exists()
    assert not requests


class _BytesHandler(BaseHTTPRequestHandler):
    body = b"W" * 1500

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        reported_length = (
            30 * 1024 * 1024 if self.path.endswith(".mp4") else len(self.body)
        )
        self.send_header("Content-Length", str(reported_length))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, format: str, *args: Any) -> None:
        return


def _server_base_url() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _BytesHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{str(host)}:{port}"


def test_asset_download_shell_avoids_large_python_heredoc() -> None:
    shell = SCRIPT.read_text(encoding="utf-8")
    helper = SCRIPT.parent / "asset_download.py"

    assert "<<" not in shell
    assert '"$PYTHON_BIN" "$SCRIPT_DIR/asset_download.py"' in shell
    assert '"$REPO_ROOT/.venv/bin/python3"' in shell
    assert helper.is_file()


def test_asset_download_prefers_repo_venv_over_path_python(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir()
    (ref / "visible-images.json").write_text("[]", encoding="utf-8")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "path-python-used"
    fake_python = bin_dir / "python3"
    fake_python.write_text(
        "#!/usr/bin/env bash\n"
        f"touch '{marker}'\n"
        "exit 91\n",
        encoding="utf-8",
    )
    fake_python.chmod(0o755)

    env = os.environ.copy()
    env.pop("PYTHON_BIN", None)
    env.pop("VIRTUAL_ENV", None)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    proc = subprocess.run(
        ["bash", str(SCRIPT), str(ref), str(public)],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
        cwd=ROOT,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not marker.exists()


def test_asset_download_uses_guarded_downloader(
    tmp_path: Path,
) -> None:
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir()
    server, base_url = _server_base_url()
    try:
        (ref / "head.json").write_text(
            json.dumps({"url": f"{base_url}/"}),
            encoding="utf-8",
        )
        (ref / "visible-images.json").write_text(
            json.dumps([
                {"src": f"{base_url}/assets/hero.webp"},
            ]),
            encoding="utf-8",
        )

        env = os.environ.copy()
        env["PYTHON_BIN"] = sys.executable
        env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
        proc = subprocess.run(
            ["bash", str(SCRIPT), str(ref), str(public)],
            capture_output=True,
            text=True,
            env=env,
            timeout=20,
            cwd=ROOT,
        )
    finally:
        server.shutdown()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    dest = public / "assets" / "hero.webp"
    assert dest.read_bytes() == _BytesHandler.body

    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["succeeded"] == 1
    assert log["failed"] == 0
    assert log["attempts"][0]["via"] == "guarded-urlopen"


def test_asset_download_blocks_decoded_path_traversal(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir()
    (ref / "visible-images.json").write_text(
        json.dumps([
            {"src": "https://cdn.example/%2e%2e/escaped.txt"},
        ]),
        encoding="utf-8",
    )

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_success_curl(bin_dir)
    env = os.environ.copy()
    env["PYTHON_BIN"] = sys.executable
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    proc = subprocess.run(
        ["bash", str(SCRIPT), str(ref), str(public)],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
        cwd=ROOT,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (tmp_path / "impl" / "escaped.txt").exists()
    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["attempts"][0]["status"] == "blocked"
    assert log["attempts"][0]["reason"] == "unsafe-destination"


def test_asset_download_blocks_symlink_escape(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    outside = tmp_path / "outside"
    ref.mkdir()
    public.mkdir(parents=True)
    outside.mkdir()
    (public / "assets").symlink_to(outside, target_is_directory=True)
    (ref / "visible-images.json").write_text(
        json.dumps([{"src": "https://cdn.example/assets/escaped.txt"}]),
        encoding="utf-8",
    )

    proc = subprocess.run(
        ["bash", str(SCRIPT), str(ref), str(public)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHON_BIN": sys.executable},
        timeout=20,
        cwd=ROOT,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (outside / "escaped.txt").exists()
    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["attempts"][0]["status"] == "blocked"
    assert log["attempts"][0]["reason"] == "unsafe-destination"


def test_asset_download_blocks_link_local_url_before_curl(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir()
    (ref / "visible-images.json").write_text(
        json.dumps([
            {"src": "http://169.254.169.254/latest/meta-data/iam"},
        ]),
        encoding="utf-8",
    )

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "curl-called"
    fake = bin_dir / "curl"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        f"touch '{marker}'\n"
        "exit 91\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env = os.environ.copy()
    env["PYTHON_BIN"] = sys.executable
    env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    proc = subprocess.run(
        ["bash", str(SCRIPT), str(ref), str(public)],
        capture_output=True,
        text=True,
        env=env,
        timeout=20,
        cwd=ROOT,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not marker.exists()
    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["attempts"][0]["status"] == "blocked"
    assert log["attempts"][0]["reason"] == "ssrf-blocked"


def _write_success_curl(bin_dir: Path) -> None:
    """Fake curl that 'downloads' by writing bytes to -o and reporting 200."""
    fake = bin_dir / "curl"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        "out=''\n"
        "while [ \"$#\" -gt 0 ]; do\n"
        "  if [ \"$1\" = '-o' ]; then out=\"$2\"; shift 2; continue; fi\n"
        "  shift\n"
        "done\n"
        "if [ -n \"$out\" ]; then head -c 800 /dev/zero | tr '\\0' 'W' > \"$out\"; fi\n"
        "printf '200'\n"
        "exit 0\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)


def test_asset_download_mirrors_required_lottie_without_visible_images(tmp_path: Path) -> None:
    """Bundle-discovered Lottie JSON is required media even when it is never a
    visible DOM image; asset-download must not skip when visible-images.json is
    absent."""
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir()
    server, base_url = _server_base_url()
    try:
        (ref / "head.json").write_text(
            json.dumps({"url": f"{base_url}/"}),
            encoding="utf-8",
        )
        (ref / "required-media.json").write_text(
            json.dumps({
                "schemaVersion": 1,
                "videos": [],
                "lottie": [{"path": "/img/lottie/reference-main-intro.json"}],
                "svgs": [],
            }),
            encoding="utf-8",
        )

        env = os.environ.copy()
        env["PYTHON_BIN"] = sys.executable
        env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
        proc = subprocess.run(
            ["bash", str(SCRIPT), str(ref), str(public)],
            capture_output=True,
            text=True,
            env=env,
            timeout=20,
            cwd=ROOT,
        )
    finally:
        server.shutdown()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (public / "img" / "lottie" / "reference-main-intro.json").exists()
    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["totalAttempted"] == 1
    assert log["succeeded"] == 1
    assert log["failed"] == 0


def test_asset_download_mirrors_required_video_to_scaffold_path(tmp_path: Path) -> None:
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir()
    server, base_url = _server_base_url()
    try:
        (ref / "head.json").write_text(
            json.dumps({"url": f"{base_url}/"}),
            encoding="utf-8",
        )
        (ref / "required-media.json").write_text(
            json.dumps({
                "schemaVersion": 1,
                "videos": [{"src": f"{base_url}/assets/media/hero.mp4"}],
                "lottie": [],
                "svgs": [],
            }),
            encoding="utf-8",
        )

        env = os.environ.copy()
        env["PYTHON_BIN"] = sys.executable
        env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
        proc = subprocess.run(
            ["bash", str(SCRIPT), str(ref), str(public)],
            capture_output=True,
            text=True,
            env=env,
            timeout=20,
            cwd=ROOT,
        )
    finally:
        server.shutdown()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (public / "videos" / "hero.mp4").exists()
    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["attempts"][0]["dest"].endswith("public/videos/hero.mp4")


def test_asset_download_harvests_vimeo_oembed_thumbnail(tmp_path: Path) -> None:
    """Vimeo embeds are localized to <video poster=/videos/vimeo-<id>.jpg>;
    asset-download must mirror the oEmbed thumbnail into that stable path even
    when the hero iframe is not reported as a visible image."""
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    oembed_dir = ref / "resources" / "vimeo.com" / "api"
    oembed_dir.mkdir(parents=True)
    server, base_url = _server_base_url()
    (ref / "head.json").write_text(json.dumps({"url": f"{base_url}/"}), encoding="utf-8")
    (ref / "visible-images.json").write_text("[]", encoding="utf-8")
    (oembed_dir / "oembed-44bfb360.json").write_text(
        json.dumps({
            "video_id": 949632393,
            "thumbnail_url": f"{base_url}/video/1857665641-d_1280",
        }),
        encoding="utf-8",
    )

    env = os.environ.copy()
    env["PYTHON_BIN"] = sys.executable
    env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
    try:
        proc = subprocess.run(
            ["bash", str(SCRIPT), str(ref), str(public)],
            capture_output=True,
            text=True,
            env=env,
            timeout=20,
            cwd=ROOT,
        )
    finally:
        server.shutdown()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (public / "videos" / "vimeo-949632393.jpg").exists()
    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["totalAttempted"] == 1
    assert log["succeeded"] == 1
    assert log["failed"] == 0
    assert log["attempts"][0]["dest"].endswith("public/videos/vimeo-949632393.jpg")
    assert log["attempts"][0]["via"] == "guarded-urlopen"


def test_asset_download_harvests_vimeo_progressive_signed_mp4(tmp_path: Path) -> None:
    """Vimeo progressive URLs include a signed query escaped inside captured
    JSON; truncating at `.mp4` drops the token and 403s."""
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir()
    server, base_url = _server_base_url()
    signed_url = (
        f"{base_url}/progressive_redirect/playback/949632393/"
        "rendition/1080p/file.mp4%20%281080p%29.mp4"
        "?loc=external&oauth2_token_id=1747418641&signature=abc123"
    )
    try:
        (ref / "head.json").write_text(
            json.dumps({"url": f"{base_url}/"}),
            encoding="utf-8",
        )
        (ref / "visible-images.json").write_text("[]", encoding="utf-8")
        (ref / "required-media.json").write_text(
            json.dumps({
                "schemaVersion": 1,
                "videos": [{"src": signed_url}],
                "lottie": [],
                "svgs": [],
            }),
            encoding="utf-8",
        )

        env = os.environ.copy()
        env["PYTHON_BIN"] = sys.executable
        env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
        proc = subprocess.run(
            ["bash", str(SCRIPT), str(ref), str(public)],
            capture_output=True,
            text=True,
            env=env,
            timeout=20,
            cwd=ROOT,
        )
    finally:
        server.shutdown()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (public / "videos" / "file.mp4 (1080p).mp4").exists()
    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["totalAttempted"] == 1
    assert log["failed"] == 0
    assert log["attempts"][0]["dest"].endswith("public/videos/file.mp4 (1080p).mp4")
    assert "?loc=external&oauth2_token_id=1747418641&signature=abc123" in log["attempts"][0]["url"]
    assert "%20%281080p%29.mp4" in log["attempts"][0]["url"]


def test_asset_download_harvests_image_urls_from_structure(tmp_path: Path) -> None:
    """Images referenced in the captured DOM (structure.json) but missing from
    visible-images.json must still be downloaded. RealFood: intro/ images appear
    in structure.json but were never captured as 'visible', so they 404'd."""
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir()
    server, base_url = _server_base_url()
    try:
        (ref / "head.json").write_text(json.dumps({"url": f"{base_url}/"}), encoding="utf-8")
        (ref / "visible-images.json").write_text(
            json.dumps([
                {"src": f"{base_url}/cdn-cgi/image/width=3840,quality=90,format=auto,fit=scale-down/images/pyramid/broccoli.webp"},
            ]),
            encoding="utf-8",
        )
        (ref / "structure.json").write_text(
            json.dumps({
                "tag": "body",
                "children": [
                    {"tag": "img", "src": "/cdn-cgi/image/width=2048,quality=90,format=auto,fit=scale-down/images/intro/broccoli.webp"},
                    {"tag": "img", "src": "/cdn-cgi/image/width=1080,quality=90,format=auto,fit=scale-down/images/pyramid/broccoli.webp"},
                ],
            }),
            encoding="utf-8",
        )

        env = os.environ.copy()
        env["PYTHON_BIN"] = sys.executable
        env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
        proc = subprocess.run(
            ["bash", str(SCRIPT), str(ref), str(public)],
            capture_output=True, text=True, env=env, timeout=20, cwd=ROOT,
        )
    finally:
        server.shutdown()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    # both the visible pyramid image AND the structure-only intro image land.
    assert (public / "images" / "pyramid" / "broccoli.webp").exists()
    assert (public / "images" / "intro" / "broccoli.webp").exists(), \
        "intro/ image referenced in structure.json must be downloaded"
    # width-variant duplicates resolve to an existing file (skipped-exists) and
    # must not be scored as failures — a present file is a success.
    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["failed"] == 0


def test_asset_download_harvests_url_with_decoy_middle_extension(tmp_path: Path) -> None:
    """A CDN image URL whose MIDDLE path segment ends in a decoy `.PNG` before
    the real trailing `/<file>.png` segment must be harvested in full. The DOM-
    harvest regex must be greedy: a non-greedy quantifier truncates the URL at
    the first (fake) extension, downloading to the wrong path so the served
    <img src> (which keeps the full path) 404s. Placeholder host; the bug is in
    the URL *shape*, not the host."""
    ref = tmp_path / "ref"
    public = tmp_path / "impl" / "public"
    ref.mkdir()
    server, base_url = _server_base_url()
    try:
        (ref / "head.json").write_text(json.dumps({"url": f"{base_url}/"}), encoding="utf-8")
        (ref / "visible-images.json").write_text(
            json.dumps([{"src": f"{base_url}/images/logo.png"}]),
            encoding="utf-8",
        )
        full = (
            f"{base_url}/MjAySEG1AA/"
            "MDAxHASHaa.tok1AAAA.tok2BBBB.PNG/photo_wide.png?type=w960"
        )
        (ref / "structure.json").write_text(
            json.dumps({"tag": "body", "children": [{"tag": "img", "src": full}]}),
            encoding="utf-8",
        )

        env = os.environ.copy()
        env["PYTHON_BIN"] = sys.executable
        env["UI_CLONE_RESOURCE_MIRROR_ALLOW_PRIVATE"] = "1"
        proc = subprocess.run(
            ["bash", str(SCRIPT), str(ref), str(public)],
            capture_output=True, text=True, env=env, timeout=20, cwd=ROOT,
        )
    finally:
        server.shutdown()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    # The file must land at the FULL path (query stripped) — exactly what the
    # scaffold's rewrite_asset_url emits as the <img src>.
    dest = public / "MjAySEG1AA" / "MDAxHASHaa.tok1AAAA.tok2BBBB.PNG" / "photo_wide.png"
    assert dest.exists(), (
        "decoy-middle-extension URL must download to its full path, not a "
        "truncated one"
    )
    log = json.loads((ref / "download-log.json").read_text(encoding="utf-8"))
    assert log["failed"] == 0
    assert log["successRate"] == 100.0, "skipped-existing files must count as success"
