"""Optional native input preparation for CSS transition observations.

The caller supplies reviewed routes or enables paired disclosure discovery.
A route never supplies an expected grade or executable page code.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, TypeGuard
from urllib.parse import urlsplit


def _text(value: Any) -> TypeGuard[str]:
    return isinstance(value, str) and 0 < len(value.strip()) <= 512


def load(selectors: list[str]) -> dict[str, Any] | None:
    path = os.environ.get("UI_CLONE_HOVER_PLAN")
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"urls", "routes"}:
        raise ValueError("expected paired URLs and hover routes")
    urls = data["urls"]
    if (
        not isinstance(urls, list)
        or len(urls) != 2
        or any(
            not _text(url)
            or urlsplit(url).scheme not in ("http", "https")
            or not urlsplit(url).hostname
            or urlsplit(url).username is not None
            for url in urls
        )
    ):
        raise ValueError("invalid paired hover URLs")
    routes = data["routes"]
    if not isinstance(routes, dict) or not routes or not set(routes) <= set(selectors):
        raise ValueError("route does not match a selected transition")
    for route in routes.values():
        triggers = {"owner", "control", "foreground"}
        if (
            not isinstance(route, dict)
            or not route
            or set(route) - {"before", "after", "phase"} - triggers
        ):
            raise ValueError("unexpected hover route")
        if (
            any(not _text(route[k]) for k in triggers if k in route)
            or len(set(route) & triggers) > 1
        ):
            raise ValueError("invalid hover control")
        if "foreground" in route and "phase" not in route:
            raise ValueError("decorative media requires a natural phase")
        if "phase" in route:
            phase = route["phase"]
            if (
                not isinstance(phase, dict)
                or set(phase) != {"selector", "settleMs"}
                or not _text(phase["selector"])
                or type(phase["settleMs"]) is not int
                or not 0 < phase["settleMs"] <= 5000
                or "owner" in route
                or "control" in route
            ):
                raise ValueError("invalid hover phase")
        for k in ("before", "after"):
            if k not in route:
                continue
            step = route[k]
            if not isinstance(step, dict) or not _text(step.get("selector")):
                raise ValueError("invalid hover preparation")
            if step.get("action") == "tab":
                if set(step) != {"action", "selector"}:
                    raise ValueError("invalid tab route")
            elif (
                step.get("action") not in ("open", "close")
                or set(step) != {"action", "selector", "name", "panel"}
                or not all(_text(step.get(field)) for field in ("name", "panel"))
            ):
                raise ValueError("invalid hover activation")
    return data


# This script only observes the live page. The click target must be a named,
# non-submit control. Only literal '#' anchors are eligible as local toggles.
def _observe(qa: Any, session: str, url: str, step: dict[str, str]) -> dict[str, Any]:
    script = (
        "(() => { const [url,step]="
        + json.dumps([url, step])
        + r""";
      if(location.href!==url)return null;
      const single=selector=>{const list=document.querySelectorAll(selector);return list.length===1?list[0]:null};
      const el=single(step.selector);
      if(step.action==='tab')return JSON.stringify({focused:!!el && el===document.activeElement});
      const panel=single(step.panel);
      if(document.querySelectorAll(step.panel).length>1)return null;
      const shown=target=>{
        if(!target)return false;
        const r=target.getBoundingClientRect();
        if(r.width<2||r.height<2)return false;
        for(let e=target;e;e=e.parentElement){
          const s=getComputedStyle(e);
          if(s.display==='none'||(e===target&&s.visibility!=='visible')||Number(s.opacity)<.15)return false;
        }
        return true;
      };
      const result={visible:shown(panel),point:null};
      const localToggle=el && (el.matches('button[type=button]:enabled,a[href="#"]')
        || (el.matches('button:enabled:not([type],[form],[formaction],[formmethod])') && el.form===null));
      if(step._discovered && localToggle && panel && el.getAttribute('aria-controls')===panel.id){
        result.name=(el.getAttribute('aria-label')||el.textContent||'').replace(/\s+/g,' ').trim();
        result.expanded=el.getAttribute('aria-expanded');
      }
      if(localToggle && shown(el)
         && (el.getAttribute('aria-label')||el.textContent||'').replace(/\s+/g,' ').trim()===step.name){
        const r=el.getBoundingClientRect(), x=Math.floor(r.x+r.width/2),y=Math.floor(r.y+r.height/2);
        const hit=document.elementFromPoint(x,y);
        if(hit && hit.closest('button,a')===el)result.point=[x,y];
      }
      return JSON.stringify(result);
    })()"""
    )
    value = qa._unwrap_eval_json(qa._eval_text(session, script))
    if not isinstance(value, dict):
        raise ValueError("hover action URL, selector or observation mismatch")
    return value


def _disclosure_scroll_probe(
    qa: Any, session: str, url: str, step: dict[str, Any], *, move: bool,
) -> dict[str, Any]:
    """Align an observed disclosure control while preserving clipped ancestors."""
    script = (
        "(async () => { const [url,step,move]="
        + json.dumps([url, step, move])
        + r""";
      if(location.href!==url)return null;
      const single=s=>{const nodes=document.querySelectorAll(s);return nodes.length===1?nodes[0]:null};
      const control=single(step.selector),panel=single(step.panel);
      const shown=e=>{
        if(!e)return false;
        const r=e.getBoundingClientRect();if(r.width<2||r.height<2)return false;
        for(let n=e;n;n=n.parentElement){const s=getComputedStyle(n);
          if(s.display==='none'||(n===e&&s.visibility!=='visible')||Number(s.opacity)<.15)return false;}
        return true;
      };
      const valid=()=>location.href===url && single(step.selector)===control && single(step.panel)===panel &&
        !!control && !!panel && control.tagName==='BUTTON' && control.type==='button' &&
        !control.disabled && !control.form && !['form','formaction','formmethod'].some(k=>control.hasAttribute(k)) &&
        control.getAttribute('aria-controls')===panel.id &&
        control.getAttribute('aria-expanded')===String(step.action==='close') && shown(control) &&
        shown(panel)===(step.action==='close') &&
        (control.getAttribute('aria-label')||control.textContent||'').replace(/\s+/g,' ').trim()===step.name;
      if(!valid())return null;
      const before=[scrollX,scrollY],clipped=[];
      const point=()=>{const r=control.getBoundingClientRect();return [Math.floor(r.x+r.width/2),Math.floor(r.y+r.height/2)];};
      const outside=()=>{const [x,y]=point();return x<0||y<0||x>=innerWidth||y>=innerHeight;};
      if(move && outside()){
        for(let p=control.parentElement;p && p!==document.scrollingElement;p=p.parentElement){
          const cs=getComputedStyle(p),x=cs.overflowX==='hidden'||cs.overflowX==='clip',y=cs.overflowY==='hidden'||cs.overflowY==='clip';
          if(x||y)clipped.push({p,x,y,left:p.scrollLeft,top:p.scrollTop});
        }
        control.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
        for(const c of clipped){
          c.p.scrollTo({left:c.x?c.left:c.p.scrollLeft,top:c.y?c.top:c.p.scrollTop,behavior:'instant'});
          if((c.x && c.p.scrollLeft!==c.left)||(c.y && c.p.scrollTop!==c.top))return null;
        }
        let previous=null,stable=0;
        for(let i=0;i<12;i++){
          await new Promise(resolve=>setTimeout(resolve,100));
          const now=point();
          stable=previous && now.every((v,j)=>v===previous[j])?stable+1:0;
          previous=now;if(stable>=2)break;
        }
        if(stable<2)return null;
      }
      if(!valid())return null;
      const needsScroll=outside(),[x,y]=point();
      const hit=!needsScroll && document.elementFromPoint(x,y);
      if(!needsScroll && (!hit||hit.closest('button')!==control))return null;
      return JSON.stringify({valid:true,needsScroll,before,after:[scrollX,scrollY],
        clippedAncestors:clipped.length});
    })()"""
    )
    value = qa._unwrap_eval_json(qa._eval_text(session, script))
    if not isinstance(value, dict) or value.get("valid") is not True:
        raise ValueError("disclosure control identity, visibility or scroll alignment changed")
    return value


def _align_disclosure_pair(
    qa: Any, pair: list[tuple[str, str]], step: dict[str, Any], records: list[dict[str, Any]],
) -> None:
    """Validate both controls before scrolling either one. Every click remains native."""
    if os.environ.get("UI_CLONE_DISCOVER_DISCLOSURES") != "1":
        raise ValueError("disclosure preparation requires explicit discovery opt-in")
    before = [_disclosure_scroll_probe(qa, s, u, step, move=False) for s, u in pair]
    record: dict[str, Any] = {"before": before, "after": []}
    records.append(record)
    for (session, url), state in zip(pair, before, strict=True):
        aligned = _disclosure_scroll_probe(qa, session, url, step, move=bool(state.get("needsScroll")))
        record["after"].append(aligned)
        if aligned.get("needsScroll") is not False:
            raise ValueError("disclosure control remains outside the viewport")


def apply(
    qa: Any,
    sessions: tuple[str, str],
    urls: list[str],
    step: dict[str, Any],
    receipts: list[dict[str, Any]],
) -> None:
    """Check both preconditions before interacting and record both outcomes."""
    pair = list(zip(sessions, urls, strict=True))
    if step.get("_discovered") is True:
        alignment: list[dict[str, Any]] = []
        receipts.append({"step": step, "alignment": alignment})
        _align_disclosure_pair(qa, pair, step, alignment)
    before = [_observe(qa, s, u, step) for s, u in pair]
    actions: list[dict[str, Any]] = []
    record: dict[str, Any] = {"step": step, "before": before, "commands": actions}
    receipts.append(record)
    keyboard = step["action"] == "tab"
    opening = step["action"] == "open"
    if keyboard:
        if any(o.get("focused") is not False for o in before):
            raise ValueError("focus baseline missing or already active")
    elif any(o.get("visible") is not (not opening) or not o.get("point") for o in before):
        raise ValueError("paired control or panel precondition not met")
    for (s, u), state in zip(pair, before, strict=True):

        def command(*args: str, session: str = s) -> None:
            result = qa._run_agent_browser(["agent-browser", "--session", session, *args])
            actions.append(
                {"session": session, "command": list(args), "returncode": result.returncode}
            )
            if result.returncode:
                raise ValueError("native hover preparation failed")

        if keyboard:
            command("press", "Tab")
        else:
            command("mouse", "move", *map(str, state["point"]))
            if _observe(qa, s, u, step) != state:
                raise ValueError("panel or control moved before click")
            command("mouse", "down", "left")
            command("mouse", "up", "left")
            command("mouse", "move", "-1", "-1")
    time.sleep(0.95)
    after = [_observe(qa, s, u, step) for s, u in pair]
    record["after"] = after
    if any(o.get("focused" if keyboard else "visible") is not (keyboard or opening) for o in after):
        raise ValueError("paired hover activation was not observed")
    if step.get("_discovered") is True:
        name = after[0].get("name")
        if (not _text(name) or len(name) > 160 or any(
                obs.get("name") != name or obs.get("expanded") != ("true" if opening else "false")
                for obs in after)):
            raise ValueError("paired disclosure state or label differs")
        if opening:
            record["closeName"] = name
        elif name != step.get("_closedName", step["name"]):
            raise ValueError("disclosure did not restore the original label")


def await_phase(qa: Any, session: str, selector: str, route: dict[str, Any]) -> dict[str, Any]:
    """Wait for one natural inactive-to-active edge. Never seek, pause or retry a missed edge."""
    state: dict[str, Any] = {}
    deadline = time.monotonic() + 75
    while time.monotonic() < deadline:
        args = json.dumps([route["url"], selector, route["phase"], state])
        script = (
            """(async () => {const [url,selector,phase,state]="""
            + args
            + """;
          const start=performance.now();
          do {
            if(location.href!==url)return {error:'phase URL mismatch'};
            const candidates=Array.from(document.querySelectorAll(selector));
            const active=candidates.filter(n=>n.closest(phase.selector));
            if(!candidates.length||active.length>1)return {error:'absent or ambiguous phase subject'};
            const now=performance.now();
            if(!active.length){
              if(state.edge!=null)return {error:'active phase lost before settle'};
              state.inactive=now;
            }else if(state.inactive!=null){
              state.edge??=now;
              if(now-state.edge>=phase.settleMs)return {ready:true,now,...state};
            }
            await new Promise(resolve=>setTimeout(resolve,50));
          } while(performance.now()-start<2500);
          return {pending:state};
        })()"""
        )
        sample = qa._unwrap_eval_json(qa._eval_text(session, script))
        if not isinstance(sample, dict) or sample.get("error"):
            raise ValueError(
                str(sample.get("error"))
                if isinstance(sample, dict)
                else "missing phase observation"
            )
        if sample.get("ready") is True and time.monotonic() < deadline:
            timestamps = [sample.get(key) for key in ("inactive", "edge", "now")]
            if (
                not all(type(x) in (int, float) for x in timestamps)
                or not sample["inactive"]
                < sample["edge"]
                <= sample["now"] - route["phase"]["settleMs"]
            ):
                raise ValueError("missing natural activation or insufficient settling time")
            return sample
        pending = sample.get("pending")
        if not isinstance(pending, dict):
            raise ValueError("invalid phase observation")
        state = pending
    raise ValueError("no natural hover phase within 75 seconds")


def observe_background(
    qa: Any, session: str, target: dict[str, Any], fields: tuple[str, ...], minimum_ms: int
) -> dict[str, Any]:
    """Sample the declared CSS duration under native foreground hover."""
    args = json.dumps([target["selector"], target["inputSelector"], fields, minimum_ms])
    script = (
        """(async()=>{const [selector,trigger,fields,minimum]="""
        + args
        + """;
      const el=document.querySelector(selector),input=document.querySelector(trigger);
      if(!el||!input)return null;
      const cs=getComputedStyle(el);
      const times=value=>value.split(',').map(t=>parseFloat(t)*(t.trim().endsWith('ms')?1:1000));
      const duration=times(cs.transitionDuration), delay=times(cs.transitionDelay);
      const windowMs=Math.max(400,minimum,...delay.map((t,i)=>t+duration[i%duration.length]),...duration.map((d,i)=>d+delay[i%delay.length]));
      if(windowMs>4000||!Number.isFinite(windowMs)||Number(cs.opacity)<.15)return null;
      const value=()=>fields.map(f=>cs[f]).join('|'), initial=value();
      const start=performance.now();
      let samples=0,transition=false,hover=true,changed=false,elapsed=0;
      const onRun=e=>{if(e.target===el)transition=true};
      el.addEventListener('transitionrun',onRun);
      try {
        do{
          samples++;
          hover &&= input.matches(':hover') && !el.matches(':hover');
          transition ||= el.getAnimations().some(a=>a.pending||a.playState==='running');
          changed ||= value()!==initial;
          elapsed=performance.now()-start;
          if(elapsed<windowMs)await new Promise(r=>requestAnimationFrame(r));
        }while(elapsed<windowMs);
        return {samples,windowMs,duration,delay,elapsed,transition,hover,changed};
      }finally{el.removeEventListener('transitionrun',onRun)}
    })()"""
    )
    result = qa._unwrap_eval_json(qa._eval_text(session, script))
    if not isinstance(result, dict):
        raise ValueError("missing decorative media observation")
    return result
