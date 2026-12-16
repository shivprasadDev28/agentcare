#!/usr/bin/env node
/**
 * Starts the Expo dev server so a USB-connected phone (adb reverse) can always reach it.
 *
 * Why not use the --localhost flag of Expo?  In that mode Expo makes Metro listen on the NAME "localhost".
 * Node then resolves that name itself, and on many Windows setups it resolves to IPv6 (::1) only.
 * adb's tunnel and Expo Go connect over IPv4 (127.0.0.1), so the connection is refused and Expo Go
 * shows "Failed to download remote update".
 *
 * Here Metro listens on all addresses (IPv4 and IPv6) and the URL it hands to the phone is 127.0.0.1,
 * which the phone reaches through `adb reverse tcp:8081 tcp:8081`.
 *
 * Usage:  node tools/start.js [--android] [--clear] [--port 8081]      (npm start / npm run android)
 */
const { spawn, spawnSync } = require('child_process');
const win = process.platform === 'win32';
const args = process.argv.slice(2);
const portIdx = args.indexOf('--port');
const PORT = portIdx >= 0 ? args[portIdx + 1] : process.env.METRO_PORT || '8081';
const wantAndroid = args.includes('--android');
const passthrough = args.filter((a, i) => a !== '--android' && !(portIdx >= 0 && (i === portIdx || i === portIdx + 1)));

function adb(...a) {
  const r = win ? spawnSync(['adb', ...a].join(' '), { encoding: 'utf8', shell: true }) : spawnSync('adb', a, { encoding: 'utf8' });
  return { ok: r.status === 0, out: `${r.stdout || ''}${r.stderr || ''}`.trim() };
}

if (adb('version').ok) {
  const devs = adb('devices').out.split('\n').slice(1).filter((l) => /\sdevice$/.test(l.trim()));
  if (devs.length === 1) {
    for (const p of [PORT, '8000']) {
      const r = adb('reverse', `tcp:${p}`, `tcp:${p}`);
      console.log(`adb reverse tcp:${p} -> ${r.ok ? 'ok' : 'FAILED: ' + r.out}`);
    }
  } else if (devs.length === 0) {
    console.log('No phone found by adb (run "adb devices"). Starting Metro anyway.');
  } else {
    console.log('More than one adb device is connected. Set ANDROID_SERIAL=<serial> and run again so the tunnel goes to the right one.');
  }
} else {
  console.log('adb not found in PATH, skipping the USB tunnel step.');
}

const env = { ...process.env, REACT_NATIVE_PACKAGER_HOSTNAME: '127.0.0.1', EXPO_NO_TELEMETRY: '1' };
const cmd = ['expo', 'start', '--lan', '--port', PORT, ...passthrough, ...(wantAndroid ? ['--android'] : [])];
console.log(`\n> npx ${cmd.join(' ')}   (advertising 127.0.0.1:${PORT} to the phone)\n`);
const child = win ? spawn(`npx ${cmd.join(' ')}`, { stdio: 'inherit', env, shell: true }) : spawn('npx', cmd, { stdio: 'inherit', env });
child.on('exit', (code) => process.exit(code ?? 0));
for (const s of ['SIGINT', 'SIGTERM']) process.on(s, () => child.kill(s));
