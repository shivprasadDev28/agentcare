#!/usr/bin/env node
/**
 * Connection doctor for the AgentCare phone app.   Run:  npm run doctor
 * Start Metro first (npm start) in another terminal and leave it running.
 *
 * It repeats what Expo Go does and tells you which step fails:
 *   1 adb sees the phone        2 USB tunnels exist (8081 Metro, 8000 backend)
 *   3 Metro answers (IPv4/IPv6) 4 manifest is served   5 JS bundle downloads   6 backend answers
 * Options:  --no-bundle  skip the (slow, first time) bundle download     --port 8081   --api-port 8000
 */
const http = require('http');
const { spawnSync } = require('child_process');
const win = process.platform === 'win32';
const argv = process.argv.slice(2);
const opt = (n, d) => { const i = argv.indexOf(n); return i >= 0 ? argv[i + 1] : d; };
const MP = opt('--port', process.env.METRO_PORT || '8081');
const AP = opt('--api-port', process.env.API_PORT || '8000');
const skipBundle = argv.includes('--no-bundle');

let fails = 0, warns = 0;
const ok = (m) => console.log(`  [ OK ] ${m}`);
const bad = (m, fix) => { fails++; console.log(`  [FAIL] ${m}`); if (fix) console.log(`         -> ${fix}`); };
const warn = (m, fix) => { warns++; console.log(`  [WARN] ${m}`); if (fix) console.log(`         -> ${fix}`); };
const head = (m) => console.log(`\n${m}`);

function adb(...a) {
  const r = win ? spawnSync(['adb', ...a].join(' '), { encoding: 'utf8', shell: true }) : spawnSync('adb', a, { encoding: 'utf8' });
  if (r.error) return { ok: false, out: String(r.error.code || r.error.message), missing: r.error.code === 'ENOENT' };
  return { ok: r.status === 0, out: `${r.stdout || ''}${r.stderr || ''}`.trim(), missing: !win && r.status === 127 };
}

function get(host, port, path, { headers = {}, timeout = 8000, maxBytes = 200000 } = {}) {
  return new Promise((resolve) => {
    const t0 = Date.now();
    const req = http.get({ host, port, path, headers, timeout, family: host.includes(':') ? 6 : host === 'localhost' ? 0 : 4 }, (res) => {
      let size = 0, kept = 0; const chunks = [];
      res.on('data', (c) => { size += c.length; if (kept < maxBytes) { const part = c.subarray(0, maxBytes - kept); chunks.push(part); kept += part.length; } });
      res.on('end', () => resolve({ status: res.statusCode, size, ms: Date.now() - t0, body: Buffer.concat(chunks).toString('utf8') }));
    });
    req.on('timeout', () => { req.destroy(); resolve({ error: `timed out after ${timeout / 1000}s` }); });
    req.on('error', (e) => resolve({ error: e.code || e.message }));
  });
}

(async () => {
  console.log('AgentCare phone connection doctor');

  // 1 + 2: adb
  head('1. Phone and USB tunnel');
  let serial = process.env.ANDROID_SERIAL;
  const v = adb('version');
  if (!v.ok) bad('adb is not available in PATH.', 'Install Android platform-tools and add the folder to PATH, then reopen the terminal.');
  else {
    const lines = adb('devices').out.split('\n').slice(1).map((l) => l.trim()).filter(Boolean);
    const ready = lines.filter((l) => /\sdevice$/.test(l)).map((l) => l.split(/\s+/)[0]);
    const other = lines.filter((l) => !/\sdevice$/.test(l));
    for (const l of other) bad(`adb lists "${l}"`, /unauthorized/.test(l) ? 'Unlock the phone and accept the "Allow USB debugging" prompt.' : /offline/.test(l) ? 'Unplug and re-plug the cable, or run: adb kill-server' : 'Check the cable and USB debugging.');
    if (!ready.length) bad('No phone is connected and authorised.', 'Enable USB debugging, plug in the cable, run: adb devices');
    else {
      if (ready.length > 1 && !serial) warn(`Several devices connected (${ready.join(', ')}).`, 'Set ANDROID_SERIAL=<serial> (PowerShell: $env:ANDROID_SERIAL="<serial>") so the tunnel goes to the right phone.');
      serial = serial || ready[0];
      ok(`phone found: ${serial}`);
      const base = serial ? ['-s', serial] : [];
      const have = adb(...base, 'reverse', '--list').out;
      for (const [p, what] of [[MP, 'Metro (app bundle)'], [AP, 'backend (login, chat)']]) {
        if (!new RegExp(`tcp:${p}\\s+tcp:${p}`).test(have)) {
          const r = adb(...base, 'reverse', `tcp:${p}`, `tcp:${p}`);
          r.ok ? ok(`tunnel tcp:${p} was missing for ${what}; created it`) : bad(`could not create tunnel tcp:${p} for ${what}: ${r.out}`);
        } else ok(`tunnel tcp:${p} exists for ${what}`);
      }
    }
  }

  // 3: Metro
  head(`2. Metro dev server on port ${MP}`);
  const reach = {};
  for (const h of ['127.0.0.1', '::1']) reach[h] = await get(h, MP, '/status', { timeout: 4000 });
  for (const [h, r] of Object.entries(reach)) {
    if (r.body && /running/.test(r.body)) ok(`${h}:${MP} answers (${r.ms} ms)`);
    else console.log(`  [ -- ] ${h}:${MP} no answer (${r.error || 'HTTP ' + r.status})`);
  }
  if (!/running/.test(reach['127.0.0.1'].body || '')) {
    if (/running/.test(reach['::1'].body || '')) bad('Metro listens on IPv6 only. The phone tunnel uses IPv4, so Expo Go cannot connect (this causes "Failed to download remote update").', 'Stop Metro and start it with:  npm start   (it avoids the --localhost flag that causes this).');
    else bad(`Nothing is listening on port ${MP}.`, 'In another terminal run:  npm start   and leave it running (do not press Ctrl+C). If it printed a different port, run: npm run doctor -- --port <port>');
    return finish();
  }

  // 4: manifest
  head('3. What Expo Go downloads first (manifest)');
  const mf = await get('127.0.0.1', MP, '/', { headers: { 'Expo-Platform': 'android', Accept: 'application/expo+json,application/json' }, timeout: 20000 });
  let bundleUrl = null;
  if (mf.error) bad(`manifest request failed: ${mf.error}`);
  else if (mf.status !== 200) bad(`manifest returned HTTP ${mf.status}`, mf.body.slice(0, 300));
  else {
    try {
      const j = JSON.parse(mf.body); bundleUrl = j.launchAsset && j.launchAsset.url;
      ok(`manifest served (${mf.ms} ms), SDK runtime ${j.runtimeVersion || '?'}`);
      const host = bundleUrl && new URL(bundleUrl).hostname;
      if (host && host !== '127.0.0.1' && host !== 'localhost') warn(`The bundle URL points to ${host}, which the phone can only reach over the same Wi-Fi, not through the USB tunnel.`, 'Start Metro with:  npm start   (it advertises 127.0.0.1).');
      else ok(`bundle URL host is ${host}, reachable through the tunnel`);
    } catch { bad('manifest is not valid JSON', mf.body.slice(0, 200)); }
  }

  // 5: bundle
  head('4. JavaScript bundle (the part that can be slow or fail to compile)');
  if (skipBundle || !bundleUrl) console.log('  [ -- ] skipped');
  else {
    console.log('  downloading... the first time Metro compiles everything, this can take 1-3 minutes on a slow PC');
    const u = new URL(bundleUrl);
    const b = await get('127.0.0.1', u.port || MP, u.pathname + u.search, { headers: { 'Expo-Platform': 'android' }, timeout: 600000, maxBytes: 4000 });
    if (b.error) bad(`bundle download failed: ${b.error}`);
    else if (b.status !== 200) bad(`Metro could not build the app (HTTP ${b.status}). This is the real error:`, b.body.slice(0, 700).replace(/\s+/g, ' '));
    else {
      ok(`bundle built and downloaded: ${(b.size / 1048576).toFixed(1)} MB in ${(b.ms / 1000).toFixed(1)} s`);
      if (b.ms > 40000) warn('The first build was slow. Expo Go may time out on a cold start.', 'It is cached now: close Expo Go completely and open the app again. Later loads take a few seconds.');
    }
  }

  // 6: backend
  head(`5. AgentCare backend on port ${AP}`);
  const be = await get('127.0.0.1', AP, '/api/health', { timeout: 5000 });
  if (be.status === 200) {
    let llm = ''; try { const j = JSON.parse(be.body); llm = j.llm && j.llm.ok ? ` (language model ready: ${j.llm.model})` : ' (language model offline: rule-based mode)'; } catch { /* ignore */ }
    ok(`backend answers${llm}`);
  } else bad(`backend does not answer on port ${AP}: ${be.error || 'HTTP ' + be.status}`, 'Start it in another terminal:  scripts\\run.bat   (Windows)  or  scripts/run.sh');

  finish();
})();

function finish() {
  console.log('\n' + (fails ? `RESULT: ${fails} problem(s) found. Fix the first [FAIL] above, then run this again.`
    : warns ? 'RESULT: connection works, with warnings (see [WARN]).' : 'RESULT: everything the phone needs is reachable.'));
  if (!fails) console.log('Now open the project in Expo Go (npm run android). If Expo Go still shows an error, force-stop Expo Go, clear its storage (Settings > Apps > Expo Go) and update it from the Play Store.');
  process.exit(fails ? 1 : 0);
}
