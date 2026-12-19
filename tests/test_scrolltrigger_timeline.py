"""Diagnostic ScrollTrigger comparisons never infer acceptance from missing data."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any, cast

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = (ROOT / "scripts/extract/scrolltrigger-timeline.mjs").as_uri()


def node(source: str, data: Any = None) -> Any:
    result = subprocess.run(
        ["node", "--input-type=module", "-e", source],
        input=json.dumps(data),
        text=True,
        capture_output=True,
        timeout=15,
        check=True,
        cwd=ROOT,
    )
    return json.loads(result.stdout)


def evidence() -> dict[str, Any]:
    animation = {
        "kind": "tween",
        "paused": False,
        "reversed": False,
        "targets": [{"id": "card", "uniqueId": True, "connected": True}],
        "timing": {
            key: 1
            for key in [
                "startTime",
                "duration",
                "totalDuration",
                "delay",
                "time",
                "totalTime",
                "progress",
                "totalProgress",
                "timeScale",
                "repeat",
                "repeatDelay",
            ]
        },
        "stagger": 0.2,
        "ease": "none",
        "easeStatus": "literal",
        "children": [],
    }
    trigger = {
        "identity": "unique",
        "scroller": {"root": True, "horizontal": False},
        "start": 0,
        "end": 1000,
        "progress": 0.5,
        "pin": None,
        "pinState": None,
        "scrub": 0.2,
        "animation": animation,
    }
    samples = [
        {
            "status": "observed",
            "truncated": False,
            "issues": [],
            "baseIssues": [],
            "leg": leg,
            "requestedY": y,
            "actualY": y,
            "viewport": {"innerWidth": 1000, "innerHeight": 800},
            "triggers": [copy.deepcopy(trigger)],
        }
        for leg, y in [("forward", 0), ("forward", 500), ("return", 0)]
    ]
    return {
        "schemaVersion": 1,
        "kind": "scrolltrigger-timeline",
        "plan": {"positions": [0, 500], "returnTrip": True, "settleMs": 250},
        "samples": samples,
    }


def compare(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return cast(
        dict[str, Any],
        node(
            f'import {{compareTimelines}} from {json.dumps(MODULE)}; let data=""; for await(const chunk of process.stdin)data+=chunk; const [a,b]=JSON.parse(data); console.log(JSON.stringify(compareTimelines(a,b)));',
            [left, right],
        ),
    )


def test_complete_samples_remain_diagnostic() -> None:
    result = compare(evidence(), evidence())
    assert result["status"] == "no-observed-difference"
    assert result["diagnosticOnly"] is True
    assert "acceptanceEligible" not in result


@pytest.mark.parametrize(
    "change",
    ["missing", "duplicate", "clamped", "viewport", "truncated", "unknown", "missing-runtime"],
)
def test_uncertainty_stays_incomplete(change: str) -> None:
    reference = evidence()
    candidate = copy.deepcopy(reference)
    sample = candidate["samples"][1]
    if change == "missing":
        sample["triggers"] = []
    elif change == "duplicate":
        sample["triggers"] *= 2
    elif change == "clamped":
        sample["actualY"] = 25
    elif change == "viewport":
        sample["viewport"]["innerWidth"] = 900
    elif change == "truncated":
        sample["truncated"] = True
    elif change == "unknown":
        sample["triggers"][0]["animation"]["timing"]["duration"] = None
    else:
        sample["status"] = "not-exposed"
    result = compare(reference, candidate)
    assert result["status"] == "incomplete"
    assert result["issues"] or result["unknown"]


def test_nested_child_timing_and_return_trip_regression() -> None:
    reference = evidence()
    parent = reference["samples"][2]["triggers"][0]["animation"]
    parent["children"] = [copy.deepcopy(parent)]
    candidate = copy.deepcopy(reference)
    candidate["samples"][2]["triggers"][0]["animation"]["children"][0]["timing"]["duration"] = 2
    result = compare(reference, candidate)
    assert result["status"] == "observed-differences"
    assert any(
        "samples.2." in item["key"] and "children.0.duration" in item["key"]
        for item in result["differences"]
    )


def test_reader_uses_public_direct_children_and_missing_api() -> None:
    result = node(f"""import {{collectScrollTriggerTimelines}} from {json.dumps(MODULE)};
    globalThis.window={{scrollY:42}}; globalThis.document={{}};
    const missing=collectScrollTriggerTimelines({{}});
    const calls=[];
    const child={{vars:{{stagger:0.2,ease:'none'}},targets:()=>[],duration:()=>1}};
    const timeline={{vars:{{}},getChildren:(...args)=>{{calls.push(args);return [child]}},duration:()=>1}};
    window.ScrollTrigger={{version:'test',getAll:()=>[{{animation:timeline,vars:{{scrub:true}},start:0,end:100,progress:0.42,scroll:()=>42}}]}};
    const observed=collectScrollTriggerTimelines({{}});
    console.log(JSON.stringify({{missing,observed,calls}}));""")
    assert result["missing"]["status"] == "not-exposed"
    assert result["calls"] == [[False, True, True]]
    tree = result["observed"]["triggers"][0]["animation"]
    assert tree["children"][0]["stagger"] == 0.2
    assert result["observed"]["triggers"][0]["identityStatus"] == "missing-or-ambiguous"


def test_no_runtime_injection_or_animation_seek() -> None:
    text = (ROOT / "scripts/extract/scrolltrigger-timeline.mjs").read_text()
    assert "addScriptTag" not in text
    assert ".refresh(" not in text
    assert ".seek(" not in text
    assert "collectMotionSignals" in text
    assert "flag: 'wx'" in text


def test_missing_sample_and_ambiguous_child_target() -> None:
    reference = evidence()
    candidate = copy.deepcopy(reference)
    candidate["samples"][0] = None
    assert compare(reference, candidate)["status"] == "incomplete"
    candidate = copy.deepcopy(reference)
    candidate["samples"][1]["triggers"][0]["animation"]["targets"][0]["uniqueId"] = False
    result = compare(reference, candidate)
    assert result["status"] == "incomplete"
    assert any("ambiguous-animation-target" in issue for issue in result["issues"])


@pytest.mark.parametrize(
    "text", ["", " ", ",100", "0,", "0,,100", "0, ,100", "0", "10,0", "0,0", "0,NaN"]
)
def test_cli_positions_reject_empty_and_nonincreasing_entries(text: str) -> None:
    result = node(f"""import {{parsePositions}} from {json.dumps(MODULE)};
    let rejected=false;try{{parsePositions({json.dumps(text)})}}catch{{rejected=true}}
    console.log(JSON.stringify(rejected));""")
    assert result is True


@pytest.mark.parametrize(
    "change",
    [
        "missing-return",
        "missing-forward",
        "repeated-step",
        "wrong-leg",
        "invalid-plan",
        "truncated",
    ],
)
def test_same_missing_or_invalid_samples_on_both_arms_stay_incomplete(change: str) -> None:
    report = evidence()
    if change == "missing-return":
        report["samples"].pop()
    elif change == "missing-forward":
        report["samples"].pop(0)
    elif change == "repeated-step":
        report["samples"][1] = copy.deepcopy(report["samples"][0])
    elif change == "wrong-leg":
        report["samples"][2]["leg"] = "forward"
    elif change == "invalid-plan":
        report["plan"]["positions"] = [0, 0]
    else:
        report["samples"][1]["truncated"] = True
    result = compare(report, copy.deepcopy(report))
    assert result["status"] == "incomplete"
    assert result["issues"]


def test_plan_direction_and_library_default_return() -> None:
    result = node(f"""import {{timelineSteps,captureTimeline}} from {json.dumps(MODULE)};
    const plan={{positions:[0,100,200],returnTrip:false,settleMs:0}};
    const forward=timelineSteps(plan),both=timelineSteps({{...plan,returnTrip:true}});
    let invalid=false;try{{await captureTimeline({{}},{{positions:[0,0]}})}}catch(e){{invalid=e.message==='Invalid bounded capture plan'}}
    console.log(JSON.stringify({{forward,both,invalid}}));""")
    assert [step["leg"] for step in result["forward"]] == ["forward"] * 3
    assert [step["y"] for step in result["both"]] == [0, 100, 200, 100, 0]
    assert result["invalid"] is True


def test_invalid_cli_positions_fail_before_browser_launch(tmp_path: Path) -> None:
    output = tmp_path / "must-not-exist.json"
    proc = subprocess.run(
        [
            "node",
            str(ROOT / "scripts/extract/scrolltrigger-timeline.mjs"),
            "capture",
            "--url",
            "http://127.0.0.1:1",
            "--positions",
            "0,,200",
            "--out",
            str(output),
        ],
        capture_output=True,
        timeout=15,
        text=True,
        cwd=ROOT,
    )
    assert proc.returncode != 0
    assert "Expected nonempty numeric positions" in proc.stderr
    assert not output.exists()


def reconstruction_sample() -> dict[str, Any]:
    sample: dict[str, Any] = copy.deepcopy(evidence()["samples"][0])
    trigger = sample["triggers"][0]
    trigger.update(
        trigger={"id": "scene", "uniqueId": True, "connected": True},
        authoredStart="top top",
        authoredEnd="+=1200",
        dynamicRange=False,
        configuration={
            "vars": {"pinSpacing": False, "toggleActions": "play reverse play reverse"},
            "unsupported": [],
        },
    )
    child = trigger["animation"]
    child["timing"].update(startTime=1.4, delay=0.2, timeScale=0.5)
    child["declaration"] = {
        "vars": {
            "duration": 0.8,
            "ease": "power3.out",
            "delay": 0.2,
            "startAt": {"y": 100, "opacity": 0},
            "y": 0,
            "opacity": 1,
            "stagger": 0.12,
        },
        "unsupported": [],
    }
    trigger["animation"] = {
        "kind": "timeline",
        "declaration": {"vars": {"repeat": 2, "yoyo": True}, "unsupported": []},
        "timing": {"startTime": 0, "delay": 0, "timeScale": 1},
        "reversed": False,
        "paused": False,
        "children": [child],
    }
    return sample


def test_reconstruction_executes_nested_from_to_without_double_delay() -> None:
    result = node(
        f"""import {{reconstructTimelines}} from {json.dumps(MODULE)};
    const input=JSON.parse(await new Promise(resolve=>{{let s='';process.stdin.on('data',c=>s+=c);process.stdin.on('end',()=>resolve(s))}}));
    const report=reconstructTimelines(input),calls=[];
    const animation=name=>({{timeScale:value=>calls.push(['scale',name,value]),add:(child,at)=>calls.push(['add',at]),paused:value=>calls.push(['paused',value])}});
    const gsap={{timeline:vars=>{{calls.push(['timeline',vars]);return animation('timeline')}},
      fromTo:(targets,from,to)=>{{calls.push(['fromTo',targets,from,to]);return animation('tween')}}}};
    const ScrollTrigger={{create:vars=>calls.push(['trigger',vars])}};
    const root={{querySelectorAll:selector=>[{{selector,isConnected:true,tagName:selector.includes('scene')?'SECTION':'DIV'}}]}};
    if(report.code) Function('return ('+report.code+')')()(gsap,ScrollTrigger,root);
    console.log(JSON.stringify({{report,calls}}));""",
        reconstruction_sample(),
    )
    assert result["report"]["status"] == "ready"
    calls = result["calls"]
    tween = next(call for call in calls if call[0] == "fromTo")
    assert tween[2] == {"y": 100, "opacity": 0}
    assert tween[3]["duration"] == 0.8
    assert tween[3]["stagger"] == 0.12
    assert ["scale", "tween", 0.5] in calls
    assert next(call for call in calls if call[0] == "add")[1] == pytest.approx(1.2)
    assert calls[0] == ["timeline", {"repeat": 2, "yoyo": True}]
    trigger = next(call for call in calls if call[0] == "trigger")[1]
    assert trigger["start"] == "top top"
    assert trigger["end"] == "+=1200"
    assert trigger["pinSpacing"] is False
    assert trigger["toggleActions"] == "play reverse play reverse"


@pytest.mark.parametrize(
    "change", ["function", "ambiguous", "dynamic", "old-capture", "ease", "reversed"]
)
def test_reconstruction_blocks_unsupported_information(change: str) -> None:
    sample = reconstruction_sample()
    trigger = sample["triggers"][0]
    child = trigger["animation"]["children"][0]
    if change == "function":
        child["declaration"]["unsupported"] = ["y"]
    elif change == "ambiguous":
        child["targets"][0]["uniqueId"] = False
    elif change == "dynamic":
        trigger["dynamicRange"] = True
    elif change == "old-capture":
        del child["declaration"]
    elif change == "ease":
        del child["declaration"]["vars"]["ease"]
    else:
        child["reversed"] = True
    result = node(
        f"""import {{reconstructTimelines}} from {json.dumps(MODULE)};
    let input='';for await(const chunk of process.stdin)input+=chunk;
    console.log(JSON.stringify(reconstructTimelines(JSON.parse(input))));""",
        sample,
    )
    assert result["status"] == "blocked"
    assert result["code"] is None
    assert result["issues"]


@pytest.mark.parametrize("run_backwards", [True, 1])
def test_gsap_from_normalized_run_backwards_is_preserved(run_backwards: bool | int) -> None:
    sample = reconstruction_sample()
    declaration = sample["triggers"][0]["animation"]["children"][0]["declaration"]
    declaration["vars"].pop("startAt")
    declaration["vars"]["runBackwards"] = run_backwards
    result = node(
        f"""import {{reconstructTimelines}} from {json.dumps(MODULE)};
    let input='';for await(const chunk of process.stdin)input+=chunk;
    console.log(JSON.stringify(reconstructTimelines(JSON.parse(input))));""",
        sample,
    )
    assert result["status"] == "ready"
    assert "gsap.from(" in result["code"]
    assert "gsap.to(" not in result["code"]


def test_reader_preserves_motion_declarations_without_invoking_functions() -> None:
    result = node(f"""import {{collectScrollTriggerTimelines}} from {json.dumps(MODULE)};
    let invoked=false;
    const tween={{vars:{{duration:0.8,ease:'none',y:()=>{{invoked=true;return 100}},startAt:{{opacity:0}}}},targets:()=>[]}};
    globalThis.window={{scrollY:0,ScrollTrigger:{{getAll:()=>[{{animation:tween,vars:{{pinSpacing:false}}}}]}}}};
    globalThis.document={{}};
    const data=collectScrollTriggerTimelines({{}});
    console.log(JSON.stringify({{invoked,trigger:data.triggers[0]}}));""")
    assert result["invoked"] is False
    declaration = result["trigger"]["animation"]["declaration"]
    assert declaration["vars"]["startAt"] == {"opacity": 0}
    assert declaration["unsupported"] == ["y"]
    assert result["trigger"]["configuration"]["vars"]["pinSpacing"] is False


def test_authored_motion_values_and_trigger_options_are_compared() -> None:
    reference = evidence()
    for sample in reference["samples"]:
        sample["triggers"][0]["animation"]["declaration"] = {
            "vars": {"y": 100, "duration": 1, "ease": "none"},
            "unsupported": [],
        }
        sample["triggers"][0]["configuration"] = {"vars": {"pinSpacing": False}, "unsupported": []}
    candidate = copy.deepcopy(reference)
    candidate["samples"][1]["triggers"][0]["animation"]["declaration"]["vars"]["y"] = 200
    candidate["samples"][1]["triggers"][0]["configuration"]["vars"]["pinSpacing"] = True
    report = compare(reference, candidate)
    assert report["status"] == "observed-differences"
    assert any(row["key"].endswith(".declaration") for row in report["differences"])
    assert any(row["key"].endswith(".configuration") for row in report["differences"])
    candidate["samples"][1]["triggers"][0]["animation"]["declaration"]["unsupported"] = ["y"]
    assert compare(reference, candidate)["status"] == "incomplete"


def test_reconstruction_cli_writes_new_provenance_bound_report(tmp_path: Path) -> None:
    source, output = tmp_path / "sample.json", tmp_path / "reconstruction.json"
    source.write_text(json.dumps(reconstruction_sample()))
    command = [
        "node",
        str(ROOT / "scripts/extract/scrolltrigger-timeline.mjs"),
        "reconstruct",
        "--input",
        str(source),
        "--out",
        str(output),
    ]
    first = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert first.returncode == 0, first.stderr
    report = json.loads(output.read_text())
    assert report["status"] == "ready"
    assert len(report["input"]["sha256"]) == 64
    assert "acceptanceEligible" not in report
    second = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=15)
    assert second.returncode != 0
    assert "EEXIST" in second.stderr


def test_capture_verified_data_attribute_and_class_without_positional_guess() -> None:
    result = node(f"""import {{collectScrollTriggerTimelines}} from {json.dumps(MODULE)};
    const scene={{tagName:'SECTION',id:'',isConnected:true,classList:[],getAttribute:key=>key==='data-testid'?'hero-scene':null}};
    const card={{tagName:'ARTICLE',id:'',isConnected:true,classList:['is-active','hero-card'],getAttribute:()=>null}};
    const duplicate={{tagName:'ARTICLE',id:'',isConnected:true,classList:['shared'],getAttribute:()=>null}};
    globalThis.document={{querySelectorAll:selector=>selector==='section[data-testid="hero-scene"]'?[scene]:selector==='article.hero-card'?[card]:selector==='article.shared'?[duplicate,card]:[]}};
    globalThis.window={{scrollY:0,ScrollTrigger:{{getAll:()=>[{{trigger:scene,vars:{{}},animation:{{vars:{{duration:1,ease:'none'}},targets:()=>[card,duplicate]}}}}]}}}};
    console.log(JSON.stringify(collectScrollTriggerTimelines({{}})));""")
    trigger = result["triggers"][0]
    assert trigger["identityStatus"] == "unique-selector-verified"
    assert trigger["trigger"]["selectorKind"] == "data-attribute"
    targets = trigger["animation"]["targets"]
    assert targets[0]["selector"] == "article.hero-card"
    assert targets[0]["selectorKind"] == "class"
    assert targets[1]["selectorStatus"] == "missing-or-ambiguous"
    assert "nth-" not in json.dumps(result)


@pytest.mark.parametrize("failure", [None, "duplicate", "stale", "wrong-tag"])
def test_selector_preflight_fails_before_animation_mutation(failure: str | None) -> None:
    sample = reconstruction_sample()
    trigger = sample["triggers"][0]
    trigger["trigger"] = {
        "tag": "section",
        "connected": True,
        "uniqueId": False,
        "selector": 'section[data-testid="hero"]',
        "selectorStatus": "unique-selector-verified",
    }
    trigger["animation"]["children"][0]["targets"] = [
        {
            "tag": "article",
            "connected": True,
            "uniqueId": False,
            "selector": "article.hero-card",
            "selectorStatus": "unique-selector-verified",
        }
    ]
    result = node(
        f"""import {{reconstructTimelines}} from {json.dumps(MODULE)};
    let text='';for await(const chunk of process.stdin)text+=chunk;
    const report=reconstructTimelines(JSON.parse(text)),failure={json.dumps(failure)};
    let calls=0,error=null;
    const animation={{timeScale:()=>{{}},add:()=>{{}}}};
    const gsap={{timeline:()=>{{calls++;return animation}},fromTo:()=>{{calls++;return animation}}}};
    const root={{querySelectorAll:selector=>{{const card=selector.includes('hero-card');
      const n={{isConnected:!(card&&failure==='stale'),tagName:card?(failure==='wrong-tag'?'DIV':'ARTICLE'):'SECTION'}};
      return card&&failure==='duplicate'?[n,n]:[n]}}}};
    try{{if(report.code)Function('return ('+report.code+')')()(gsap,{{create:()=>{{}}}},root)}}catch(e){{error=e.message}}
    console.log(JSON.stringify({{report,calls,error}}));""",
        sample,
    )
    assert result["report"]["status"] == "ready"
    if failure:
        assert result["calls"] == 0
        assert "stale" in result["error"]
    else:
        assert result["calls"] == 2
        assert result["error"] is None


@pytest.mark.parametrize("hazard", ["__proto__", "constructor", "prototype"])
def test_reconstruction_rejects_object_key_hazards(hazard: str) -> None:
    sample = reconstruction_sample()
    sample["triggers"][0]["animation"]["children"][0]["declaration"]["vars"]["startAt"][hazard] = {
        "polluted": True
    }
    result = node(
        f"""import {{reconstructTimelines}} from {json.dumps(MODULE)};
    let text='';for await(const chunk of process.stdin)text+=chunk;
    console.log(JSON.stringify(reconstructTimelines(JSON.parse(text))));""",
        sample,
    )
    assert result["status"] == "blocked"
    assert result["code"] is None
    assert any("unsafe" in item for item in result["issues"])


def test_capture_declaration_accessors_are_not_executed() -> None:
    result = node(f"""import {{collectScrollTriggerTimelines}} from {json.dumps(MODULE)};
    let calls=0;
    const start={{}};Object.defineProperty(start,'opacity',{{enumerable:true,get:()=>{{calls++;return 0}}}});
    const vars={{duration:1,ease:'none',startAt:start}};
    Object.defineProperty(vars,'y',{{enumerable:true,get:()=>{{calls++;return 100}}}});
    globalThis.window={{scrollY:0,ScrollTrigger:{{getAll:()=>[{{vars:{{}},animation:{{vars,targets:()=>[]}}}}]}}}};
    globalThis.document={{}};
    const observed=collectScrollTriggerTimelines({{}});
    console.log(JSON.stringify({{calls,declaration:observed.triggers[0].animation.declaration}}));""")
    assert result["calls"] == 0
    assert set(result["declaration"]["unsupported"]) == {"startAt.opacity", "y"}
