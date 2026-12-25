#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import {
  analyzeTrack,
  compareScrollLayers,
  compareScrollRepeats,
  explainFit,
  fitMotion,
  planMotionReads,
  readTrack,
} from './index.js';
import { ticks } from './frame-gap.js';
import { readbackLog } from './readback.js';
import { clockTolerance } from './schedule.js';
import { checkPlan, readCoverage } from './read-plan.mjs';

const usage =
  'motion-fit --scroll-layers [trial.json|-]\nmotion-fit [--motion [--explain] [--plan-reads] [--max-gap-ms N | --keyframes frames.json | --source-keyframes times.json | --source-clock clock.json] [--holdout samples.json [--schedule times.json | --max-gap-ms N]]] [--axis x|y] [--pixel-step N] [--max-error-px N] [track.json|-]\nmotion-fit [--motion] --batch N [jobs.json|-]\nWithout --holdout, --max-gap-ms plans the check reads for a scalar sample array, with a positive error budget and no axis or keyframes. Beside --holdout, it limits the stretch without a recorded row.\n--pixel-step declares the unit that --motion sample arrays were cut to, such as 0.015625 for layout lengths in Chromium. The error budget stays 0.5 px.\n--plan-reads assumes an independently seekable scalar track. Only --source-keyframes may supply markers.';

// A clock conflict stays a refusal. Name one of the reads behind it, so
// a readback of another time can be told apart from requests that are
// too close. When every flagged pair was requested a
// full declared resolution apart and no readback collides, reverses or
// differs from an exact round trip, only that round trip brought the two
// readbacks closer than the resolution.
function describeConflict(error, rows, holdout) {
  if (error.message !== 'Conflicting recorded clock evidence') return error;
  try {
    // Explain only flat sample arrays whose requested times are all distinct.
    if (!Array.isArray(rows) || (holdout !== undefined && !Array.isArray(holdout))) return error;
    const all = rows.concat(holdout ?? []);
    if (!all.every((r) => Number.isFinite(r?.ms)) || new Set(all.map((r) => r.ms)).size !== all.length)
      return error;
    const log = readbackLog();
    for (const { ms, readbackMs, resolutionMs } of all) log.record(ms, readbackMs, resolutionMs);
    const { readings, mismatchedMs, collisions, reversed, unresolved } = log.report();
    const limit = new Map(all.map((r) => [r.ms, r.resolutionMs ?? 0]));
    const close = unresolved.find(([a, b]) => ticks(b) - ticks(a) < ticks(Math.max(limit.get(a), limit.get(b))));
    const between = ([a, b]) => a + ' and ' + b + ' ms';
    let why;
    if (mismatchedMs.length) {
      const { ms, readbackMs } = readings.find((r) => r.ms === mismatchedMs[0]);
      why = mismatchedMs.length + ' of ' + readings.length + ' readbacks are neither the requested time nor its ' +
        'seconds round trip, for example ' + readbackMs + ' for ' + ms + ' ms. The source may have kept moving, ' +
        'its clock may round, or the readback is not in elapsed milliseconds.';
    } else if (collisions.length) why = 'the requests at ' + between(collisions[0]) + ' returned the same time.';
    else if (close) why = 'the requests at ' + between(close) + ' are closer than the declared resolutionMs.';
    else if (unresolved.length && !reversed.length)
      why = 'in ' + unresolved.length + ' pair(s) the requests are a full resolutionMs apart and only ' +
        'the seconds round trip of the readback is closer, first at ' + between(unresolved[0]) + '. No request ' +
        'collided. Declare the resolution the clock has or plan reads two ticks apart.';
    return why ? new Error(error.message + ': ' + why) : error;
  } catch {
    return error;
  }
}

// Every refusal stays the library's, and its message keeps its wording.
// Add the rows it is about and a time to look for, both found again in the
// input. Without them the message is returned as it is.
function locate(error, rows, { holdout, schedule, axis }) {
  const { message } = error;
  const say = (why) => new Error(message + why);
  const lists = [
    { name: 'training rows', rows, planned: schedule?.fit },
    { name: '--holdout rows', rows: holdout, planned: schedule?.holdout },
  ];
  const conflict = message.startsWith('Conflicting recorded clock');
  // One reader takes both inputs. The first that fails in it alone, with
  // this message, is the one to correct.
  const failing = lists.find((list) => {
    try {
      if (list.rows !== undefined) readTrack(list.rows, { axis });
    } catch (cause) {
      return cause.message === message;
    }
  });
  if (failing && !conflict) {
    const where = holdout === undefined ? '' : ' in the ' + failing.name;
    const list = failing.rows;
    if (!Array.isArray(list)) return say(where);
    if (message.startsWith('Expected 2 to 4096')) return say(where + ', got ' + list.length);
    if (message.startsWith('Sample times must')) {
      const i = list.findIndex((row, k) => k && row.ms <= list[k - 1].ms);
      return say(where + ': ' + list[i].ms + ' ms follows ' + list[i - 1].ms + ' ms');
    }
    return say(where + (/^Sample \d/.test(message) ? ', counting from 0' : ''));
  }
  if (!Array.isArray(rows) || !Array.isArray(holdout)) return conflict ? describeConflict(error, rows, holdout) : error;
  const side = /differs from schedule\.(fit|holdout)/.exec(message)?.[1];
  if (side) {
    const { name, rows: list, planned } = lists[side === 'fit' ? 0 : 1];
    const read = list.map((row) => row.ms);
    const only = (all, other, what) => {
      const rest = all.filter((ms) => !other.includes(ms));
      return rest.length ? [rest.length + ' ' + what + ', first ' + rest[0] + ' ms'] : [];
    };
    const found = [...only(planned, read, 'planned without a row'), ...only(read, planned, 'read but not planned')];
    // The rows are in order here, so the same times can only differ from a plan that is not.
    if (!found.length) return say(': the planned times are out of order or repeated');
    return say(' in the ' + name + ': ' + found.join('. '));
  }
  if (message.startsWith('Holdout samples must be inside')) {
    const [first, last] = [rows[0].ms, rows.at(-1).ms];
    return say(': ' + holdout.find(({ ms }) => ms < first || ms > last).ms + ' ms is outside ' + first + ' to ' + last + ' ms');
  }
  // Times that are only close are named by describeConflict.
  for (const { ms } of holdout) {
    const near = rows.find((row) => (conflict ? row.ms === ms : Math.abs(row.ms - ms) <= clockTolerance(ms)));
    if (near && (conflict || message.startsWith('Holdout timestamps must be disjoint')))
      // Rows that conflict on their own come first.
      return failing
        ? describeConflict(error, failing.rows)
        : say(': ' + ms + ' ms in the --holdout rows and ' + near.ms + ' ms in the training rows');
  }
  return conflict ? describeConflict(error, rows, holdout) : error;
}

function describeRefusal(error, rows, options) {
  try {
    return locate(error, rows, options);
  } catch {
    return error;
  }
}

function readJson(path) {
  const text = readFileSync(path === '-' ? 0 : path, 'utf8');
  try {
    return JSON.parse(text);
  } catch (error) {
    throw new Error((path === '-' ? 'stdin' : path) + ': ' + error.message);
  }
}

async function main(args) {
  if (args.length === 1 && args[0] === '--help') {
    console.log(usage);
    return;
  }
  if (args[0] === '--scroll-layers') {
    const file = args[1] ?? '-';
    if (args.length > 2 || (file !== '-' && file.startsWith('-'))) throw new Error(usage);
    const input = JSON.parse(readFileSync(file === '-' ? 0 : file, 'utf8'));
    const repeats = Object.hasOwn(input, 'captures');
    if (repeats && ('reference' in input || 'candidate' in input))
      throw new Error('Supply captures or a single reference and candidate');
    const report = repeats ? compareScrollRepeats(input) : compareScrollLayers(input);
    process.stdout.write(JSON.stringify(report) + '\n');
    process.exitCode = { pass: 0, unmeasured: 2, fail: 3 }[report.status];
    return;
  }
  const batch = args[0] === '--motion' ? args.slice(1) : args;
  if (batch[0] === '--batch') {
    const [, count, file = '-'] = batch;
    if (batch.length > 3 || !/^[1-4]$/.test(count) || (file !== '-' && file.startsWith('-')))
      throw new Error(usage);
    const { runBatch } = await import('./batch.mjs');
    const jobs = JSON.parse(readFileSync(file === '-' ? 0 : file, 'utf8'));
    const records = await runBatch(jobs, Number(count), args[0] === '--motion');
    process.stdout.write(JSON.stringify(records) + '\n');
    process.exitCode = [1, 2, 3].find((code) => records.some((row) => row.exitCode === code)) ?? 0;
    return;
  }
  const options = {};
  let path,
    keyframePath,
    keyframeFlag,
    holdoutPath,
    schedulePath,
    widthMs,
    pixelStep,
    explain = false,
    plan = false,
    motion = false;
  for (let i = 0; i < args.length; i++) {
    const flag = args[i];
    if (flag === '--motion' && !motion) motion = true;
    else if (flag === '--explain' && !explain) explain = true;
    else if (flag === '--plan-reads' && !plan) plan = true;
    else if (
      ['--keyframes', '--source-keyframes', '--source-clock'].includes(flag) &&
      keyframePath === undefined
    ) {
      keyframeFlag = flag;
      keyframePath = args[++i];
      if (!keyframePath || keyframePath.startsWith('-')) throw new Error(usage);
    } else if (flag === '--holdout' && holdoutPath === undefined) {
      holdoutPath = args[++i];
      if (!holdoutPath || holdoutPath.startsWith('-')) throw new Error(usage);
    } else if (flag === '--schedule' && schedulePath === undefined) {
      schedulePath = args[++i];
      if (!schedulePath || schedulePath.startsWith('-')) throw new Error(usage);
    } else if (flag === '--axis' && !('axis' in options)) {
      const axis = args[++i];
      if (!['x', 'y'].includes(axis)) throw new Error(usage);
      options.axis = axis;
    } else if (flag === '--max-gap-ms' && widthMs === undefined) {
      const value = args[++i];
      if (!value?.trim() || !(Number(value) > 0) || !Number.isFinite(Number(value))) throw new Error(usage);
      widthMs = Number(value);
    } else if (flag === '--pixel-step' && pixelStep === undefined) {
      const value = args[++i];
      if (!value?.trim() || !(Number(value) > 0) || !Number.isFinite(Number(value))) throw new Error(usage);
      pixelStep = Number(value);
    } else if (flag === '--max-error-px' && !('maxErrorPx' in options)) {
      const value = args[++i];
      if (!value?.trim() || !Number.isFinite(Number(value)) || Number(value) < 0) throw new Error(usage);
      options.maxErrorPx = Number(value);
    } else if (path === undefined && (flag === '-' || !flag.startsWith('-'))) path = flag;
    else throw new Error(usage);
  }
  const planning = widthMs !== undefined && holdoutPath === undefined;
  if (explain && !motion) throw new Error('--explain requires --motion');
  if (plan && (!motion || planning || options.axis || (keyframeFlag && keyframeFlag !== '--source-keyframes')))
    throw new Error(usage);
  // Before the check reads the width plans them. Beside rows recorded while
  // the animation ran, it limits the stretch that no row covers.
  if (widthMs !== undefined && (planning ? !motion || keyframePath || options.axis || options.maxErrorPx === 0 : schedulePath !== undefined))
    throw new Error(usage);
  if (pixelStep !== undefined && (!motion || keyframePath || options.axis)) throw new Error(usage);
  if (keyframePath !== undefined) {
    if (!motion) throw new Error(keyframeFlag + ' requires --motion');
    const key =
      keyframeFlag === '--source-clock'
        ? 'sourceClock'
        : keyframeFlag === '--source-keyframes'
          ? 'sourceKeyframeTimesMs'
          : 'keyframeTimesMs';
    options[key] = readJson(keyframePath);
  }
  if (schedulePath !== undefined) {
    if (!holdoutPath) throw new Error('--schedule requires --holdout');
    options.schedule = readJson(schedulePath);
  }
  if (holdoutPath !== undefined) {
    if (!motion) throw new Error('--holdout requires --motion');
    options.holdout = readJson(holdoutPath);
  }
  const input = readJson(path ?? '-');
  if (pixelStep !== undefined) {
    if (!Array.isArray(input)) throw new Error('--pixel-step requires a scalar sample array');
    // The unit explains the cut of each position. It buys no larger error.
    options.maxErrorPx ??= 0.5;
  }
  const track = pixelStep === undefined ? input : { samples: input, pixelStep };
  const recorded = widthMs !== undefined && !planning;
  let result;
  try {
    // Rows of a running animation have no planned times. Take their own, so
    // that only the declared width is left to check.
    const own = (track) => readTrack(track, options).samples.map((r) => r.ms);
    const width = recorded && { schedule: { fit: own(input), holdout: own(options.holdout), maxGapMs: widthMs } };
    result = (motion ? fitMotion : analyzeTrack)(track, { ...options, ...width });
  } catch (error) {
    throw describeRefusal(error, input, options);
  }
  if (recorded) result.holdout.scheduleChecked = false;
  if (explain) result.explanation = explainFit(result);
  if (plan) {
    if (options.holdout !== undefined && !Array.isArray(options.holdout))
      throw new Error('--plan-reads requires scalar holdout arrays');
    result.readPlan = planMotionReads(input, {
      seekable: true,
      sourceKeyframeTimesMs: options.sourceKeyframeTimesMs,
      reservedTimesMs: options.holdout?.map((row) => row.ms),
      maxErrorPx: result.maxErrorPx,
    });
  }
  if (planning) {
    if (!Array.isArray(input)) throw new Error('--max-gap-ms requires a scalar sample array');
    // The reads test the selected model, so without one there is nothing to plan.
    result.checkPlan = result.selected ? checkPlan(input, widthMs) :
      { requestedMaxGapMs: widthMs, status: 'no-model-selected', diagnosticOnly: true };
  }
  if (result.holdout && (result.holdout.gaps || explain) && Array.isArray(input) && Array.isArray(options.holdout))
    result.readCoverage = readCoverage(input, options.holdout, result);
  process.stdout.write(JSON.stringify(result) + '\n');
  if (!result.selected) process.exitCode = 2;
  else if (result.holdout && result.holdout.status !== 'within-budget') process.exitCode = 3;
}
try {
  await main(process.argv.slice(2));
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
