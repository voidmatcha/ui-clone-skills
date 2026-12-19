/** Render omission controls with the same production input-clock recorder. */
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import fs from 'node:fs/promises';
import path from 'node:path';
const require=createRequire(path.join(process.env.ROOT,'package.json'));
const {chromium}=require('playwright-core');
const {recordClock}=await import(pathToFileURL(process.env.ROOT+'/scripts/extract/input-clock.mjs'));
const body=await fs.readFile(new URL('./cards.html',import.meta.url),'utf8');
const browser=await chromium.launch({executablePath:process.env.BROWSER});
const result={};
const variants=[['healthy','a'],['healthy','b'],['healthy','c'],['deleted','c'],['cut','c'],['reversed','c'],['wrong-initial-asset','c'],['delay-150','c'],['delay-150-implicit','c'],['missing-middle','c'],['wrong-easing','c'],['outside-subject','c'],['reference-drift','b']];
try{
 for(const [variant,side]of variants){
  const context=await browser.newContext({viewport:{width:320,height:180}});
  try{
   const page=await context.newPage();
   await page.route('http://omission.test/**',r=>r.fulfill({body:body.replace('__VARIANT__',variant),contentType:'text/html'}));
   const options={url:'http://omission.test/'+(side==='c'?'candidate':'reference'),selector:'#cards',width:320,height:180,startPx:0,endPx:100,durationMs:640,stepMs:64,readyWaitMs:32,setupMs:64};
   const folder=process.env.OUT+'/'+variant;
   result[variant+'-'+side]=await recordClock(page,options,side,folder);
  }finally{await context.close()}
 }
}finally{await browser.close()}
await fs.writeFile(process.env.OUT+'/capture.json',JSON.stringify(result,null,2));
