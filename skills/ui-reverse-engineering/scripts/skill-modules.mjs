import { createHash } from 'node:crypto';
import { lstatSync, readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

export const owners = { 'motion-fit': 'visual-debug', 'capture-ready': 'ui-capture' };

// A single-skill install may have unrelated or older siblings. Check the
// top-level CLI modules and manifest before loading any code from a neighboring skill.
export function fingerprint(directory, name) {
  const pkg = JSON.parse(readFileSync(join(directory, 'package.json'), 'utf8'));
  if (pkg.name !== name || pkg.type !== 'module' || pkg.bin?.[name] !== 'cli.mjs')
    throw new Error('Unexpected module manifest');
  const hash = createHash('sha256');
  const files = readdirSync(directory).filter(f => f === 'package.json' || /\.[cm]?js$/.test(f));
  if (!files.includes('cli.mjs')) throw new Error('Missing module CLI');
  for (const file of files.sort()) {
    const source = join(directory, file);
    if (!lstatSync(source).isFile()) throw new Error('Expected a regular module file');
    const bytes = readFileSync(source);
    hash.update(JSON.stringify([file, bytes.length])).update(bytes);
  }
  return { version: pkg.version, sha256: hash.digest('hex') };
}
