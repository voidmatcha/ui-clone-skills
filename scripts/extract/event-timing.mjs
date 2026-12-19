/** Record observed timing without seeking, pausing, or replacing page animation. */
import {writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {loadMotionRuntime} from './motion-runtime.mjs';

export function installEventTimingProbe({readySelector, animationSelector, animationName, transitionProperty, durationMs, requestWheel=false}) {
  const anchors = [{id:'navigation',kind:'navigation',target:'document',property:'navigation',source:'performance',intervalMs:[0,0]}];
  const issues = [];
  const requestedAnchors=['navigation',...(readySelector?['ready']:[]),...(animationSelector?['animation-start']:[]),...(requestWheel?['wheel','scroll','wheel-progress-10','wheel-progress-50','wheel-progress-90']:[])];
  const result = {requestedAnchors,schemaVersion:1,clock:'navigation-performance-ms',anchors,issues,samples:[],complete:false,truncated:false};
  window.__uiCloneEventTiming = result;
  result.cssTarget={selector:animationSelector,animationName,transitionProperty};
  result.otherStarts=[];
  let prior = 0, ready = false, lastY = 0, wheelCount = 0, scrollObserved = false, progression=null;
  const append = row => {
    if (anchors.length >= 256) {result.truncated = true; return;}
    anchors.push(row);
  };
  const point = (id,kind,target,property,source,extra={}) => {
    const ms = performance.now();
    append({id,kind,target,property,source,intervalMs:[ms,ms],...extra});
  };
  addEventListener('DOMContentLoaded', () => point('dom-content-loaded','lifecycle','document','DOMContentLoaded','event'), {once:true});
  for (const name of ['animationstart','transitionstart']) addEventListener(name,e=>{
    if (!animationSelector || !e.target?.matches(animationSelector)) return;
    if ((animationName && (name!=='animationstart'||e.animationName!==animationName)) ||
        (transitionProperty && (name!=='transitionstart'||e.propertyName!==transitionProperty))) {
      if(result.otherStarts.length<256)result.otherStarts.push({ms:performance.now(),eventType:name,property:e.animationName||e.propertyName});
      else result.truncated=true;
      return;
    }
    if (document.querySelectorAll(animationSelector).length !== 1) {
      issues.push('ambiguous animation target'); return;
    }
    point('animation-start','animation-start',animationSelector,e.animationName || e.propertyName,'event', {eventType:name,elapsedTime:e.elapsedTime});
  },true);
  addEventListener('wheel',e=>{
    const id = wheelCount++ ? 'wheel:'+wheelCount : 'wheel';
    if(!e.isTrusted){issues.push('untrusted wheel observed');return;}
    if(id!=='wheel'){issues.push('additional wheel interrupts progression');progression=null;}
    else if(e.deltaMode!==0 || !e.deltaY || e.deltaX){issues.push('wheel progression requires vertical CSS pixel input');}
    else {
      const ms=performance.now();
      progression={ms,startY:scrollY,delta:e.deltaY,prior:ms,pending:new Set([10,50,90])};
      for(const name of ['wheel','scroll','wheel-progress-10','wheel-progress-50','wheel-progress-90'])if(!requestedAnchors.includes(name))requestedAnchors.push(name);
    }
    point(id,'wheel','document','wheel','event',{trusted:e.isTrusted,deltaX:e.deltaX,deltaY:e.deltaY,deltaMode:e.deltaMode});
  },{passive:true,capture:true});
  const frame = ()=>{
    const now = performance.now();
    if(readySelector && !ready){
      const nodes=document.querySelectorAll(readySelector);
      if(nodes.length>1){issues.push('ambiguous readiness selector');ready=true;}
      else if(nodes.length===1){
        append({id:'ready',kind:'readiness',target:readySelector,property:'selector-match',source:'requestAnimationFrame',intervalMs:[prior,now]});ready=true;
      }
    }
    if(scrollY!==lastY && !scrollObserved){
      append({id:'scroll',kind:'scroll',target:'document',property:'scrollY',source:'requestAnimationFrame',intervalMs:[prior,now],before:lastY,after:scrollY});scrollObserved=true;
    }
    if(progression){
      const p=progression, ratio=(scrollY-p.startY)/p.delta;
      for(const percent of [...p.pending])if(ratio>=percent/100){
        append({id:'wheel-progress-'+percent,kind:'wheel-progress',target:'document',property:'scrollY',source:'requestAnimationFrame',intervalMs:[p.prior,now],elapsedMs:[p.prior-p.ms,now-p.ms],fraction:percent/100,startY:p.startY,delta:p.delta,observedY:scrollY,samplingIssue:now-p.prior>80?'sample gap over 80 ms':null});
        p.pending.delete(percent);
      }
      p.prior=now;
    }
    if(result.samples.length<8000)result.samples.push({ms:now,scrollY});
    else result.truncated=true;
    lastY=scrollY;
    result.maxSampleGapMs=Math.max(result.maxSampleGapMs||0,now-prior);
    prior=now;
    if(now<durationMs) requestAnimationFrame(frame);
    else {result.complete=true;result.observedUntilMs=now;}
  };
  requestAnimationFrame(frame);
}

async function main(){
  const args={};
  for(let i=2;i<process.argv.length;i+=2){
    const key=process.argv[i],value=process.argv[i+1];
    if(!['--url','--out','--ready-selector','--animation-selector','--animation-name','--transition-property','--duration-ms','--wheel-delta','--wheel-after-ms'].includes(key)||value==null||key in args)throw Error('Invalid or repeated option');
    args[key]=value;
  }
  if(!args['--url']||!args['--out']||!/^https?:$/.test(new URL(args['--url']).protocol))throw Error('Use --url HTTP_URL --out FILE');
  const filters=['--animation-name','--transition-property'].filter(key=>key in args);
  if(filters.length && (!args['--animation-selector']||filters.length!==1||!args[filters[0]].trim()))throw Error('Use one CSS event filter with --animation-selector');
  const durationMs=Number(args['--duration-ms']||10000),wheelAfter=Number(args['--wheel-after-ms']||1000),wheelDelta=Number(args['--wheel-delta']||0);
  if(!Number.isFinite(durationMs)||durationMs<100||durationMs>60000||!Number.isFinite(wheelAfter)||wheelAfter<0||(wheelDelta!==0&&wheelAfter>=durationMs)||!Number.isFinite(wheelDelta))throw Error('Invalid duration or wheel input');
  const {chromium}=loadMotionRuntime();
  const browser=await chromium.launch(process.env.UI_CLONE_CHROMIUM_PATH?{executablePath:process.env.UI_CLONE_CHROMIUM_PATH}:{channel:process.env.UI_CLONE_BROWSER_CHANNEL||'chrome'});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:900},deviceScaleFactor:1});
    await page.addInitScript(installEventTimingProbe,{readySelector:args['--ready-selector'],animationSelector:args['--animation-selector'],animationName:args['--animation-name'],transitionProperty:args['--transition-property'],durationMs,requestWheel:wheelDelta!==0});
    const response=await page.goto(args['--url'],{waitUntil:'domcontentloaded',timeout:40000});
    if(!response?.ok())throw Error('Reference navigation failed');
    if(wheelDelta){
      await page.waitForFunction(t=>(()=>performance.now()>=t)(),wheelAfter,{timeout:durationMs+5000});
      await page.mouse.move(720,450);await page.mouse.wheel(0,wheelDelta);
    }
    await page.waitForFunction(()=>(()=>window.__uiCloneEventTiming?.complete)(),null,{timeout:durationMs+5000});
    const capture=await page.evaluate(()=>(()=>window.__uiCloneEventTiming)());
    capture.url=page.url();capture.viewport={width:1440,height:900};
    await writeFile(args['--out'],JSON.stringify(capture,null,2)+'\n',{flag:'wx'});
    console.log('Event timing capture written');
  }finally{await browser.close();}
}
if(process.argv[1]&&fileURLToPath(import.meta.url)===process.argv[1])main().catch(e=>{console.error(e.message);process.exitCode=1;});
