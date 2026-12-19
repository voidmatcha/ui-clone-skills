#!/usr/bin/env node
/** Observe per-surface rendering on two reference visits and one local visit. */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';

export function clipRect(rect,width,height){
 if(!rect||!['x','y','width','height'].every(k=>typeof rect[k]==='number'&&Number.isFinite(rect[k]))||rect.width<=0||rect.height<=0)return null;
 const result=[Math.max(0,Math.floor(rect.x)),Math.max(0,Math.floor(rect.y)),Math.min(width,Math.ceil(rect.x+rect.width)),Math.min(height,Math.ceil(rect.y+rect.height))];
 return result[2]>result[0]&&result[3]>result[1]?result:null;
}
export function roundTrip(positions){
 if(!Array.isArray(positions)||!positions.length||positions.length>16||positions.some((v,i)=>typeof v!=='number'||!Number.isFinite(v)||v<0||i&&v<=positions[i-1]))throw Error('positions must be 1–16 strictly increasing nonnegative numbers');
 return [...positions.map(y=>({y,leg:'forward'})),...positions.slice(0,-1).reverse().map(y=>({y,leg:'return'}))];
}
export function parseArgs(argv){
 const options={};
 for(let i=0;i<argv.length;i+=2){if(!argv[i].startsWith('--')||!argv[i+1]||argv[i+1].startsWith('--'))throw Error('expected --option value');const k=argv[i].slice(2);if(k in options)throw Error('duplicate option '+k);options[k]=argv[i+1]}
 for(const k of Object.keys(options))if(!['reference','implementation','recon','surface-indices','positions','out','executable','python','settle-ms','baseline','scroll-settle-ms'].includes(k))throw Error('unknown option '+k);
 for(const k of ['reference','implementation','recon','surface-indices','positions','out'])if(!options[k])throw Error('missing --'+k);
 for(const k of ['reference','implementation','baseline']){
  if(k==='baseline'&&options[k]===undefined)continue;
  const url=new URL(options[k]);
  if(!['http:','https:'].includes(url.protocol)||url.username||url.password)throw Error('Expected HTTP(S) URLs without credentials');
 }
 options.scrollSettle=Number(options['scroll-settle-ms']??900);
 if(!Number.isSafeInteger(options.scrollSettle)||options.scrollSettle<0||options.scrollSettle>10000)throw Error('Invalid scroll settle interval');
 const tokens=options['surface-indices'].split(',');if(tokens.some(t=>!/^\d+$/.test(t)))throw Error('surface indices must be nonnegative integers');
 options.indices=tokens.map(Number);if(new Set(options.indices).size!==options.indices.length||options.indices.length>4)throw Error('select 1–4 distinct surfaces');
 const values=options.positions.split(',');if(values.some(t=>!t.trim()))throw Error('empty position');
 options.plan=roundTrip(values.map(Number));
 options.settle=options['settle-ms']?Number(options['settle-ms']):6000;if(!Number.isFinite(options.settle)||options.settle<0||options.settle>20000)throw Error('settle must be 0–20000ms');
 return options;
}
export function surfaceVisibility(el){
 const r=el.getBoundingClientRect(),style=getComputedStyle(el),ancestors=[],uncertainty=[],hidden=[];
 let area=[Math.max(0,r.left),Math.max(0,r.top),Math.min(innerWidth,r.right),Math.min(innerHeight,r.bottom)],opacity=1;
 for(let node=el;node instanceof Element;node=node.parentElement){
  const css=getComputedStyle(node),bounds=node.getBoundingClientRect();
  const a=Number(css.opacity);if(Number.isFinite(a))opacity*=a;else uncertainty.push('opacity-unavailable');
  if(css.display==='none')hidden.push('display-none');
  if(css.contentVisibility==='hidden')hidden.push('content-visibility-hidden');
  if(css.contentVisibility==='auto')uncertainty.push('content-visibility-auto');
  if(css.clipPath&&css.clipPath!=='none')uncertainty.push('clip-path-not-resolved');
  if(css.maskImage&&css.maskImage!=='none')uncertainty.push('mask-not-resolved');
  const cropX=/^(hidden|clip|scroll|auto)$/.test(css.overflowX),cropY=/^(hidden|clip|scroll|auto)$/.test(css.overflowY);
  if(node!==el&&node!==document.documentElement&&node!==document.body&&(cropX||cropY)){
   if(cropX){area[0]=Math.max(area[0],bounds.left);area[2]=Math.min(area[2],bounds.right)}
   if(cropY){area[1]=Math.max(area[1],bounds.top);area[3]=Math.min(area[3],bounds.bottom)}
   uncertainty.push('ancestor-overflow-clip');
  }
  if(node===el||css.opacity!=='1'||css.contentVisibility!=='visible'||cropX||cropY||css.clipPath!=='none')ancestors.push({tag:node.tagName,id:node.id||null,opacity:css.opacity,contentVisibility:css.contentVisibility,overflowX:css.overflowX,overflowY:css.overflowY,clipPath:css.clipPath,maskImage:css.maskImage});
 }
 if(style.visibility!=='visible')hidden.push('computed-visibility-hidden');
 if(opacity<=0)hidden.push('zero-effective-opacity');
 else if(opacity<.01)uncertainty.push('low-effective-opacity');
 if(area[2]<=area[0]||area[3]<=area[1])hidden.push('outside-visible-clip');
 if(style.pointerEvents==='none')uncertainty.push('pointer-events-none-prevents-hit-evidence');
 const hits=[];
 if(!hidden.length){
  for(const fy of [.15,.5,.85])for(const fx of [.15,.5,.85]){
   const x=area[0]+(area[2]-area[0])*fx,y=area[1]+(area[3]-area[1])*fy,top=document.elementFromPoint(x,y);
   const reached=top===el||!!top&&el.contains(top);
   hits.push({x,y,reached,top:top?{tag:top.tagName,id:top.id||null}:null});
  }
  if(hits.some(h=>!h.reached))uncertainty.push('occlusion-or-hit-routing-unresolved');
 }
 return {status:hidden.length?'not-contributing':uncertainty.length?'uncertain':'exposed-at-probe-points',effectiveOpacity:opacity,hiddenReasons:[...new Set(hidden)],uncertainty:[...new Set(uncertainty)],effectiveClip:area,ancestors,hitSamples:hits,scope:'CSS and sparse hit observations; no compositor proof'};
}
const scorer=String.raw`
import json,sys,hashlib,math
from pathlib import Path
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity
root=Path(sys.argv[1]);result=json.loads((root/'captures.json').read_text());results=[]
by={r['arm']:r for r in result['visits']}
for index,item in enumerate(result['plan']):
 for surface in result['surfaces']:
  n=surface['index'];capture={k:next((r for r in v.get('samples',[])if r['index']==index),{}) for k,v in by.items()}
  rows={k:next((s for s in c.get('surfaces',[]) if s['index']==n),{})for k,c in capture.items()}
  row={'sample':index,'leg':item['leg'],'requestedY':item['y'],'surfaceIndex':n,'selector':surface['selector'],'observations':rows,'issues':[],'pairs':{},'regionPairs':{},'rendererAttribution':'unresolved','geometryDeltas':{}}
  if any(not c for c in capture.values()):row['issues'].append('missing visit sample')
  if any(c.get('hidden') is not False for c in capture.values()):row['issues'].append('document visibility unavailable or hidden')
  if any(abs(c.get('y',float('inf'))-item['y'])>2 for c in capture.values()):row['issues'].append('requested scroll position not reached')
  if any(r.get('count')!=1 or not r.get('clip') for r in rows.values()):row['issues'].append('exact surface geometry correspondence missing')
  for arm,r in rows.items():
   if r.get('visibility',{}).get('status')!='exposed-at-probe-points':row['issues'].append(arm+': surface visibility or contribution unresolved')
   context=r.get('canvas',{})
   if not context.get('contextObserved') or context.get('contextLost') is True:row['issues'].append(arm+': renderer context unavailable or lost')
   expected={'WEBGL1':'webgl','WEBGL2':'webgl2','CANVAS2D':'2d'}.get(surface.get('contextType'))
   actual=context.get('requestedContext')
   if expected and expected!=('webgl' if actual=='experimental-webgl' else actual):row['issues'].append(arm+': renderer type differs from inventory')
   if expected in ('webgl','webgl2') or actual in ('webgl','experimental-webgl','webgl2'):
    if not context.get('drawCalls'):row['issues'].append(arm+': no WebGL draw submissions observed')
   refrect=rows.get('r1',{}).get('rect',{});rect=r.get('rect',{})
   if all(isinstance(v,(float,int)) for v in [*(refrect.get(k)for k in ['x','y','width','height']),*(rect.get(k)for k in ['x','y','width','height'])]):row['geometryDeltas'][arm]={k:rect[k]-refrect[k]for k in ['x','y','width','height']}
  clip=rows.get('r1',{}).get('clip')
  row['referenceClip']=clip
  comparisons=[('r1','candidate'),('candidate','r2'),('r1','r2')]
  if 'baseline' in by:comparisons.extend([('r1','baseline'),('baseline','r2')])
  for a,b in comparisons:
   if not clip or not capture.get(a) or not capture.get(b):continue
   arrays=[]
   for k in (a,b):
    f=root/capture[k]['file']
    if hashlib.sha256(f.read_bytes()).hexdigest()!=capture[k]['sha256']:raise RuntimeError('capture changed')
    arrays.append(np.asarray(Image.open(f).convert('RGB').crop(clip)))
   x,y=arrays
   ae=int(np.any(x!=y,axis=2).sum());delta=np.abs(x.astype(np.int16)-y.astype(np.int16))
   small=min(x.shape[:2]);score=float(structural_similarity(x,y,channel_axis=-1,data_range=255,win_size=min(7,small if small%2 else small-1))) if ae and small>=3 else 1.0 if not ae else None
   row['regionPairs'][a+':'+b]={'ssim':score,'changedPixels':ae,'totalPixels':int(x.shape[0]*x.shape[1]),'maxChannelDelta':int(delta.max()),'clip':clip,'scope':'same-screen-region rendered pixels, phase not synchronized'}
  if not row['issues']:
   row['pairs']=row['regionPairs'].copy()
   row['rendererAttribution']='eligible-surface-sample-with-sparse-visibility-evidence'
  row['validSurfaceSample']=not bool(row['issues'])
  results.append(row)
report={**result,'comparisons':results,'acceptanceEligible':False,'wholeCloneCertified':False,'scope':'GPU surface rendered sample diagnostics; no motion or phase equivalence claim'}
(root/'gpu-audit.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
print('GPU audit compared',sum(bool(r['regionPairs'])for r in results),'of',len(results),'surface observations')
`;
export async function run(options){
 const out=path.resolve(options.out);if(fs.existsSync(out))throw Error('output must be a new directory');
 const reference=JSON.parse(fs.readFileSync(options.recon));
 if(!Array.isArray(reference.gpuSurfaces))throw Error('reference has no GPU inventory');
 const surfaces=options.indices.map(index=>{const s=reference.gpuSurfaces[index];if(!s||typeof s.selector!=='string'||!s.selector)throw Error('surface missing '+index);return {index,selector:s.selector,contextType:s.contextType,driver:s.driver}});
 const {loadMotionRuntime}=await import('../extract/motion-runtime.mjs');
 const {chromium}=loadMotionRuntime();
 fs.mkdirSync(out,{recursive:true});
 const receipt={schemaVersion:3,scrollSettleMs:options.scrollSettle??900,settleMs:options.settle,scriptSha256:crypto.createHash('sha256').update(fs.readFileSync(fileURLToPath(import.meta.url))).digest('hex'),createdAt:new Date().toISOString(),viewport:{width:1440,height:900,deviceScaleFactor:1},plan:options.plan,surfaces,referenceInventorySha256:crypto.createHash('sha256').update(fs.readFileSync(options.recon)).digest('hex'),visits:[],acceptanceEligible:false};
 const browser=await chromium.launch({executablePath:options.executable||process.env.UI_CLONE_CHROMIUM_PATH});
 try{
  const visits=[['r1',options.reference],['candidate',options.implementation],['r2',options.reference]];
  if(options.baseline)visits.splice(1,0,['baseline',options.baseline]);
  for(const [arm,url]of visits){
   const page=await browser.newPage({viewport:{width:1440,height:900},deviceScaleFactor:1});
   const visit={arm,url,startedAt:new Date().toISOString(),samples:[],errors:[]};receipt.visits.push(visit);
   page.on('pageerror',e=>visit.errors.push(e.message.slice(0,240)));
   try{
    await page.addInitScript(()=>{(()=>{
     const observed=new WeakMap();window.__gpuAuditContexts=observed;
     const original=HTMLCanvasElement.prototype.getContext;
     HTMLCanvasElement.prototype.getContext=new Proxy(original,{apply(target,canvas,args){
      const result=Reflect.apply(target,canvas,args);
      if(result&&observed.get(canvas)?.context!==result)
       observed.set(canvas,{requested:String(args[0]),context:result,drawCalls:0,firstDrawMs:null,lastDrawMs:null});
      return result;
     }});
     // Count non-empty main-thread submissions without consuming GL errors or
     // reading the drawing buffer. A submission alone cannot prove presentation.
     for(const Constructor of [window.WebGLRenderingContext,window.WebGL2RenderingContext]){
      if(!Constructor)continue;
      for(const method of ['drawArrays','drawElements','drawArraysInstanced','drawElementsInstanced','drawRangeElements']){
       const proto=Constructor.prototype;
       if(!Object.hasOwn(proto,method)||typeof proto[method]!=='function')continue;
       proto[method]=new Proxy(proto[method],{apply(target,gl,args){
        const result=Reflect.apply(target,gl,args),info=observed.get(gl.canvas);
        const count=args[method.startsWith('drawArrays')?2:method==='drawRangeElements'?3:1];
        if(info?.context===gl&&count>0&&(!method.endsWith('Instanced')||args.at(-1)>0)){
         info.drawCalls++;
         info.lastDrawMs=performance.now();
         info.firstDrawMs??=info.lastDrawMs;
        }
        return result;
       }});
      }
     }
    })()});
    await page.addInitScript('window.__gpuAuditVisibility = '+surfaceVisibility.toString());
    const response=await page.goto(url,{waitUntil:'domcontentloaded',timeout:40000});visit.status=response.status();if(!response.ok())throw Error('navigation status '+response.status());
    await page.waitForTimeout(options.settle);
    for(const [index,step]of options.plan.entries()){
     await page.evaluate(y=>(()=>scrollTo({top:y,behavior:'instant'}))(),step.y);await page.waitForTimeout(options.scrollSettle??900);
     const sample=await page.evaluate(surfacePlan=>(()=>{
      const visibilityProbe=window.__gpuAuditVisibility;
      const surfaces=surfacePlan.map(s=>{
       let nodes=[];try{nodes=[...document.querySelectorAll(s.selector)]}catch{}
       const row={index:s.index,selector:s.selector,count:nodes.length};if(nodes.length!==1)return row;
       const el=nodes[0],r=el.getBoundingClientRect(),css=getComputedStyle(el),ctx=window.__gpuAuditContexts?.get(el);
       const live=ctx?.context;let lost=null;try{if(typeof live?.isContextLost==='function')lost=live.isContextLost()}catch{}
       return {...row,visibility:visibilityProbe(el),rect:{x:r.x,y:r.y,width:r.width,height:r.height},css:{opacity:css.opacity,visibility:css.visibility,display:css.display,transform:css.transform},canvas:{requestedContext:ctx?.requested||null,contextObserved:!!ctx,contextLost:lost,drawCalls:ctx?.drawCalls??null,firstDrawMs:ctx?.firstDrawMs??null,lastDrawMs:ctx?.lastDrawMs??null,bufferWidth:el.width??null,bufferHeight:el.height??null},sampleMs:performance.now()};
      });return {y:scrollY,sampleMs:performance.now(),hidden:document.hidden,surfaces};
     })(),surfaces);
     for(const s of sample.surfaces)s.clip=clipRect(s.rect,1440,900);
     const file=arm+'-'+String(index).padStart(2,'0')+'.png';const bytes=await page.screenshot({path:path.join(out,file),timeout:12000});
     visit.samples.push({...sample,index,leg:step.leg,requestedY:step.y,file,sha256:crypto.createHash('sha256').update(bytes).digest('hex'),captureEndMs:await page.evaluate(()=>(()=>performance.now())())});
    }
   }catch(error){visit.error=String(error.message).slice(0,500)}finally{await page.close();fs.writeFileSync(path.join(out,'captures.json'),JSON.stringify(receipt,null,2)+'\n')}
  }
 }finally{await browser.close()}
 const result=spawnSync(options.python||process.env.PYTHON||'python3',['-c',scorer,out],{encoding:'utf8',timeout:120000});
 if(result.status!==0)throw Error(result.stderr||String(result.error));
 process.stdout.write(result.stdout);
 return receipt;
}
if(process.argv[1]&&fileURLToPath(import.meta.url)===path.resolve(process.argv[1])){
 try{await run(parseArgs(process.argv.slice(2)))}catch(error){console.error(error.message);process.exitCode=1}
}
