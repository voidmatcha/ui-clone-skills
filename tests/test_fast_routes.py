"""Route coverage report: inventory, classification, politeness, CLI wiring, evidence-only guards."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from ui_clone.fast import __main__ as fast_main
from ui_clone.fast import recon, routes


def link(raw: str, base: str = "https://aardvark.test") -> dict[str, str]:
    from urllib.parse import urljoin
    return {"raw": raw, "href": urljoin(base + "/", raw) if not raw.startswith(("mailto:", "tel:", "javascript:")) else raw}


def test_inventory_normalizes_filters_and_dedupes() -> None:
    raws = ["/gifting", "/gifting/", "/gifting?ref=nav#top", "#top", "", "mailto:a@b.c", "tel:123", "javascript:void(0)",
            "https://aardvark.test/books/", "https://www.aardvark.test/about", "https://shop.aardvark.test/x",
            "https://other.example/y", "/press.pdf", "/img/logo.PNG", "/app.js", "/", "/faq"]
    inv = routes.build_inventory([link(r) for r in raws], "https://aardvark.test/", max_routes=12)
    assert inv["routes"] == ["/gifting", "/books", "/about", "/faq"]
    assert inv["droppedByCap"] == 0 and inv["found"] == 4
    assert inv["skipped"]["external-or-subdomain"] == 2 and inv["skipped"]["asset-file"] == 3
    assert inv["skipped"]["non-http-scheme"] == 3 and inv["skipped"]["duplicate"] == 2
    assert inv["skipped"]["fragment-or-empty"] == 2 and inv["skipped"]["home"] == 1


def test_inventory_cap_accounting() -> None:
    inv = routes.build_inventory([link(f"/p{i}") for i in range(20)], "https://aardvark.test/", max_routes=12)
    assert inv["routes"] == [f"/p{i}" for i in range(12)] and inv["droppedByCap"] == 8 and inv["found"] == 20


@pytest.mark.parametrize("path", ["/admin", "/admin/users", "/login", "/cart", "/checkout/step", "/account/", "/wp-admin"])
def test_politeness_skip_list(path: str) -> None:
    inv = routes.build_inventory([link(path), link("/administrators")], "https://aardvark.test/", max_routes=12)
    assert inv["routes"] == ["/administrators"] and inv["skipped"]["polite-skip"] == 1


def fp(title: str = "Gifting", heading: str = "Give a book", text_len: int = 1000, hash_: str = "aa",
       path: str = "/gifting") -> dict[str, Any]:
    return {"path": path, "title": title, "heading": heading, "textLen": text_len, "links": 5, "hash": hash_, "sample": "x"}


REF_HOME = fp("Home", "Welcome", 3000, "hh", "/")
IMPL_HOME = fp("Home", "Welcome", 3100, "hh", "/")


def classify(ref: Any, impl: Any) -> dict[str, Any]:
    return routes.classify_route(ref, impl, ref_home=REF_HOME, impl_home=IMPL_HOME)


def test_classification_table() -> None:
    assert classify(fp(), fp(text_len=1100))["class"] == "match"
    assert classify(fp(path="/gifting/"), fp())["class"] == "match"  # trailing slash normalized
    differs = classify(fp(), fp(title="Other", text_len=500))
    assert differs["class"] == "differs" and differs["differs"] == ["title", "textLen"]
    assert classify(fp(path="/gifting"), fp(path="/gifts"))["differs"] == ["path"]
    fallback = classify(fp(), {**IMPL_HOME, "path": "/gifting"})
    assert fallback["class"] == "clone-fallback"
    # Reference page equal to its own home is not evidence of a missing clone route.
    assert classify({**REF_HOME, "path": "/home"}, {**IMPL_HOME, "path": "/home"})["class"] == "match"
    assert classify(None, fp())["class"] == "reference-unreachable"
    assert classify(fp(title="404 Page not found", heading="Oops"), fp())["class"] == "reference-unreachable"
    assert classify(fp(), None)["class"] == "unmeasurable"


def test_clone_missing_and_precedence() -> None:
    err = fp("Error response", "Error response", 40, "e", "/gifting")
    missing = classify(fp(), err)
    assert missing["class"] == "clone-missing"
    assert classify(fp(), fp("Not Found", "File not found", 40))["class"] == "clone-missing"
    ref404 = fp("404", "Page not found", 10, "n")
    assert classify(ref404, err)["class"] == "reference-unreachable"
    # clone-missing wins over clone-fallback; fallback still works for a real home render.
    assert classify(fp(), {**err, "hash": IMPL_HOME["hash"]})["class"] == "clone-missing"
    assert classify(fp(), {**IMPL_HOME, "path": "/gifting"})["class"] == "clone-fallback"


def test_prose_mentioning_error_is_not_missing() -> None:
    prose = fp("Handling error response codes in HTTP APIs: a field guide", "A long guide to the history of error handling in web servers", 1000)
    assert classify(fp(), prose)["class"] != "clone-missing"
    assert classify(prose, fp())["class"] != "reference-unreachable"


def test_summary_and_markdown_show_clone_missing() -> None:
    counts = {"match": 1, "clone-missing": 3}
    assert "3 clone-missing" in routes.summary_line(4, counts, 0)
    report = {"summary": "s", "note": "n", "inventory": {"skipped": {}},
              "routes": [{"route": "/gifting", "class": "clone-missing", "detail": "d"}]}
    md = routes.render_markdown(report)
    assert "`/gifting`" in md and "clone-missing (1): `/gifting`" in md


class FakeBrowser:
    def __init__(self, pages: dict[str, dict[str, Any]], links: list[dict[str, str]] | None = None) -> None:
        self.pages, self.links, self.url = pages, links or [], ""
        self.opened: list[str] = []
        self.viewport: tuple[int, int] | None = None

    def set_viewport(self, width: int, height: int) -> None:
        self.viewport = (width, height)

    def open(self, url: str) -> None:
        self.url = url
        self.opened.append(url)
        if url not in self.pages:
            raise recon.ReconError("open failed")

    def reload(self) -> None:
        self.open(self.url)

    def wait_ms(self, ms: int) -> None:
        pass

    def eval_json(self, script: str) -> Any:
        if "links:" in script and "base:" in script:
            return {"base": self.url, "links": self.links}
        return self.pages[self.url]

    def close(self) -> None:
        pass


def fake_pair() -> tuple[FakeBrowser, FakeBrowser]:
    ref = FakeBrowser({
        "https://aardvark.test/": REF_HOME, "https://aardvark.test/books": fp("Books", "Books", 2000, "b1", "/books"),
        "https://aardvark.test/gifting": fp(), "https://aardvark.test/old": fp("404", "Not found", 10, "n"),
    }, [link("/books"), link("/gifting"), link("/old"), link("/missing"), link("/login")])
    impl = FakeBrowser({
        "http://localhost:5173/": IMPL_HOME, "http://localhost:5173/books": fp("Books", "Books", 2050, "b1", "/books"),
        "http://localhost:5173/gifting": {**IMPL_HOME, "path": "/gifting"}, "http://localhost:5173/old": fp(),
    })
    return ref, impl


def test_run_routes_end_to_end_with_delay_and_summary() -> None:
    ref, impl = fake_pair()
    sleeps: list[float] = []
    report = routes.run_routes("https://aardvark.test/", "http://localhost:5173/", ref, impl, sleep=sleeps.append)
    assert [(r["route"], r["class"]) for r in report["routes"]] == [
        ("/books", "match"), ("/gifting", "clone-fallback"), ("/old", "reference-unreachable"),
        ("/missing", "reference-unreachable")]
    assert sleeps == [routes.ROUTE_DELAY_S] * 4 and report["evidenceOnly"] is True
    assert ref.viewport == impl.viewport == (routes.DEFAULT_WIDTH, routes.DEFAULT_HEIGHT)
    assert not any("/login" in u for u in ref.opened + impl.opened)
    assert report["summary"].startswith("routes: 4 inventoried, 1 cloned-looking (match), 1 clone-fallback")
    assert report["summary"].endswith("(evidence only, not a pass)")
    assert report["counts"]["unmeasurable"] == 0


def test_initial_open_precedes_viewport_and_reload() -> None:
    class LaunchBrowser(FakeBrowser):
        def open(self, url: str) -> None:
            if not self.opened:
                self.viewport = None
            super().open(url)

    ref_base, impl_base = fake_pair()
    ref = LaunchBrowser(ref_base.pages, ref_base.links)
    impl = LaunchBrowser(impl_base.pages)
    routes.run_routes("https://aardvark.test/", "http://localhost:5173/", ref, impl, width=390, max_routes=0)
    assert ref.viewport == impl.viewport == (390, routes.DEFAULT_HEIGHT)
    assert ref.opened[:2] == ["https://aardvark.test/"] * 2
    assert impl.opened[:2] == ["http://localhost:5173/"] * 2


def test_cli_wiring_writes_reports_and_exits_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ref, impl = fake_pair()
    made = iter([ref, impl])
    monkeypatch.setattr(recon, "AgentBrowser", lambda session: next(made))
    monkeypatch.setattr(routes.time, "sleep", lambda s: None)
    argv = ["routes", "https://aardvark.test/", "http://localhost:5173/", "hero", "sess", "--ref-root", str(tmp_path),
            "--max-routes", "2"]
    assert fast_main.main(argv) == 0
    data = json.loads((tmp_path / "hero" / "routes.json").read_text())
    assert data["inventory"]["droppedByCap"] == 2 and len(data["routes"]) == 2
    assert "clone-fallback" in (tmp_path / "hero" / "routes.md").read_text() or "match" in (tmp_path / "hero" / "routes.md").read_text()


def test_cli_tool_errors_exit_two(tmp_path: Path) -> None:
    assert routes.main(["https://a.test/", "https://b.test/", "../bad", "s", "--ref-root", str(tmp_path)]) == 2
    assert routes.main(["ftp://a.test/", "https://b.test/", "ok", "s", "--ref-root", str(tmp_path)]) == 2


def test_guard_report_never_touches_qa_artifacts_or_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "hero"
    out.mkdir()
    qa_json = out / "fast-qa.json"
    qa_json.write_text(json.dumps({"pass": False, "scope": {"acceptanceEligible": False}}))
    before = qa_json.read_text()
    ref, impl = fake_pair()
    made = iter([ref, impl])
    monkeypatch.setattr(recon, "AgentBrowser", lambda session: next(made))
    monkeypatch.setattr(routes.time, "sleep", lambda s: None)
    assert routes.main(["https://aardvark.test/", "http://localhost:5173/", "hero", "s", "--ref-root", str(tmp_path)]) == 0
    assert qa_json.read_text() == before
    assert sorted(p.name for p in out.iterdir()) == ["fast-qa.json", "routes.json", "routes.md"]
    report = json.loads((out / "routes.json").read_text())
    assert "pass" not in report and "acceptanceEligible" not in json.dumps(report)
