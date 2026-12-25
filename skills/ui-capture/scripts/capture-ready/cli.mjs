#!/usr/bin/env node
import { readFileSync } from 'node:fs';
import { inspectCaptureTiming } from './index.js';

const usage = 'capture-ready [window.json|-]';
const fields = ['requestedMs', 'beforeMs', 'afterMs', 'earlyMs', 'lateMs'];
const [file = '-', ...extra] = process.argv.slice(2);
try {
  if (extra.length) throw new Error(usage);
  if (file === '--help') {
    console.log(usage + '\nOne JSON object with ' + fields.join(', ') + ' on one clock.');
  } else {
    if (file !== '-' && file.startsWith('-')) throw new Error(usage);
    const data = JSON.parse(readFileSync(file === '-' ? 0 : file, 'utf8'));
    if (!data || typeof data !== 'object' || Object.keys(data).length !== fields.length ||
        !fields.every(key => Object.hasOwn(data, key))) {
      throw new Error('Expected only ' + fields.join(', '));
    }
    const result = inspectCaptureTiming(data);
    console.log(JSON.stringify(result));
    if (result.status !== 'within-window') process.exitCode = 2;
  }
} catch (error) {
  console.error(error instanceof SyntaxError ? 'Invalid timing JSON' : error.message);
  process.exitCode = 1;
}
