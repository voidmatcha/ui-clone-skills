"""The held command names a cause only when the conditions were equal."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from ui_clone.fast import held

QUIET = np.full((180, 288, 3), 240, dtype=np.uint8)


def picture(path: Path, left: int) -> str:
    pixels = QUIET.copy()
    pixels[40:140, left:left + 90] = (20, 60, 160)
    Image.fromarray(pixels).save(path)
    return str(path)


def shots(tmp_path: Path, lefts: dict[str, int], **changed: Any) -> dict[str, dict[str, Any]]:
    out = {name: {"file": picture(tmp_path / f"{name}.png", lefts[name]), "reached": 900, "imagesReady": True, "fontsReady": True,
                  "films": [{"held": True, "canSeek": True}]} for name in held.VISITS}
    out["impl-1"].update(changed)
    return out


SAME = dict.fromkeys(held.VISITS, 20)
MOVED = {"ref-1": 20, "ref-2": 20, "impl-1": 150, "impl-2": 150}


def test_equal_pages_were_only_photographed_at_different_moments(tmp_path: Path) -> None:
    row = held.explain(shots(tmp_path, SAME))
    assert (row["cause"], row["differenceRemains"], row["explanation"]) == ("conditions", False, held.IDENTICAL)


def test_a_difference_under_equal_conditions_is_the_clones(tmp_path: Path) -> None:
    row = held.explain(shots(tmp_path, MOVED))
    assert (row["cause"], row["problems"]) == ("clone", [])
    assert row["heldPair"]["box"] == [20, 40, 240, 140]


@pytest.mark.parametrize("bad", range(4))
def test_one_differing_pair_of_visits_is_enough_to_blame_the_clone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad: int,
) -> None:
    equal = {"diffFraction": 0.0, "ssim": 1.0, "changedPixels": 0, "box": None}
    differs = {"diffFraction": 0.2, "ssim": 0.5, "changedPixels": 9, "box": [0, 0, 3, 3]}
    # Each page against itself first, then the four reference and clone pairs.
    results = iter([equal, equal, *(differs if at == bad else equal for at in range(4))])
    monkeypatch.setattr(held, "compare", lambda _a, _b: next(results))
    row = held.explain(shots(tmp_path, SAME))
    assert (row["cause"], row["heldPair"]) == ("clone", differs)


def _results(monkeypatch: pytest.MonkeyPatch, itself: dict[str, Any], pair: dict[str, Any]) -> None:
    results = iter([itself, itself, pair, pair, pair, pair])
    monkeypatch.setattr(held, "compare", lambda _a, _b: next(results))


EQUAL = {"diffFraction": 0.0, "ssim": 1.0, "changedPixels": 0, "box": None}


@pytest.mark.parametrize("one", [{"ssim": 0.5}, {"diffFraction": 0.2}])
def test_ssim_and_changed_pixels_must_both_agree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, one: dict[str, float]) -> None:
    _results(monkeypatch, EQUAL, {**EQUAL, **one})
    assert held.explain(shots(tmp_path, SAME))["cause"] == "clone"
    _results(monkeypatch, {**EQUAL, **one}, EQUAL)
    assert held.explain(shots(tmp_path, SAME))["cause"] == "not-held"


def test_a_small_remaining_difference_is_disclosed_with_its_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _results(monkeypatch, EQUAL, {"diffFraction": held.HELD_DIFF, "ssim": held.HELD_SSIM, "changedPixels": 9, "box": [1, 2, 3, 4]})
    row = held.explain(shots(tmp_path, SAME))
    assert (row["cause"], row["differenceRemains"]) == ("clone-small", True)
    assert row["explanation"].startswith(held.EXPLANATION["clone-small"]) and "[1, 2, 3, 4]" in row["explanation"]


def test_ssim_is_measured_from_the_two_pictures(tmp_path: Path) -> None:
    files = [picture(tmp_path / f"{left}.png", left) for left in (20, 150)]
    assert held.compare(Path(files[0]), Path(files[0]))["ssim"] == 1.0
    assert held.compare(Path(files[0]), Path(files[1]))["ssim"] < 0.9


@pytest.mark.parametrize(("ssim", "diff", "cause"), [
    (held.DEFAULT_SSIM_THRESHOLD, held.DEFAULT_SLICE_THRESHOLD, "clone-part"),
    (held.HELD_SSIM - 1e-5, 0.001, "clone-part"), (1.0, held.HELD_DIFF + 1e-5, "clone-part"), (held.HELD_SSIM, held.HELD_DIFF, "clone-small"),
    (held.DEFAULT_SSIM_THRESHOLD - 1e-5, 0.0, "clone"), (1.0, held.DEFAULT_SLICE_THRESHOLD + 1e-5, "clone"),
])
def test_the_limits_are_the_ones_qa_uses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ssim: float, diff: float, cause: str,
) -> None:
    _results(monkeypatch, EQUAL, {**EQUAL, "ssim": ssim, "diffFraction": diff})
    assert held.explain(shots(tmp_path, SAME))["cause"] == cause


@pytest.mark.parametrize(("reached", "cause"), [(902, "conditions"), (902.5, "not-held")])
def test_visits_may_stop_two_pixels_apart(tmp_path: Path, reached: float, cause: str) -> None:
    assert held.explain(shots(tmp_path, SAME, reached=reached))["cause"] == cause


@pytest.mark.parametrize(("name", "side"), [("ref-1", "reference"), ("impl-1", "implementation")])
def test_random_drawing_is_named_for_the_page_that_differs_from_itself(tmp_path: Path, name: str, side: str) -> None:
    taken = shots(tmp_path, {**SAME, name: 150})
    taken[name]["randomCalls"] = 7
    (problem,) = held.explain(taken)["problems"]
    assert problem.startswith(f"two visits to the {side} differ") and "drew 7 random numbers" in problem


def test_images_of_different_sizes_never_match(tmp_path: Path) -> None:
    Image.fromarray(QUIET).save(tmp_path / "a.png")
    Image.fromarray(QUIET[:-1]).save(tmp_path / "b.png")
    result = held.compare(tmp_path / "a.png", tmp_path / "b.png")
    assert (result["diffFraction"], result["ssim"]) == (1.0, 0.0)


@pytest.mark.parametrize(("name", "side"), [("ref-1", "reference"), ("impl-1", "implementation")])
def test_a_missing_hover_target_names_its_page(tmp_path: Path, name: str, side: str) -> None:
    taken = shots(tmp_path, SAME)
    taken[name]["hoverFound"] = False
    row = held.explain(taken)
    assert (row["cause"], row["problems"]) == ("not-held", [f"the hover target was not found on the {side}"])


def test_a_selector_with_several_matches_is_not_called_missing(tmp_path: Path) -> None:
    row = held.explain(shots(tmp_path, SAME, hoverFound=False, hoverPoint={"status": "ambiguous"}))
    assert row["cause"] == "not-held" and "matches several elements on the implementation: name exactly one" in " ".join(row["problems"])


def test_a_hover_target_outside_the_window_is_not_a_match(tmp_path: Path) -> None:
    row = held.explain(shots(tmp_path, SAME, hoverFound=True, hoverInView=False))
    assert row["cause"] == "not-held" and "outside the window on the implementation" in row["problems"][0]
    assert held.explain(shots(tmp_path, SAME, hoverFound=True, hoverInView=True))["cause"] == "conditions"


def test_a_capture_that_runs_out_of_time_says_how_far_it_came(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    def late(command: list[str], **options: Any) -> None:
        raise subprocess.TimeoutExpired(command, options["timeout"], stderr=b"70.1 s ref-1: 900\n")

    monkeypatch.setattr(held.subprocess, "run", late)
    assert held.main(["https://a.test/", "https://b.test/", "--offsets", "900", "--out", str(tmp_path / "out")]) == 1
    assert "70.1 s ref-1: 900" in capsys.readouterr().err


def test_changed_pixels_are_counted_on_the_same_scale_as_in_qa(tmp_path: Path) -> None:
    faint, strong = QUIET - 20, QUIET.copy()
    strong[:90] -= 40
    for name, pixels in (("quiet", QUIET), ("faint", faint), ("strong", strong)):
        Image.fromarray(pixels).save(tmp_path / f"{name}.png")
    assert held.compare(tmp_path / "quiet.png", tmp_path / "faint.png")["diffFraction"] == 0
    assert held.compare(tmp_path / "quiet.png", tmp_path / "strong.png")["diffFraction"] == 0.5


def test_a_playing_film_that_cannot_be_moved_leaves_identical_pictures_identical(tmp_path: Path) -> None:
    film: dict[str, Any] = {"films": [{"held": False, "canSeek": True}]}
    row = held.explain(shots(tmp_path, SAME, **film))
    assert row["cause"] == "conditions" and row["explanation"] == held.IDENTICAL and not row["problems"]
    row = held.explain(shots(tmp_path, MOVED, **film))
    assert row["cause"] == "not-held" and any("could not be moved" in problem for problem in row["problems"])


@pytest.mark.parametrize("lefts", [SAME, MOVED])
@pytest.mark.parametrize(("changed", "text"), [
    ({"films": [{"held": False, "canSeek": False}]}, "byte ranges"),
    ({"films": [{"held": False, "canSeek": False, "loaded": False}]}, "loaded nothing"),
    ({"films": [{"held": False, "canSeek": False, "playable": False}]}, "cannot play"),
    ({"imagesReady": False}, "image"), ({"fontsReady": False}, "fonts"),
    ({"reached": 700}, "scroll offsets"), ({"reached": None}, "scroll offsets"),
])
def test_no_cause_is_named_when_a_condition_was_not_equal(tmp_path: Path, lefts: dict[str, int], changed: dict[str, Any], text: str) -> None:
    row = held.explain(shots(tmp_path, lefts, **changed))
    assert row["cause"] == "not-held" and any(text in problem for problem in row["problems"])


@pytest.mark.parametrize("name", held.VISITS)
def test_a_page_that_differs_from_itself_leaves_the_cause_open(tmp_path: Path, name: str) -> None:
    assert held.explain(shots(tmp_path, {**SAME, name: 150}))["cause"] == "not-held"


def test_only_slices_that_did_not_pass_are_taken_from_the_report() -> None:
    rows = [{"offset": 0, "pass": True}, {"offset": 1800, "pass": False}, {"offset": 900, "pass": False, "status": "unmeasurable"}]
    assert held.failed_offsets({"widths": {"1440": {"slices": rows}}}, 1440) == [900, 1800]
    assert held.failed_offsets({"widths": {"1440": {"slices": rows}}}, 390) == []


def test_the_page_is_passed_one_screen_at_a_time() -> None:
    assert [(row["y"], len(row["steps"])) for row in held.scroll_steps([2000, 0, 900], 900)] == [(0, 1), (900, 1), (2000, 2)]


def test_a_used_directory_and_a_clean_report_are_refused(tmp_path: Path) -> None:
    report = tmp_path / "fast-qa.json"
    report.write_text(json.dumps({"widths": {"1440": {"slices": [{"offset": 0, "pass": True}]}}}), encoding="utf-8")
    for out in (tmp_path, tmp_path / "new"):
        with pytest.raises(SystemExit) as stopped:
            held.main(["http://a.test", "http://b.test", "--from", str(report), "--out", str(out)])
        assert stopped.value.code == 2


CHROMIUM = os.environ.get("UI_CLONE_CHROMIUM_PATH")


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_a_moving_strip_is_a_condition_and_a_wrong_color_is_the_clones(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    page = """<body style="margin:0;height:3000px"><div style="height:900px"></div><div id="s" style="width:300px;height:600px;background:{color}"></div>
<script>let x=0;(function f(){{x=(x+7)%900;s.style.transform=`translateX(${{x}}px)`;requestAnimationFrame(f)}})()</script>"""
    urls = {}
    for name, color in (("reference", "navy"), ("same", "navy"), ("wrong", "tomato")):
        file = tmp_path / f"{name}.html"
        file.write_text(page.format(color=color), encoding="utf-8")
        urls[name] = file.as_uri()
    for name, code, cause in (("same", 0, "conditions"), ("wrong", 3, "clone")):
        out = tmp_path / name
        assert held.main([urls["reference"], urls[name], "--offsets", "900", "--intro-ms", "500", "--out", str(out)]) == code
        report = json.loads((out / "held.json").read_text(encoding="utf-8"))
        assert report["slices"][0]["cause"] == cause
        assert (report["diagnosticOnly"], report["acceptanceEligible"]) == (True, False)
    assert "QA scores and verdicts are unchanged" in capsys.readouterr().out


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_intro_and_hover_motion_is_compared_in_the_middle_of_its_way(tmp_path: Path) -> None:
    page = """<style>body{{margin:0}} #i{{width:600px;height:300px;background:navy;animation:in {intro}ms linear both}}
@keyframes in{{from{{transform:translateX(600px)}}}} a{{display:block;width:900px;margin-top:900px}}
b{{display:block;width:400px;height:300px;background:teal;transition:transform {hover}ms linear;pointer-events:none}}
a:hover b{{transform:translateX(500px)}}</style><div id="i"></div>{link}"""
    urls = {}
    for name, intro, hover, link in (("reference", 1000, 600, "<a>Lark<b></b></a>"), ("wrong", 400, 150, "<a>Lark<b></b></a>"), ("missing", 1000, 600, "<br>")):
        file = tmp_path / f"{name}.html"
        file.write_text(page.format(intro=intro, hover=hover, link=link), encoding="utf-8")
        urls[name] = file.as_uri()
    causes = {}
    for name in ("wrong", "missing"):
        held.main([urls["reference"], urls[name], "--intro", "500,1200", "--hover", "a", "--intro-ms", "1200", "--settle-ms", "300", "--out", str(tmp_path / name)])
        rows = json.loads((tmp_path / name / "held.json").read_text(encoding="utf-8"))["slices"]
        causes[name] = {row["moment"]: row["cause"] for row in rows}
    # The two pages start and end alike, so only the moments on the way can tell them apart.
    assert causes["wrong"] == {"intro 500 ms": "clone", "intro 1200 ms": "conditions", "hover a 100 ms": "clone", "hover a 300 ms": "clone", "hover a 1000 ms": "conditions"}
    assert causes["missing"] == {"intro 500 ms": "conditions", "intro 1200 ms": "conditions", **{f"hover a {ms} ms": "not-held" for ms in (100, 300, 1000)}}


def test_the_qa_report_points_to_this_command_only_when_a_slice_failed() -> None:
    from ui_clone.fast.qa_report import build_markdown

    def text(passed: bool) -> str:
        row = {"offset": 0, "pass": passed, "ssim": 0.5, "diffFraction": 0.5}
        return build_markdown({"refUrl": "https://a.test/", "implUrl": "http://b.test/", "pass": passed, "widths": {"1440": {"docHeightRef": 900, "docHeightImpl": 900, "slices": [row]}}})

    assert "ui_clone.fast held https://a.test/ http://b.test/ --from" in text(False)
    assert "ui_clone.fast held" not in text(True)


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
@pytest.mark.parametrize(("left", "cause"), [(1240, "clone"), (1600, "not-held")])
def test_the_pointer_enters_the_visible_part_of_a_wide_target(tmp_path: Path, left: int, cause: str) -> None:
    urls = []
    for name, color in (("reference", "navy"), ("wrong", "red")):
        file = tmp_path / f"{name}.html"
        file.write_text(f"""<style>a{{position:fixed;left:{left}px;top:0;width:800px;height:900px;background:teal}}
a:hover{{background:{color}}}</style><a></a>""", encoding="utf-8")
        urls.append(file.as_uri())
    held.main([*urls, "--hover", "a", "--intro-ms", "100", "--settle-ms", "100", "--out", str(tmp_path / "out")])
    rows = json.loads((tmp_path / "out" / "held.json").read_text(encoding="utf-8"))["slices"]
    assert {row["cause"] for row in rows} == {cause}


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_the_same_random_numbers_show_what_lies_under_random_drawing(tmp_path: Path) -> None:
    page = """<body style="margin:0"><h1 style="margin:200px 0 0 {left}px;font:120px sans-serif">Title</h1>
<canvas id="c" width="1440" height="900" style="position:fixed;inset:0;opacity:.6"></canvas><script>
{first}
const g=c.getContext('2d');for(let i=0;i<4000;i++){{g.fillStyle=`hsl(${{Math.random()*360}} 80% 50%)`;g.fillRect(Math.random()*1440,Math.random()*900,30,30)}}
document.title=new Date().toISOString();</script>"""
    urls = {}
    # The copies draw one more random number first, so a single shared stream would drift.
    for name, left, first in (("reference", 100, ""), ("same", 100, "window.id=Math.random();"), ("moved", 400, "window.id=Math.random();")):
        file = tmp_path / f"{name}.html"
        file.write_text(page.format(left=left, first=first), encoding="utf-8")
        urls[name] = file.as_uri()

    def cause(name: str, *extra: str) -> tuple[str, bool]:
        out = tmp_path / ("-".join([name, *extra]))
        held.main([urls["reference"], urls[name], "--offsets", "0", "--intro-ms", "100", "--out", str(out), *extra])
        row = json.loads((out / "held.json").read_text(encoding="utf-8"))["slices"][0]
        return row["cause"], row["differenceRemains"]

    assert cause("same")[0] == "not-held"
    assert cause("same", "--same-random") == ("conditions", False)
    # The title moved 300 px. That is within the QA limits for a whole screen, so the row must say it.
    assert cause("moved", "--same-random") == ("clone-part", True)


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_a_reveal_without_its_delay_is_found_while_the_page_moves(tmp_path: Path) -> None:
    page = """<body style="margin:0;height:4000px"><style>i{{position:absolute;top:1300px;width:400px;height:400px;background:navy;opacity:0;transition:opacity .4s;transition-delay:{delay}}}.on{{opacity:1}}</style>
<i style="left:100px"></i><i style="left:600px"></i>
<script>const io=new IntersectionObserver(x=>x.forEach(e=>{{if(e.isIntersecting)e.target.classList.add('on')}}));document.querySelectorAll('i').forEach(e=>io.observe(e))</script>"""
    urls = {}
    for name, delay in (("reference", "150ms"), ("same", ".15s"), ("late", "0s")):
        file = tmp_path / f"{name}.html"
        file.write_text(page.format(delay=delay), encoding="utf-8")
        urls[name] = file.as_uri()

    def rows(name: str, *extra: str) -> dict[str, str]:
        out = tmp_path / ("-".join([name, *extra]))
        held.main([urls["reference"], urls[name], "--offsets", "900", "--intro-ms", "100", "--settle-ms", "1000", "--out", str(out), *extra])
        found = json.loads((out / "held.json").read_text(encoding="utf-8"))["slices"]
        return {row["moment"]: "clone" if row["differenceRemains"] else row["cause"] for row in found}

    assert rows("late") == {"900": "conditions"}  # the page has settled, so nothing is left to see
    assert rows("late", "--moving") == {"200 ms after scroll 1": "clone", "900": "conditions"}
    assert rows("same", "--moving") == {"200 ms after scroll 1": "conditions", "900": "conditions"}


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None or shutil.which("ffmpeg") is None, reason="needs Node, ffmpeg and UI_CLONE_CHROMIUM_PATH")
@pytest.mark.parametrize("shadow", [False, True])
def test_a_film_that_the_page_starts_again_is_still_held(tmp_path: Path, shadow: bool) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:r=25:d=6", "-c:v", "libvpx", "-g", "10", str(tmp_path / "film.webm")],
                   check=True, timeout=60)
    page = tmp_path / "page.html"
    player = "const v=document.createElement('video');Object.assign(v,{src:'film.webm',muted:true,autoplay:true,loop:true});"
    root = "p.attachShadow({mode:'open'}).append(v);" if shadow else "p.append(v);"
    page.write_text(f"""<body style="margin:0"><div id="p"></div><script>{player}{root}
v.addEventListener('pause',()=>v.play())</script>""", encoding="utf-8")
    out = tmp_path / "out"
    assert held.main([page.as_uri(), page.as_uri(), "--intro", "100,400", "--intro-ms", "400", "--out", str(out)]) == 0
    rows = json.loads((out / "held.json").read_text(encoding="utf-8"))["slices"]
    films = [film for row in rows for visit in row["visits"].values() for film in visit["films"]]
    assert len(films) == 8 and all(film["held"] for film in films)


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None or shutil.which("ffmpeg") is None, reason="needs Node, ffmpeg and UI_CLONE_CHROMIUM_PATH")
def test_a_film_left_at_the_set_time_is_held_again_and_an_unseen_picture_does_not_block(tmp_path: Path) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x240:r=25:d=6", "-c:v", "libvpx", "-g", "10", str(tmp_path / "film.webm")],
                   check=True, timeout=60)
    page = tmp_path / "page.html"
    page.write_text("""<body style="margin:0"><video src="film.webm" muted autoplay loop playsinline></video>
<div style="opacity:0"><img id="i" width="90" height="90" alt=""></div><script>
Object.defineProperty(i,'complete',{get:()=>false});i.setAttribute('data-src','preview.png')</script>""", encoding="utf-8")
    out = tmp_path / "out"
    assert held.main([page.as_uri(), page.as_uri(), "--intro", "100,300", "--intro-ms", "400", "--out", str(out)]) == 0
    visits = [visit for row in json.loads((out / "held.json").read_text(encoding="utf-8"))["slices"] for visit in row["visits"].values()]
    assert len(visits) == 8 and all(film["held"] for visit in visits for film in visit["films"])
    assert all(visit["imagesReady"] for visit in visits)


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_a_timer_does_not_change_the_frame_in_which_a_strip_starts(tmp_path: Path) -> None:
    page = """<body style="margin:0;height:5000px"><div id="s" style="position:absolute;top:2000px;width:300px;height:600px;background:navy"></div>
<script>{timer}
let x=0,seen=false;new IntersectionObserver(e=>{{seen=e.at(-1).isIntersecting}}).observe(s);
(function f(){{if(seen)s.style.transform=`translateX(${{x+=5}}px)`;requestAnimationFrame(f)}})()</script>"""
    urls = []
    # A copy without the original's analytics timer must start its strip in the same frame.
    for name, timer in (("reference", "setInterval(()=>{},3);"), ("copy", "")):
        file = tmp_path / f"{name}.html"
        file.write_text(page.format(timer=timer), encoding="utf-8")
        urls.append(file.as_uri())
    out = tmp_path / "out"
    assert held.main([*urls, "--offsets", "1800", "--intro-ms", "100", "--out", str(out)]) == 0
    row = json.loads((out / "held.json").read_text(encoding="utf-8"))["slices"][0]
    assert (row["cause"], row["heldPair"]["changedPixels"]) == ("conditions", 0)


def test_a_late_image_is_named(tmp_path: Path) -> None:
    row = held.explain(shots(tmp_path, SAME, imagesReady=False, imagesPending=["/icons/arrow.svg"]))
    assert row["cause"] == "not-held" and any("(/icons/arrow.svg)" in problem for problem in row["problems"])


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_custom_intermediate_times_and_covered_hover(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text("""<body style="margin:0;height:3000px"><button style="margin-top:1200px">Go</button>
<div style="position:fixed;inset:0;background:teal"></div>""")
    out = tmp_path / "new"
    result = held.main([page.as_uri(), page.as_uri(), "--offsets", "900", "--intro-ms", "100",
                        "--moving-at", "320,80,160,80", "--hover", "button", "--out", str(out)])
    assert result == 2
    report = json.loads((out / "held.json").read_text())
    assert report["movingMs"] == [80, 160, 320]
    assert [r["moment"] for r in report["slices"][:4]] == [
        "80 ms after scroll 1", "160 ms after scroll 1", "320 ms after scroll 1", "900"]
    assert [r["cause"] for r in report["slices"]] == ["conditions"] * 4 + ["not-held"] * 3


@pytest.mark.parametrize("times", ["0", "321", "15", "20,30,40,50,60,70,80,90,100"])
def test_reject_invalid_scroll_schedule(tmp_path: Path, times: str) -> None:
    with pytest.raises(SystemExit):
        held.main(["a", "b", "--moving-at", times, "--offsets", "900", "--out", str(tmp_path / "new")])


def test_presented_video_time_is_independent_of_seek(tmp_path: Path) -> None:
    visits = shots(tmp_path, SAME)
    assert held.explain(visits)["videoPresentation"] == "unknown"
    for visit in visits.values():
        visit["films"][0]["presented"] = {"mediaTime": 2.0}
    assert held.explain(visits)["videoPresentation"] == "same-media-times"
    visits["impl-1"]["films"][0]["presented"]["mediaTime"] = 1.8
    assert held.explain(visits)["cause"] == "not-held"


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_horizontal_snap_records_reached_positions_and_rejects_wrong_offset(tmp_path: Path) -> None:
    page = tmp_path / "page.html"
    page.write_text("""<style>main{display:flex;overflow:auto;width:300px;scroll-snap-type:x mandatory}
section{flex:0 0 300px;scroll-snap-align:start;height:100px;background:teal}</style>
<main><section></section><section></section><section></section></main>""")
    out = tmp_path / "new"
    assert held.main([page.as_uri(), page.as_uri(), "--offsets", "250,600", "--intro-ms", "100",
                      "--width", "500", "--height", "300", "--axis", "x", "--scroll-container", "main",
                      "--out", str(out)]) == 2
    first, second = json.loads((out / "held.json").read_text())["slices"]
    assert first["cause"] == "not-held" and second["cause"] == "conditions"
    assert {v["reached"] for v in first["visits"].values()} == {300}
    assert {v["reached"] for v in second["visits"].values()} == {600}


def test_time_budget_grows_with_the_intro_and_the_settles() -> None:
    assert held._budget_s(3, 0, 0) == 180
    assert held._budget_s(3, 12000, 1000) >= 600
    assert held._budget_s(1, 100, 0) < 160




def test_a_small_wrong_target_is_not_hidden_by_the_equal_rest_of_the_window(tmp_path: Path) -> None:
    def hovered(folder: str, tilt: int) -> dict[str, dict[str, Any]]:
        (tmp_path / folder).mkdir()
        taken = {}
        for name in held.VISITS:
            pixels = np.full((900, 1440, 3), 240, dtype=np.uint8)
            top = 400 + (tilt if name.startswith("impl") else 0)
            pixels[top:top + 40, 600:760] = (240, 110, 200)
            file = tmp_path / folder / f"{name}.png"
            Image.fromarray(pixels).save(file)
            taken[name] = {"file": str(file), "reached": 0, "imagesReady": True, "fontsReady": True, "films": [],
                           "hoverFound": True, "hoverInView": True, "hoverBox": [600, 400, 760, 440]}
        return taken

    wrong = held.explain(hovered("wrong", 12))
    assert held.within_limits(wrong["heldPair"]) and wrong["cause"] == "clone"
    assert "around the hovered target" in wrong["explanation"]
    assert wrong["hoverTarget"]["box"] == [600, 400, 760, 452]
    assert held.explain(hovered("same", 0))["cause"] == "conditions"


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_a_click_that_reloads_the_page_is_followed(tmp_path: Path) -> None:
    file = tmp_path / "page.html"
    file.write_text("""<body style="margin:0;background:teal"><button onclick="setTimeout(() => {
location.search = 'done'; }, 100)">Weiger</button><script>if (location.search) document.body.innerHTML = '<p>Welcome</p>';</script>""",
                    encoding="utf-8")
    out = tmp_path / "out"
    assert held.main([file.as_uri(), file.as_uri(), "--click", "button", "--offsets", "0", "--intro-ms", "100",
                      "--settle-ms", "100", "--out", str(out)]) == 0
    row = json.loads((out / "held.json").read_text(encoding="utf-8"))["slices"][0]
    with Image.open(row["visits"]["ref-1"]["file"]) as image:
        # Teal everywhere in the button's corner: the picture shows the page after the reload.
        assert image.convert("RGB").getpixel((4, 4)) == (0, 128, 128)


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_a_press_is_compared_while_a_menu_opens_and_closes(tmp_path: Path) -> None:
    page = """<body style="margin:0;height:3000px"><style>#m{{position:fixed;top:200px;left:0;width:600px;height:600px;background:navy;transform:translateX(-600px);transition:transform {time} linear}}.on #m{{transform:none}}</style>
<button id="b" style="position:fixed;top:20px;left:20px;width:100px;height:60px" onclick="document.body.classList.toggle('on')"></button><div id="m"></div>"""
    urls = {}
    for name, time in (("reference", "500ms"), ("same", ".5s"), ("slow", "900ms")):
        file = tmp_path / f"{name}.html"
        file.write_text(page.format(time=time), encoding="utf-8")
        urls[name] = file.as_uri()

    def pressed(name: str) -> tuple[int, dict[str, str]]:
        out = tmp_path / name
        code = held.main([urls["reference"], urls[name], "--press", "#b", "--press", "#b", "--intro-ms", "100", "--settle-ms", "200", "--out", str(out)])
        found = json.loads((out / "held.json").read_text(encoding="utf-8"))["slices"]
        return code, {row["moment"]: row["cause"] for row in found}

    moments = [f"press {turn} #b {ms} ms" for turn in (1, 2) for ms in (100, 300, 1000)]
    assert pressed("same") == (0, dict.fromkeys(moments, "conditions"))
    code, causes = pressed("slow")
    assert code == 3
    assert [causes[moment] for moment in moments if moment.endswith("1000 ms")] == ["conditions", "conditions"]
    assert all(causes[moment].startswith("clone") for moment in moments if not moment.endswith("1000 ms"))
    with Image.open(tmp_path / "same" / "ref-1-2.png") as opened, Image.open(tmp_path / "same" / "ref-1-5.png") as closed:
        assert opened.convert("RGB").getpixel((300, 500)) == (0, 0, 128) and closed.convert("RGB").getpixel((300, 500)) == (255, 255, 255)


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_a_lazy_film_without_an_address_is_nothing_to_hold(tmp_path: Path) -> None:
    file = tmp_path / "page.html"
    file.write_text('<video width="400" height="300"><source src=""></video><video width="400" height="300" data-src="later.mp4"></video>', encoding="utf-8")
    out = tmp_path / "out"
    assert held.main([file.as_uri(), file.as_uri(), "--offsets", "0", "--intro-ms", "100", "--settle-ms", "100", "--out", str(out)]) == 0
    broken = tmp_path / "broken.html"
    broken.write_text('<video width="400" height="300" src="missing.mp4"></video>', encoding="utf-8")
    assert held.main([broken.as_uri(), broken.as_uri(), "--offsets", "0", "--intro-ms", "100", "--settle-ms", "100", "--out", str(tmp_path / "bad")]) == 2


def test_an_offset_that_no_visit_reached_is_not_compared(tmp_path: Path) -> None:
    top = shots(tmp_path, SAME)
    for shot in top.values():
        shot["reached"] = 0
    row = held.explain(top, asked=1360)
    assert row["cause"] == "not-held" and "no visit left the top" in row["problems"][0]
    assert held.explain(top, asked=0)["cause"] == held.explain(top)["cause"] == "conditions"
    assert held.explain(shots(tmp_path, SAME), asked=1360)["cause"] == "conditions"


@pytest.mark.skipif(not CHROMIUM or shutil.which("node") is None, reason="needs Node and UI_CLONE_CHROMIUM_PATH")
def test_a_page_that_scrolls_by_its_own_code_is_compared_with_the_wheel(tmp_path: Path) -> None:
    urls = []
    for name, color in (("reference", "navy"), ("wrong", "red")):
        file = tmp_path / f"{name}.html"
        file.write_text(f"""<style>body{{margin:0;overflow:hidden}}#s{{position:fixed;inset:0}}#s div{{height:900px;background:teal}}
#s div+div{{background:{color}}}</style><div id="s"><div></div><div></div></div><script>let y=0;
addEventListener('wheel',e=>{{y=Math.min(900,y+e.deltaY);s.style.transform=`translateY(${{-y}}px)`}})</script>""", encoding="utf-8")
        urls.append(file.as_uri())
    held.main([*urls, "--offsets", "900", "--wheel", "0,900", "--intro-ms", "100", "--settle-ms", "100", "--out", str(tmp_path / "out")])
    rows = json.loads((tmp_path / "out" / "held.json").read_text(encoding="utf-8"))["slices"]
    assert {row["moment"]: row["cause"] for row in rows} == {"900": "not-held", "wheel 0 px": "conditions", "wheel 900 px": "clone"}


@pytest.mark.parametrize(("boxes", "said"), [([[0, 542, 1440, 874]] * 3 + [[0, 0, 9, 9]], True), ([[0, 542, 1440, 874]] * 2, False), ([None] * 4, False)])
def test_one_fixed_element_that_differs_everywhere_is_named(boxes: list[Any], said: bool) -> None:
    same = {"ssim": 1.0}
    rows = [{"moment": str(at), "cause": "clone", "explanation": "", "problems": [], "samePage": {"reference": same, "implementation": same},
             "heldPair": {"box": box, "ssim": 0.5, "changedPixels": 9}} for at, box in enumerate(boxes)]
    text = held.markdown({"sameRandom": False, "slices": rows})
    assert ("differs in 3 rows" in text and "--click" in text) is said


def test_canvas_video_without_a_clock_receipt_prevents_a_held_diagnosis(tmp_path: Path) -> None:
    visits = shots(tmp_path, SAME)
    for visit in visits.values():
        visit["films"] = []
    assert held.explain(visits)["videoPresentation"] == "no-video"
    visits["ref-2"]["unheldCanvasVideos"] = 1
    row = held.explain(visits)
    assert (row["cause"], row["videoPresentation"]) == ("not-held", "unknown")
    assert any("canvas" in issue and "reference" in issue for issue in row["problems"])
    for visit in visits.values():
        visit["films"] = [{"held": True, "presented": {"mediaTime": 2.0}}]
    assert held.explain(visits)["videoLag"]["status"] == "unknown"


def test_a_press_that_leaves_the_page_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    failed = subprocess.CompletedProcess([], 1, "", "triggerUncaughtException\njsHandle.evaluate: Execution context was destroyed, most likely because of a navigation")
    monkeypatch.setattr(held.subprocess, "run", lambda *_a, **_k: failed)
    pages = ["http://a.test", "http://b.test", "--offsets", "0"]
    assert held.main([*pages, "--press", "a", "--out", str(tmp_path / "one")]) == 1
    assert "may be a link" in capsys.readouterr().err
    assert held.main([*pages, "--out", str(tmp_path / "two")]) == 1
    assert "triggerUncaughtException" in capsys.readouterr().err


def test_a_negative_wheel_distance_is_explained(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        held.main(["http://a.test", "http://b.test", "--wheel", "400,-300", "--out", str(tmp_path / "out")])
    assert "negative ones are not supported" in capsys.readouterr().err
