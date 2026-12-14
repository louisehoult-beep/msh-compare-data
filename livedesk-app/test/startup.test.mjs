import { test } from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';

// Runs the real src/main.js with fake native plugins, to prove the launch image
// comes down and the app renders even when the store or sign-in never answers.
async function launch(hang) {
  const fake = `
    const h = new Set(${JSON.stringify(hang)});
    const call = (name, value) => () => h.has(name) ? new Promise(() => {}) : Promise.resolve(value);
    const any = new Proxy({}, { get: (_, k) => call(k, {}) });
    export const Capacitor = { isNativePlatform: () => true, getPlatform: () => 'ios' };
    export const registerPlugin = () => any;
    export const App = any, Browser = any, StatusBar = any, FirebaseMessaging = any;
    export const Style = { Dark: 'DARK' };
    export const SplashScreen = { hide: async () => { globalThis.__splashHidden = true; } };
    export const Preferences = { get: async () => ({ value: null }), set: async () => {}, remove: async () => {} };
    export const Purchases = new Proxy({}, { get: (_, k) => call(k, k === 'getOfferings' ? { all: {} } : { customerInfo: {} }) });
    export const createClient = () => ({ auth: {
      getSession: call('getSession', { data: { session: null } }),
      signInAnonymously: call('signInAnonymously', { data: { user: { id: 'u1', is_anonymous: true } }, error: null }),
    } });
  `;
  const config = `export const CONFIG = { version: '0', supabaseUrl: 'https://x.invalid', supabaseAnonKey: 'k', revenueCatKey: { ios: 'k', android: 'k' }, specialities: [] };`;
  const out = await build({
    entryPoints: [new URL('../src/main.js', import.meta.url).pathname], bundle: true, write: false, format: 'iife',
    plugins: [{ name: 'fakes', setup(b) {
      b.onResolve({ filter: /^(@capacitor|@capacitor-firebase|@revenuecat|@supabase)\/|config\.js$/ }, (a) => ({ path: a.path, namespace: 'fake' }));
      b.onLoad({ filter: /.*/, namespace: 'fake' }, (a) => ({ contents: a.path.endsWith('config.js') ? config : fake, loader: 'js' }));
    } }],
  });
  const el = () => ({ innerHTML: '', style: {}, classList: { toggle() {}, remove() {} }, addEventListener() {}, setAttribute() {}, querySelectorAll: () => [], appendChild() {} });
  const app = el();
  globalThis.__splashHidden = false;
  const doc = { getElementById: (id) => (id === 'app' ? app : null), createElement: el, body: el(), addEventListener() {}, querySelectorAll: () => [], activeElement: null };
  const timers = [];
  const soon = (fn) => { const t = setImmediate(fn); timers.push(t); return t; }; // every timeout fires at once
  new Function('window', 'document', 'setTimeout', 'clearTimeout', 'setInterval', 'fetch', out.outputFiles[0].text)(
    { addEventListener() {}, scrollY: 0 }, doc, soon, clearImmediate, () => 0,
    async () => ({ status: 200, json: async () => ({ ok: true, access: false }) }),
  );
  for (let i = 0; i < 50; i++) await new Promise((r) => setImmediate(r));
  return { hidden: globalThis.__splashHidden, html: app.innerHTML };
}

for (const hang of [['getOfferings'], ['getCustomerInfo'], ['configure', 'logIn'], ['signInAnonymously'], ['getSession']]) {
  test(`launch completes when ${hang.join(' and ')} never answers`, async () => {
    const r = await launch(hang);
    assert.equal(r.hidden, true, 'launch image still up');
    assert.ok(!r.html.includes('spinner'), 'still on the loading screen');
    assert.ok(r.html.length > 0);
  });
}
