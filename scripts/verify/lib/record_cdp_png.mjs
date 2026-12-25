#!/usr/bin/env node
// Standalone diagnostic recorder; existing canonical capture paths are unchanged.
// Protocol: https://chromedevtools.github.io/devtools-protocol/tot/Page/#method-startScreencast
// PNG bytes are retained verbatim. Timestamps describe received compositor frames,
// not guaranteed delivery of every browser frame and not a constant frame rate.
import { mkdir, open, writeFile, stat, statfs } from 'node:fs/promises';
import { resolve, join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
import { performance } from 'node:perf_hooks';

export function validateOptions(input) {
  const o = { durationMs: 5000, maxFrames: 600, maxBytes: 268435456,
    minFreeBytes: 1073741824, maxPendingFrames: 16, setupTimeoutMs: 10000,
    allowNavigation: false, ...input };
  if (!o.targetId || typeof o.targetId !== 'string' || !o.out) {
    throw new Error('Explicit isolated target-id and new output directory are required');
  }
  const url = new URL(o.endpoint);
  if (!['ws:', 'wss:', 'http:', 'https:'].includes(url.protocol)
      || !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)
      || url.username || url.password) {
    throw new Error('Endpoint must be an explicit loopback CDP endpoint without credentials');
  }
  for (const [key, max] of Object.entries({ durationMs: 60000, maxFrames: 3600,
    maxBytes: 2147483648, minFreeBytes: Number.MAX_SAFE_INTEGER,
    maxPendingFrames: 64, setupTimeoutMs: 30000 })) {
    if (!Number.isSafeInteger(o[key]) || o[key] <= 0 || o[key] > max) {
      throw new Error(`Invalid ${key}`);
    }
  }
  o.out = resolve(o.out);
  return o;
}

export function inspectPng(bytes) {
  if (bytes.length < 45 || !bytes.subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex'))
      || bytes.readUInt32BE(8) !== 13 || bytes.toString('ascii', 12, 16) !== 'IHDR') {
    throw new Error('Frame is not a PNG');
  }
  const width = bytes.readUInt32BE(16), height = bytes.readUInt32BE(20);
  if (!width || !height || width > 32768 || height > 32768) throw new Error('Invalid PNG dimensions');
  let cursor = 8, ended = false;
  while (cursor + 12 <= bytes.length) {
    const length = bytes.readUInt32BE(cursor), next = cursor + length + 12;
    if (next > bytes.length) throw new Error('Truncated PNG chunk');
    if (bytes.toString('ascii', cursor + 4, cursor + 8) === 'IEND') {
      ended = length === 0 && next === bytes.length;
      break;
    }
    cursor = next;
  }
  if (!ended) throw new Error('PNG has no complete IEND');
  return { width, height };
}

export class CdpConnection {
  constructor(socket) {
    this.socket = socket; this.sequence = 0; this.pending = new Map(); this.listeners = new Set();
    socket.addEventListener('message', event => {
      try {
        const message = JSON.parse(event.data);
        if (message.id) {
          const request = this.pending.get(message.id);
          if (!request) return;
          this.pending.delete(message.id); clearTimeout(request.timer);
          if (message.error) request.reject(new Error(JSON.stringify(message.error)));
          else request.resolve(message.result);
        } else for (const listener of this.listeners) listener(message);
      } catch (error) { this.fail(error); }
    });
    socket.addEventListener('close', () => this.fail(new Error('CDP connection closed')));
    socket.addEventListener('error', () => this.fail(new Error('CDP connection error')));
  }
  static async connect(endpoint) {
    let url = new URL(endpoint);
    if (url.protocol.startsWith('http')) {
      const response = await fetch(new URL('/json/version', url), {
        signal: AbortSignal.timeout(5000), redirect: 'error',
      });
      if (!response.ok) throw new Error(`CDP discovery HTTP ${response.status}`);
      const found = new URL((await response.json()).webSocketDebuggerUrl);
      if (!['ws:', 'wss:'].includes(found.protocol) || found.hostname !== url.hostname
          || found.port !== url.port || found.username || found.password) {
        throw new Error('CDP discovery redirected outside the explicit endpoint');
      }
      url = found;
    }
    const socket = new WebSocket(url);
    await new Promise((resolveOpen, reject) => {
      const timer = setTimeout(() => { socket.close(); reject(new Error('CDP connection timeout')); }, 5000);
      socket.addEventListener('open', () => { clearTimeout(timer); resolveOpen(); }, { once: true });
      socket.addEventListener('error', () => { clearTimeout(timer); reject(new Error('CDP connection failed')); }, { once: true });
    });
    const connection = new CdpConnection(socket);
    connection.pageEndpointId = url.pathname.startsWith('/devtools/page/')
      ? decodeURIComponent(url.pathname.slice('/devtools/page/'.length)) : null;
    return connection;
  }
  onEvent(listener) { this.listeners.add(listener); return () => this.listeners.delete(listener); }
  send(method, params = {}, sessionId) {
    const id = ++this.sequence;
    return new Promise((resolveRequest, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id); reject(new Error(`CDP command timeout: ${method}`));
      }, 5000);
      this.pending.set(id, { resolve: resolveRequest, reject, timer });
      try { this.socket.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) })); }
      catch (error) { clearTimeout(timer); this.pending.delete(id); reject(error); }
    });
  }
  fail(error) {
    for (const request of this.pending.values()) { clearTimeout(request.timer); request.reject(error); }
    this.pending.clear();
    for (const listener of this.listeners) listener({ method: 'Recorder.connectionFailed', error: String(error) });
  }
  close() { this.socket.close(); }
}

async function exists(path) {
  try { await stat(path); return true; } catch (error) { if (error.code === 'ENOENT') return false; throw error; }
}

export async function recordPng(input, injected = {}) {
  const o = validateOptions(input);
  const now = injected.now ?? (() => performance.now());
  const wall = () => new Date().toISOString();
  const stamp = () => ({ wallTime: wall(), monotonicMs: now() });
  const freeBytes = injected.freeBytes ?? (async () => {
    const info = await statfs(o.out, { bigint: true }); return Number(info.bavail * info.bsize);
  });
  await mkdir(o.out); // Existing evidence is never overwritten or reused.
  const receipt = { schemaVersion: 1, kind: 'cdp-png-diagnostic', status: 'recording',
    targetId: o.targetId, started: stamp(), options: o, receivedFrames: 0,
    retainedFrames: 0, retainedBytes: 0, acknowledgedFrames: 0, navigationEvents: [], sameDocumentStops: 0,
    framesAfterFailure: 0,
    timingContract: 'Successful recordings retain all received frames without deduplication or CFR resampling; browser delivery completeness is unknown',
    pixelContract: 'CDP PNG payload bytes retained verbatim; no resize or quality parameter',
  };
  let connection, session, removeListener, manifest, capturing = false, started = false;
  let queue = Promise.resolve(), queuedFrames = 0, queuedBytes = 0, admittedBytes = 0, previousTimestamp = null;
  let failure = null, finished = false, timer, poll, setupTimer, polling = false;
  let pollTask = Promise.resolve(), navigating = false, visibility;
  let resolveDone, resolveFirst;
  const done = new Promise(r => { resolveDone = r; });
  const first = new Promise(r => { resolveFirst = r; });
  const stop = (reason, error) => {
    if (error && !failure) failure = String(error.message ?? error);
    if (!finished) { finished = true; receipt.stopReason = reason; resolveDone(); resolveFirst(); }
  };
  const abort = () => stop('signal', new Error('Recording interrupted by signal; partial evidence retained'));
  const send = (method, params = {}) => connection.send(method, params, session);
  const checkSpace = async (additional = 0) => {
    if (await freeBytes() < o.minFreeBytes + additional) throw new Error('Disk free-space floor reached');
  };
  try {
    if ((o.stopFile && await exists(o.stopFile)) || (o.readyFile && await exists(o.readyFile))) {
      throw new Error('Control file already exists; use fresh ready/stop paths');
    }
    await checkSpace();
    await mkdir(join(o.out, 'frames'));
    manifest = await open(join(o.out, 'frames.jsonl'), 'wx');
    connection = injected.connection ?? await CdpConnection.connect(o.endpoint);
    if (connection.pageEndpointId && connection.pageEndpointId !== o.targetId) {
      throw new Error('Page endpoint does not match explicit target ID');
    }
    const { targetInfo } = await connection.send('Target.getTargetInfo', { targetId: o.targetId });
    if (targetInfo?.targetId !== o.targetId || targetInfo.type !== 'page') {
      throw new Error('Explicit target is not the requested page');
    }
    receipt.target = targetInfo;
    if (!connection.pageEndpointId) {
      ({ sessionId: session } = await connection.send('Target.attachToTarget', { targetId: o.targetId, flatten: true }));
      if (!session) throw new Error('CDP attachment returned no session');
    }
    await send('Page.enable'); await send('Runtime.enable');
    const tree = await send('Page.getFrameTree');
    const mainFrameId = tree.frameTree.frame.id;
    visibility = async () => {
      const result = await send('Runtime.evaluate', {
        expression: '(() => ({visibility: document.visibilityState, url: location.href}))()',
        returnByValue: true,
      });
      if (result.exceptionDetails || result.result?.value?.visibility !== 'visible') {
        throw new Error('Target visibility is hidden or unavailable');
      }
      return result.result.value;
    };
    receipt.initialState = await visibility();
    removeListener = connection.onEvent(message => {
      if (message.method === 'Recorder.connectionFailed') { stop('connection-failed', message.error); return; }
      if (session && message.sessionId !== session) return;
      const p = message.params ?? {};
      if (message.method === 'Page.screencastVisibilityChanged' && p.visible === false) {
        stop('hidden', new Error('Screencast target became hidden')); return;
      }
      if (message.method === 'Inspector.detached') { stop('detached', new Error('Target detached')); return; }
      if (message.method === 'Page.frameNavigated' && !p.frame?.parentId) {
        receipt.navigationEvents.push({ ...stamp(), frame: p.frame });
        if (capturing) navigating = 'document';
        if (capturing && !o.allowNavigation) stop('navigation', new Error('Navigation is not allowed for this recording'));
      }
      if (message.method === 'Page.frameStartedLoading' && p.frameId === mainFrameId && capturing) {
        navigating = navigating ? 'document' : 'pending';
        if (!o.allowNavigation) stop('navigation', new Error('Main frame reload/navigation started'));
      }
      // A history update emits start/within-document/stop without a load event.
      // A bare stop (including an aborted navigation) cannot finish a document.
      if (message.method === 'Page.navigatedWithinDocument' && p.frameId === mainFrameId && navigating === 'pending')
        navigating = 'same-document';
      if (message.method === 'Page.frameStoppedLoading' && p.frameId === mainFrameId && navigating === 'same-document') {
        navigating = false;
        receipt.sameDocumentStops++;
      }
      if (message.method === 'Page.loadEventFired') navigating = false;
      if (message.method !== 'Page.screencastFrame' || !capturing) return;
      receipt.receivedFrames++;
      // A clean stop can deliver one last frame. A failed stream must not
      // resume writing past a rejected frame while stopScreencast is pending.
      if (failure !== null) { receipt.framesAfterFailure++; return; }
      const received = stamp();
      try {
        if (!Number.isInteger(p.sessionId) || typeof p.data !== 'string'
            || !/^[A-Za-z0-9+/]*={0,2}$/.test(p.data) || p.data.length % 4 !== 0) throw new Error('Invalid CDP frame payload');
        const size = Buffer.byteLength(p.data, 'base64');
        // Pending ACKs still occupy queue slots, but their bytes were already
        // charged to the recording budget at admission.
        if (receipt.receivedFrames > o.maxFrames || queuedFrames >= o.maxPendingFrames
            || queuedBytes + size > Math.min(o.maxBytes, 67108864)
            || admittedBytes + size > o.maxBytes) throw new Error('Frame count/byte/queue limit exceeded');
        const timestamp = p.metadata?.timestamp;
        const invalidTime = !Number.isFinite(timestamp) || timestamp < 0;
        if (invalidTime || (previousTimestamp !== null && timestamp < previousTimestamp)) {
          receipt.rejectedFrameTiming = {
            index: receipt.receivedFrames, previousTimestamp,
            timestamp: Number.isFinite(timestamp) ? timestamp : null,
            reason: invalidTime ? 'missing-or-invalid' : 'regression',
          };
          throw new Error(invalidTime ? 'Missing or invalid CDP frame timestamp' : 'Regressing CDP frame timestamp');
        }
        const bytes = Buffer.from(p.data, 'base64'), dimensions = inspectPng(bytes);
        const row = { index: receipt.receivedFrames, file: `frames/f-${String(receipt.receivedFrames).padStart(6, '0')}.png`,
          bytes: bytes.length, sha256: createHash('sha256').update(bytes).digest('hex'), ...dimensions,
          metadata: p.metadata, received, intervalSeconds: previousTimestamp === null ? null : timestamp - previousTimestamp };
        previousTimestamp = timestamp; queuedFrames++; queuedBytes += bytes.length; admittedBytes += bytes.length;
        queue = queue.then(async () => {
          await checkSpace(bytes.length);
          await writeFile(join(o.out, row.file), bytes, { flag: 'wx' });
          await manifest.write(`${JSON.stringify(row)}\n`);
          receipt.retainedFrames++; receipt.retainedBytes += bytes.length;
          await send('Page.screencastFrameAck', { sessionId: p.sessionId });
          receipt.acknowledgedFrames++; resolveFirst();
        }).catch(error => stop('frame-failed', error)).finally(() => { queuedFrames--; queuedBytes -= bytes.length; });
      } catch (error) {
        receipt.firstRejectedFrame = receipt.receivedFrames;
        stop('frame-rejected', error);
      }
    });
    o.signal?.addEventListener('abort', abort, { once: true });
    if (o.signal?.aborted) throw new Error('Recording was aborted before start');
    setupTimer = setTimeout(() => stop('first-frame-timeout', new Error('No initial frame before setup deadline')), o.setupTimeoutMs);
    capturing = true; receipt.startCommand = stamp();
    // A timed-out start may already have reached Chrome and still needs teardown.
    started = true;
    await send('Page.startScreencast', { format: 'png', everyNthFrame: 1 });
    receipt.startAcknowledged = stamp();
    await Promise.race([first, done]); clearTimeout(setupTimer);
    if (failure || finished) throw new Error(failure ?? 'Stopped before initial frame');
    receipt.ready = stamp();
    if (o.readyFile) await writeFile(o.readyFile, JSON.stringify({ targetId: o.targetId, out: o.out, ...receipt.ready }), { flag: 'wx' });
    injected.onReady?.(receipt);
    timer = setTimeout(() => stop('duration'), o.durationMs);
    poll = setInterval(() => {
      if (polling || finished) return;
      polling = true;
      pollTask = (async () => {
        try {
          if (o.stopFile && await exists(o.stopFile)) stop('stop-file');
          if (!finished) {
            await checkSpace();
            if (!(o.allowNavigation && navigating)) await visibility();
          }
        } catch (error) { stop('monitor-failed', error); }
        finally { polling = false; }
      })();
    }, 100);
    await done;
  } catch (error) { stop('setup-failed', error); }
  finally {
    clearTimeout(timer); clearTimeout(setupTimer); clearInterval(poll);
    o.signal?.removeEventListener('abort', abort);
    // Stop delivery first, then drain every already-admitted frame without deletion.
    receipt.stopRequested = stamp();
    if (started) { try { await send('Page.stopScreencast'); } catch (error) { stop('stop-failed', error); } }
    capturing = false;
    receipt.stopAcknowledged = stamp();
    await pollTask;
    await queue;
    if (!failure && visibility) {
      try {
        // oxlint-disable-next-line no-unsafe-finally -- the throw is caught by the enclosing try inside this finally block
        if (navigating) throw new Error('Navigation did not finish before recording stopped');
        receipt.finalState = await visibility();
      } catch (error) { stop('final-state-failed', error); }
    }
    removeListener?.();
    if (session) { try { await connection.send('Target.detachFromTarget', { sessionId: session }); } catch (error) { stop('detach-failed', error); } }
    connection?.close();
    if (manifest) { await manifest.sync(); await manifest.close(); }
    receipt.finished = stamp();
    if (!receipt.retainedFrames && !failure) failure = 'No frames retained';
    receipt.status = failure ? 'failed' : 'captured'; receipt.error = failure;
    receipt.validForCanonicalComparison = false;
    await writeFile(join(o.out, 'receipt.json'), `${JSON.stringify(receipt, null, 2)}\n`, { flag: 'wx' });
  }
  return receipt;
}

function parseArgs(args) {
  const names = { endpoint: 'endpoint', 'target-id': 'targetId', out: 'out',
    'duration-ms': 'durationMs', 'max-frames': 'maxFrames', 'max-bytes': 'maxBytes',
    'min-free-bytes': 'minFreeBytes', 'ready-file': 'readyFile', 'stop-file': 'stopFile' };
  const numeric = new Set(['durationMs', 'maxFrames', 'maxBytes', 'minFreeBytes']);
  const parsed = {};
  for (let i = 0; i < args.length; i++) {
    const key = args[i].replace(/^--/, '');
    if (args[i] === '--allow-navigation') { parsed.allowNavigation = true; continue; }
    if (!args[i].startsWith('--') || !names[key] || !args[i + 1] || args[i + 1].startsWith('--')) {
      throw new Error(`Unknown or incomplete argument: ${args[i]}`);
    }
    parsed[names[key]] = numeric.has(names[key]) ? Number(args[++i]) : args[++i];
  }
  return parsed;
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  process.on('SIGINT', abort); process.on('SIGTERM', abort);
  try {
    const receipt = await recordPng({ ...parseArgs(process.argv.slice(2)), signal: controller.signal });
    process.stdout.write(`${JSON.stringify({ status: receipt.status, frames: receipt.retainedFrames, out: receipt.options.out, error: receipt.error })}\n`);
    if (receipt.status !== 'captured') process.exitCode = 2;
  } catch (error) { process.stderr.write(`${error.message}\n`); process.exitCode = 2; }
  finally { process.off('SIGINT', abort); process.off('SIGTERM', abort); }
}
