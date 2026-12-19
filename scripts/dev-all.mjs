import { spawn, spawnSync } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, '..');
const backendScriptPath = path.join(rootDir, '_api_ref', 'run-backend.ps1');
const viteBinPath = path.join(rootDir, 'node_modules', 'vite', 'bin', 'vite.js');

/**
 * Probe whether a local TCP port is already accepting connections.
 */
function isPortOpen(host, port, timeoutMs = 400) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host, port });
    let settled = false;

    const finish = (result) => {
      if (settled) return;
      settled = true;
      socket.destroy();
      resolve(result);
    };

    socket.setTimeout(timeoutMs);
    socket.once('connect', () => finish(true));
    socket.once('timeout', () => finish(false));
    socket.once('error', () => finish(false));
  });
}

/**
 * Forward a child stream line-by-line with a tag prefix.
 */
function pipeLines(stream, prefix, target) {
  if (!stream) return;
  let buffer = '';
  stream.setEncoding('utf8');
  stream.on('data', (chunk) => {
    buffer += chunk;
    const lines = buffer.split(/\r?\n/);
    buffer = lines.pop() ?? '';
    for (const line of lines) {
      target.write(`${prefix} ${line}\n`);
    }
  });
  stream.on('end', () => {
    if (buffer.length > 0) {
      target.write(`${prefix} ${buffer}\n`);
      buffer = '';
    }
  });
}

/**
 * Terminate a spawned child process and its descendants cleanly.
 */
function killTree(child) {
  if (!child || child.exitCode !== null || child.killed) return;
  if (process.platform === 'win32' && child.pid) {
    spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], {
      stdio: 'ignore',
    });
    return;
  }
  child.kill('SIGTERM');
}

async function main() {
  console.log('[dev:all] Starting WebDatVe3D (API :8000 + Vite :5173)...');

  const [backendOpen, webOpen] = await Promise.all([
    isPortOpen('127.0.0.1', 8000),
    isPortOpen('127.0.0.1', 5173),
  ]);

  let backendChild = null;
  let webChild = null;
  let shuttingDown = false;

  const shutdown = (exitCode = 0) => {
    if (shuttingDown) return;
    shuttingDown = true;
    killTree(webChild);
    killTree(backendChild);
    process.exit(exitCode);
  };

  process.on('SIGINT', () => shutdown(0));
  process.on('SIGTERM', () => shutdown(0));

  if (backendOpen) {
    console.log('[backend] Already running on http://127.0.0.1:8000 (skipping launch)');
  } else if (fs.existsSync(backendScriptPath)) {
    backendChild = spawn(
      'powershell.exe',
      ['-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', backendScriptPath],
      { cwd: rootDir, stdio: ['ignore', 'pipe', 'pipe'] },
    );
    pipeLines(backendChild.stdout, '[backend]', process.stdout);
    pipeLines(backendChild.stderr, '[backend]', process.stderr);

    backendChild.on('error', (err) => {
      console.warn(`[backend] Failed to start API: ${err.message}. Continuing with Vite.`);
    });
    backendChild.on('exit', (code) => {
      if (!shuttingDown) {
        console.warn(`[backend] API process exited (code ${code ?? 'unknown'}). Vite will keep running.`);
      }
    });
  } else {
    console.warn(`[backend] Script not found at ${backendScriptPath}. Continuing with Vite only.`);
  }

  if (webOpen) {
    console.log('[web] Already running on http://127.0.0.1:5173/');
    if (!backendChild) {
      console.log('[dev:all] Both services are already running:');
      console.log('  - Web: http://127.0.0.1:5173/');
      console.log('  - API: http://127.0.0.1:8000/');
      process.exit(0);
    }
    return;
  }

  if (!fs.existsSync(viteBinPath)) {
    console.error(`[web] Vite binary not found at ${viteBinPath}. Run "npm install" first.`);
    shutdown(1);
    return;
  }

  webChild = spawn(
    process.execPath,
    [viteBinPath, '--host', '127.0.0.1', '--port', '5173'],
    { cwd: rootDir, stdio: ['ignore', 'pipe', 'pipe'] },
  );
  pipeLines(webChild.stdout, '[web]', process.stdout);
  pipeLines(webChild.stderr, '[web]', process.stderr);

  webChild.on('error', (err) => {
    console.error(`[web] Failed to start Vite: ${err.message}`);
    shutdown(1);
  });
  webChild.on('exit', (code) => {
    shutdown(code ?? 0);
  });
}

main().catch((err) => {
  console.error('[dev:all] Unexpected error:', err);
  process.exit(1);
});
