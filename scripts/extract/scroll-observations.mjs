/** Observe computed scroll states in acquisition order, including unresolved targets. */
import {createHash} from 'node:crypto';
import {existsSync, realpathSync} from 'node:fs';
import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {dirname, resolve} from 'node:path';
import {fileURLToPath} from 'node:url';
import {loadMotionRuntime} from './motion-runtime.mjs';

export function validatePlan(options) {
  const url = new URL(options.url);
  if (!['http:', 'https:'].includes(url.protocol)) throw Error('Expected an HTTP(S) URL');
  const positions = typeof options.positions === 'string'
    ? options.positions.split(',').map(v => v.trim() === '' ? NaN : Number(v)) : options.positions;
  if (!Array.isArray(positions) || positions.length < 2 || positions.length > 200 ||
      positions.some((v,i) => typeof v !== 'number' || !Number.isFinite(v) || v < 0 || v > 1e7 ||
        i > 0 && positions[i-1] >= v)) throw Error('Positions require 2 to 200 strictly increasing finite offsets');
  if (!Array.isArray(options.selectors) || !options.selectors.length || options.selectors.length > 32 ||
      options.selectors.some(s => typeof s !== 'string' || !s.trim() || s.length > 512) ||
      new Set(options.selectors).size !== options.selectors.length) throw Error('Expected 1 to 32 distinct selectors');
  const settleMs = options.settleMs ?? 300;
  const readyMs = options.readyMs ?? 6500;
  for (const n of [settleMs, readyMs]) if (typeof n !== 'number' || !Number.isFinite(n) || n < 0 || n > 30000)
    throw Error('Observation delays require 0 to 30000 milliseconds');
  if (options.returnTrip !== undefined && typeof options.returnTrip !== 'boolean') throw Error('Invalid return plan');
  return {url: url.href, positions, selectors: options.selectors, settleMs, readyMs, returnTrip: !!options.returnTrip};
}

/** This function is serializable into the browser. It reads every selector independently. */
export function sampleStyles(selectors) {
  return (() => {
    const elements = {}, targets = {}, issues = [];
    const y = window.scrollY;
    const beforeMs = performance.now();
    for (const selector of selectors) {
      let matches;
      try {matches = document.querySelectorAll(selector);}
      catch {targets[selector] = {status:'invalid-selector', count:null}; issues.push('invalid selector: '+selector); continue;}
      targets[selector] = {status: matches.length === 1 ? 'observed' : matches.length ? 'ambiguous' : 'missing', count:matches.length};
      if (matches.length !== 1) {elements[selector] = {}; continue;}
      const el = matches[0], css = getComputedStyle(el), rect = el.getBoundingClientRect();
      elements[selector] = {opacity:css.opacity, transformOrigin:css.transformOrigin,
        clipPath:css.clipPath, inset:css.inset, transform:css.transform,
        rect:[rect.x,rect.y,rect.width,rect.height], visibility:css.visibility, display:css.display};
    }
    return {y, ms:performance.now(), beforeMs, finalY:window.scrollY, timeOrigin:performance.timeOrigin,
      documentUrl:location.href, elements, targets, issues, viewport:[innerWidth,innerHeight]};
  })();
}

export async function captureScrollObservations(options) {
  const plan = validatePlan(options);
  const {chromium} = loadMotionRuntime();
  const executablePath = options.executablePath || process.env.UI_CLONE_CHROMIUM_PATH || process.env.AGENT_BROWSER_EXECUTABLE_PATH;
  const browser = await chromium.launch(executablePath ? {executablePath} :
    {channel:process.env.UI_CLONE_BROWSER_CHANNEL || 'chrome'});
  const samples = [], issues = [];
  let source = null;
  try {
    const page = await browser.newPage({viewport:{width:1440,height:900}, deviceScaleFactor:1});
    const response = await page.goto(plan.url,{waitUntil:'domcontentloaded',timeout:45000});
    if (!response?.ok()) throw Error('Navigation failed: '+response?.status());
    await page.waitForTimeout(plan.readyMs);
    source = await page.evaluate(() => (() => ({timeOrigin:performance.timeOrigin, documentUrl:location.href}))());
    const steps = plan.positions.map(y => ({y, leg:'forward'}));
    if (plan.returnTrip) steps.push(...plan.positions.slice(0,-1).reverse().map(y => ({y, leg:'return'})));
    for (const step of steps) {
      const requestedAtMs = await page.evaluate(y => (() => {window.scrollTo({top:y,behavior:'instant'});return performance.now();})(), step.y);
      await page.waitForTimeout(plan.settleMs);
      const sample = await page.evaluate(sampleStyles, plan.selectors);
      sample.requestedY = step.y; sample.leg = step.leg;
      sample.requestedAtMs = requestedAtMs;
      sample.observationDelayMs = sample.ms-requestedAtMs;
      sample.delayOverrunMs = Math.max(0,sample.observationDelayMs-plan.settleMs);
      if (sample.delayOverrunMs > 250) sample.issues.push('observation exceeded requested settling delay by more than 250ms');
      sample.diagnosticOnly = true; sample.acceptanceEligible = false;
      const wrong = Math.abs(sample.y-step.y) > 2 || Math.abs(sample.finalY-step.y)>2;
      if (wrong) sample.issues.push('requested offset was not observed');
      if (sample.timeOrigin !== source.timeOrigin || sample.documentUrl !== source.documentUrl)
        sample.issues.push('document identity changed');
      if (sample.issues.length) {sample.reason = sample.issues.join('; '); sample.gapBefore = true;}
      samples.push(sample);
      if (sample.timeOrigin !== source.timeOrigin) break;
    }
  } catch (error) {issues.push(String(error.message));}
  finally {await browser.close();}
  return {samples, metadata:{schemaVersion:1, kind:'scroll-observations', plan, source,
    diagnosticOnly:true, acceptanceEligible:false, wholeCloneCertified:false, issues,
    sampleIssueCount:samples.filter(s => s.issues.length).length,
    observedSamples:samples.length, expectedSamples:plan.positions.length*(plan.returnTrip?2:1)-(plan.returnTrip?1:0)}};
}

async function main(args) {
  const values = {selectors:[],returnTrip:false};
  for (let i=0;i<args.length;i++) {
    const arg = args[i];
    if (arg === '--return') {values.returnTrip=true;continue;}
    if (!['--url','--selector','--positions','--out','--settle-ms','--ready-ms'].includes(arg) || i+1===args.length)
      throw Error('Usage: --url URL --selector CSS --positions 0,900 [--return] [--settle-ms 300] [--ready-ms 6500] --out FILE');
    const value = args[++i];
    if (arg === '--selector') values.selectors.push(value);
    else if (arg === '--settle-ms') values.settleMs=Number(value);
    else if (arg === '--ready-ms') values.readyMs=Number(value);
    else values[arg.slice(2)]=value;
  }
  if (!values.out) throw Error('Expected --out FILE');
  if (existsSync(values.out) || existsSync(values.out+'.meta.json')) throw Error('Choose unused capture and metadata paths');
  const result = await captureScrollObservations(values);
  const raw = JSON.stringify(result.samples,null,2)+'\n';
  result.metadata.samplesSha256 = createHash('sha256').update(raw).digest('hex');
  result.metadata.producerSha256 = createHash('sha256').update(await readFile(fileURLToPath(import.meta.url))).digest('hex');
  await mkdir(dirname(values.out),{recursive:true});
  await writeFile(values.out,raw,{flag:'wx'});
  await writeFile(values.out+'.meta.json',JSON.stringify(result.metadata,null,2)+'\n',{flag:'wx'});
  console.log(JSON.stringify({samples:result.samples.length,issues:result.metadata.issues,out:values.out}));
  if (result.metadata.issues.length || result.samples.length !== result.metadata.expectedSamples) process.exitCode=2;
}
if (process.argv[1] && realpathSync(resolve(process.argv[1])) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).catch(error => {console.error('scroll-observations: '+error.message);process.exitCode=2;});
}
