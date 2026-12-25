"""Observe natural browser motion and retain inconclusive scroll samples."""

from __future__ import annotations

import functools
import http.server
import json
import os
import threading
import warnings
from collections.abc import Iterator
from pathlib import Path

import pytest

from ui_clone.fast import scroll_settle as settle

_BROWSER = pytest.mark.skipif(
    not os.environ.get("UI_CLONE_CHROMIUM_PATH"), reason="Requires a Chromium path"
)


def _args(out: Path, url: str) -> list[str]:
    return [
        url,
        url,
        "--selector",
        "#card",
        "--positions",
        "600",
        "--width",
        "320",
        "--height",
        "220",
        "--ready-ms",
        "20",
        "--wait-ms",
        "60",
        "--quiet-ms",
        "100",
        "--timeout-ms",
        "2500",
        "--out",
        str(out),
    ]


_TIMING_ISSUES = (
    "fixed capture outside the time window: ",
    "Requested document timing unresolved.",
    "Fixed screenshots have no shared scroll-relative time.",
)


def _host_stall(out: Path) -> str | None:
    """Return the measured lateness when it is the only reason a run is incomplete."""
    doc = json.loads((out / "report.json").read_bytes())
    issues = [issue for point in doc["points"] for issue in point["issues"]]
    if not issues or not all(issue.startswith(_TIMING_ISSUES) for issue in issues):
        return None
    late = []
    for point in doc["points"]:
        clock = point["fixedClock"]
        scheduled = clock["scheduledMs"]
        # Every screenshot was on time after its own scroll, so only the moment
        # when the computer delivered a scroll keeps the visits apart.
        if (
            scheduled is not None
            and clock["documentPhase"]["status"] == "disjoint"
            and point["fixedTiming"]["status"] == "within-window"
        ):
            late.append(f"scrolls {clock['actionSpreadMs']:.1f} ms apart")
        for side, visit in point["visits"].items():
            reasons = visit.get("captureTiming", {}).get("reasons", [])
            if any(not reason.startswith("late-") for reason in reasons):
                return None
            late += [f"{side} {reason}" for reason in reasons]
            action = clock["visits"][side].get("dclActionMs")
            if scheduled is not None and action is not None and action > scheduled + 50:
                late.append(f"{side} late scroll")
    return ", ".join(late) or None


def _observe(args: list[str]) -> int:
    """Visit again when the computer stalled. The time window itself never widens.

    The tool must call a late screenshot incomplete, so a busy computer cannot
    pass these tests in one attempt. Any other gap fails at once, and a capture
    that is always late still fails.
    """
    out = Path(args[args.index("--out") + 1])
    for attempt in range(3):
        code = settle.main(args)
        stall = _host_stall(out) if code == 2 else None
        if stall is None or attempt == 2:
            return code
        warnings.warn(f"Computer stalled during a timed capture: {stall}", stacklevel=2)
        out.rename(out.with_name(f"{out.name}-stalled-{attempt}"))
    raise AssertionError("unreachable")


@pytest.mark.parametrize(
    ("issues", "reasons", "calls", "expected"),
    [
        ([["fixed capture outside the time window: ref"], []], ["late-finish"], 2, 0),
        ([["fixed capture outside the time window: ref"]] * 3, ["late-finish"], 3, 2),
        ([["fixed capture outside the time window: ref"]], ["early-start"], 1, 2),
        ([["incomplete observation"]], ["late-finish"], 1, 2),
        ([["fixed capture outside the time window: ref"]], [], 1, 2),
    ],
)
@pytest.mark.filterwarnings("ignore:Computer stalled")
def test_only_a_measured_stall_earns_another_visit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    issues: list[list[str]],
    reasons: list[str],
    calls: int,
    expected: int,
) -> None:
    out = tmp_path / "run"
    seen: list[list[str]] = []

    def main(_: list[str]) -> int:
        found = issues[len(seen)]
        seen.append(found)
        out.mkdir()
        point = {
            "issues": found,
            "visits": {"ref": {"captureTiming": {"reasons": reasons}}},
            "fixedClock": {"scheduledMs": None, "visits": {"ref": {}}},
        }
        (out / "report.json").write_text(json.dumps({"points": [point]}))
        return 2 if found else 0

    monkeypatch.setattr(settle, "main", main)
    assert _observe(["--out", str(out)]) == expected
    assert len(seen) == calls


@pytest.fixture
def page_url(tmp_path: Path) -> Iterator[str]:
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("""<!doctype html>
<style>
body {height:1800px;margin:0}
#card {position:absolute;top:650px;width:200px;height:60px;background:navy;color:white}
#art {position:absolute;top:725px;width:50px;height:20px;background:red;opacity:.9;pointer-events:none}
@keyframes reveal {from { opacity:0; transform:translateY(12px) } to { opacity:1; transform:none }}
.show #card {animation:reveal 230ms linear 260ms both}
.curve #card {animation:reveal 230ms ease-in 260ms both}
.loop #card span {animation:reveal 300ms linear infinite}
.mask::after {content:"";position:fixed;inset:0;background:white}
.pinned #card {position:fixed;top:50px}
</style>
<button type="button" onclick="this.remove()">Enter</button>
<div id="card"><span>Details</span></div>
<div id="art"></div>
<script>
(() => {
  const mode = location.search.slice(1);
  if (mode.startsWith("entry-")) {
    const button = document.querySelector("button");
    if (mode === "entry-return") {
      button.addEventListener("click", () => setTimeout(() => document.body.prepend(button), 300));
    } else {
      button.remove();
      addEventListener("load", () => setTimeout(() => document.body.prepend(button),
        mode === "entry-late" ? 2500 : 300));
    }
  }
  if (mode.startsWith("nested")) {
    document.querySelector("button").remove();
    document.documentElement.style.cssText = "height:220px;overflow:hidden";
    document.body.style.cssText = "height:220px;overflow:hidden;margin:0";
    const holder = document.createElement("div");
    holder.id = "holder";
    holder.style.cssText = "position:relative;width:320px;height:220px;overflow:auto";
    const inner = document.createElement("div");
    inner.id = "inner";
    inner.style.cssText = "position:relative;height:1800px";
    inner.append(document.querySelector("#card"), document.querySelector("#art"));
    holder.append(inner);
    document.body.append(holder);
    if (mode === "nested-replace") {
      holder.addEventListener("scroll", () => {
        const offset = holder.scrollTop;
        const replacement = holder.cloneNode(true);
        holder.replaceWith(replacement);
        replacement.scrollTop = offset;
      }, {once:true});
    }
  }
  if (mode.startsWith("video-")) {
    // Deterministic IDL values exercise the census and comparison, independent of codecs.
    const clip = document.createElement("video");
    clip.id = "clip";
    clip.style.cssText = "position:absolute;top:750px;width:120px;height:30px;opacity:0";
    const simulated = {paused:true, readyState:4, seeking:false, duration:4, videoWidth:120,
      videoHeight:30, currentTime:mode === "video-ref" ? 1.25 : 2.25};
    for (const [key, value] of Object.entries(simulated)) Object.defineProperty(clip, key, {value});
    document.body.append(clip);
  }
  if (mode.startsWith("oversized")) {
    const main = document.createElement("div");
    main.id = "main";
    main.className = "ordinal";
    main.style.cssText = "position:absolute;top:760px;width:200px;height:20px;overflow:hidden";
    main.textContent = "Initially measurable";
    document.body.append(main);
    const expand = () => { main.textContent = "x".repeat(8193); };
    if (mode === "oversized-grow") {
      addEventListener("scroll", () => {
        requestAnimationFrame(() => requestAnimationFrame(expand));
      }, {once:true});
    } else expand();
    if (mode === "oversized-ordinal") {
      const sibling = document.createElement("div");
      sibling.className = "ordinal";
      sibling.textContent = "Small ordinal";
      sibling.style.cssText = "position:absolute;top:790px;width:150px;height:20px";
      main.before(sibling);
    }
  }
  if (mode==="blink" || mode==="remove" || mode==="hide") {
    const art = document.querySelector("#art");
    addEventListener("scroll",()=>{
      if (mode==="remove") art.remove();
      if (mode==="hide") art.style.display="none";
      if (mode==="blink") {
        setTimeout(()=>{art.style.opacity="0"},120);
        setTimeout(()=>{art.style.opacity=".9"},390);
      }
    },{once:true});
  }
  if (mode==="split" || mode==="joined") {
    const parent=document.querySelector("#card");
    parent.prepend("Widget ");
    if(mode==="split")parent.firstChild.splitText(6);
  }
  if (mode==="retain" || mode==="reset" || mode==="recycle") {
    let entered=false;
    addEventListener("scroll",()=>{
      if (scrollY===640) entered=true;
      if (mode==="recycle" && scrollY===640) {
        const old = document.querySelector("#art");
        old.replaceWith(old.cloneNode(true));
      }
      const expanded = mode==="retain" ? entered : scrollY===640;
      document.querySelector("#art").style.opacity=expanded?".8":".9";
      document.querySelector("#card").setAttribute("aria-expanded", String(expanded));
    });
  }
  if (mode==="shortWait" || mode==="longWait") {
    const art=document.querySelector("#art");
    art.remove();
    const move=window.scrollTo.bind(window);
    let started=false;
    window.scrollTo=(...args)=>{
      move(...args);
      if (started || scrollY===0) return;
      started=true;
      // Match the observer's scroll-call origin. A callback count measures
      // different elapsed times when the runner changes its frame cadence.
      const deadline=performance.now()+(mode==="shortWait" ? 400 : 1000);
      const show=()=>{
        if (performance.now() >= deadline) document.body.append(art);
        else requestAnimationFrame(show);
      };
      requestAnimationFrame(show);
    };
  }
  if (mode==="insert") {
    const art=document.querySelector("#art");
    art.remove();
    addEventListener("scroll",()=>{
      requestAnimationFrame(()=>requestAnimationFrame(()=>document.body.append(art)));
    },{once:true});
  }
  document.addEventListener("scroll", () => {
    if (document.querySelector("button")) return;
    if(mode==="late") {
      setTimeout(()=>{document.body.className="show"},320);
      return;
    }
    document.body.className=mode;
    if (mode==="replace") setTimeout(() => {
      const el = document.querySelector("#card");
      el.replaceWith(el.cloneNode(true));
    },50);
  },{once:true});
})();
</script>""")
    (site / "pending.html").write_text("""<!doctype html>
<style>body{margin:0}#holder{width:320px;height:220px;overflow:auto}
#card{position:absolute;top:650px;width:200px;height:60px;background:navy}</style>
<img src="/held.png" style="position:fixed;left:280px;width:10px;height:10px">
<script>
document.addEventListener("DOMContentLoaded", () => setTimeout(() => {
  document.body.insertAdjacentHTML("beforeend",
    '<div id="holder"><div style="height:1800px;position:relative"><div id="card"></div></div></div>');
}, 100));
</script>""")

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/held.png":
                threading.Event().wait(1.8)
                self.send_response(204)
                self.end_headers()
                return
            super().do_GET()

    handler = functools.partial(Handler, directory=str(site))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/?"
        finally:
            server.shutdown()
            thread.join()


@_BROWSER
def test_inline_boundaries_survive_capture_without_storing_label_text(
    tmp_path: Path, page_url: str
) -> None:
    out = tmp_path / "runs"
    args = _args(out, page_url + "split")
    args[1] = page_url + "joined"
    assert _observe(args + ["--selector", "#card span"]) == 0
    report = json.loads((out / "report.json").read_bytes())
    point = report["points"][0]
    rows = {row["selector"]: row for row in point["endpoint"]["elements"]}
    for selector, name in (("#card", "leading"), ("#card span", "preceding")):
        row = rows[selector]
        assert row["referenceStable"]
        assert row["textRuns"][name] == {"ref": [6, 1], "impl": [7], "repeat": [6, 1]}
        assert any(f"identical {name} text" in note for note in row["findings"])
    assert "different node lengths" in (out / "report.html").read_text()
    for path in out.rglob("*.json"):
        assert "Widget" not in path.read_text()


@_BROWSER
def test_document_schedule_can_observe_a_late_root_before_page_load(
    tmp_path: Path, page_url: str
) -> None:
    out = tmp_path / "pending"
    args = _args(out, page_url.removesuffix("?") + "pending.html")
    args[args.index("--ready-ms") + 1] = "600"
    args[args.index("--wait-ms") + 1] = "200"
    assert _observe(args + ["--scroll-root", "#holder", "--cadence-ms", "auto"]) == 0
    doc = json.loads((out / "report.json").read_bytes())
    assert doc["documentTiming"] == {"withinWindow": 1, "total": 1, "unresolved": []}
    assert doc["points"][0]["fixedClock"]["scheduledMs"] == 600
    for side in ("ref", "impl", "repeat"):
        shot = json.loads((out / side / "0/fixed.json").read_bytes())
        assert shot["before"]["assets"]["pendingImages"] == 1
        assert shot["before"]["scrollY"] == 600
        assert shot["before"]["dclStartMs"] == shot["before"]["dclActionMs"]
    assert not doc["acceptanceEligible"]


@_BROWSER
@pytest.mark.parametrize("mode", ["natural", "entry-hydrated"])
def test_document_schedule_includes_the_reviewed_entry_in_the_first_slot(
    tmp_path: Path, page_url: str, mode: str
) -> None:
    out = tmp_path / "entry"
    args = _args(out, page_url + mode)
    args[args.index("--ready-ms") + 1] = "1200"
    args[args.index("--wait-ms") + 1] = "200"
    assert _observe(args + ["--entry-selector", "button", "--cadence-ms", "3500"]) == 0
    doc = json.loads((out / "report.json").read_bytes())
    assert doc["plan"]["entryState"] == "button"
    assert doc["documentTiming"]["withinWindow"] == 1
    assert doc["points"][0]["fixedClock"]["scheduledMs"] == 1200
    clock = doc["points"][0]["fixedClock"]
    assert set(clock["entryPhase"]["bracketsMs"]) == {"ref", "impl", "repeat"}
    for side, bracket in clock["entryPhase"]["bracketsMs"].items():
        fixed = json.loads((out / side / "0/fixed.json").read_bytes())
        click = fixed["before"]["dclEntryMs"]
        assert 0 <= click == fixed["after"]["dclEntryMs"] < fixed["before"]["dclStartMs"]
        assert bracket == pytest.approx([ms - click for ms in clock["visits"][side]["bracketMs"]])
    assert not doc["acceptanceEligible"]


@_BROWSER
@pytest.mark.parametrize("mode", ["entry-late", "entry-return"])
def test_document_schedule_rejects_a_late_or_returning_entry(
    tmp_path: Path, page_url: str, mode: str
) -> None:
    out = tmp_path / "entry"
    args = _args(out, page_url + mode)
    args[args.index("--ready-ms") + 1] = "1200"
    assert settle.main(args + ["--entry-selector", "button", "--cadence-ms", "auto"]) == 2
    doc = json.loads((out / "report.json").read_bytes())
    assert doc["documentTiming"]["unresolved"] == [0]
    for side in ("ref", "impl", "repeat"):
        error = json.loads((out / f"{side}-error.json").read_bytes())
        assert "entry" in error["reason"]
        assert not (out / side / "0/observation.json").exists()


@_BROWSER
def test_document_cadence_retains_overrun_and_does_not_shift_next_slot(
    tmp_path: Path, page_url: str
) -> None:
    args = _args(tmp_path / "case", page_url + "natural")
    args[args.index("--positions") + 1] = "600,640"
    # Approach waits one second. The first command must miss DCL + 20 ms.
    assert settle.main(args + ["--from-y", "0", "--cadence-ms", "2200"]) == 2
    doc = json.loads((tmp_path / "case/report.json").read_bytes())
    first, second = doc["points"]
    assert first["fixedClock"]["status"] == "unresolved"
    assert first["status"] == "incomplete" and first["fixed"]["status"] == "measured"
    assert "Requested document timing unresolved" in " ".join(first["issues"])
    assert first["selectorStates"][0]["status"] == "unresolved"
    assert second["fixedClock"]["scheduledMs"] == 2220
    for side in ("ref", "impl", "repeat"):
        raw = json.loads((tmp_path / "case" / side / "1/fixed.json").read_bytes())
        assert raw["before"]["dclActionMs"] == raw["after"]["dclActionMs"]
        assert raw["before"]["dclActionMs"] >= 2215
    assert doc["status"] == "incomplete" and doc["acceptanceEligible"] is False


@_BROWSER
def test_scroll_back_exposes_a_pinned_card_despite_matching_first_and_last_stops(
    tmp_path: Path,
    page_url: str,
) -> None:
    out = tmp_path / "case"
    args = _args(out, page_url + "natural")
    args[1] = page_url + "pinned"
    args[args.index("--positions") + 1] = "600,640"
    assert _observe(args + ["--entry-selector", "button", "--return"]) == 0
    report = json.loads((out / "report.json").read_bytes())
    rows = report["points"]
    assert report["plan"]["positions"] == [600, 640, 600]
    events = report["history"]["events"]
    assert [e["deltaY"]["ref"] for e in events] == [-40, 40]
    assert all(e["status"] == "different" and e["deltaY"]["impl"] == 0 for e in events)
    assert [p["endpoint"]["pairs"]["ref:impl"]["exact"] for p in rows] == [True, False, True]
    assert [p["endpoint"]["elements"][0]["boxDeltas"]["ref:impl"][1] for p in rows] == [0, 40, 0]
    assert all(p["endpoint"]["referenceStable"] and not p["acceptanceEligible"] for p in rows)
    assert "residual at endpoint" in rows[1]["signals"]


@_BROWSER
@pytest.mark.parametrize("mode", ["reset", "recycle"])
def test_real_return_distinguishes_reset_from_replaced_target(
    tmp_path: Path,
    page_url: str,
    mode: str,
) -> None:
    out = tmp_path / "history"
    args = _args(out, page_url + "retain")
    args[1] = page_url + mode
    args[args.index("--positions") + 1] = "600,640,600"
    assert _observe(args + ["--entry-selector", "button", "--inspect", "#art"]) == 0
    history = json.loads((out / "report.json").read_bytes())["history"]
    assert history["returnPairs"] == [[0, 2]]
    returns = [e for e in history["events"] if e["kind"] == "return-state"]
    states = {e["property"]: e for e in returns}
    assert states["aria-expanded"]["values"]["ref"] == ["false", "true"]
    assert states["aria-expanded"]["values"]["impl"] == ["false", "false"]
    if mode == "reset":
        assert history["status"] == "observed"
        assert states["opacity"]["values"]["ref"] == [0.9, 0.8]
        assert states["opacity"]["status"] == "different"
    else:
        assert history["status"] == "partial"
        assert states["identity"]["status"] == "unresolved"
        assert "opacity" not in states
    html = (out / "report.html").read_text()
    assert "Scroll state history" in html and 'href="#step-2"' in html


@_BROWSER
def test_delay_and_motion_are_observed_before_endpoint(tmp_path: Path, page_url: str) -> None:
    out = tmp_path / "case"
    assert (
        _observe(
            _args(out, page_url + "show") + ["--entry-selector", "button", "--inspect", "#art"]
        )
        == 0
    )
    report = json.loads((out / "report.json").read_bytes())
    row = report["points"][0]
    assert not report["acceptanceEligible"] and report["diagnosticOnly"]
    assert row["status"] == "observed" and not row["acceptanceEligible"]
    assert row["endpoint"]["pairs"]["ref:impl"]["exact"]
    assert "Passive layer. Visibility unverified." in (out / "report.html").read_text()
    for side in ("ref", "impl", "repeat"):
        visit = row["visits"][side]
        assert not visit["fixedStable"] and visit["endpointStable"]
        timing = visit["captureTiming"]
        assert timing["status"] == "within-window" and timing["acceptanceEligible"] is False
        assert timing["durationMs"] == visit["fixedMs"][1] - visit["fixedMs"][0]
        assert not timing.get("reportedTimingMismatch")
        assert set(timing["hostMs"]) == {"beforeRead", "screenshot", "afterRead"}
        assert all(ms >= 0 for ms in timing["hostMs"].values())
        assert timing["hostMs"]["screenshot"] > 0
        assert visit["endpointMs"][0] > visit["fixedMs"][1]
        animation = visit["animations"][0]
        assert visit["targets"][0]["animationIds"] == [animation["id"]]
        assert animation["delayMs"] == 260 and animation["durationMs"] == 230
        assert animation["lastActiveMs"] < visit["endpointMs"][0]
        assert visit["targets"][0]["quietFrames"] >= 3
        layer = visit["targets"][1]
        assert layer["passive"] and not layer["hit"] and layer["opacity"] == 0.9
        assert (out / side / "0" / "fixed.png").read_bytes() != (
            out / side / "0" / "endpoint.png"
        ).read_bytes()
    (out / "impl" / "0" / "endpoint.png").write_bytes(b"changed")
    damaged = settle._point(out, report["plan"], 0)
    assert damaged["status"] == "incomplete"
    assert any("digest mismatch" in issue for issue in damaged["issues"])


@_BROWSER
@pytest.mark.parametrize("mode", ["loop", "mask", "replace", "missing"])
def test_unproven_endpoint_keeps_the_timed_capture(
    tmp_path: Path, page_url: str, mode: str
) -> None:
    out = tmp_path / "case"
    args = _args(out, page_url + mode) + [
        "--entry-selector",
        "button",
        "--timeout-ms",
        "580",
        "--inspect",
        "#art",
    ]
    if mode == "missing":
        args += ["--selector", "#absent"]
    assert settle.main(args) == 2
    row = json.loads((out / "report.json").read_bytes())["points"][0]
    assert row["status"] == "incomplete"
    for side in ("ref", "impl", "repeat"):
        visit = row["visits"][side]
        assert visit["issue"] and "endpointMs" not in visit
        assert (out / side / "0" / "fixed.png").is_file()
        assert not (out / side / "0" / "endpoint.png").exists()
        if mode == "loop":
            assert visit["animations"][0]["finite"] is False
        if mode == "mask":
            assert visit["targets"][0]["hit"] is False
        if mode == "replace":
            assert visit["issue"] == "target replaced"
        if mode == "missing":
            assert visit["missing"] == ["#absent"]


@_BROWSER
@pytest.mark.parametrize("mode", ["natural", "curve"])
def test_identical_final_pixels_do_not_hide_an_absent_or_changed_reveal(
    tmp_path: Path, page_url: str, mode: str
) -> None:
    out = tmp_path / "motion"
    args = _args(out, page_url + "show")
    args[1] = page_url + mode
    args[args.index("--wait-ms") + 1] = "780"
    assert _observe(args + ["--entry-selector", "button"]) == 0
    point = json.loads((out / "report.json").read_bytes())["points"][0]
    assert point["fixed"]["pairs"]["ref:impl"]["exact"]
    assert point["endpoint"]["pairs"]["ref:impl"]["exact"]
    expected: dict[str, object] = dict(selector="#card", index=0, status="different")
    if mode == "natural":
        expected["countDifferences"] = [
            dict(name="reveal", status="fewer", counts={"ref": 1, "impl": 0, "repeat": 1})
        ]
        assert "original 1, clone 0, revisit 1" in (out / "report.html").read_text()
    assert point["animationDifferences"] == [expected]
    assert "Observed animation differences before settling" in (out / "report.html").read_text()
    assert not point["acceptanceEligible"]

    if mode == "curve":
        baseline = point["visits"]["ref"]["animations"][0]
        changed = point["visits"]["impl"]["animations"][0]
        for field in ("delayMs", "durationMs", "name"):
            assert baseline[field] == changed[field]
        assert baseline["timing"]["segments"] != changed["timing"]["segments"]
        assert "ease-in" in (out / "report.html").read_text()


@_BROWSER
def test_equal_declarations_can_start_in_distinct_sampling_windows(
    tmp_path: Path, page_url: str
) -> None:
    out = tmp_path / "first-seen"
    args = _args(out, page_url + "show")
    args[1] = page_url + "late"
    args[args.index("--wait-ms") + 1] = "1150"
    assert _observe(args + ["--entry-selector", "button"]) == 0
    point = json.loads((out / "report.json").read_bytes())["points"][0]
    assert point["fixed"]["pairs"]["ref:impl"]["exact"]
    assert point["endpoint"]["pairs"]["ref:impl"]["exact"]
    effects = point["animationDifferences"][0]["effects"]
    assert effects[0]["status"] == "later"
    assert "first observation later" in (out / "report.html").read_text()
    assert not point["acceptanceEligible"]


@_BROWSER
def test_deferred_dom_insert_is_visible_before_an_identical_endpoint(
    tmp_path: Path, page_url: str
) -> None:
    out = tmp_path / "insert"
    args = _args(out, page_url + "natural")
    args[1] = page_url + "insert"
    args[args.index("--wait-ms") + 1] = "450"
    assert _observe(args + ["--entry-selector", "button", "--inspect", "#art"]) == 0
    point = json.loads((out / "report.json").read_bytes())["points"][0]
    assert point["status"] == "observed" and not point["acceptanceEligible"]
    assert point["fixed"]["pairs"]["ref:impl"]["exact"]
    assert point["endpoint"]["pairs"]["ref:impl"]["exact"]
    assert not point["animationDifferences"]
    difference = point["earlyPresence"]["differences"][0]
    assert difference["selector"] == "#art" and difference["status"] == "different"
    assert difference["counts"]["ref"] == difference["counts"]["repeat"] == [1, 1, 1]
    assert difference["counts"]["impl"][0] == 0
    assert "In-viewport box counts" in (out / "report.html").read_text()


@_BROWSER
def test_late_script_insert_after_identical_early_callbacks(tmp_path: Path, page_url: str) -> None:
    out = tmp_path / "later"
    args = _args(out, page_url + "shortWait")
    args[1] = page_url + "longWait"
    # Retain identical endpoints after both monotonic insertion deadlines.
    args[args.index("--wait-ms") + 1] = "1750"
    assert _observe(args + ["--entry-selector", "button", "--inspect", "#art"]) == 0
    point = json.loads((out / "report.json").read_bytes())["points"][0]
    assert point["fixed"]["pairs"]["ref:impl"]["exact"]
    assert point["endpoint"]["pairs"]["ref:impl"]["exact"]
    assert not point["animationDifferences"] and not point["acceptanceEligible"]
    assert point["earlyPresence"] == {"status": "sampled", "differences": []}
    (finding,) = point["boxArrivalDifferences"]
    assert finding["selector"] == "#art" and finding["status"] == "later"
    assert "First in-viewport box observations" in (out / "report.html").read_text()


@_BROWSER
def test_equal_pixels_can_hide_a_temporary_loss_of_opacity(tmp_path: Path, page_url: str) -> None:
    out = tmp_path / "blink"
    args = _args(out, page_url + "natural")
    args[1] = page_url + "blink"
    args[args.index("--wait-ms") + 1] = "700"
    assert _observe(args + ["--entry-selector", "button", "--inspect", "#art"]) == 0
    point = json.loads((out / "report.json").read_bytes())["points"][0]
    assert all(point[p]["pairs"]["ref:impl"]["exact"] for p in ("fixed", "endpoint"))
    assert all(row["status"] == "same" for row in point["selectorStates"])
    assert point["earlyPresence"]["differences"] == []
    runs = [r for r in point["timeGrid"]["runs"] if r["status"] == "different"]
    assert any(
        r["selector"] == "#art"
        and r["endMs"] - r["startMs"] >= 50
        and r["values"] == dict(ref="positive", impl="transparent", repeat="positive")
        for r in runs
    )
    assert "Pre-capture samples" in (out / "report.html").read_text()
    assert not point["acceptanceEligible"] and not point["timeGrid"]["acceptanceEligible"]


@_BROWSER
def test_first_scroll_exit_and_changed_image(tmp_path: Path, page_url: str) -> None:
    out = tmp_path / "exit"
    args = _args(out, page_url + "remove")
    args[1] = page_url + "hide"
    args[args.index("--wait-ms") + 1] = "300"
    args[args.index("--timeout-ms") + 1] = "900"
    assert settle.main(args + ["--entry-selector", "button", "--inspect", "#art"]) == 2
    report = json.loads((out / "report.json").read_bytes())
    point = report["points"][0]
    assert point["status"] == "incomplete"
    art = point["selectorStates"][1]
    assert art["status"] == "different"
    assert art["values"] == dict(ref="detached", impl="display-none", repeat="detached")
    saved = out / "impl/0/fixed.json"
    original = saved.read_bytes()
    saved.write_bytes(b"{}")
    stale = settle._point(out, report["plan"], 0)
    assert stale["selectorStates"][1]["status"] == "unresolved"
    saved.write_bytes(original)
    (out / "impl/0/fixed.png").write_bytes(b"changed")
    invalid = settle._point(out, report["plan"], 0)
    assert all(row["status"] == "unresolved" for row in invalid["selectorStates"])
    assert invalid["timeGrid"]["counts"] == {"unresolved": 10}


@_BROWSER
def test_transparent_video_keeps_held_time_separate_from_box_state(
    tmp_path: Path, page_url: str
) -> None:
    out = tmp_path / "held"
    args = _args(out, page_url + "video-ref")
    args[1] = page_url + "video-impl"
    args[args.index("--wait-ms") + 1] = "320"
    assert settle.main(args + ["--inspect", "#clip"]) == 2
    point = json.loads((out / "report.json").read_bytes())["points"][0]
    assert point["selectorStates"][1]["status"] == "same"
    video = point["videoStates"][0]
    assert video["status"] == "different" and not video["acceptanceEligible"]
    assert video["observations"]["heldTime"]["values"] == dict(ref=1.25, impl=2.25, repeat=1.25)
    assert "heldTime · different" in (out / "report.html").read_text()


@_BROWSER
@pytest.mark.parametrize("mode", ["oversized", "oversized-grow", "oversized-ordinal"])
def test_oversized_target_preserves_siblings_without_partial_text_or_absence(
    tmp_path: Path, page_url: str, mode: str
) -> None:
    out = tmp_path / mode
    args = _args(out, page_url + mode)
    args[args.index("--positions") + 1] = "600,640"
    args[args.index("--wait-ms") + 1] = "300"
    selector = ".ordinal" if mode == "oversized-ordinal" else "#main"
    assert settle.main(args + ["--inspect", selector, "--inspect", "#art"]) == 2
    for side in ("ref", "impl", "repeat"):
        assert not (out / f"{side}-error.json").exists()
        for step in (0, 1):
            raw = json.loads((out / side / str(step) / "observation.json").read_bytes())
            assert raw["endpoint"] is None
            assert raw["issue"] != "target disappeared"
            for state in (raw["fixed"]["before"], raw["fixed"]["after"], raw["state"]):
                rows = {row["selector"]: row for row in state["selectorStates"]}
                unavailable = rows[selector]
                assert unavailable["state"] == "unavailable"
                assert unavailable["reason"] == "target text limit exceeded"
                assert "text" not in unavailable and "textHash" not in unavailable
                assert state["missing"] == [selector]
                elements = {row["selector"]: row for row in state["elements"]}
                assert set(elements) == {"#card", "#art"}
                assert elements["#card"]["textHash"]
                assert state["earlyFrames"] == []
                assert state["issue"] != "target disappeared"
            before = raw["fixed"]["before"]
            assert before["frameSamples"]
            assert all(frame["boxes"][1] == "unknown" for frame in before["frameSamples"])
            assert all(frame["boxes"][2] == "positive" for frame in before["frameSamples"])
    report = json.loads((out / "report.json").read_bytes())
    assert all(point["status"] == "incomplete" for point in report["points"])
    for point in report["points"]:
        assert point["fixed"]["status"] == "measured"
        states = {row["selector"]: row for row in point["selectorStates"]}
        assert states[selector]["status"] == "unresolved"
        assert states[selector]["reason"] == "Target text exceeded the capture limit."
        assert states["#art"]["status"] == "same"
        assert point["fixedTiming"]["status"] == "within-window"


@_BROWSER
def test_explicit_nested_scroll_root_reaches_approach_and_return_positions(
    tmp_path: Path, page_url: str
) -> None:
    out = tmp_path / "nested"
    args = _args(out, page_url + "nested")
    args[args.index("--positions") + 1] = "600,640"
    assert _observe(args + ["--scroll-root", "#holder", "--from-y", "500", "--return"]) == 0
    report = json.loads((out / "report.json").read_bytes())
    assert report["plan"]["positions"] == [600, 640, 600]
    assert report["plan"]["fromY"] == 500
    assert report["plan"]["scrollRoot"] == "#holder"
    assert all(point["status"] == "observed" for point in report["points"])
    assert report["acceptanceEligible"] is False
    for step, offset in enumerate((600, 640, 600)):
        point = report["points"][step]
        assert point["endpoint"]["status"] == "measured"
        assert all(pair["exact"] for pair in point["endpoint"]["pairs"].values())
        for side in ("ref", "impl", "repeat"):
            assert point["visits"][side]["scrollY"] == offset
            fixed = json.loads((out / side / str(step) / "fixed.json").read_bytes())
            for state in (fixed["before"], fixed["after"]):
                assert state["scrollY"] == offset
                root = state["scrollRoot"]
                assert root["selector"] == "#holder"
                assert root["scrollTop"] == offset
                assert root["windowY"] == 0
    events = [event for event in report["history"]["events"] if "deltaY" in event]
    assert [event["deltaY"]["ref"] for event in events] == [-40, 40]


@_BROWSER
@pytest.mark.parametrize("selector", ["#absent", "#holder, #inner", "#inner"])
def test_invalid_explicit_scroll_root_keeps_every_visit_incomplete(
    tmp_path: Path, page_url: str, selector: str
) -> None:
    out = tmp_path / "invalid-root"
    assert settle.main(_args(out, page_url + "nested") + ["--scroll-root", selector]) == 2
    report = json.loads((out / "report.json").read_bytes())
    assert report["status"] == "incomplete" and report["acceptanceEligible"] is False
    for point in report["points"]:
        assert point["status"] == "incomplete"
        assert all(point[phase]["status"] != "measured" for phase in ("fixed", "endpoint"))
    for side in ("ref", "impl", "repeat"):
        assert (out / (side + "-error.json")).is_file()
        assert not list((out / side).rglob("fixed.png"))


@_BROWSER
def test_replaced_explicit_scroll_root_does_not_rebind_same_markup(
    tmp_path: Path, page_url: str
) -> None:
    out = tmp_path / "replaced-root"
    args = _args(out, page_url + "nested")
    args[1] = page_url + "nested-replace"
    assert settle.main(args + ["--scroll-root", "#holder"]) == 2
    report = json.loads((out / "report.json").read_bytes())
    point = report["points"][0]
    assert report["status"] == "incomplete" and point["status"] == "incomplete"
    assert all(point[phase]["status"] != "measured" for phase in ("fixed", "endpoint"))
    assert report["acceptanceEligible"] is False
    for side in ("ref", "repeat"):
        fixed = json.loads((out / side / "0/fixed.json").read_bytes())
        assert fixed["before"]["scrollRoot"]["scrollTop"] == 600
        assert fixed["after"]["scrollRoot"]["windowY"] == 0
    issues = " ".join(point["issues"]).lower()
    assert "root" in issues
