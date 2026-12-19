/** Resolve the pinned browser library from the plugin or its installed shared cache. */
import {createRequire} from 'node:module';
import {readFileSync,realpathSync,existsSync,mkdirSync,mkdtempSync,writeFileSync,renameSync,rmSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {spawnSync} from 'node:child_process';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const read = file => JSON.parse(readFileSync(file, 'utf8'));
export function runtimePlan(base = root, env = process.env) {
  const pkg = read(path.join(base, 'package.json'));
  const lockFile = path.join(base, 'package-lock.json');
  const lock = existsSync(lockFile) ? read(lockFile) : null;
  const version = pkg.dependencies?.['playwright-core'];
  const entry = read(path.join(base,'scripts/extract/motion-runtime-lock.json'));
  const locked = lock?.packages?.['node_modules/playwright-core'];
  if (!/^\d+\.\d+\.\d+$/.test(version || '') || entry?.version !== version ||
      !/^sha512-[A-Za-z0-9+/]+=*$/.test(entry?.integrity || '') ||
      (lock && (['version','resolved','integrity'].some(k=>locked?.[k] !== entry[k]) ||
        lock.packages?.['']?.dependencies?.['playwright-core'] !== version))) {
    throw new Error('Motion runtime needs the exact playwright-core pin and matching package-lock.json integrity.');
  }
  const home = env.XDG_CACHE_HOME || (env.HOME && path.join(env.HOME, '.cache'));
  if (!home || !path.isAbsolute(home)) throw new Error('Motion runtime cache requires an absolute HOME or XDG_CACHE_HOME.');
  const digest = createHash('sha256').update(entry.integrity).digest('hex').slice(0,16);
  const cache = path.join(home, 'ui-clone-skills', 'node-runtime', version + '-' + digest);
  return {version,entry,cache};
}
function loadAt(folder, version) {
  const req = createRequire(path.join(folder, 'package.json'));
  // Resolve at this package only. Neither the working directory nor NODE_PATH
  // may substitute a different library for the captured provenance.
  const file = path.join(folder, 'node_modules/playwright-core/package.json');
  if (!existsSync(file) || read(file).version !== version) return null;
  const api = req(path.join(folder, 'node_modules/playwright-core'));
  return {chromium:api.chromium,playwrightVersion:version};
}
export function loadMotionRuntime(base = root, env = process.env) {
  const {version,cache} = runtimePlan(base,env);
  const loaded = loadAt(base,version) || loadAt(cache,version);
  if (loaded) return loaded;
  throw new Error(`Motion runtime playwright-core ${version} is unavailable. Run the checkout install.sh without --no-deps, or run node ${path.join(base,'scripts/extract/motion-runtime.mjs')} --install. Capture never installs dependencies.`);
}
export function installMotionRuntime(base = root, env = process.env) {
  const {version,entry,cache} = runtimePlan(base,env);
  if (loadAt(cache,version)) return cache;
  mkdirSync(path.dirname(cache),{recursive:true});
  const tmp = mkdtempSync(cache + '.install-');
  try {
    const pkg = {name:'ui-clone-motion-runtime',private:true,version:'1.0.0',dependencies:{'playwright-core':version}};
    const lock = {name:pkg.name,version:pkg.version,lockfileVersion:3,requires:true,
      packages:{'':pkg,'node_modules/playwright-core':entry}};
    writeFileSync(path.join(tmp,'package.json'),JSON.stringify(pkg,null,2));
    writeFileSync(path.join(tmp,'package-lock.json'),JSON.stringify(lock,null,2));
    const proc = spawnSync('npm',['ci','--omit=dev','--ignore-scripts','--no-audit','--no-fund'],{cwd:tmp,env,stdio:'inherit'});
    if (proc.error || proc.status !== 0 || !loadAt(tmp,version)) throw new Error('Pinned motion runtime installation failed. Retry the installer when npm dependencies are available.');
    try { renameSync(tmp,cache); }
    catch (error) { if (!loadAt(cache,version)) throw error; }
    return cache;
  } finally { rmSync(tmp,{recursive:true,force:true}); }
}
if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    if (process.argv[2] === '--install') console.log(installMotionRuntime());
    else if (process.argv[2] === '--check') console.log('playwright-core ' + loadMotionRuntime().playwrightVersion);
    else throw new Error('Usage: node motion-runtime.mjs --check|--install');
  } catch (error) { console.error(error.message); process.exitCode = 1; }
}
