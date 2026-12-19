#!/usr/bin/env python3
"""Compare an instantaneous text underline when video cannot resolve its pixels.

This deliberately excludes transitions, descendants, media, and other effects.
It uses real pointer hover and preserves screenshots and state receipts.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops

STYLE_KEYS = (
    "color",
    "font",
    "letterSpacing",
    "lineHeight",
    "textDecorationLine",
    "textDecorationColor",
    "textDecorationStyle",
    "textDecorationThickness",
    "textUnderlineOffset",
    "opacity",
    "transform",
    "backgroundColor",
)


def evaluate(states: dict[str, Any], images: dict[str, Image.Image]) -> tuple[int, str]:
    """Fail closed unless a reversible, stable, painted underline matches."""
    for side in ("ref", "impl"):
        rows = [states[f"{side}-{phase}"] for phase in ("idle", "hover", "stable", "leave")]
        if any(not row.get("eligible") or not row.get("visible") for row in rows):
            return 2, "target is not an eligible instantaneous text-only effect"
        if len({json.dumps(row.get("identity"), sort_keys=True) for row in rows}) != 1:
            return 2, "target identity changed"
        if len({json.dumps(row.get("rect"), sort_keys=True) for row in rows}) != 1:
            return 2, "target moved during hover"
        idle, hover, stable, leave = [row["style"] for row in rows]
        if idle != leave or hover != stable:
            return 2, "state is not stable and reversible"
        changed = {key for key in idle if idle[key] != hover.get(key)}
        if (
            changed != {"textDecorationLine"}
            or idle["textDecorationLine"] != "none"
            or hover["textDecorationLine"] != "underline"
        ):
            return 2, "effect is not an isolated none-to-underline change"
        if (
            len({images[f"{side}-{phase}"].size for phase in ("idle", "hover", "stable", "leave")})
            != 1
        ):
            return 2, "target geometry changed"
        if ImageChops.difference(images[f"{side}-hover"], images[f"{side}-stable"]).getbbox():
            return 2, "hover pixels remain dynamic"
        if ImageChops.difference(images[f"{side}-idle"], images[f"{side}-leave"]).getbbox():
            return 2, "leave pixels did not restore"
        if not ImageChops.difference(images[f"{side}-idle"], images[f"{side}-hover"]).getbbox():
            return 2, "reference or implementation change is not painted"
    for phase in ("idle", "hover", "stable", "leave"):
        if states[f"ref-{phase}"].get("identity") != states[f"impl-{phase}"].get("identity"):
            return 1, "target identity differs"
        if states[f"ref-{phase}"]["style"] != states[f"impl-{phase}"]["style"]:
            return 1, "computed style differs"
        ref, impl = images[f"ref-{phase}"], images[f"impl-{phase}"]
        if ref.size != impl.size:
            return 1, "target dimensions differ"
        # Small effects cannot use a whole-frame ratio that hides their pixels.
        # Exact local raster agreement is conservative and avoids a new threshold.
        if ImageChops.difference(ref, impl).getbbox():
            return 1, "target-local pixels differ"
    return 0, "stable painted underline matches before, during, and after real hover"


def capture(
    url: str,
    session: str,
    selector: str,
    out: Path,
    side: str,
    width: int,
    height: int,
    *,
    states: dict[str, Any] | None = None,
    images: dict[str, Image.Image] | None = None,
) -> tuple[dict[str, Any], dict[str, Image.Image]]:
    def ab(*args: str) -> str:
        return subprocess.run(
            ["agent-browser", "--session", session, *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=45,
        ).stdout

    def state() -> dict[str, Any]:
        script = """(() => {
 const nodes=document.querySelectorAll(SELECTOR); const el=nodes[0];
 if(nodes.length!==1 || !el) return {eligible:false,visible:false};
 const c=getComputedStyle(el), r=el.getBoundingClientRect();
 const zero=v=>v.split(',').every(x=>Number.parseFloat(x)===0);
 const layers=[c,getComputedStyle(el,'::before'),getComputedStyle(el,'::after')];
 let hoverRules=0, safeRules=true; const unsafeRules=[], unreadableSheets=[];
 const walk=rules=>{ for(const rule of rules) {
   if(rule.selectorText && rule.selectorText.includes(':hover')) {
     for(const part of rule.selectorText.split(',')) {
       try { if(part.includes(':hover') && el.matches(part.replaceAll(':hover',''))) {
         hoverRules++;
         if([...rule.style].some(p=>!['text-decoration','text-decoration-line','text-decoration-color','text-decoration-style','text-decoration-thickness'].includes(p))) {safeRules=false;unsafeRules.push({selector:part,style:rule.style.cssText});}
       }} catch(error) { safeRules=false;unsafeRules.push({selector:part,error:String(error)}); }
     }
   }
   if(rule.cssRules) walk(rule.cssRules);
 }};
 for(const sheet of document.styleSheets) { try { walk(sheet.cssRules); } catch(error) { safeRules=false;unreadableSheets.push({href:sheet.href,error:String(error)}); } }
 const eligible=hoverRules>0 && safeRules && el.children.length===0 && !!el.textContent.trim() &&
 layers.every(s=>zero(s.transitionDuration)&&zero(s.transitionDelay)&&s.animationName==='none') &&
 el.getAnimations({subtree:true}).every(a=>a.playState==='finished');
 return {eligible,visible:r.width>0&&r.height>0&&r.top>=0&&r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth,
 identity:{tag:el.tagName,text:el.textContent},selector:SELECTOR,style:Object.fromEntries(KEYS.map(k=>[k,c[k]])),rect:{x:r.x,y:r.y,width:r.width,height:r.height},
 diagnostics:{hoverRules,safeRules,unsafeRules,unreadableSheets,childCount:el.children.length,
 layers:layers.map(s=>({duration:s.transitionDuration,delay:s.transitionDelay,animation:s.animationName})),
 animations:el.getAnimations({subtree:true}).map(a=>({state:a.playState}))},dpr:devicePixelRatio}; })()""".replace(
            "SELECTOR", json.dumps(selector)
        ).replace("KEYS", json.dumps(STYLE_KEYS))
        raw = ab("eval", script)
        value = json.loads(raw)
        if isinstance(value, str):
            value = json.loads(value)
        if not isinstance(value, dict):
            raise ValueError("state capture did not return an object")
        return dict(value)

    # Write through to caller-owned collectors so an ineligible or failed
    # capture retains every observed state in the final diagnostic receipt.
    rows: dict[str, Any] = {} if states is None else states
    pictures: dict[str, Image.Image] = {} if images is None else images
    try:
        ab("set", "viewport", str(width), str(height))
        ab("open", url)
        ab("wait", "1000")
        ab("eval", "(() => document.fonts.ready.then(() => true))()")
        # Match the video comparator's first visible target, then lock a unique
        # structural selector so a broad CSS selector cannot hover another node.
        resolved = ab(
            "eval",
            """(() => {
 const e=[...document.querySelectorAll(SELECTOR)].find(n=>{const r=n.getBoundingClientRect();return r.width>0&&r.height>0;});
 if(!e)return null; const parts=[]; for(let n=e;n&&n.nodeType===1;n=n.parentElement){
 const siblings=n.parentElement?[...n.parentElement.children].filter(x=>x.tagName===n.tagName):[n];
 parts.unshift(n.tagName.toLowerCase()+':nth-of-type('+(siblings.indexOf(n)+1)+')'); }
 return parts.join(' > '); })()""".replace("SELECTOR", json.dumps(selector)),
        )
        selected = json.loads(resolved)
        if not isinstance(selected, str) or not selected:
            raise ValueError("no visible target")
        selector = selected
        ab(
            "eval",
            "(() => { const e=document.querySelector("
            + json.dumps(selector)
            + "); if(e)e.scrollIntoView({block:'center',behavior:'instant'}); })()",
        )
        ab("mouse", "move", "0", "0")
        for phase in ("idle", "hover", "stable", "leave"):
            if phase == "hover":
                ab("hover", selector)
            if phase == "leave":
                ab("mouse", "move", "0", "0")
            ab("wait", "150")
            key = f"{side}-{phase}"
            row = state()
            rows[key] = row
            if not row.get("eligible") or not row.get("visible"):
                raise ValueError("ineligible target")
            path = out / f"{key}.png"
            ab("screenshot", str(path))
            picture = Image.open(path).convert("RGB")
            # Derive screenshot scale from viewport width, not devicePixelRatio:
            # screenshot implementations can emit either CSS or device pixels.
            scale = picture.width / width
            rect = row["rect"]
            box = tuple(
                round(v * scale)
                for v in (
                    rect["x"],
                    rect["y"],
                    rect["x"] + rect["width"],
                    rect["y"] + rect["height"],
                )
            )
            cropped = picture.crop(box)
            cropped.save(out / f"{key}-target.png")
            pictures[key] = cropped
    finally:
        ab("close")
    return rows, pictures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("ref_url")
    parser.add_argument("impl_url")
    parser.add_argument("session")
    parser.add_argument("selector")
    parser.add_argument("out", type=Path)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    states: dict[str, Any] = {}
    images: dict[str, Image.Image] = {}
    try:
        for side, url in (("ref", args.ref_url), ("impl", args.impl_url)):
            rows, pictures = capture(
                url,
                args.session + "-" + side,
                args.selector,
                args.out,
                side,
                args.width,
                args.height,
                states=states,
                images=images,
            )
            states.update(rows)
            images.update(pictures)
        status, reason = evaluate(states, images)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        status, reason = 2, str(exc)
    (args.out / "receipt.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "method": "instantaneous-text-underline",
                "selector": args.selector,
                "status": "pass" if status == 0 else "fail" if status == 1 else "unmeasurable",
                "reason": reason,
                "states": states,
            },
            indent=2,
        )
        + "\n"
    )
    return status


if __name__ == "__main__":
    raise SystemExit(main())
