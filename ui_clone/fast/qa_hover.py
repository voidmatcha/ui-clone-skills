"""ui_clone.fast.qa_hover — Fast QA motion: the transition-fires check (hover and focus change the style)."""

from __future__ import annotations

import json
import os
import time
from typing import Any

from ui_clone.fast.qa_reveal_match import _normalize_transform

from . import css_color

MAX_TRANSITION_TARGETS = 15
HOVER_SETTLE_S = 0.4

# Small enough to catch a real
# animation, above sub-pixel/float noise so a static element does not fire.
OPACITY_EPS = 0.02

HOVER_STYLE_FIELDS = (
    "color",
    "backgroundColor",
    "borderColor",
    "outlineColor",
    "textDecorationColor",
    "boxShadow",
    "filter",
    "opacity",
    "transform",
)


# --------------------------------------------------------------------------
# 3. transition-fires — port of transition-fires-check.sh's core "measured
# runtime delta" decision, driven from motion.json's `transitions` list
# instead of transition-spec.json (fast flow has no spec).
# --------------------------------------------------------------------------


def _declared_values(sample: dict[str, Any]) -> dict[str, Any]:
    values = sample.get("_transitionValues")
    return values if isinstance(values, dict) else {}


def _hover_fields(before: dict[str, Any], after: dict[str, Any]) -> tuple[str, ...]:
    return tuple(dict.fromkeys((*HOVER_STYLE_FIELDS, *_declared_values(before), *_declared_values(after))))


def _incomplete_endpoints(before: dict[str, Any], after: dict[str, Any]) -> bool:
    # A property added by :hover may have no pre-hover measurement.
    first, last = _declared_values(before), _declared_values(after)
    return any(first.get(key, before.get(key)) is None or last.get(key, after.get(key)) is None
               for key in first.keys() | last.keys())


def hover_style_changed(
    before: dict[str, Any], after: dict[str, Any], fields: tuple[str, ...] | None = None
) -> bool:
    before_declared, after_declared = _declared_values(before), _declared_values(after)
    comparing_endpoints = fields is not None
    if fields is None:
        fields = _hover_fields(before, after)
    for field in fields:
        b, a = before_declared.get(field, before.get(field)), after_declared.get(field, after.get(field))
        if b is None or a is None:
            if comparing_endpoints and (field in before_declared or field in after_declared):
                return True
            continue
        if field == "opacity":
            try:
                if abs(float(b) - float(a)) > OPACITY_EPS:
                    return True
            except (TypeError, ValueError):
                continue
        elif field == "transform":
            if _normalize_transform(str(b)) != _normalize_transform(str(a)):
                return True
        elif str(b) != str(a) and not css_color.same_color(str(b), str(a)):
            return True
    return False


def _transition_selector(entry: dict[str, Any]) -> str | None:
    # Recon emits target; older captures used example.
    for key in ("target", "example"):
        selector = entry.get(key)
        if isinstance(selector, str) and selector.strip():
            return selector.strip()
    return None


def select_transition_targets(
    transitions: list[dict[str, Any]], max_targets: int = MAX_TRANSITION_TARGETS
) -> list[dict[str, Any]]:
    """motion.json's `transitions` list is already sorted by element count
    descending; take the top N with a usable selector, deduped."""
    seen: set[str] = set()
    targets: list[dict[str, Any]] = []
    for entry in transitions:
        if not isinstance(entry, dict):
            continue
        selector = _transition_selector(entry)
        if selector is None or selector in seen:
            continue
        seen.add(selector)
        targets.append(entry)
        if len(targets) >= max_targets:
            break
    return targets


def transition_fires_result(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep failed actions and unresolved hover states outside acceptance."""
    checked = [e for e in entries if e.get("outcome") in ("pass", "fail")]
    failed = [e for e in checked if e.get("outcome") == "fail"]
    unresolved = [e for e in entries if e.get("outcome") == "unmeasurable"]
    ok = not failed and not unresolved
    if unresolved:
        detail = f"{len(unresolved)} hover comparison(s) unmeasurable; {len(failed)} measured failure(s)"
    elif not checked:
        detail = f"{len(entries)} candidate transition(s), none had a measurable ref-side hover delta to verify"
    elif ok:
        detail = f"{len(checked)} hover transition(s) fire on impl, matching ref"
    else:
        examples = "; ".join(f"{e.get('selector')!r}" for e in failed[:5])
        detail = f"{len(failed)}/{len(checked)} hover transition(s) differ on impl: {examples}"
    row: dict[str, Any] = {"name": "transition-fires", "pass": ok, "detail": detail, "entries": entries}
    if unresolved:
        row["status"] = "unmeasurable"
    elif not checked:
        row["status"] = "not-measured"
    row["coverage"] = {
        "endpointComparisons": len(checked),
        "timingMatched": sum(e.get("coverage", {}).get("timing") == "matched" for e in entries),
        "trajectory": "not-measured",
    }
    row["covers"] = "settled hover endpoints and observed CSS transition timing metadata; no trajectory comparison"
    return row


def _hover_prepare_js(
    selector: str, reference: dict[str, Any] | None = None, *, route: dict[str, Any] | None = None,
) -> str:
    return r"""(async () => {
      const [selector,reference,route] = ARGS;
      if(route && location.href!==route.url)return {status:'unmeasurable',reason:'hover route URL mismatch'};
      // A previous probe may still be returning to the top via a smooth
      // scroller. Select a target only after that independent input is quiet.
      // Keep the two post-selection baselines and native action checks intact.
      const landing=[scrollY];
      if(scrollY!==0 && !route?.phase){
        for(let i=0;i<18;i++){
          await new Promise(resolve=>setTimeout(resolve,100));
          landing.push(scrollY);
          if(landing.length>=4 && landing.slice(-4).every(y=>y===scrollY))break;
        }
        if(!landing.slice(-4).every(y=>y===scrollY))
          return {status:'unmeasurable',reason:'scroll still moving before target selection',landing};
      }
      if(reference?._diagnosticNoScroll && (reference.centered || reference.ownerCentered || Math.abs(scrollY-reference.scrollY)>1))
        return {status:'unmeasurable',reason:'diagnostic replay would require scrolling'};
      const marker = 'data-ui-clone-hover-probe';
      const inputMarker = 'data-ui-clone-hover-input';
      for (const attr of [marker,inputMarker]) document.querySelectorAll('['+attr+']').forEach(el => el.removeAttribute(attr));
      const nodes = Array.from(document.querySelectorAll(selector)).filter(n=>!route?.phase || n.closest(route.phase.selector));
      if(route?.phase && nodes.length!==1)return {status:'unmeasurable',reason:'active phase changed'};
      if (!nodes.length) return null;
      const displayHidden = el => {
        for(let n=el;n;n=n.parentElement) if(getComputedStyle(n).display==='none') return true;
        return false;
      };
      if(nodes.every(displayHidden)) return {status:'not-applicable',reason:'all matching targets are display:none at this viewport'};
      // Embedded styles and scripts are text nodes too, but nobody reads them as a label.
      const wordsOf = node => !node?.childNodes ? node?.textContent || '' : [...node.childNodes].map(child =>
        child.nodeType===3 ? child.data : ['STYLE','SCRIPT','TEMPLATE','NOSCRIPT'].includes(String(child.tagName).toUpperCase()) ? '' :
          wordsOf(child)).join('');
      const semantic = el => {
        const owner = el.closest('button,a,[role="button"],label') || el;
        return {tag:el.tagName, owner:owner.tagName,
          name:(owner.getAttribute('aria-label') || wordsOf(owner) || (route?.phase && owner.querySelector('img')?.alt) || '').replace(/\s+/g,' ').trim().slice(0,160)};
      };
      const anchor = el => {
        const r=el.getBoundingClientRect();
        if(r.width<2 || r.height<2) return null;
        for(let n=el;n;n=n.parentElement){const s=getComputedStyle(n);
          // A child can be visible inside a parent with visibility:hidden.
          if(s.display==='none'||(n===el&&s.visibility!=='visible')||Number(s.opacity)<.15) return false;}
        const candidates=reference?.anchor ? [reference.anchor] :
          [[.5,.5],[.2,.5],[.8,.5],[.5,.2],[.5,.8],[.2,.2],[.8,.2],[.2,.8],[.8,.8]];
        const hittable=([u,v])=>{
          const x=Math.floor(r.x+r.width*u), y=Math.floor(r.y+r.height*v);
          if(x<0||x>=innerWidth||y<0||y>=innerHeight)return false;
          const hit=document.elementFromPoint(x,y);return !!hit && (el===hit || el.contains(hit));
        };
        const point=candidates.find(hittable);
        if(point || reference?.anchor)return point;
        // A rail or viewport can expose less than the outer fifth of a button.
        // Clipping bounds only suggest a point. The browser must confirm the hit.
        let left=Math.max(0,r.x), right=Math.min(innerWidth,r.x+r.width);
        let top=Math.max(0,r.y), bottom=Math.min(innerHeight,r.y+r.height);
        if(right-left<2 || bottom-top<2)return null;
        for(let p=el.parentElement;p && p!==document.scrollingElement;p=p.parentElement){
          const s=getComputedStyle(p);
          const x=s.overflowX && s.overflowX!=='visible', y=s.overflowY && s.overflowY!=='visible';
          if(!(x||y) || !p.getBoundingClientRect)continue;
          const clip=p.getBoundingClientRect();
          if(x){left=Math.max(left,clip.x);right=Math.min(right,clip.x+clip.width);}
          if(y){top=Math.max(top,clip.y);bottom=Math.min(bottom,clip.y+clip.height);}
        }
        if(right-left<2 || bottom-top<2 || (right-left===r.width && bottom-top===r.height))return null;
        const middle=[((left+right)/2-r.x)/r.width,((top+bottom)/2-r.y)/r.height];
        return hittable(middle) ? middle : null;
      };
      const visible = el => !!anchor(el);
      const passive = el => {
        if(!el || !['IMG','VIDEO'].includes(el.tagName) || getComputedStyle(el).pointerEvents!=='none') return null;
        const r=el.getBoundingClientRect(), points=[.2,.5,.8].flatMap(x=>[.2,.5,.8].map(y=>({x:r.x+x*r.width,y:r.y+y*r.height})));
        if(r.width<2||r.height<2||points.some(p=>p.x<0||p.x>=innerWidth||p.y<0||p.y>=innerHeight)) return null;
        if(points.some(p=>{const hit=document.elementFromPoint(p.x,p.y);return el===hit||el.contains(hit);})) return null;
        const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
        const interactive='button,a[href],[role="button"],label';
        let input=hit?.closest(interactive);
        if(route?.foreground){
          const elements=document.querySelectorAll(route.foreground), section=el.closest('section');
          if(input || elements.length!==1 || hit!==elements[0] || el.tagName!=='IMG' ||
             el.getAttribute('alt')!=='' || !el.closest('[aria-hidden="true"]') || el.closest(interactive) ||
             !section || hit.closest('section')!==section || !hit.textContent.trim())return null;
          input=hit;
        }
        if(!input || !visible(input) || input===el || el.contains(input)) return null;
        const identity=semantic(input);
        if(reference && (!reference.passive || ['tag','owner','name'].some(key=>identity[key]!==reference.inputIdentity?.[key]))) return null;
        el.setAttribute(marker,'1');input.setAttribute(inputMarker,'1');
        return {status:'ready',passive:true,index:nodes.indexOf(el),identity:semantic(el),scrollY,
          inputIdentity:identity,anchor:anchor(input),selector:'['+marker+'="1"]',inputSelector:'['+inputMarker+'="1"]'};
      };
      const settle = () => new Promise(resolve => setTimeout(resolve,600));
      // scrollIntoView also scrolls overflow:hidden ancestors. Those offsets
      // can persist at window.scrollY=0 and corrupt later hero screenshots.
      // Preserve each clipped axis while allowing real scroll panels to move.
      const restoredOverflow=[];
      const changedScroll=new Set();
      const centerForHover = async node => {
        const clips=[];
        const before=[];
        for(let p=node.parentElement;p && p!==document.scrollingElement;p=p.parentElement){
          before.push({p,left:p.scrollLeft ?? 0,top:p.scrollTop ?? 0});
          const cs=getComputedStyle(p);
          const x=['hidden','clip'].includes(cs.overflowX), y=['hidden','clip'].includes(cs.overflowY);
          if(x||y)clips.push({p,x,y,left:p.scrollLeft,top:p.scrollTop});
        }
        node.scrollIntoView({block:'center',behavior:'instant'});
        for(const {p,x,y,left,top} of clips){
          const dx=x?p.scrollLeft-left:0, dy=y?p.scrollTop-top:0;
          if(!dx && !dy)continue;
          restoredOverflow.push({dx,dy});
          p.scrollTo({left:x?left:p.scrollLeft,top:y?top:p.scrollTop,behavior:'instant'});
          if((x && p.scrollLeft!==left)||(y && p.scrollTop!==top))
            throw Error('clipped ancestor moved during hover preparation');
        }
        // Retain only offsets changed synchronously by this preparation.
        // Other matching targets may live inside independently moving rails.
        for(const {p,left,top} of before)
          if((p.scrollLeft ?? 0)!==left || (p.scrollTop ?? 0)!==top)changedScroll.add(p);
        await settle();
      };
      const align = async top => {
        if(reference?._diagnosticNoScroll)return Math.abs(scrollY-top)<=1;
        for(let attempt=0;attempt<3;attempt++){
          scrollTo({top,behavior:'instant'});await settle();
          if(Math.abs(scrollY-top)<=1) return true;
        }
        return false;
      };
      const scrollSnapshot = () => {
        const elements=new Set();
        for(const node of nodes)for(let p=node.parentElement;p;p=p.parentElement)elements.add(p);
        if(document.scrollingElement)elements.add(document.scrollingElement);
        return {x:globalThis.scrollX ?? 0,y:scrollY,overflowCount:restoredOverflow.length,
          elements:Array.from(elements,p=>({p,left:p.scrollLeft ?? 0,top:p.scrollTop ?? 0}))};
      };
      const restoreScroll = async state => {
        const affected=state.elements.filter(({p})=>changedScroll.has(p));
        const unchanged=()=>(globalThis.scrollX ?? 0)===state.x && scrollY===state.y &&
          affected.every(({p,left,top})=>(p.scrollLeft ?? 0)===left && (p.scrollTop ?? 0)===top);
        if(unchanged()){restoredOverflow.length=state.overflowCount;changedScroll.clear();return true;}
        for(const {p,left,top} of affected){
          if((p.scrollLeft ?? 0)===left && (p.scrollTop ?? 0)===top)continue;
          if(typeof p.scrollTo==='function')p.scrollTo({left,top,behavior:'instant'});
          else {p.scrollLeft=left;p.scrollTop=top;}
        }
        if((globalThis.scrollX ?? 0)!==state.x || scrollY!==state.y)
          scrollTo({left:state.x,top:state.y,behavior:'instant'});
        await settle();
        restoredOverflow.length=state.overflowCount;
        const restored=unchanged();
        if(restored)changedScroll.clear();
        return restored;
      };
      const ownerScroll = input => {
        const nested=[];
        for(let p=input.parentElement;p && p!==document.scrollingElement;p=p.parentElement){
          const cs=getComputedStyle(p);
          if(!['auto','scroll','hidden','clip'].includes(cs.overflowX) &&
             !['auto','scroll','hidden','clip'].includes(cs.overflowY) &&
             !(p.scrollLeft || p.scrollTop))continue;
          nested.push({tag:p.tagName ?? '',id:p.id ?? '',left:p.scrollLeft ?? 0,top:p.scrollTop ?? 0});
        }
        return {x:globalThis.scrollX ?? 0,y:scrollY,nested};
      };
      const sameScroll = (actual,expected) => {
        const moved=state=>state.nested.filter(p=>p.left!==0 || p.top!==0);
        const a=moved(actual),b=moved(expected);
        // Window alignment already permits one pixel. Nested movement keeps
        // its exact offset requirement while ignoring zero-offset wrappers.
        return actual.x===expected.x && Math.abs(actual.y-expected.y)<=1 && a.length===b.length &&
          a.every((p,i)=>p.left===b[i].left && p.top===b[i].top);
      };
      const hasBox = node => {
        if(!node || displayHidden(node))return false;
        const r=node.getBoundingClientRect();return r.width>=2 && r.height>=2;
      };
      const ownerFor = node => node.closest('a[href],button,[role="button"]');
      const sameIdentity = (a,b) => ['tag','owner','name'].every(k=>a?.[k]===b?.[k]);
      if(route?.foreground){
        const el=nodes[reference?.index ?? 0];
        if(el && !displayHidden(el)){
          if(reference)await align(reference.scrollY);
          else {await centerForHover(el);}
          const prepared=passive(el);
          if(prepared && (!reference || ['tag','owner','name'].every(k=>prepared.identity[k]===reference.identity[k])))
            return prepared;
        }
        return {status:'unmeasurable',reason:'no verified decorative media beneath the declared foreground'};
      }
      if(route?.owner || route?.control){
        // Measure the subject, but send the pointer to its actual trigger.
        // Allow only an enclosing interactive ancestor or a link in the same navigation.
        const controls=route.control && document.querySelectorAll(route.control);
        const candidates=reference?[nodes[reference.index]]:nodes;
        for(const subject of candidates){
          if(!subject || displayHidden(subject))continue;
          const input=route.owner ? subject.closest(route.owner) : controls.length===1 && controls[0];
          if(!input || subject===input || !input.matches('a,button,[role="button"]'))continue;
          const nav=subject.closest('nav,[role="navigation"]');
          if(route.control && (!nav || nav!==input.closest('nav,[role="navigation"]')))continue;
          if(reference){
            if(!await align(reference.scrollY))break;
          }else if(!visible(input)){
            await centerForHover(input);
          }
          const point=anchor(input);
          if(!point)continue;
          const identity=semantic(subject), inputIdentity=semantic(input);
          if(reference && (!reference.routed || ['tag','owner','name'].some(k=>
              identity[k]!==reference.identity[k] || inputIdentity[k]!==reference.inputIdentity[k])))break;
          subject.setAttribute(marker,'1');input.setAttribute(inputMarker,'1');
          return {status:'ready',routed:true,index:nodes.indexOf(subject),identity,inputIdentity,
            anchor:point,scrollY,selector:'['+marker+'="1"]',inputSelector:'['+inputMarker+'="1"]'};
        }
        return {status:'unmeasurable',reason:'no matching visible hover trigger for subject'};
      }
      const prepareOwner = async subject => {
        if(route || !subject || displayHidden(subject))return null;
        const input=subject.closest('a[href],button,[role="button"]');
        if(!input || input===subject)return null;
        const identity=semantic(subject),inputIdentity=semantic(input);
        // Repeated selectors may name distinct cards. Require a unique semantic
        // owner on each page before sending native input to one of them.
        const sameOwner=nodes.filter(node=>{
          const owner=node.closest('a[href],button,[role="button"]');
          return !displayHidden(node) && owner && ['tag','owner','name'].every(k=>semantic(node)[k]===identity[k] &&
            semantic(owner)[k]===inputIdentity[k]);
        });
        if(sameOwner.length!==1)return null;
        if(reference && (!reference.automaticOwner || ['tag','owner','name'].some(k=>
            identity[k]!==reference.identity?.[k] || inputIdentity[k]!==reference.inputIdentity?.[k])))return null;
        if(reference && !reference.ownerCentered && !visible(input))return null;
        let ownerCentered=null;
        if(reference?.ownerCentered || !visible(input)){
          await centerForHover(input);
          const r=input.getBoundingClientRect();ownerCentered=[r.x,r.y];
        }
        const point=anchor(input);
        if(!point)return null;
        if(reference?.ownerCentered && reference.ownerCentered.some((v,i)=>Math.abs(v-ownerCentered[i])>2))return null;
        const scrollState=ownerScroll(input);
        if(reference?.ownerScroll && !sameScroll(scrollState,reference.ownerScroll))return null;
        subject.setAttribute(marker,'1');input.setAttribute(inputMarker,'1');
        return {status:'ready',automaticOwner:true,index:nodes.indexOf(subject),identity,inputIdentity,
          anchor:point,scrollY,ownerCentered,ownerScroll:scrollState,restoredOverflow:[...restoredOverflow],selector:'['+marker+'="1"]',inputSelector:'['+inputMarker+'="1"]'};
      };
      if(reference?.automaticOwner){
        if(!await align(reference.scrollY))return {status:'unmeasurable',reason:'enclosing hover owner scroll does not match reference'};
        const state=scrollSnapshot();
        const matches=nodes.filter(node=>!displayHidden(node) && ownerFor(node) &&
          sameIdentity(semantic(node),reference.identity) &&
          sameIdentity(semantic(ownerFor(node)),reference.inputIdentity));
        const prepared=matches.length===1 ? await prepareOwner(matches[0]) : null;
        if(prepared)return prepared;
        if(!await restoreScroll(state))return {status:'unmeasurable',reason:'hover candidate scroll restoration failed'};
        return {status:'unmeasurable',reason:'enclosing hover owner does not match reference'};
      }
      const searchState=scrollSnapshot();
      let el, centered=null;
      if(reference){
        el=nodes[reference.index];
        if(!el || ['tag','owner','name'].some(key=>semantic(el)[key]!==reference.identity[key]))
          return {status:'unmeasurable',reason:'no matching hover target identity'};
        // Window scroll alone cannot reveal a clipped control in an
        // overflow panel. Replay the same preparation on its matched node.
        if(reference.centered){
          await centerForHover(el);
          centered=el;
        }
        await align(reference.scrollY);
        if(reference.passive){const prepared=passive(el);if(prepared)return prepared;
          return {status:'unmeasurable',reason:'passive media input route does not match reference'};}
      } else {
        el=nodes.find(visible);
        if(!el){
          // The window sweep below already checks every matching document target.
          // Repeated document jumps can advance visible-only autoplay before QA
          // captures its slices. Reserve extra attempts for nested scroll panels.
          const needsPanel = node => {
            for(let p=node.parentElement;p && p!==document.scrollingElement;p=p.parentElement){
              const cs=getComputedStyle(p);
              if((['scroll','auto','overlay'].includes(cs.overflowY) && p.scrollHeight>p.clientHeight) ||
                 (['scroll','auto','overlay'].includes(cs.overflowX) && p.scrollWidth>p.clientWidth))return true;
            }
            return false;
          };
          const candidates=nodes.filter(hasBox).filter((node,i)=>i===0 || needsPanel(node)).slice(0,4);
          for(const candidate of candidates){
            if(!await restoreScroll(searchState))return {status:'unmeasurable',reason:'hover candidate scroll restoration failed'};
            const r=candidate.getBoundingClientRect();
            if(r.width<2||r.height<2)continue;
            await centerForHover(candidate);
            if(visible(candidate)){el=candidate;centered=candidate;break;}
            if(!needsPanel(candidate)){
              el=nodes.find(visible);
              if(el)break;
            }
            const prepared=passive(candidate);if(prepared)return prepared;
          }
          if(!el && !await restoreScroll(searchState))return {status:'unmeasurable',reason:'hover candidate scroll restoration failed'};
        }
        if(!el){
          const end=Math.max(0,document.documentElement.scrollHeight-innerHeight);
          for(const fraction of [0,.2,.4,.6,.8,1]){
            scrollTo({top:end*fraction,behavior:'instant'});await settle();el=nodes.find(visible);if(el)break;
          }
        }
      }
      if(!reference && (!el || !visible(el))){
        // Bound layout work even on repeated selectors with hundreds of hidden children.
        for(const node of nodes.filter(n=>!displayHidden(n) && hasBox(ownerFor(n))).slice(0,4)){
          if(!await restoreScroll(searchState))return {status:'unmeasurable',reason:'hover candidate scroll restoration failed'};
          const prepared=await prepareOwner(node);if(prepared)return prepared;
        }
        if(!await restoreScroll(searchState))return {status:'unmeasurable',reason:'hover candidate scroll restoration failed'};
      }
      // A custom cursor follows the pointer in a fixed layer that the pointer passes through, so no hover can start on it.
      // A closed menu can be such a layer too, but it holds controls.
      const passesThrough = node => {
        const controls='a[href],button,[role="button"],summary';
        if(node.closest(controls))return false;
        for(let n=node;n && getComputedStyle(n).pointerEvents==='none';n=n.parentElement)
          if(getComputedStyle(n).position==='fixed')return !n.querySelector(controls);
        return false;
      };
      if(!reference && !el && nodes.length && nodes.every(passesThrough))
        return {status:'not-applicable',reason:'every match lies in a fixed layer that the pointer passes through'};
      // No pointer reaches a decorative drawing that lets it pass, unless the hover of an element around it styles it.
      const styledByHover = node => {
        const reaches = rules => [...rules].some(rule => {
          if(rule.selectorText?.includes(':hover')){
            if(rule.parentRule?.selectorText || rule.cssRules?.length)return true;
            if(node.matches(rule.selectorText.replaceAll(':hover',':is(*)')))return true;
          }
          return !!rule.cssRules && reaches(rule.cssRules);
        });
        try{return [...document.styleSheets,...(document.adoptedStyleSheets||[])].some(sheet=>reaches(sheet.cssRules));}
        catch(_){return true;}
      };
      if(!reference && !el && nodes.length && nodes.every(node=>node.tagName==='CANVAS'
          && getComputedStyle(node).pointerEvents==='none' && !node.closest('a[href],button,[role="button"],summary')
          && !styledByHover(node)))
        return {status:'not-applicable',reason:'the pointer passes through every matching canvas and no hover rule styles it'};
      if(!el || !visible(el)) return {status:'unmeasurable',reason:'no visible hittable hover target',
        candidates:nodes.slice(0,12).map(node=>{
          const r=node.getBoundingClientRect(),s=getComputedStyle(node);
          const owner=node.closest('a[href],button,[role="button"],summary');
          const hidden=displayHidden(node);
          return {identity:semantic(node),bounds:[r.x,r.y,r.width,r.height],
            displayHidden:hidden,visibility:s.visibility,opacity:s.opacity,pointerEvents:s.pointerEvents,
            hasInteractiveOwner:!!owner,
            category:hidden?'hidden':s.visibility!=='visible'||Number(s.opacity)<.15?'invisible':
              r.width<2||r.height<2?'zero-area':s.pointerEvents==='none'?'pointer-transparent':
              r.bottom<0||r.top>=innerHeight||r.right<0||r.left>=innerWidth?'outside-viewport':'covered'};
        })};
      const bounds=el.getBoundingClientRect();
      const locationAfterCentering=centered===el ? [bounds.x,bounds.y] : null;
      if(reference?.centered && reference.centered.some((v,i)=>Math.abs(v-locationAfterCentering[i])>2))
        return {status:'unmeasurable',reason:'centered hover target positions differ'};
      el.setAttribute(marker,'1');
      return {status:'ready',anchor:anchor(el),index:nodes.indexOf(el),identity:semantic(el),scrollY,landing,
        centered:locationAfterCentering,restoredOverflow,
        selector:'['+marker+'="1"]'};
    })()""".replace("ARGS", json.dumps([selector, reference, route]), 1)


def _hover_response_scope_js() -> str:
    """Read a bounded local neighborhood; these observations never grade fidelity."""
    return r"""
      const responseScope=()=>{
        const responseNodes=[],responseSeen=new Set();let responseTruncated=false;
        const responseAdd=(node,key)=>{
          if(!node||responseSeen.has(node))return;
          if(responseNodes.length>=16){responseTruncated=true;return;}
          responseSeen.add(node);responseNodes.push({node,key});
        };
        responseAdd(el,'subject');responseAdd(input,'input');
        responseAdd(input.parentElement,'input-parent');
        for(const [node,key] of [[el,'subject'],[input,'input']]){
          responseAdd(node.previousElementSibling,key+'-previous');
          responseAdd(node.nextElementSibling,key+'-next');
        }
        const responseQueue=[el];
        for(let i=0;i<responseQueue.length&&i<16;i++){
          const node=responseQueue[i];
          for(let j=0;j<(node.children||[]).length;j++){
            if(responseNodes.length>=16){responseTruncated=true;break;}
            const child=node.children[j];responseAdd(child,'descendant-'+i+'-'+j);responseQueue.push(child);
          }
        }
        return {responseNodes,responseTruncated};
      };
      const {responseNodes,responseTruncated}=responseScope();
      const responseSamples=[];
      for(const {node,key} of responseNodes)for(const pseudo of ['', '::before','::after']){
        const style=getComputedStyle(node,pseudo||null);
        if(pseudo&&(!style.content||['none','normal'].includes(style.content)))continue;
        const values={};
        for(const field of RESPONSE_FIELDS)values[field]=style[field];
        responseSamples.push({key:key+pseudo,values});
      }
    """.replace("RESPONSE_FIELDS", json.dumps([*HOVER_STYLE_FIELDS, "width", "height", "display", "visibility",
                                                "clipPath", "translate", "scale", "rotate", "fill", "stroke", "content"]))


def _hover_style_js(
    selector: str, input_selector: str | None = None, anchor: list[float] | None = None,
    phase: str | None = None, timing_phase: str = "baseline",
) -> str:
    sel = json.dumps(selector)
    fields = ", ".join(f"{f}: cs.{f}" for f in HOVER_STYLE_FIELDS)
    input_sel = json.dumps(input_selector or selector)
    return (
        # A finished transition can be visible before its transitionrun event is
        # delivered. Read only after a frame, or ask the caller to read again.
        "(async () => { const framed=await new Promise(done=>{"
        "requestAnimationFrame(()=>setTimeout(()=>done(true)));setTimeout(()=>done(false),250);});"
        f" const el = document.querySelector({sel}); if (!el) return null;"
        f" const input = document.querySelector({input_sel}); if (!input) return null;"
        f" const phase={json.dumps(phase)}; if(phase && !el.closest(phase)) return null;"
        " const cs = getComputedStyle(el), r=input.getBoundingClientRect(), sr=el.getBoundingClientRect();"
        " const points=[.2,.5,.8].flatMap(x=>[.2,.5,.8].map(y=>({x:sr.x+x*sr.width,y:sr.y+y*sr.height})));"
        " const valid=points.filter(p=>p.x>=0&&p.x<innerWidth&&p.y>=0&&p.y<innerHeight);"
        " const hits=valid.filter(p=>{const h=document.elementFromPoint(p.x,p.y);return h===el||el.contains(h);});"
        f" const [u,v]={json.dumps(anchor or [0.5, 0.5])};"
        " const x=Math.floor(r.x+r.width*u),y=Math.floor(r.y+r.height*v),hit=document.elementFromPoint(x,y);"
        " const owner=el.closest?.('a[href],button,[role=\"button\"],summary');"
        " const ownerState=owner&&owner!==el?{hover:owner.matches(':hover'),hit:owner===hit||owner.contains(hit)}:null;"
        " const transitioning=!framed || [el,input].some(node=>node.getAnimations().some(a=>"
        " a instanceof CSSTransition && (a.pending || a.playState==='running')));"
        + _hover_response_scope_js()
        + " let observer=window.__uiCloneHoverTiming;"
        " if(!observer || observer.el!==el){"
        "  if(observer)document.removeEventListener('transitionrun',observer.handler,true);"
        "  observer={el,stage:'baseline',enter:[],exit:[],responseEvents:[],responseEventsTruncated:false};"
        "  observer.handler=e=>{"
        "   if(!['baseline','enter','exit'].includes(observer.stage))return;"
        "   const scope=observer.responseScope();"
        "   if(scope.responseTruncated)observer.responseEventsTruncated=true;"
        "   const local=scope.responseNodes.find(item=>item.node===e.target);"
        "   if(local){"
        "    if(observer.responseEvents.length<32)observer.responseEvents.push({stage:observer.stage,key:local.key,"
        "     pseudo:e.pseudoElement||'',property:e.propertyName});else observer.responseEventsTruncated=true;}"
        "   if(e.target!==el || e.pseudoElement || !['enter','exit'].includes(observer.stage))return;"
        "   for(const a of e.animation?[e.animation]:el.getAnimations())if(a instanceof CSSTransition && a.transitionProperty===e.propertyName){"
        "    const t=a.effect.getTiming();observer[observer.stage].push({property:a.transitionProperty,"
        "     duration:t.duration,delay:t.delay,easing:t.easing,keyframeEasing:a.effect.getKeyframes().map(k=>k.easing)});"
        "   }};window.__uiCloneHoverTiming=observer;document.addEventListener('transitionrun',observer.handler,true);"
        " }"
        " observer.responseScope=responseScope;"
        f" const nextPhase={json.dumps(timing_phase)};"
        " if(nextPhase==='baseline'){observer.responseEvents=[];observer.responseEventsTruncated=false;}"
        " if(!transitioning)observer.stage=nextPhase;"
        " const declared=typeof cs.transitionProperty==='string'?cs.transitionProperty.split(',').map(p=>p.trim()):[];"
        # Bound the extra reads for transition:all. The initial CSS duration is zero.
        " if(declared.includes('all') && cs.transitionDuration.split(',').some(d=>parseFloat(d)>0))"
        "  declared.push('height','width','max-height','max-width','font-size','line-height','letter-spacing',"
        "   'fill','stroke','stroke-width','border-radius','clip-path','translate','scale','rotate');"
        " const transitionValues=Object.fromEntries(declared.filter(p=>p && p!=='all' && p!=='none')"
        "  .map(p=>[p,cs.getPropertyValue(p)]));"
        f" return JSON.stringify({{ {fields}, _response:{{samples:responseSamples,truncated:responseTruncated,events:observer.responseEvents,eventsTruncated:observer.responseEventsTruncated}}, _transitionValues:transitionValues, _timing:{{enter:observer.enter,exit:observer.exit}}, _subject:{{pointerEvents:cs.pointerEvents,hover:el.matches(':hover'),"
        "sampleCount:valid.length,hitCount:hits.length}, _probe:{scrollY,hover:input.matches(':hover'),"
        "hit:input===hit||input.contains(hit),owner:ownerState,point:[x,y],transitioning,rect:[r.x,r.y,r.width,r.height]}}); })()"
    )


def _hover_response_diagnostic(receipt: dict[str, Any]) -> dict[str, Any]:
    """Separate bounded response evidence from the official subject endpoint gate."""
    raw_states = [receipt.get(name) for name in ("initial", "before", "after", "reset")]
    if any(not isinstance(state, dict) or not isinstance(state.get("_response"), dict) for state in raw_states):
        return {"status": "not-measured", "scope": "bounded local styles and CSS transition events"}

    states = [state for state in raw_states if isinstance(state, dict)]

    def samples(state: Any) -> dict[str, Any]:
        return {sample["key"]: sample["values"] for sample in state["_response"].get("samples", [])
                if isinstance(sample, dict) and isinstance(sample.get("key"), str)
                and isinstance(sample.get("values"), dict)}

    initial, before, after, reset = (samples(state) for state in states)

    def changed(first: dict[str, Any], last: dict[str, Any]) -> list[str]:
        return sorted(key for key in first.keys() | last.keys()
                      if key not in first or key not in last
                      or hover_style_changed(first[key], last[key], tuple(first[key].keys() | last[key].keys())))

    baseline_drift, return_drift = changed(initial, before), changed(before, reset)
    endpoint = changed(before, after)
    intermediate: set[str] = set()
    for state in receipt.get("inFlight", []):
        if isinstance(state, dict) and state.get("_probe", {}).get("hover") and isinstance(state.get("_response"), dict):
            intermediate.update(changed(before, samples(state)))
    recorded_events = states[-1]["_response"].get("events", [])
    events = [event for event in recorded_events if event.get("stage") in ("enter", "exit")]
    no_input_events = [event for event in recorded_events if event.get("stage") == "baseline"]
    stable = not baseline_drift and not return_drift and not no_input_events
    return {"status": "observed-response" if stable and (endpoint or intermediate or events)
            else "unstable-neighborhood" if not stable else "no-observed-response",
            "endpointChanges": endpoint, "intermediateChanges": sorted(intermediate), "transitionEvents": events,
            "baselineDrift": baseline_drift, "returnDrift": return_drift, "noInputTransitionEvents": no_input_events,
            "truncated": any(state["_response"].get("truncated", False) or state["_response"].get("eventsTruncated", False)
                             for state in states),
            "scope": "bounded local styles and CSS transition events; diagnostic only"}


def _response_classification(ref: dict[str, Any], impl: dict[str, Any]) -> str:
    if ref.get("status") == "observed-response":
        return "reference-response-outside-subject-endpoints"
    if (ref.get("status") != "no-observed-response" or ref.get("truncated")
            or impl.get("measurementStatus") != "measured" or impl.get("truncated")):
        return "inconclusive"
    if impl.get("status") == "observed-response":
        return "clone-only-observed-response"
    if impl.get("status") == "no-observed-response" and not impl.get("subjectEndpointChanged"):
        return "paired-no-observed-response"
    return "inconclusive"


def _hover_unmeasurable(reason: str, receipts: dict[str, Any]) -> tuple[bool, dict[str, Any], dict[str, Any]]:
    return False, {"_hover": {"status": "unmeasurable", "reason": reason, **receipts}}, {}


def _held_by_owner(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """True when the hover response itself moved the target away from the pointer.

    A label that clips or slides out on hover stops being hit, but its link or
    button is still hovered at the same point. A pointer that never arrived
    leaves the owner unhovered or the target unchanged.
    """
    owner = after["_probe"].get("owner")
    return (isinstance(owner, dict) and owner.get("hover") is True and owner.get("hit") is True
            and hover_style_changed(before, after))


def _measure_hover_delta(
    session: str, selector: str, qa: Any, *, reference: dict[str, Any] | None = None,
    route: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any], dict[str, Any]] | None:
    """Measure one hittable target after scrolling, retaining native action receipts."""
    receipts: dict[str, Any] = {"actions": []}

    def action(*args: str) -> bool:
        result = qa._run_agent_browser(["agent-browser", "--session", session, *args])
        receipt = {"command": list(args), "returncode": result.returncode,
                   "stderr": str(result.stderr or "")[:500]}
        receipts["actions"].append(receipt)
        return bool(result.returncode == 0)

    if not action("mouse", "move", "-1", "-1"):
        return _hover_unmeasurable("could not reset pointer", receipts)
    from ui_clone.fast import hover_routes

    phase = (route or {}).get("phase")
    if route and phase:
        # An unsuccessful target search may have scrolled only the reference.
        # Start both independent phase observers from the same viewport.
        qa._scroll_to(session, 0)
        receipts["phase"] = hover_routes.await_phase(qa, session, selector, route)
    target = qa._unwrap_eval_json(qa._eval_text(session, _hover_prepare_js(selector, reference, route=route)))
    if target is None:
        return None
    if isinstance(target, dict) and target.get("status") == "not-applicable":
        return False, {"_hover": {**target, **receipts}}, {}
    if not isinstance(target, dict) or target.get("status") != "ready":
        receipts["preparation"] = target
        reason = target.get("reason", "target preparation failed") if isinstance(target, dict) else "target preparation failed"
        return _hover_unmeasurable(str(reason), receipts)
    resolved = target["selector"]

    def snapshot(timing_phase: str = "baseline") -> dict[str, Any] | None:
        script = _hover_style_js(resolved, target.get("inputSelector"), target.get("anchor"),
                                 phase["selector"] if phase else None, timing_phase)
        for attempt in range(13):
            if attempt:
                time.sleep(0.12)
            value = qa._unwrap_eval_json(qa._eval_text(session, script))
            if not isinstance(value, dict):
                return None
            probe = value.get("_probe")
            if not isinstance(probe, dict) or not probe.get("transitioning"):
                return value
            receipts.setdefault("inFlight", []).append(value)
        raise TimeoutError("CSS transition did not settle")

    hovered = False
    reset_pointer = False
    try:
        time.sleep(HOVER_SETTLE_S)
        initial = snapshot()
        time.sleep(HOVER_SETTLE_S)
        before = snapshot("enter")
        receipts.update(target=target, initial=initial, before=before)
        if not initial or not before or not isinstance(before.get("_probe"), dict):
            return _hover_unmeasurable("missing settled baseline receipt", receipts)
        probe = before["_probe"]
        if not probe.get("hit") or probe.get("hover"):
            return _hover_unmeasurable("baseline target is covered or already hovered", receipts)
        if initial.get("_probe", {}).get("scrollY") != probe.get("scrollY") or hover_style_changed(initial, before):
            return _hover_unmeasurable("baseline changes without hover", receipts)
        if reference is not None and abs(float(probe["scrollY"]) - float(reference["scrollY"])) > 1:
            return _hover_unmeasurable("implementation scroll does not match reference", receipts)
        hovered = True
        # Locator hover can scroll even a fixed control. Use the very point
        # checked by elementFromPoint instead of asking it to align the node.
        point = probe.get("point")
        command = (["mouse", "move", str(point[0]), str(point[1])] if point
                   else ["hover", target.get("inputSelector", resolved)])
        if not action(*command):
            return _hover_unmeasurable("native hover action failed", receipts)
        if route and route.get("foreground"):
            window = hover_routes.observe_background(qa, session, target, HOVER_STYLE_FIELDS,
                                                      route["phase"]["settleMs"])
            receipts["foregroundWindow"] = window
            if (window.get("hover") is not True or window.get("samples", 0) < 2
                    or window.get("transition") is not False or window.get("changed") is not False):
                return _hover_unmeasurable("decorative background changed or lost hover", receipts)
        else:
            time.sleep(HOVER_SETTLE_S)
        after = snapshot("exit")
        receipts["after"] = after
        if not after or not isinstance(after.get("_probe"), dict):
            return _hover_unmeasurable("missing hover receipt", receipts)
        after_probe = after["_probe"]
        if not after_probe.get("hover") or not after_probe.get("hit"):
            if route or target.get("passive") or not _held_by_owner(before, after):
                return _hover_unmeasurable("pointer did not reach target", receipts)
            receipts["heldBy"] = "owner"
        if probe["scrollY"] != after_probe.get("scrollY"):
            return _hover_unmeasurable("scroll changed during hover", receipts)
        if not action("mouse", "move", "-1", "-1"):
            return _hover_unmeasurable("could not reset hovered target", receipts)
        reset_pointer = True
        time.sleep(HOVER_SETTLE_S)
        reset = snapshot("done")
        receipts["reset"] = reset
        if not reset or reset.get("_probe", {}).get("hover") or hover_style_changed(before, reset):
            return _hover_unmeasurable("hover state did not reset", receipts)
        if target.get("passive"):
            for state in (initial, before, after, reset):
                subject = state.get("_subject", {})
                if subject != {"pointerEvents": "none", "hover": False, "sampleCount": 9, "hitCount": 0}:
                    return _hover_unmeasurable("passive media hit-test evidence is incomplete", receipts)
        receipts["timing"] = reset.get("_timing", {"enter": [], "exit": []})
        receipts["response"] = _hover_response_diagnostic(receipts)
        before = dict(before)
        before["_hover"] = {**target, **receipts, "status": "measured"}
        return hover_style_changed(before, after), before, after
    except TimeoutError as exc:
        return _hover_unmeasurable(str(exc), receipts)
    finally:
        if hovered and not reset_pointer:
            action("mouse", "move", "-1", "-1")
        qa._eval_text(session, "(() => {const o=window.__uiCloneHoverTiming;"
                      "if(o)document.removeEventListener('transitionrun',o.handler,true);delete window.__uiCloneHoverTiming;"
                      "for(const attr of ['data-ui-clone-hover-probe','data-ui-clone-hover-input'])"
                      "document.querySelectorAll('['+attr+']').forEach(el=>el.removeAttribute(attr));return true;})()")


def _run_transition_fires(
    ref_session: str, impl_session: str, motion: dict[str, Any] | None, qa: Any
) -> dict[str, Any]:
    transitions = (motion or {}).get("transitions")
    if not isinstance(transitions, list) or not transitions:
        return {"name": "transition-fires", "pass": True, "detail": "no CSS transitions recorded on ref", "entries": []}

    from ui_clone.fast import hover_routes

    targets = select_transition_targets(transitions)
    plan = hover_routes.load([str(_transition_selector(t)) for t in targets])
    entries: list[dict[str, Any]] = []
    for target in targets:
        selector = str(_transition_selector(target))
        entry: dict[str, Any] = {"selector": selector, "property": target.get("property")}
        entries.append(entry)
        route = plan["routes"].get(selector) if plan else None
        if not route or not plan:
            _observe_transition(entry, ref_session, impl_session, qa)
            continue
        actions: list[dict[str, Any]] = []
        urls = plan["urls"]
        entry["route"] = {"urls": urls, "configuration": route, "actions": actions}
        sessions = (ref_session, impl_session)
        try:
            if "before" in route:
                hover_routes.apply(qa, sessions, urls, route["before"], actions)
            try:
                _observe_transition(entry, ref_session, impl_session, qa)
            finally:
                if "after" in route:
                    hover_routes.apply(qa, sessions, urls, route["after"], actions)
        except ValueError as exc:
            entry.update(outcome="unmeasurable", reason=str(exc))
    return transition_fires_result(entries)


def _compare_hover_timing(reference: Any, implementation: Any) -> dict[str, Any]:
    """Compare fired transition metadata without claiming intermediate-pixel parity."""
    ref = reference.get("timing", {}) if isinstance(reference, dict) else {}
    impl = implementation.get("timing", {}) if isinstance(implementation, dict) else {}
    differences: list[str] = []
    observed = False
    directions: dict[str, str] = {}
    for direction in ("enter", "exit"):
        expected = ref.get(direction, []) if isinstance(ref, dict) else []
        actual = impl.get(direction, []) if isinstance(impl, dict) else []
        directions[direction] = "matched" if expected and actual else "not-measured"
        if expected or actual:
            observed = True
            # Events for different properties can be delivered in any order.
            ordered_expected = sorted(json.dumps(e, sort_keys=True) for e in expected)
            ordered_actual = sorted(json.dumps(e, sort_keys=True) for e in actual)
            if ordered_expected != ordered_actual:
                differences.append(direction)
                directions[direction] = "fail"
    complete = all(value == "matched" for value in directions.values())
    return {"status": "fail" if differences else "matched" if complete else "partial" if observed else "not-measured",
            "reference": ref, "implementation": impl, "directions": directions, "differentDirections": differences,
            "covers": "observed CSS timing metadata only"}


def _hover_disclosure(qa: Any, session: str, selector: str) -> dict[str, Any] | None:
    """Observe a hidden subject group belonging to one closed local disclosure."""
    script = r"""(() => {
      const nodes=[...document.querySelectorAll(SELECTOR)];
      if(!nodes.length || nodes.length>200)return null;
      const controls=[...document.querySelectorAll('[aria-controls]')];
      const panelFor=target=>{
        for(let e=target;e;e=e.parentElement){
          if(e.id && controls.some(c=>c.getAttribute('aria-controls')===e.id))return e;
        }
        return null;
      };
      const panel=panelFor(nodes[0]);
      if(!panel || nodes.some(node=>panelFor(node)!==panel))return null;
      const hidden=e=>{
        const r=e.getBoundingClientRect();
        if(r.width<2||r.height<2)return true;
        for(let n=e;n;n=n.parentElement){const s=getComputedStyle(n);
          if(s.display==='none'||(n===e&&s.visibility!=='visible')||Number(s.opacity)<.15)return true;}
        return false;
      };
      if(nodes.some(node=>!hidden(node)))return null;
      const matches=controls.filter(e=>e.getAttribute('aria-controls')===panel.id);
      if(matches.length!==1)return null;
      const control=matches[0];
      if(control.tagName!=='BUTTON'||control.disabled||control.form||control.hasAttribute('formaction')||control.hasAttribute('formmethod')||
         control.hasAttribute('form')||control.type!=='button'||control.getAttribute('aria-expanded')!=='false'||hidden(control))return null;
      const name=(control.getAttribute('aria-label')||control.textContent||'').replace(/\s+/g,' ').trim();
      if(!name||name.length>160)return null;
      const r=control.getBoundingClientRect(),x=Math.floor(r.x+r.width/2),y=Math.floor(r.y+r.height/2);
      // Offscreen controls are observed here. Paired opt-in preparation must
      // scroll and hit-test them again before any native click is attempted.
      if(x>=0&&y>=0&&x<innerWidth&&y<innerHeight){
        const hit=document.elementFromPoint(x,y);
        if(!hit||hit.closest('button')!==control)return null;
      }
      const id=JSON.stringify(panel.id);
      const button='button[aria-controls='+id+']',panelSelector='[id='+id+']';
      if(document.querySelectorAll(panelSelector).length!==1)return null;
      return {url:location.href,selector:button,panel:panelSelector,name};
    })()""".replace("SELECTOR", json.dumps(selector), 1)
    value = qa._unwrap_eval_json(qa._eval_text(session, script))
    fields = ("url", "selector", "panel", "name")
    if not isinstance(value, dict) or set(value) != set(fields) or not all(
        isinstance(value.get(k), str) and value[k] for k in fields
    ):
        return None
    return value


def _observe_disclosed_transition(
    entry: dict[str, Any], ref_session: str, impl_session: str, qa: Any,
) -> bool:
    """Use matching observed aria-controls relationships and paired native actions."""
    from ui_clone.fast import hover_routes

    reference = _hover_disclosure(qa, ref_session, entry["selector"])
    if reference is None:
        return False
    implementation = _hover_disclosure(qa, impl_session, entry["selector"])
    entry["discovery"] = {"reference": reference, "implementation": implementation,
                          "kind": "aria-controls-disclosure",
                          "actionsEnabled": os.environ.get("UI_CLONE_DISCOVER_DISCLOSURES") == "1"}
    if os.environ.get("UI_CLONE_DISCOVER_DISCLOSURES") != "1":
        entry.update(outcome="unmeasurable", reason="hidden target requires a native disclosure action; discovery actions are disabled")
        return True
    if implementation is None or any(reference[k] != implementation[k] for k in ("selector", "panel", "name")):
        entry.update(outcome="unmeasurable", reason="reference disclosure has no matching closed implementation control")
        return True
    urls = [reference["url"], implementation["url"]]
    step: dict[str, Any] = {key: reference[key] for key in ("selector", "panel", "name")}
    step["_discovered"] = True
    route = {"before": {"action": "open", **step}, "after": {"action": "close", **step}}
    actions: list[dict[str, Any]] = []
    entry["route"] = {"urls": urls, "configuration": route, "actions": actions, "discovered": True}
    opened = False
    try:
        hover_routes.apply(qa, (ref_session, impl_session), urls, route["before"], actions)
        opened = True
        if actions and "closeName" in actions[-1]:
            # Use the paired expanded label only for this same observed disclosure.
            route["after"].update(name=actions[-1]["closeName"], _closedName=step["name"])
        _observe_transition(entry, ref_session, impl_session, qa)
    except ValueError as exc:
        entry.update(outcome="unmeasurable", reason=str(exc))
        if not opened:
            entry["restoration"] = {"status": "unmeasurable", "reason": "disclosure opening did not complete; inspect native action receipts before further input"}
    finally:
        if opened:
            try:
                hover_routes.apply(qa, (ref_session, impl_session), urls, route["after"], actions)
            except ValueError as exc:
                entry.update(outcome="unmeasurable", reason=str(exc))
                entry["restoration"] = {"status": "unmeasurable", "reason": str(exc)}
    return True


def _observe_transition(entry: dict[str, Any], ref_session: str, impl_session: str, qa: Any) -> None:
    selector = entry["selector"]
    config = entry.get("route")
    ref_options = {"route": {**config["configuration"], "url": config["urls"][0]}} if config else {}
    impl_options = {"route": {**config["configuration"], "url": config["urls"][1]}} if config else {}
    phased = config and "phase" in config["configuration"]
    if phased:
        # Each browser takes its own first declared natural edge. Serial replay
        # could miss a whole rotation. Compare both input receipts below.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=2) as pool:
            ref_future = pool.submit(_measure_hover_delta, ref_session, selector, qa, **ref_options)
            impl_future = pool.submit(_measure_hover_delta, impl_session, selector, qa, **impl_options)
            ref_measurement, impl_measurement = ref_future.result(), impl_future.result()
    else:
        ref_measurement = _measure_hover_delta(ref_session, selector, qa, **ref_options)
    if ref_measurement is None:
        entry.update(outcome="unmeasurable" if ref_options else "unmatched", reason="selector not found on ref")
        return
    ref_fired, ref_before, ref_after = ref_measurement
    ref_receipt = ref_before.get("_hover")
    entry["reference"] = {"before": ref_before, "after": ref_after}
    if (not config and isinstance(ref_receipt, dict)
            and ref_receipt.get("status") in ("unmeasurable", "not-applicable")
            and _observe_disclosed_transition(entry, ref_session, impl_session, qa)):
        return
    if isinstance(ref_receipt, dict) and ref_receipt.get("status") == "unmeasurable":
        entry.update(outcome="unmeasurable", reason=ref_receipt["reason"])
        return
    if isinstance(ref_receipt, dict) and ref_receipt.get("status") == "not-applicable":
        entry.update(outcome="unmeasurable" if ref_options else "skip", reason=ref_receipt["reason"])
        return
    if _incomplete_endpoints(ref_before, ref_after):
        entry.update(outcome="unmeasurable", reason="missing reference transition endpoint")
        return
    if not ref_fired and not ref_options and not (isinstance(ref_receipt, dict) and ref_receipt.get("passive")):
        entry.update(outcome="skip", reason="no measurable ref-side hover delta")
        # Paired diagnostic replay exposes clone-only/local responses without
        # converting absence of a reference subject delta into a pass or fail.
        response = {"reference": ref_receipt.get("response", {"status": "not-measured"})
                    if isinstance(ref_receipt, dict) else {"status": "not-measured"}}
        # Extra input can start autoplay or leave JS state behind. Keep it out
        # of the default run, including when the pointer can move without scroll.
        if (os.environ.get("UI_CLONE_HOVER_REPLAY") == "1"
                and isinstance(ref_receipt, dict) and ref_receipt.get("status") == "measured"):
            try:
                paired = _measure_hover_delta(impl_session, selector, qa,
                                              reference={**ref_receipt, "_diagnosticNoScroll": True})
                if paired is None:
                    response["implementation"] = {"status": "not-measured", "reason": "selector not found"}
                else:
                    impl_fired, impl_before, impl_after = paired
                    impl_receipt = impl_before.get("_hover", {})
                    response["implementation"] = {
                        **impl_receipt.get("response", {"status": "not-measured"}),
                        "subjectEndpointChanged": bool(impl_fired),
                        "measurementStatus": impl_receipt.get("status", "unknown"),
                        "reason": impl_receipt.get("reason"),
                    }
                    response["implementation"]["receipts"] = {"before": impl_before, "after": impl_after}
            except Exception as exc:  # Preserve the original skip on diagnostic failure.
                response["implementation"] = {"status": "not-measured", "reason": type(exc).__name__}
        response["classification"] = _response_classification(response["reference"], response.get("implementation", {}))
        entry["responseDiagnostic"] = response
        return
    if not phased:
        impl_measurement = (_measure_hover_delta(impl_session, selector, qa, reference=ref_receipt, **impl_options)
                            if isinstance(ref_receipt, dict) else _measure_hover_delta(impl_session, selector, qa))
    if impl_measurement is None:
        entry.update(outcome="fail", reason="selector not found on impl")
        return
    impl_fired, impl_before, impl_after = impl_measurement
    entry["implementation"] = {"before": impl_before, "after": impl_after}
    impl_receipt = impl_before.get("_hover", {})
    entry["responseDiagnostic"] = {"reference": ref_receipt.get("response", {"status": "not-measured"})
                                   if isinstance(ref_receipt, dict) else {"status": "not-measured"},
                                   "implementation": impl_receipt.get("response", {"status": "not-measured"})}
    if impl_receipt.get("status") == "unmeasurable":
        entry.update(outcome="unmeasurable", reason=impl_receipt["reason"])
        return
    if _incomplete_endpoints(impl_before, impl_after):
        entry.update(outcome="unmeasurable", reason="missing implementation transition endpoint")
        return
    if phased:
        keys = ("identity", "inputIdentity", "anchor", "scrollY", "passive")
        if (not isinstance(ref_receipt, dict) or not ref_receipt.get("phase") or not impl_receipt.get("phase")
                or any(ref_receipt.get(k) != impl_receipt.get(k) for k in keys)
                or any(ref_receipt.get("foregroundWindow", {}).get(k) != impl_receipt.get("foregroundWindow", {}).get(k)
                       for k in ("duration", "delay", "windowMs"))):
            entry.update(outcome="unmeasurable", reason="different targets at the requested phase")
            return
    if isinstance(ref_receipt, dict) and ref_receipt.get("passive") and not ref_fired:
        if ref_options and hover_style_changed(ref_before, impl_before):
            entry.update(outcome="unmeasurable", reason="different passive media phases")
        elif impl_receipt.get("passive") and not impl_fired:
            entry.update(outcome="skip", reason="paired passive media is unchanged under native hover of its hit-tested control")
        else:
            entry.update(outcome="fail", reason="passive media behavior differs from reference")
        return
    if ref_options and not ref_fired:
        if config and config["configuration"].get("control"):
            entry.update(outcome="unmeasurable", reason="navigation control did not trigger a reference change")
        elif impl_receipt.get("status") != "measured":
            entry.update(outcome="unmeasurable", reason="missing paired hover receipt")
        elif impl_fired or hover_style_changed(ref_before, impl_before) or hover_style_changed(ref_after, impl_after):
            entry.update(outcome="fail", reason="paired hover baseline or response differs")
        else:
            entry.update(outcome="skip", reason="both targets unchanged under the paired input")
        return
    changed_fields = tuple(f for f in _hover_fields(ref_before, ref_after)
                          if hover_style_changed(ref_before, ref_after, (f,)))
    matching = not (hover_style_changed(ref_before, impl_before, changed_fields)
                    or hover_style_changed(ref_after, impl_after, changed_fields))
    timing = _compare_hover_timing(ref_receipt, impl_receipt)
    entry["timing"] = timing
    entry["coverage"] = {"endpoints": bool(impl_fired and matching),
                         "timing": timing["status"], "trajectory": "not-measured"}
    entry["outcome"] = "pass" if impl_fired and matching and timing["status"] != "fail" else "fail"
    if not impl_fired:
        entry["reason"] = "ref shows a measured hover delta; impl does not"
    elif not matching:
        entry["reason"] = "measured hover values differ from reference"
    elif timing["status"] == "fail":
        entry["reason"] = "observed CSS transition timing differs from reference"
