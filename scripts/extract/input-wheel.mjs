/** Record trusted native wheel inputs and the target response on its input clock. */
import fs from 'node:fs/promises';
import path from 'node:path';
import { randomUUID } from 'node:crypto';

function schedule(options) {
  const distance = options.endPx - options.startPx;
  const travel = Math.max(180, Math.min(600, Math.round(options.durationMs / 2)));
  const hold = options.durationMs + 300;
  const weights = [1, 2, 4, 6, 4, 2, 1], total = 20;
  const steps = weights.map((_, i) => Math.round(distance * weights.slice(0, i + 1).reduce((a,b) => a+b, 0) / total)
    - Math.round(distance * weights.slice(0, i).reduce((a,b) => a+b, 0) / total));
  return ['entry','reverse','reentry'].flatMap((phase, leg) => steps.map((step, i) => ({
    ms: leg * (travel + hold) + Math.round(i * travel / (steps.length - 1)),
    deltaY: (leg === 1 ? -1 : 1) * step, phase,
  })).filter(row => row.deltaY !== 0));
}

function validate(options, side, out, inputs) {
  if (!['a','b','c'].includes(side) || !path.isAbsolute(out)) throw Error('Invalid wheel output');
  if (typeof options.selector !== 'string' || !options.selector.trim() || options.selector.length > 4096) throw Error('Invalid wheel selector');
  for (const [name,min,max] of [['width',7,10000],['height',7,10000],['startPx',0,1000000],['endPx',1,1000000],['durationMs',100,10000],['readyWaitMs',0,30000]]) {
    if (!Number.isInteger(options[name]) || options[name] < min || options[name] > max) throw Error('Invalid wheel option '+name);
  }
  if (options.endPx <= options.startPx) throw Error('endPx must exceed startPx');
  if (!Array.isArray(inputs) || inputs.length < 1 || inputs.length > 256) throw Error('Expected 1..256 wheel inputs');
  let previous = -1;
  for (const row of inputs) {
    if (!Number.isFinite(row.ms) || row.ms < 0 || row.ms > 60000 || row.ms <= previous
        || !Number.isFinite(row.deltaY) || row.deltaY === 0 || Math.abs(row.deltaY) > 1000000) throw Error('Invalid wheel input schedule');
    previous = row.ms;
  }
  if (inputs[0].ms !== 0) throw Error('The first wheel input must be at zero');
}

/** A final read can share a browser clock tick with a RAF. Keep conflicts visible. */
export function compactWheelSamples(rows) {
  const samples = [], repeatedIndices = [], issues = [];
  for (const [index, row] of rows.entries()) {
    const previous = samples.at(-1);
    if (!Number.isFinite(row.ms) || (previous && row.ms < previous.ms)) {
      issues.push('Invalid wheel sample clock at index ' + index);
    } else if (previous && row.ms === previous.ms) {
      const keys = Object.keys(row);
      if (keys.length === Object.keys(previous).length &&
          keys.every(key => Object.hasOwn(previous, key) && Object.is(row[key], previous[key]))) {
        repeatedIndices.push(index);
        continue;
      }
      issues.push('Conflicting wheel samples at index ' + index);
    }
    samples.push(row);
  }
  return {samples, repeatedIndices, issues};
}

// Translate timestamps only. Keep duration fields and the renderer's
// original frame clock separate from the first trusted listener's clock.
export function onInputClock(event, origin = 0) {
  const row = {...event, ms:event.ms-origin};
  if (Number.isFinite(event.eventMs)) row.eventMs = event.eventMs-origin;
  if (event.type === 'wheel') {
    row.priorFrameFromStartMs = event.priorFrameMs ?? null;
    row.priorFrameMs = Number.isFinite(event.priorFrameMs) ? event.priorFrameMs-origin : null;
  }
  return row;
}

// Viewport geometry can change while the window stays put. Never convert
// subject travel into document scroll or attribute the change to an input.
function stationarySubject(first, samples, wheel) {
  if (!wheel?.trusted || !Number.isFinite(wheel.eventMs) || wheel.eventMs > wheel.ms) return null;
  const before = samples.filter(s => s.ms <= wheel.eventMs).at(-1) ?? first;
  if (before.ms > wheel.eventMs) return null;
  const rows = samples.filter(s => s.ms >= wheel.ms);
  const eligible = s => s.pageVisible && s.displayed && s.inViewport && s.effectiveOpacity > 0
    && s.width > 0 && s.height > 0 && s.assetsReady && s.fontStatus === 'loaded';
  if (!rows.length || !eligible(before) ||
      samples.some(s => s.ms >= before.ms && (s.y !== before.y || s.windowX !== before.windowX))) return null;
  const visible = rows.filter(eligible);
  if (!visible.length) return null;
  return {
    diagnosticOnly: true, acceptanceEligible: false,
    baselineMs: before.ms - wheel.ms, observed: visible.length, excluded: rows.length - visible.length,
    maxAbsLeftPx: Math.max(...visible.map(s => Math.abs(s.left - before.left))),
    maxAbsTopPx: Math.max(...visible.map(s => Math.abs(s.top - before.top))),
  };
}

// Keep renderer stalls and compositor acknowledgements out of the dispatch clock.
// The page listener independently records the actual trusted delivery times.
export async function dispatchWheels(planned, result, send,
  now = () => performance.now(), sleep = ms => new Promise(resolve => setTimeout(resolve,ms))) {
  // Replay targets are listener timestamps on frame boundaries. Submit inside
  // the preceding frame so timer wakeup jitter does not miss that boundary.
  // Use the same lead on B and C. Never change the requested or observed times.
  const replay = result.side === 'b' || result.side === 'c';
  const lead = replay && planned.length > 1 ? Math.min(result.frameIntervalMs/2, planned[1].ms/2) : 0;
  const pending = [];
  const origin = now();
  try {
    for (const row of planned) {
      const leadMs = row.ms ? lead : 0;
      const deadline = origin + row.ms - leadMs;
      while (now() < deadline) await sleep(Math.ceil(deadline - now()));
      if (result.issues.length) break;
      const sent = now();
      const receipt = {...row, leadMs, dispatchMs:sent-origin};
      result.deliveries.push(receipt);
      pending.push(send(row.deltaY).then(() => {
        receipt.ackDurationMs = now()-sent;
      }, error => { result.issues.push(error.message); }));
    }
  } finally { await Promise.all(pending); }
}

// A lost or merged event can shift every subsequent index. Keep the raw
// listener history, but do not infer any dispatch-to-frame correspondence.
export function matchWheelReceipts(planned, deliveries, wheels) {
  const requested = planned.length, dispatched = deliveries.length, received = wheels.length;
  const issues = [];
  if (dispatched !== requested || received !== requested) {
    issues.push(`Wheel input counts differ (requested ${requested}, dispatched ${dispatched}, received ${received})`);
  }
  if (wheels.some((e,i) => e.trusted !== true || e.deltaMode !== 0 || e.deltaY !== planned[i]?.deltaY)) {
    issues.push('Wheel delivery was untrusted, coalesced or altered');
  }
  if (wheels.some((e,i) => !Number.isFinite(e.ms) || (i && e.ms <= wheels[i-1].ms)
      || e.ms - wheels[0].ms > 60000)) {
    issues.push('Wheel receipt times cannot form a replay schedule');
  }
  const paired = issues.length === 0;
  const first = wheels[0]?.priorFrameMs;
  for (const [i,d] of deliveries.entries()) {
    const frame = wheels[i]?.priorFrameMs;
    d.frameMs = paired && Number.isFinite(frame) && Number.isFinite(first) ? frame-first : null;
  }
  return {requested, dispatched, received, paired, issues};
}

/** The caller owns fresh navigation, readiness and browser lifecycle. */
export async function recordWheel(page, options, side, out, inputs = null) {
  const planned = inputs == null ? schedule(options) : inputs.map(row => ({...row}));
  validate(options, side, out, planned);
  const result = {diagnosticOnly:true, driver:'native-wheel', side, options:{...options}, url:page.url(),
    status:'unmeasurable', plannedInputs:planned, inputs:[], samples:[], events:[], issues:[]};
  const key = '__uiCloneWheel_' + randomUUID().replaceAll('-','');
  const file = path.join(out, 'wheel-'+side+'.json');
  await fs.mkdir(out, {recursive:true});
  try {
    await fs.access(file);
    throw Error('Refusing to overwrite '+path.basename(file));
  } catch (error) { if (error.code !== 'ENOENT') throw error; }
  const wait = ms => new Promise(resolve => setTimeout(resolve,ms));
  try {
    await page.evaluate(({options}) => (() => {
      if (innerWidth !== options.width || innerHeight !== options.height) throw Error('Wheel viewport mismatch');
      scrollTo({top:options.startPx,behavior:'instant'});
    })(), {options});
    await wait(Math.max(300,options.durationMs + 100));
    await page.mouse.move(Math.floor(options.width/2),Math.floor(options.height/2));
    // Observe the local display cadence before scheduling any inputs.
    result.frameIntervalMs=await page.evaluate(() => (() => new Promise((resolve,reject)=>{
      const stamps=[];
      let callback;
      const timer=setTimeout(()=>{
        cancelAnimationFrame(callback);
        reject(Error('Wheel frame calibration stalled'));
      },1200);
      function calibrate(t) {
        stamps.push(t);
        if(stamps.length<6){callback=requestAnimationFrame(calibrate);return;}
        clearTimeout(timer);
        resolve(stamps.slice(1).map((v,i)=>v-stamps[i]).sort((a,b)=>a-b)[2]);
      }
      callback=requestAnimationFrame(calibrate);
    }))());
    if(!(result.frameIntervalMs>0&&result.frameIntervalMs<=100))throw Error('Unstable wheel frame clock');
    result.identity = await page.evaluate(({key,options}) => (() => {
      const targets = document.querySelectorAll(options.selector);
      if (targets.length !== 1) throw Error('Wheel selector must identify exactly one node');
      const target = targets[0];
      if (Math.abs(scrollY-options.startPx)>1) throw Error('Wheel setup position unreachable');
      const state = {target, started:performance.now(), active:true, samples:[], events:[], scrollEvents:[], scrollEventsTruncated:false, issues:[], raf:0};
      function read() {
        if (!target.isConnected || document.querySelectorAll(options.selector).length !== 1 || document.querySelector(options.selector) !== target) throw Error('Wheel target disappeared or was replaced');
        const r=target.getBoundingClientRect(),s=getComputedStyle(target);
        let effectiveOpacity=1,displayed=true;
        for(let el=target;el;el=el.parentElement){const css=getComputedStyle(el);effectiveOpacity*=Number(css.opacity);displayed&&=css.display!=='none'&&css.visibility==='visible'}
        const assetsReady=[target,...target.querySelectorAll('img')].every(el=>!(el instanceof HTMLImageElement)||!el.getClientRects().length||(el.complete&&el.naturalWidth>0));
        return {ms:performance.now()-state.started,y:scrollY,windowX:scrollX,pageVisible:!document.hidden,
          top:r.top,documentTop:r.top+scrollY,left:r.left,width:r.width,height:r.height,
          opacity:Number(s.opacity),effectiveOpacity,transform:s.transform,displayed,assetsReady,fontStatus:document.fonts.status,
          inViewport:r.bottom>0&&r.top<innerHeight&&r.right>0&&r.left<innerWidth};
      }
      state.read=read;
      state.first=read();
      if(!state.first.width||!state.first.height)throw Error('Wheel target has no layout geometry');
      // Hints are captured once, outside the RAF response sampler.
      const pointed=document.elementFromPoint(Math.floor(innerWidth/2),Math.floor(innerHeight/2));
      state.ownerHints=[];
      for(let node=pointed;node;node=node.parentElement){
        const css=getComputedStyle(node);
        if(node.scrollHeight>node.clientHeight+1&&/(auto|scroll|overlay)/.test(css.overflowY))
          state.ownerHints.push({kind:'element',tag:node.localName,id:node.id,classes:[...node.classList],maxScrollPx:node.scrollHeight-node.clientHeight});
      }
      state.ownerHints.push({kind:'document',maxScrollPx:Math.max(0,document.documentElement.scrollHeight-innerHeight)});
      state.wheel = event => {
        if (!state.active) return;
        const receipt = {type:'wheel',ms:performance.now()-state.started,eventMs:event.timeStamp-state.started,
          priorFrameMs:state.lastFrameMs??null,
          deltaY:event.deltaY,deltaX:event.deltaX,deltaMode:event.deltaMode,trusted:event.isTrusted,
          cancelable:event.cancelable,defaultPrevented:null,checkedAfterMs:null};
        state.events.push(receipt);
        // Descendant listeners have not run yet. A microtask can also run
        // between listeners. Keep null if teardown wins the race.
        setTimeout(() => {
          if (!state.active || event.eventPhase !== 0) return;
          receipt.defaultPrevented = event.defaultPrevented;
          receipt.checkedAfterMs = performance.now() - state.started - receipt.ms;
        }, 0);
      };
      state.scroll = event => {
        if(!state.active)return;
        const ms=performance.now()-state.started;
        // Keep the legacy window observation separate from the actual event owner.
        state.events.push({type:'scroll',ms,y:scrollY});
        if(state.scrollEvents.length>=5000){state.scrollEventsTruncated=true;return;}
        const node=event.target,documentOwner=node===document||node===window;
        state.scrollEvents.push({ms,eventMs:event.timeStamp-state.started,windowY:scrollY,
          y:documentOwner?scrollY:node.scrollTop,
          owner:documentOwner?{kind:'document'}:{kind:'element',tag:node.localName,id:node.id,classes:[...(node.classList||[])]},
          trusted:event.isTrusted});
      };
      addEventListener('wheel',state.wheel,{capture:true,passive:true});
      addEventListener('scroll',state.scroll,{capture:true,passive:true});
      function sample(t){
        if(!state.active)return;
        state.lastFrameMs=t-state.started;
        try{
          const frame=read();state.samples.push(frame);
          if(!state.firstChange&&['opacity','documentTop','left','width','height','transform'].some(k=>frame[k]!==state.first[k])){
            state.firstChange={type:'first-change',ms:frame.ms};state.events.push(state.firstChange);
          }
          if(state.samples.length>=5000)throw Error('Wheel sample limit reached');
        }catch(error){state.issues.push(error.message);state.active=false;return}
        state.raf=requestAnimationFrame(sample);
      }
      state.samples.push({...state.first,ms:0});
      state.raf=requestAnimationFrame(sample);
      window[key]=state;
      return {tag:target.localName,role:target.getAttribute('role'),text:target.textContent.trim().replace(/\s+/g,' '),label:target.getAttribute('aria-label'),alt:target.getAttribute('alt')};
    })(),{key,options});
    // Establish a pre-input frame, then send each input at its absolute deadline.
    if (planned.length === 1) await wait(165);
    await page.evaluate(() => (() => new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(Error('Wheel animation frame clock stalled')),500);
      requestAnimationFrame(()=>{clearTimeout(timer);resolve();});
    }))());
    result.deliveries=[];
    await dispatchWheels(planned,result,dy=>page.mouse.wheel(0,dy));
    await wait(options.durationMs+300);
  } catch(error) { result.issues.push(String(error.message||error)); }
  finally {
    const data = await page.evaluate(key=>(()=>{
      const s=window[key];if(!s)return null;
      s.active=false;cancelAnimationFrame(s.raf);
      removeEventListener('wheel',s.wheel,true);removeEventListener('scroll',s.scroll,true);
      try{s.samples.push(s.read())}catch(error){s.issues.push(error.message)}
      delete window[key];
      return {samples:s.samples,events:s.events,issues:s.issues,first:s.first,scrollEvents:s.scrollEvents,scrollEventsTruncated:s.scrollEventsTruncated,ownerHints:s.ownerHints};
    })(),key).catch(error=>{result.issues.push(error.message);return null});
    if(data){
      // Exclude the synthetic zero-time baseline from real clock comparisons.
      const observed = compactWheelSamples(data.samples.slice(1));
      result.repeatedSampleIndices = observed.repeatedIndices;
      result.issues.push(...data.issues, ...observed.issues);
      const wheels=data.events.filter(e=>e.type==='wheel'),origin=wheels[0]?.ms;
      result.receiptMatch = matchWheelReceipts(planned, result.deliveries ?? [], wheels);
      result.issues.push(...result.receiptMatch.issues);
      result.stationaryWindowSubject = !result.issues.length
        ? stationarySubject(data.first, observed.samples, wheels[0]) : null;
      result.scrollEvents=data.scrollEvents.map(e=>onInputClock(e,origin));
      result.scrollEventsTruncated=data.scrollEventsTruncated;
      result.scrollOwnerHints=data.ownerHints;
      result.events=data.events.map(e=>onInputClock(e,origin));
      if (planned.length === 1 && origin !== undefined) {
        result.eventClockSamples = observed.samples.map(({ms,y})=>({ms:ms-origin,y}));
      }
      result.samples=[{...data.first,ms:0},...observed.samples.filter(s=>s.ms>=(origin??0)).map(s=>({...s,ms:s.ms-(origin??0)}))];
      result.inputs=wheels.map(e=>({ms:e.ms-origin,deltaY:e.deltaY}));
      result.inputOriginMs=origin??null;
      result.maxDeliveryErrorMs=result.receiptMatch.paired?Math.max(...wheels.map((e,i)=>Math.abs(e.ms-origin-planned[i].ms))):null;
      if(result.maxDeliveryErrorMs>100)result.issues.push('Wheel delivery drift exceeds 100 ms');
      result.maxFrameGapMs=Math.max(0,...result.samples.slice(1).map((s,i)=>s.ms-result.samples[i].ms));
      if(result.maxFrameGapMs>100)result.issues.push('Wheel frame gap exceeds 100 ms');
      const first=result.samples[0],last=result.samples.at(-1);
      result.motionObserved=result.samples.some(s=>Math.abs(s.documentTop-first.documentTop)>.01||Math.abs(s.opacity-first.opacity)>.0001||s.transform!==first.transform);
      result.scrollObserved=result.samples.some(s=>Math.abs(s.y-first.y)>1);
      const end=Math.abs(last.y-options.endPx)<=Math.max(8,(options.endPx-options.startPx)*.03);
      const signs=result.inputs.map(e=>Math.sign(e.deltaY));
      const changes=result.inputs.filter((e,i)=>!i||Math.sign(e.deltaY)!==signs[i-1]);
      result.legs=changes.map((input,i)=>{
        const endMs=changes[i+1]?.ms??last.ms;
        const before=result.samples.filter(s=>s.ms<=input.ms).at(-1)??first;
        const samples=result.samples.filter(s=>s.ms>=input.ms&&s.ms<endMs);
        const to=samples.at(-1)??before;
        const direction=Math.sign(input.deltaY);
        return {name:i===0?'entry':direction<0?'reverse':'reentry',inputMs:input.ms,endMs,fromY:before.y,toY:to.y,
          direction,scrollObserved:samples.some(s=>(s.y-before.y)*direction>1)};
      });
      result.coverage={trusted:wheels.length>0&&wheels.every(e=>e.trusted),pause:result.inputs.some((e,i)=>i&&e.ms-result.inputs[i-1].ms>=150),
        reverse:result.legs.some(l=>l.direction<0&&l.scrollObserved),
        reentry:result.legs.some((l,i)=>i>0&&l.direction>0&&l.scrollObserved),endReached:end};
      if(result.legs.some(l=>!l.scrollObserved))result.issues.push('A requested wheel direction produced no observed scroll');
      if(!result.scrollObserved)result.issues.push('Wheel input produced no observed scroll');
      if(!end)result.issues.push('Wheel final position differs from requested endpoint');
      if(!last.displayed||!last.assetsReady||last.fontStatus!=='loaded')result.issues.push('Wheel target assets, fonts or geometry unavailable');
    }
    if(page.url()!==result.url)result.issues.push('URL changed during wheel replay');
    if(!result.issues.length)result.status='observed';
    await fs.writeFile(file,JSON.stringify(result),{flag:'wx'});
  }
  return result;
}
