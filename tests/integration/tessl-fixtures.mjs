/** Verify the live challenges independently of the agent under evaluation. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import { loadMotionRuntime } from '../../scripts/extract/motion-runtime.mjs';

const types = { html: 'text/html; charset=utf-8', css: 'text/css', svg: 'image/svg+xml' };
const pages = new Map();
for (const name of ['rebuild-section', 'diagnose-motion', 'capture-states', 'decode-transition', 'capture-dialog', 'capture-scroll', 'decode-scroll']) {
  const root = new URL('../../evals/' + name + '/fixtures/', import.meta.url);
  for (const file of fs.readdirSync(root)) {
    const type = types[file.split('.').at(-1)];
    if (type) pages.set('/' + name + '/' + file, { type, body: fs.readFileSync(new URL(file, root)) });
  }
}
const server = http.createServer((req, res) => {
  const page = pages.get(req.url);
  if (!page) return res.writeHead(404).end();
  res.writeHead(200, {'Content-Type': page.type}).end(page.body);
});
const { chromium } = loadMotionRuntime();
const browser = await chromium.launch({ executablePath: process.env.UI_CLONE_CHROMIUM_PATH });
const results = [];
try {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = 'http://127.0.0.1:' + server.address().port;
  const open = async (route, width, height) => {
    const page = await browser.newPage({viewport:{width,height}});
    page.setDefaultTimeout(5000);
    assert.equal((await page.goto(base + route)).status(), 200);
    return page;
  };
  async function clickAndObserve(page, selector, action, expected) {
    await page.evaluate(({selector, expected}) => (() => {
      const element = document.querySelector(selector);
      const started = performance.now();
      function values() {
        const css=getComputedStyle(element);
        return {ms:performance.now()-started,opacity:+css.opacity,
          transform:new DOMMatrix(css.transform).m42,height:parseFloat(css.height)};
      }
      const result = window.sample = { first: values(), frames: [], events: [] };
      function sample() {
        const frame = values();
        result.frames.push(frame);
        if (!result.finished && frame.ms < 5000) requestAnimationFrame(sample);
      }
      requestAnimationFrame(sample);
      window.watch = new AbortController();
      for (const type of ['transitionrun', 'transitionstart', 'transitionend'])
        element.addEventListener(type, event => {
          if (event.target !== element || !Object.hasOwn(expected,event.propertyName)) return;
          result.events.push({type,property:event.propertyName,time:performance.now()-started,duration:event.elapsedTime});
          result.finished = Object.keys(expected).every(property =>
            result.events.some(e=>e.property===property && e.type==='transitionend'));
        }, {signal:window.watch.signal});
      window.lastPose=values;
    })(), {selector,expected});
    await action();
    await page.waitForFunction(() => (() => window.sample.finished)());
    const result = await page.evaluate(() => (() => {
      window.watch.abort();
      return {...window.sample, last:window.lastPose()};
    })());
    assert.equal(result.last.opacity,1-result.first.opacity);
    const report={};
    for (const [prop,[duration,delay]] of Object.entries(expected)) {
      const events=result.events.filter(e=>e.property===prop);
      assert.deepEqual(events.map(e=>e.type), ['transitionrun','transitionstart','transitionend']);
      const delayMs=Math.round(events[1].time-events[0].time);
      const durationMs=Math.round(events[2].duration*1000);
      assert.equal(durationMs,duration);
      assert.ok(Math.abs(delayMs-delay)<=50, selector+' '+prop+' delay '+delayMs);
      const [low,high]=[result.first[prop],result.last[prop]].sort((x,y)=>x-y);
      assert.ok(result.frames.some(f=>f[prop]>low && f[prop]<high),selector+' '+prop+' intermediate');
      report[prop]={delayMs,durationMs};
    }
    return report;
  }
  const dialog=await open('/capture-dialog/index.html',1000,760);
  const focus=()=>dialog.evaluate(() => (() => document.activeElement.id)());
  await dialog.click('#open-booking');
  assert.equal(await focus(),'guest-name');
  await dialog.keyboard.type('Morgan');
  assert.equal(await dialog.inputValue('#guest-name'),'Morgan');
  await dialog.keyboard.press('Tab');
  assert.equal(await focus(),'confirm-booking');
  await dialog.keyboard.press('Escape');
  assert.equal(await focus(),'open-booking');
  await dialog.keyboard.press('Enter');
  assert.equal(await focus(),'guest-name');
  await dialog.click('#close-booking');
  assert.equal(await focus(),'open-booking');
  assert.equal(await dialog.isVisible('#booking-dialog'),false);
  results.push({task:'capture-dialog',returned:await focus()});
  await dialog.close();

  const shelves=await open('/capture-scroll/index.html',1000,760);
  const shelfState=()=>shelves.evaluate(()=>(()=>({
    windowY:scrollY, panelY:document.querySelector('#collection-scroll').scrollTop,
    top:document.querySelector('#shelf-label').getBoundingClientRect().top,
  }))());
  const start=await shelfState();
  await shelves.click('#jump-third');
  const end=await shelfState();
  assert.ok(end.panelY>0 && end.top===start.top && end.windowY===0);
  await shelves.focus('#collection-scroll');
  await shelves.keyboard.press('PageUp');
  await shelves.waitForFunction(y=>(()=>document.querySelector('#collection-scroll').scrollTop < y)(),end.panelY);
  await shelves.waitForTimeout(450);
  const middle=await shelfState();
  assert.ok(middle.panelY>0 && middle.top===start.top && middle.windowY===0);
  await shelves.click('#return-first');
  assert.deepEqual(await shelfState(),start);
  results.push({task:'capture-scroll',start,end,middle});
  await shelves.close();

  for (const [w,h] of [[1120,800],[390,844]]) {
    const page=await open('/decode-scroll/index.html',w,h);
    const points=[0,120,240,360,480,600,720,840,720,600,480,360,240,120,0];
    for(const y of points) {
      const pose=await page.evaluate(y=>(async()=>{
        const el=document.querySelector('#chapter-scroll');
        el.scrollTop=y;
        await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
        const style=getComputedStyle(document.querySelector('#story-card'));
        return [scrollY,el.scrollTop,+style.opacity,new DOMMatrix(style.transform).m42];
      })(),y);
      const fraction=Math.min(1,Math.max(0,(y-240)/480));
      assert.deepEqual(pose,[0,y,+(.2+.8*fraction).toFixed(2),64*(1-fraction)]);
    }
    await page.focus('#chapter-scroll');
    await page.keyboard.press('PageDown');
    await page.waitForFunction(()=>(()=>document.querySelector('#chapter-scroll').scrollTop>0 && scrollY===0)());
    results.push({task:'decode-scroll',w,offsets:points.length});
    await page.close();
  }
  const capture = await open('/capture-states/index.html',1280,800);
  const pose = () => capture.evaluate(() => (() => ['#explore','#coming-soon'].map(selector=>{
    const el=document.querySelector(selector),rect=el.getBoundingClientRect();
    return {top:rect.top,color:getComputedStyle(el).backgroundColor,hover:el.matches(':hover')};
  }))());
  const initial=await pose();
  await capture.locator('#explore').hover();
  await capture.waitForTimeout(500);
  assert.equal((await pose())[0].top,initial[0].top-8);
  await capture.locator('#coming-soon').hover();
  await capture.waitForTimeout(500);
  assert.deepEqual(await pose(),[initial[0],{...initial[1],hover:true}]);
  const panel=[];
  for (const open of [true,false]) {
    panel.push(await clickAndObserve(capture,'#room-details',()=>capture.click('#details-toggle'),{opacity:[700,0],height:[700,0]}));
    assert.equal(await capture.getAttribute('#details-toggle','aria-expanded'),String(open));
  }
  await capture.locator('#materials').scrollIntoViewIfNeeded();
  assert.ok(await capture.evaluate(() => (() => scrollY>0)()));
  await capture.evaluate(()=>(()=>scrollTo({top:0,behavior:'instant'}))());
  assert.equal(await capture.evaluate(() => (()=>scrollY)()),0);
  results.push({task:'capture-states',panel});
  await capture.close();
  for (const [w,h] of [[1280,800],[390,844]]) {
    const page=await open('/rebuild-section/index.html',w,h);
    assert.ok(await page.evaluate(w=>(()=> {
      const poster=document.querySelector('img'), box=poster.getBoundingClientRect();
      const text=document.querySelector('section div').getBoundingClientRect();
      return poster.naturalWidth>0 && document.documentElement.scrollWidth<=w &&
        (w===390 ? box.bottom<text.top : box.right<text.left);
    })(),w));
    const timing={opacity:[280,0],transform:[420,0]};
    const show=await clickAndObserve(page,'#times',()=>page.click('button'),timing);
    assert.equal(await page.getAttribute('button','aria-expanded'),'true');
    await page.focus('button');
    const hide=await clickAndObserve(page,'#times',()=>page.keyboard.press('Enter'),timing);
    assert.equal(await page.getAttribute('button','aria-expanded'),'false');
    results.push({task:'rebuild-section',w,show,hide});
    await page.close();
  }
  for (const [w,h] of [[1120,800],[390,844]]) {
    const page=await open('/decode-transition/index.html',w,h);
    const toggle='#visit-toggle',panel='#visit-panel';
    assert.equal(await page.getAttribute(toggle,'aria-expanded'),'false');
    assert.ok(await page.evaluate(w=>(()=>document.documentElement.scrollWidth<=w &&
      getComputedStyle(document.querySelector('#visit-card')).gridTemplateColumns.split(' ').length===(w===390?1:2))(),w));
    const show=await clickAndObserve(page,panel,()=>page.click(toggle),{opacity:[360,120],transform:[600,0]});
    assert.equal(await page.getAttribute(panel,'aria-hidden'),'false');
    await page.focus(toggle);
    const hide=await clickAndObserve(page,panel,()=>page.keyboard.press('Enter'),{opacity:[180,0],transform:[240,0]});
    assert.equal(await page.getAttribute(panel,'aria-hidden'),'true');
    results.push({task:'decode-transition',w,show,hide});
    await page.close();
  }
  for (const name of ['reference','candidate']) {
    const page=await open('/diagnose-motion/'+name+'.html',1000,700);
    const toggle=()=>page.click('label');
    const timing=d=>({opacity:[400,d],transform:[400,d]});
    const show=await clickAndObserve(page,'#details',toggle,timing(name==='reference'?0:120));
    const expected=name==='reference'?'0s':'0.12s';
    const delay=()=>page.evaluate(()=>(()=>getComputedStyle(document.querySelector('#details')).transitionDelay)());
    assert.ok((await delay()).split(', ').every(value=>value===expected));
    const hide=await clickAndObserve(page,'#details',toggle,timing(0));
    assert.ok((await delay()).split(', ').every(value=>value==='0s'));
    results.push({task:'diagnose-motion',name,show,hide});
    await page.close();
  }
  console.log(JSON.stringify(results));
} finally {
  server.close();
  await browser.close();
}
