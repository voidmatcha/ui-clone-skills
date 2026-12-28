#!/usr/bin/env node
import { spawnSync } from 'node:child_process';
import { accessSync, constants, lstatSync, readFileSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { delimiter, dirname, isAbsolute, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { owners, fingerprint } from './skill-modules.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const skills = resolve(here, '../..');
const pins = JSON.parse(readFileSync(join(here, 'skill-modules.json'), 'utf8'));
const version = readFileSync(join(here, '../SKILL.md'), 'utf8').match(/^  version: "([^"]+)"/m)?.[1];
const usage = 'ui-clone.mjs doctor | diagnose [evidence.json|-] | fit-motion [options] | capture-timing [window.json|-] | inspect|motion|motion-loop|compare|clone|recon|qa ...';

function engine() {
  // Only a configured installation may supply Python or browser commands.
  // Never search the caller's working directory or PATH.
  const env = process.env;
  let root = env.UI_CLONE_ROOT || env.PLUGIN_ROOT || env.CODEX_PLUGIN_ROOT || env.CLAUDE_PLUGIN_ROOT;
  try {
    if (!root) root = readFileSync(join(homedir(), '.config/ui-clone-skills/root'), 'utf8').trim();
    if (!isAbsolute(root)) return { status: 'invalid-root' };
    const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf8'));
    if (!version || pkg.name !== 'ui-clone-cli' || pkg.version !== version)
      return { status: 'version-mismatch' };
    for (const file of ['bin/ui-clone', 'ui_clone/fast/__main__.py', 'pyproject.toml', 'uv.lock'])
      if (!statSync(join(root, file)).isFile()) return { status: 'incomplete' };
    return { status: 'located', root, version };
  } catch {
    return { status: root ? 'incomplete' : 'missing' };
  }
}

// What npm cannot supply, with the command that installs it.
const tools = {
  uv: [['uv'], 'https://docs.astral.sh/uv/getting-started/installation/'],
  'agent-browser': [['agent-browser'], 'npm install -g agent-browser'],
  ffmpeg: [['ffmpeg'], 'brew install ffmpeg | apt-get install ffmpeg'],
  imagemagick: [['magick', 'convert'], 'brew install imagemagick | apt-get install imagemagick'],
  dssim: [['dssim'], 'brew install dssim | cargo install dssim'],
};

function missingTools() {
  const found = command => (process.env.PATH ?? '').split(delimiter).some(directory => {
    try { accessSync(join(directory || '.', command), constants.X_OK); return true; } catch { return false; }
  });
  const missing = Object.entries(tools).filter(([, [commands]]) => !commands.some(found))
    .map(([tool, [, install]]) => ({ tool, install }));
  // Before 0.45.0 it records at a fixed low rate, so no motion recording can be measured.
  if (found('agent-browser') && !/--fps/.test(spawnSync('agent-browser', ['record', '--help'], { encoding: 'utf8', timeout: 10_000 }).stdout ?? ''))
    missing.push({ tool: 'agent-browser 0.45.0 or newer', install: tools['agent-browser'][1] });
  return missing;
}

function locate(name, full) {
  const skill = owners[name];
  const relative = join(skill, 'scripts', name);
  let directory = join(skills, relative);
  try {
    // A dangling local link is a damaged copy and must not disappear into
    // fallback resolution. Normal host skill-directory links remain valid.
    lstatSync(directory);
  } catch (error) {
    if (error.code !== 'ENOENT') return { status: 'mismatch', skill };
    if (full.status !== 'located') return { status: 'missing', skill };
    directory = join(full.root, 'skills', relative);
    try { lstatSync(directory); }
    catch (error) { return { status: error.code === 'ENOENT' ? 'missing' : 'mismatch', skill }; }
  }
  try {
    const actual = fingerprint(directory, name);
    if (actual.version === pins[name].version && actual.sha256 === pins[name].sha256)
      return { status: 'verified', skill, version: actual.version, cli: join(directory, 'cli.mjs') };
  } catch { /* A partial copy cannot be run. */ }
  return { status: 'mismatch', skill };
}

function run(cli, args, input) {
  const [command, first] = cli ? [process.execPath, [cli]] : ['npx', ['--yes', 'ui-clone-cli@' + version]];
  const result = spawnSync(command, [...first, ...args], {
    input, stdio: [input === undefined ? 'inherit' : 'pipe', 'inherit', 'inherit'],
  });
  if (result.error) throw result.error;
  process.exitCode = result.status ?? 1;
}

function main([command, ...args]) {
  if (!command || ['--help', '-h', 'help'].includes(command)) return console.log(usage);
  if (['doctor', 'diagnose'].includes(command) && args.length === 1 &&
      ['--help', '-h', 'help'].includes(args[0])) return console.log(usage);
  const full = engine();
  if (command === 'doctor' && !args.length) {
    const modules = Object.fromEntries(Object.keys(owners).map(name => [name, locate(name, full)]));
    return console.log(JSON.stringify({ version, modules, engine: full, missingTools: missingTools() }));
  }
  if (['inspect', 'motion', 'motion-loop', 'compare', 'clone', 'recon', 'qa'].includes(command)) {
    // A skills-only copy fetches the engine of its own release and no other.
    if (full.status === 'missing') return run(null, [command, ...args]);
    if (full.status !== 'located')
      throw new Error('Full engine ' + full.status + '. Set UI_CLONE_ROOT to a reviewed ' + version + ' checkout or plugin.');
    return run(join(full.root, 'bin/ui-clone'), [command, ...args]);
  }
  let input;
  if (command === 'diagnose') {
    const [file = '-'] = args;
    if (args.length > 1 || (file !== '-' && file.startsWith('-'))) throw new Error(usage);
    input = readFileSync(file === '-' ? 0 : file);
    const data = JSON.parse(input.toString('utf8'));
    const motion = Array.isArray(data) || Array.isArray(data?.samples) || data?.videoSha256 !== undefined;
    const capture = ['requestedMs', 'beforeMs', 'afterMs', 'earlyMs', 'lateMs'].some(key => Object.hasOwn(data ?? {}, key));
    if (motion === capture) throw new Error('Supply one motion track or one capture window');
    command = motion ? 'fit-motion' : 'capture-timing';
    args = ['-'];
  }
  if (!['fit-motion', 'capture-timing'].includes(command)) throw new Error(usage);
  const name = command === 'fit-motion' ? 'motion-fit' : 'capture-ready';
  const module = locate(name, full);
  if (module.status !== 'verified')
    throw new Error(name + ' ' + module.status + '. Install ' + module.skill + ' from the same release.');
  if (args.length === 1 && ['--help', 'help', '-h'].includes(args[0])) args = ['--help'];
  else if (command === 'fit-motion' && args[0] !== '--scroll-layers') args.unshift('--motion');
  run(module.cli, args, input);
}
try {
  main(process.argv.slice(2));
} catch (error) {
  console.error(error instanceof SyntaxError ? 'Invalid evidence JSON' : error.message);
  process.exitCode = 1;
}
