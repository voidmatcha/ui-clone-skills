#!/usr/bin/env node
// Standalone installs use only the vendored files. No sibling checkout is required.
import { createHash } from 'node:crypto';
import { lstatSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { owners, fingerprint } from '../../skills/ui-reverse-engineering/scripts/skill-modules.mjs';

const skills = fileURLToPath(new URL('../../skills/', import.meta.url));
const lock = join(skills, 'ui-reverse-engineering/scripts/skill-modules.json');
const coreLock = fileURLToPath(new URL('matchakit-lock.json', import.meta.url));
const args = process.argv.slice(2);
const write = args.at(-1) === '--write';
if (write) args.pop();
if (args.length && (args.length !== 2 || args[0] !== '--matchakit' || !args[1] || args[1].startsWith('-')))
  throw new Error('Usage: skill-modules.mjs [--matchakit <workspace>] [--write]');
const source = args[1] && resolve(args[1], 'packages');
const json = value => JSON.stringify(value, null, 2) + '\n';
const names = Object.keys(owners);
const directories = Object.fromEntries(names.map(name => [name, join(skills, owners[name], 'scripts', name)]));
const fingerprints = () => json(Object.fromEntries(names.map(name => [name, fingerprint(directories[name], name)])));

function read(file) {
  if (!lstatSync(file).isFile()) throw new Error('Expected a regular file: ' + file);
  return readFileSync(file);
}

function core(name, directory, upstream) {
  const pkg = JSON.parse(read(join(directory, 'package.json')));
  const id = '@matchakit/' + name;
  if (pkg.name !== (upstream ? id : name) || pkg.type !== 'module' || !pkg.version)
    throw new Error('Unexpected module manifest for ' + id);
  const base = upstream ? join(directory, 'src') : directory;
  if (!lstatSync(base).isDirectory()) throw new Error('Expected a source directory: ' + base);
  const files = {};
  const hashes = {};
  for (const file of readdirSync(base).sort()) {
    if (upstream && name === 'motion-fit' && file === 'public-probe.js') continue;
    if (!upstream && !/\.(js|d\.ts)$/.test(file)) continue;
    if (!/^[a-z0-9-]+\.(js|d\.ts)$/.test(file)) throw new Error('Unexpected source file: ' + file);
    const bytes = read(join(base, file));
    files[file] = bytes;
    hashes[file] = createHash('sha256').update(bytes).digest('hex');
  }
  if (!files['index.js'] || !files['index.d.ts']) throw new Error('Incomplete core: ' + id);
  return { files, record: { name: id, version: pkg.version, sha256: hashes } };
}

const records = {};
const changes = [];
for (const name of names) {
  const dest = directories[name];
  const current = core(name, dest, false);
  records[name] = current.record;
  if (!source) continue;
  const next = core(name, join(source, name), true);
  if (next.record.version !== current.record.version) throw new Error('Version mismatch for ' + name);
  for (const file of Object.keys(current.files)) {
    if (!next.files[file]) throw new Error('Review removal of ' + name + '/' + file + ' before syncing');
  }
  for (const [file, bytes] of Object.entries(next.files)) {
    if (!current.files[file] || !bytes.equals(current.files[file]))
      changes.push({ path: join(dest, file), bytes });
  }
}

// Preflight both packages before writing anything. Never bless a hand-edited
// core with --write, or carry an unreviewed CLI change into a core refresh.
if (read(coreLock).toString() !== json(records))
  throw new Error('Vendored Matchakit files changed. Review local changes and sync from the canonical workspace.');
const previous = read(lock).toString();
if ((!write || source) && fingerprints() !== previous)
  throw new Error('Skill adapters changed. Review them and run node scripts/verify/skill-modules.mjs --write');
if (changes.length && !write) throw new Error('Matchakit differs: ' + changes.map(c => c.path).join(', '));
if (write) {
  for (const change of changes) writeFileSync(change.path, change.bytes);
  if (changes.length) {
    for (const name of names) records[name] = core(name, directories[name], false).record;
    writeFileSync(coreLock, json(records));
  }
  const expected = fingerprints();
  if (previous !== expected) writeFileSync(lock, expected);
}
