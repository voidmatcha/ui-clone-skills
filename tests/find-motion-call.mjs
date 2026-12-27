import { spawn } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const command = fileURLToPath(new URL('../skills/visual-debug/scripts/find-motion.mjs', import.meta.url));
// Runs the command. With `out`, the result file is read back as well.
export const call = (args, out) =>
  new Promise((done) => {
    const job = spawn(process.execPath, [command, ...args, ...(out ? ['--out', out] : [])]);
    let err = '';
    job.stderr.on('data', (d) => (err += d));
    job.on('close', (code) => {
      const file = out && join(out, 'result.json');
      done({ code, err, ...(file && existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : {}) });
    });
  });
