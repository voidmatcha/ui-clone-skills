"""Local Chromium controls for route binding and late-loading image evidence."""

from __future__ import annotations

import json
import os
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ui_clone.fast import state_check


@pytest.mark.skipif(not os.getenv("UI_CLONE_CHROMIUM_PATH"), reason="Requires Chromium")
def test_source_identification_and_zero_size_image(tmp_path: Path) -> None:
    page = "<h1>Ship faster with less</h1><a href='/other'>Other</a>"
    (tmp_path / "ok.html").write_text(page)
    (tmp_path / "lazy.html").write_text(page + '<img src="/absent.png" width="0" height="0">')
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({
        "states": [{"path": path, "landmark": "h1", "text": " Ship faster\nwith less "}
                   for path in ("/ok.html", "/lazy.html")],
        "widths": [390], "height": 480, "settleMs": 50,
    }))
    out = tmp_path / "samples"
    handler = partial(SimpleHTTPRequestHandler, directory=str(tmp_path))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            origin = f"http://127.0.0.1:{server.server_port}"
            assert state_check.main([origin, "--plan", str(plan), "--out", str(out)]) == 2
        finally:
            server.shutdown()
            thread.join()
    report = json.loads((out / "states.json").read_bytes())
    assert report["captureExit"] == 0
    assert report["unverifiedLinks"] == ["/other"]
    ready, failed = report["rows"]
    assert ready["status"] == "repeatable-source"
    assert failed["status"] == "source-unavailable"
    assert failed["issues"]["source"] == ["not-ready", "not-ready"]
